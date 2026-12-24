"""orchestrator-authored gate: the models panel must also surface llama-server SIDECARS (gemma4 vision :8336,
GLM :8090) as loaded local models — not just ollama models. Root cause of the owner-reported bug: GPU is
busy from a sidecar but ollama /api/ps is empty, so nothing showed. Pure/headless; readers monkeypatched."""
import io
import json
import subprocess
from types import SimpleNamespace

import pytest

from fleet_tui.sources import modelstate
from fleet_tui.models import ModelState


# ── the pure composer now takes a `sidecars` list ──────────────────────────────────────

def test_build_includes_sidecars_as_loaded_and_busy():
    ps = [{"name": "qwen3.6:35b", "size": 23e9, "expires_at": ""}]
    # a sidecar with a LIVE request on its own port → in-flight (busy from its OWN flag now,
    # NOT global gpu_busy — see the fix in _sidecar_busy).
    sidecars = [{"name": "gemma4-e4b-q4-k-m", "port": 8336, "busy": True}]
    states = modelstate.build_model_states(ps, ["qwen3.6:35b", "gemma4:12b"],
                                           now_epoch=1.0, gpu_busy=True, sidecars=sidecars)
    side = [s for s in states if "8336" in s.name]
    assert len(side) == 1, "the :8336 sidecar must appear exactly once"
    assert side[0].loaded is True
    assert side[0].busy is True            # from the sidecar's own request flag
    # an IDLE sidecar is NOT in-flight even when the GPU is busy (the owner-reported false-positive)
    idle = [{"name": "gemma4-e4b-q4-k-m", "port": 8336, "busy": False}]
    st2 = modelstate.build_model_states(ps, [], 1.0, gpu_busy=True, sidecars=idle)
    assert [s for s in st2 if "8336" in s.name][0].busy is False


def test_sidecar_name_identifies_the_port():
    # the display name must make it distinguishable from an ollama model (owner sees WHICH thing is loaded)
    sidecars = [{"name": "gemma4-e4b-q4-k-m", "port": 8336}]
    states = modelstate.build_model_states([], [], 1.0, gpu_busy=False, sidecars=sidecars)
    assert len(states) == 1
    assert "8336" in states[0].name and "gemma4-e4b-q4-k-m" in states[0].name


def test_sidecars_grouped_with_loaded_before_cold():
    # order: ollama-loaded, then sidecars (also loaded), then cold on-disk models
    ps = [{"name": "qwen3-coder:30b", "size": 19e9, "expires_at": ""}]
    sidecars = [{"name": "gemma4-e4b-q4-k-m", "port": 8336}]
    states = modelstate.build_model_states(ps, ["qwen3-coder:30b", "llama3:8b"],
                                           1.0, gpu_busy=True, sidecars=sidecars)
    loaded = [s for s in states if s.loaded]
    cold = [s for s in states if not s.loaded]
    assert all(s.loaded for s in loaded) and len(loaded) == 2      # ollama model + sidecar
    assert [s.name for s in cold] == ["llama3:8b"]                 # cold set unchanged


def test_backward_compat_no_sidecars_arg():
    # existing callers pass no sidecars → behaves EXACTLY as before (default empty)
    ps = [{"name": "qwen3.6:35b", "size": 23e9, "expires_at": ""}]
    a = modelstate.build_model_states(ps, ["qwen3.6:35b", "gemma4:12b"], 1.0, gpu_busy=False)
    assert [s.name for s in a] == ["qwen3.6:35b", "gemma4:12b"]
    assert a[0].loaded is True and a[1].loaded is False


def test_empty_sidecars_adds_nothing():
    states = modelstate.build_model_states([], ["m1"], 1.0, gpu_busy=False, sidecars=[])
    assert [s.name for s in states] == ["m1"]


# ── the sidecar reader (the only I/O) — safe + parses OpenAI /v1/models ──────────────────

def test_read_sidecars_safe_when_endpoint_down(monkeypatch):
    def boom(*a, **k):
        raise OSError("connection refused")
    monkeypatch.setattr(modelstate.urllib.request, "urlopen", boom)
    assert modelstate.read_sidecars() == []          # asleep/unbound sidecars → [], never raises


def test_read_sidecars_parses_v1_models(monkeypatch):
    # one endpoint responds with an OpenAI-style /v1/models payload → one loaded sidecar record
    class _Resp:
        def __init__(self, body): self._b = body.encode()
        def read(self): return self._b
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(url, timeout=0):
        if "8336" in str(url):
            return _Resp('{"data":[{"id":"gemma4-e4b-q4-k-m"}]}')
        raise OSError("down")                         # :8090 asleep
    monkeypatch.setattr(modelstate.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(modelstate, "_sidecar_vram_mb", lambda port: 0)
    monkeypatch.setattr(modelstate, "_sidecar_busy", lambda port: False)
    recs = modelstate.read_sidecars()
    assert any(r["name"] == "gemma4-e4b-q4-k-m" and r["port"] == 8336 for r in recs)
    assert all(r["port"] != 8090 for r in recs)      # the down endpoint contributes nothing


def test_module_stays_headless():
    import sys
    src = open(sys.modules["fleet_tui.sources.modelstate"].__file__).read()
    assert "import textual" not in src


# ── a sidecar that could not be checked is neither busy nor idle ─────────────────────────

ROW = "ESTAB 0 0 127.0.0.1:8336 127.0.0.1:5000"
SS = {"missing": (FileNotFoundError(2, "No such file or directory", "ss"), None), "not-executable": (PermissionError(13, "Permission denied"), None),
      "hangs": (subprocess.TimeoutExpired("ss", 3), None), "no-text": (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x"), None), "fails": (("", 1), None), "killed": (("\n", -9), None),
      "busy": ((ROW, 0), True), "busy-and-fails": ((ROW, 1), True), "idle": (("", 0), False), "blank": (("\n", 0), False)}
NAME = "[b] vision (:8336)"


@pytest.fixture
def sidecar(monkeypatch):
    """One sidecar on port 8336, and what `ss` answers for it."""
    def make(how):
        answer, busy = SS[how]

        def run(args, **kw):
            if args[0] == "ss" and not isinstance(answer, Exception):
                assert args[-1] == "( sport = :8336 )"
                return SimpleNamespace(stdout=answer[0], returncode=answer[1])
            raise answer if args[0] == "ss" else OSError("no other program")

        def web(url, **kw):
            if ":8336/" in str(url):
                return io.BytesIO(json.dumps({"data": [{"id": "[b] vision"}]}).encode())
            raise OSError("nobody")
        for cache in ("_sidecar_busy_cache", "_sidecar_vram_cache", "_util_cache"):
            monkeypatch.setattr(modelstate, cache, {})
        monkeypatch.setattr(modelstate.subprocess, "run", run)
        monkeypatch.setattr(modelstate.urllib.request, "urlopen", web)
        return busy
    return make


@pytest.mark.parametrize("how", SS)
def test_a_sidecar_that_could_not_be_checked_has_a_state_of_its_own(sidecar, how):
    """It was busy=False, which every reader takes as idle."""
    from fleet_tui.sources import inflight
    from fleet_tui.widgets.format import format_coding
    busy = sidecar(how)
    row, = modelstate.list_models()
    assert (row.name, row.loaded) == (NAME, True) and row.busy is busy
    assert modelstate._sidecar_busy(8336) is busy and modelstate._sidecar_busy_cache[8336][1] is busy   # also from the cache
    assert [entry["name"] for entry in inflight.build_inflight([row], [], [])] == [NAME] * (busy is True)
    state = {None: "[yellow]? could not be checked for requests[/] (ss)", True: "[yellow]▶ in-flight[/]", False: "[green]◍ warm[/]    "}[busy]
    assert f"  {state}  " in format_coding([], [row], 0)


# Under the name of the case: the row of the table, the line under it, and the row under the name of the box
UNKNOWN = ["—                             ? [b] vision (:8336) 0.0GB    —", "⚠ 1 loaded model (?) could not be checked for requests (ss)", "? [b] vision (:8336) could not be checked (ss)"]
IDLE = ["—                             ◍ [b] vision (:8336) 0.0GB    —", "◍ [b] vision (:8336) idle"]
BUSY = ["● [b] vision (:8336) 0.0GB    —                             —", "◍ [b] vision (:8336) idle"]


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("how,shown,said,stopped", [
    ("missing", UNKNOWN, "No idle models to unload. 1 left loaded: could not be checked for requests (ss)", []),
    ("fails", UNKNOWN, "No idle models to unload. 1 left loaded: could not be checked for requests (ss)", []),
    ("idle", IDLE, "✅ Unloaded idle models: [b] vision (:8336)", [NAME]), ("busy", BUSY, "No idle models to unload.", [])],
    ids=["missing", "fails", "control-idle", "control-busy"])
async def test_the_panel_and_the_unload_key_say_that_a_sidecar_could_not_be_checked(sidecar, monkeypatch, how, shown, said, stopped, width):
    """The panel said `idle`, and the key said that the model had been unloaded as an idle one."""
    app_module = pytest.importorskip("fleet_tui.app")
    from textual.content import Content
    from fleet_tui.models import FleetBox
    sidecar(how)
    rows, sent, notes = modelstate.list_models(), [], []
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._fx = False
        app._apply({**app_module.gather_data(), "path_notices": {}, "models": rows, "boxes": [FleetBox()], "models_by_box": {"local": rows}})
        await pilot.pause()
        lines = str(app.query_one("#models").render()).split("\n")
        monkeypatch.setattr(app, "notify", lambda message, **kw: notes.append(Content.from_markup(message).plain))
        monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: sent.append(args))
        await pilot.press("u")
        await pilot.pause()
    assert lines[0].split() == ["▶", "IN-FLIGHT", f"({int(how == 'busy')})", "◍", "LOADED", f"({int(how != 'busy')})", "○", "IDLE", "(0)"]
    assert lines[1:1 + len(shown)] == [*shown[:-1], "local MODELS"] and lines[1 + len(shown)] == shown[-1]
    assert (notes, sent) == ([said], [["ollama", "stop", name] for name in stopped])


def test_the_unload_key_names_the_unloaded_and_the_unknown(monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    said, sent = [], []
    monkeypatch.setattr(modelstate, "list_models", lambda: [ModelState("a", loaded=True), ModelState("b", loaded=True, busy=None), ModelState("c", loaded=True, busy=True),
                                                            ModelState("d", loaded=True, busy=None), ModelState("e")])
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: sent.append(args[-1]))
    app_module.FleetTUI.action_unload_idle_models(SimpleNamespace(notify=lambda message, **kw: said.append(message)))
    assert (said, sent) == (["✅ Unloaded idle models: a · 2 left loaded: could not be checked for requests (ss)"], ["a"])


def test_the_table_counts_the_models_that_could_not_be_checked():
    from fleet_tui.widgets.format import format_models
    rows = [ModelState(name, loaded=True, busy=busy) for name, busy in (("a", None), ("b", False), ("c", None), ("d", True))]
    lines = format_models(rows).split("\n")
    assert lines[-1] == "[yellow]⚠ 2 loaded models (?) could not be checked for requests[/] (ss)"
    assert [line.count("[yellow]?[/]") for line in lines] == [0, 1, 0, 1, 0]
    assert "?" not in format_models(rows[1::2])   # control
