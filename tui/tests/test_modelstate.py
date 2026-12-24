"""Tests for the fleet-model-state source (loaded/running vs cold/idle)."""
import io
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from fleet_tui.sources import modelstate
from fleet_tui.sources.modelstate import build_model_states, read_ps, read_tags
from fleet_tui.models import ModelState


def test_build_loaded_and_cold():
    now = 1000.0
    ps = [{"name": "qwen3-coder:30b", "size": 18_600_000_000, "expires_at": ""}]
    tags = ["qwen3-coder:30b", "gemma4:12b", "qwen3.6:35b-a3b-q4_K_M"]
    states = build_model_states(ps, tags, now)
    by_name = {s.name: s for s in states}
    assert by_name["qwen3-coder:30b"].loaded is True
    assert abs(by_name["qwen3-coder:30b"].gb - 18.6) < 0.1
    # the two not in ps are cold (loaded False), and not duplicated
    assert by_name["gemma4:12b"].loaded is False
    assert by_name["qwen3.6:35b-a3b-q4_K_M"].loaded is False
    assert len(states) == 3


def test_idle_countdown():
    now = 1000.0
    # expires 5 minutes from now (epoch 1300 = now+300)
    import datetime
    exp = datetime.datetime.fromtimestamp(now + 300, datetime.timezone.utc).isoformat()
    ps = [{"name": "m", "size": 1_000_000_000, "expires_at": exp}]
    states = build_model_states(ps, ["m"], now)
    assert states[0].loaded is True
    assert states[0].idle_in == "5m"


def test_build_empty():
    assert build_model_states([], [], 1000.0) == []


def test_all_cold_when_none_loaded():
    states = build_model_states([], ["a", "b"], 1000.0)
    assert all(not s.loaded for s in states)
    assert len(states) == 2


def test_reader_safety():
    with patch("urllib.request.urlopen", side_effect=Exception("boom")):
        assert read_ps() == []
        assert read_tags() == []


def test_busy_when_gpu_active():
    ps = [{"name": "m", "size": 1_000_000_000, "size_vram": 1_000_000_000, "expires_at": ""}]
    busy = build_model_states(ps, ["m"], 1000.0, gpu_busy=True)
    assert busy[0].loaded is True and busy[0].busy is True
    idle = build_model_states(ps, ["m"], 1000.0, gpu_busy=False)
    assert idle[0].busy is False


def test_sidecar_busy_from_own_request_not_global_gpu():
    # THE FIX: an idle resident sidecar must NOT show in-flight just because the GPU is busy
    # (this is the gemma4-vision false-'in-flight' the owner spotted during the eval).
    sc_idle = [{"name": "gemma4-vision", "port": 8336, "gb": 0.3, "busy": False}]
    st = build_model_states([], [], 1000.0, gpu_busy=True, sidecars=sc_idle)
    scs = [s for s in st if "8336" in s.name][0]
    assert scs.loaded is True and scs.busy is False   # gpu_busy=True but sidecar idle → NOT busy
    # a sidecar WITH a live request on its own port shows in-flight even when the GPU is idle
    sc_busy = [{"name": "gemma4-vision", "port": 8336, "gb": 0.3, "busy": True}]
    st2 = build_model_states([], [], 1000.0, gpu_busy=False, sidecars=sc_busy)
    assert [s for s in st2 if "8336" in s.name][0].busy is True


def test_bonsai_sidecar_registered_and_loads():
    """Bonsai (on-demand llama-server :8100) is a known sidecar and shows as a LOADED model with
    in-flight when its sidecar record is present (mirrors the gemma4/glm sidecar handling)."""
    from fleet_tui.sources.modelstate import SIDECARS, build_model_states
    assert (8100, "bonsai-ternary") in SIDECARS
    sc = [{"name": "Bonsai-Ternary-27B", "port": 8100, "gb": 9.0, "busy": True}]
    states = build_model_states([], [], 1000.0, sidecars=sc)
    b = [s for s in states if "Bonsai-Ternary-27B" in s.name]
    assert len(b) == 1
    assert b[0].loaded is True and b[0].busy is True and b[0].gb == 9.0
    assert ":8100" in b[0].name          # port in the name → distinguishable from an ollama model


# ── a GPU load that could not be read is neither a load of 0 nor one at work ─────────────────────────

NO_LOAD = {   # what `nvidia-smi` answers: its text and exit status, or how it ends without an answer
    "missing": FileNotFoundError(2, "No such file or directory", "nvidia-smi"), "not-executable": PermissionError(13, "Permission denied"),
    "hangs": subprocess.TimeoutExpired("nvidia-smi", 5), "no-text": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x"),
    "fails": ("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.\n", 9), "no-card": ("No devices were found\n", 6), "silent-and-fails": ("", 1),
    "nothing": ("", 0), "blank": ("\n \n", 0), "text": ("no load today\n", 0), "not-available": ("[N/A]\n", 0), "a-fraction": ("3.5\n", 0), "digits-of-another-kind": ("\u00b2\n", 0),
    "too-many-digits": ("9" * 5000 + "\n", 0), "one-of-two": ("3\n[N/A]\n", 0), "the-first-of-two": ("ERR!\n19\n", 0),
    "only-the-second-card": ("0, 1\n", 0), "a-gap": ("0, 0\n0, 2\n", 0), "a-number-twice": ("0, 0\n0, 0\n", 0), "twice-among-three": ("0, 0\n0, 1\n0, 1\n", 0),
    "no-number": ("0, 0\n0, [N/A]\n", 0), "no-second-field": ("no load\n0, 1\n", 0), "only-loads": (" 0 0\n", 0), "ten-digits": ("9999999999\n", 0), "below-zero": ("-5\n", 0),
    "one-is-lost": ("0\nUnable to determine the device handle for GPU1: GPU is lost.\n", 15), "a-load-and-fails": ("0\n", 1)}
LOAD = {"idle": (("0\n", 0), 0), "two-idle": (("0\n19\n", 0), 19), "blanks": ((" 7 \n\n", 0), 7), "busy": (("20\n", 0), 20), "one-of-two-busy": (("0\n95\n", 0), 95),
        "busy-beside-an-unread-one": (("95\n[N/A]\n", 0), 95), "just-busy-beside-an-unread-one": (("[N/A]\n20\n", 0), 20), "busy-and-fails": (("95\n", 1), 95),
        "busy-beside-digits-that-int-refuses": (("9" * 5000 + "\n95\n", 0), 95), "busy-only-the-second-card": (("95, 1\n", 0), 95), "busy-under-a-number-twice": (("0, 0\n95, 0\n", 0), 95),
        "busy-without-a-number": (("95, [N/A]\n", 0), 95), "named-in-another-order": (("3, 1\n0, 0\n", 0), 3)}


def _asked(args, text):
    """Of the lines `load, number of the card` what the query asks for."""
    return text if args[1].endswith(",index") else "".join(line.rsplit(",", 1)[0] + "\n" for line in text.splitlines())


@pytest.fixture
def smi(monkeypatch):
    """One loaded ollama model, `[b] big`, and what `nvidia-smi` answers. A line that is one word gets the number of its card."""
    def make(answer):
        if not isinstance(answer, Exception):
            lines = [line for line in answer[0].split("\n") if line.strip()]
            answer = ("".join(f"{line}, {number}\n" if len(line.split()) == 1 else f"{line}\n" for number, line in enumerate(lines)) or answer[0], answer[1])
        def run(args, **kw):
            if args[0] != "nvidia-smi" or isinstance(answer, Exception):
                raise answer if args[0] == "nvidia-smi" else OSError("no other program")
            return SimpleNamespace(stdout=_asked(args, answer[0]), returncode=answer[1])

        def web(url, **kw):
            if str(url).endswith(("/api/ps", "/api/tags")):
                return io.BytesIO(b'{"models": [{"name": "[b] big", "size": 5000000000, "size_vram": 5000000000}]}')
            raise OSError("nobody")
        monkeypatch.setattr(modelstate, "_util_cache", {})
        monkeypatch.setattr(modelstate.subprocess, "run", run)
        monkeypatch.setattr(modelstate.urllib.request, "urlopen", web)
    return make


@pytest.mark.parametrize("answer", NO_LOAD.values(), ids=NO_LOAD)
def test_a_gpu_load_that_could_not_be_read_is_not_known(smi, answer):
    """It was 0, or that of the other card, so a model at work was an idle one."""
    smi(answer)
    assert modelstate.read_gpu_util() is None and modelstate.read_gpu_util() is None   # also from the cache
    row, = modelstate.list_models()
    assert (row.name, row.loaded, row.busy, row.sidecar) == ("[b] big", True, None, False)


@pytest.mark.parametrize("answer,load", LOAD.values(), ids=LOAD)
def test_control_a_gpu_load_that_was_read(smi, answer, load):
    smi(answer)
    assert modelstate.read_gpu_util() == load and type(modelstate.read_gpu_util()) is int
    row, = modelstate.list_models()
    assert row.busy is (load >= 20)


# Under the name of the case: the row of the table, the line under it if there is one, the row under the name of the box, and what the key says
GPU_ROWS = {
    "missing": (["—                             ? [b] big 5.0GB               —", "1 loaded model (?) could not be checked for GPU load (nvidia-smi)"],
                "? [b] big could not be checked (nvidia-smi)", "No idle models to unload. 1 left loaded: could not be checked for GPU load (nvidia-smi)"),
    "idle": (["—                             ◍ [b] big 5.0GB               —"], "◍ [b] big idle", "▶ Sent `ollama stop` for idle models: [b] big"),
    "busy": (["● [b] big 5.0GB               —                             —"], "▶ [b] big busy", "No idle models to unload.")}
GPU_ROWS["fails"] = GPU_ROWS["one-of-two"] = GPU_ROWS["missing"]


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("how", GPU_ROWS)
async def test_the_panel_and_the_unload_key_say_that_the_gpu_load_is_not_known(smi, monkeypatch, how, width):
    """The panel said `idle`, and the key unloaded the model. The header stays as it is: a machine without `nvidia-smi` is an ordinary one."""
    app_module = pytest.importorskip("fleet_tui.app")
    from textual.content import Content
    from fleet_tui.models import FleetBox
    smi(NO_LOAD[how] if how in NO_LOAD else LOAD[how][0])
    rows, sent, notes = modelstate.list_models(), [], []
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._cos = {"cats": {"health": False}}   # else the panels are always animated
        app._apply({**app_module.gather_data(), "path_notices": {}, "models": rows, "util": modelstate.read_gpu_util(), "boxes": [FleetBox()], "models_by_box": {"local": rows}})
        app._fx = False
        app._paint()
        moving = app._anything_active()
        await pilot.pause()
        markup = app_module.fmt.format_models(rows)
        lines = str(app.query_one("#models").render()).split("\n")
        header = "".join(part.text for part in app.query_one("HeaderTitle").render_line(0)).strip()
        monkeypatch.setattr(app, "notify", lambda message, **kw: notes.append(Content.from_markup(message).plain))
        monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: sent.append(args))
        await pilot.press("u")
        await pilot.pause()
    table, row, said = GPU_ROWS[how]
    assert lines[1:3 + len(table)] == [*table, "local MODELS", row]
    assert (notes, sent) == ([said], [["ollama", "stop", "[b] big"]] * (how == "idle"))
    assert header == f"Fleet TUI — v{app_module.VERSION}  ✓clear · {app.theme}" and "yellow" not in markup and "⚠" not in markup
    assert moving is (how == "busy")


@pytest.mark.parametrize("starts_after,busy", [("ps", True), ("tags", True), ("nothing", True), ("the load", False)], ids=["ps", "tags", "control-before-all", "control-after-the-load"])
def test_a_request_that_starts_while_the_models_are_listed_is_seen(monkeypatch, starts_after, busy):
    """The load was read before the lists, so a model that began to work meanwhile was idle, and `u` stopped it."""
    app_module = pytest.importorskip("fleet_tui.app")
    done, sent = ["nothing"], []

    def web(url, **kw):
        if not str(url).endswith(("/api/ps", "/api/tags")):
            raise OSError("nobody")
        done.append(str(url).rsplit("/", 1)[1])
        return io.BytesIO(b'{"models": [{"name": "big", "size": 5000000000, "size_vram": 5000000000}]}')

    def run(args, **kw):
        load = 80 if starts_after in done else 0
        done.append("the load")
        return SimpleNamespace(stdout=_asked(args, f"{load}, 0\n"), returncode=0)
    monkeypatch.setattr(modelstate, "_util_cache", {})   # a load from the cache is older than the lists
    monkeypatch.setattr(modelstate.subprocess, "run", run)
    monkeypatch.setattr(modelstate.urllib.request, "urlopen", web)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: sent.append(args))
    app_module.FleetTUI.action_unload_idle_models(SimpleNamespace(notify=lambda message, **kw: None))
    assert sent == [["ollama", "stop", "big"]] * (not busy)
    done[:], modelstate._util_cache = ["nothing"], {}
    row, = modelstate.list_models()
    assert row.busy is busy


def test_the_unload_key_names_each_reason(monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    said, sent = [], []
    rows = modelstate.build_model_states([{"name": "a", "size_vram": 9}, {"name": "b", "size_vram": 9}], [], 0, None, [{"name": "a", "port": 1, "busy": busy} for busy in (None, False, True)])
    monkeypatch.setattr(modelstate, "list_models", lambda: rows)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: sent.append(args))
    app_module.FleetTUI.action_unload_idle_models(SimpleNamespace(notify=lambda message, **kw: said.append(message)))
    assert (said, sent) == (["No idle models to unload. 1 left loaded: could not be checked for requests (ss) · 2 left loaded: could not be checked for GPU load (nvidia-smi)"
                             " · 1 left loaded: a sidecar, which ollama does not run"], [])


def test_the_table_has_a_line_for_each_program_that_gave_no_answer():
    from fleet_tui.widgets.format import format_models
    rows = modelstate.build_model_states([{"name": "a", "size_vram": 9}, {"name": "b", "size_vram": 9}], [], 0, None, [{"name": "c", "port": 1, "busy": None}])
    lines = format_models(rows).split("\n")
    assert lines[-2:] == ["[yellow]⚠ 1 loaded model (?) could not be checked for requests[/] (ss)", "[dim]2 loaded models (?) could not be checked for GPU load[/] (nvidia-smi)"]
    assert ["[dim]?[/]" in line for line in lines[1:4]] == [True, True, False] and "[yellow]?[/]" in lines[3]


def test_the_coding_view_says_that_the_gpu_load_is_not_known():
    """It said 0% and idle."""
    from fleet_tui.models import ModelState
    from fleet_tui.widgets.format import format_coding
    row = ModelState("big", loaded=True, gb=5.0, busy=None)
    for frame in (None, 3):
        lines = format_coding([], [row], None, frame).split("\n")
        assert lines[0] == "GPU utilization: [dim]could not be checked[/] (nvidia-smi)"
        assert [line for line in lines if "big" in line and line.startswith("  [dim]? could not be checked for GPU load[/] (nvidia-smi)  ")]
        assert "idle" not in format_coding([], [], None, frame)
    assert format_coding([], [], 0).split("\n")[0] == "GPU utilization: [green]0%[/]   [green](idle)[/]" and "(none loaded — GPU idle)" in format_coding([], [], 0)   # control


@pytest.mark.parametrize("answer,loads", [("1, 2, 30, 0\n1, 2, 30, [N/A]\n", [0, None]), ("1, 2, 30, 95\n", [95]), ("", [])], ids=["one-of-two", "control", "control-no-card"])
def test_the_json_answers_have_null_for_a_load_that_could_not_be_read(monkeypatch, capsys, answer, loads):
    """They had 0, and the text said 0%."""
    import json
    import sys
    from fleet_tui.fleet_cli import __main__ as cli
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.sources import health
    monkeypatch.setattr(health, "_cache", {})
    monkeypatch.setattr(health.subprocess, "run", lambda *args, **kw: SimpleNamespace(stdout=answer, returncode=0))
    snap = HealthSnapshot(gpu=health.read_gpu())
    monkeypatch.setattr(health, "snapshot", lambda: snap)
    monkeypatch.setattr(cli.jobs, "list_jobs", lambda: [])
    monkeypatch.setattr(cli.dispatch, "recent", lambda: [])
    monkeypatch.setattr(cli.cloud_legs, "cloud_snapshot", lambda rows: [])
    for verb in ("status", "context"):
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["fleet", verb, "--json"])
        cli.main()
        assert json.loads(capsys.readouterr().out)["gpu"] == [{"used": 1, "total": 2, "temp": 30, "util": load} for load in loads]
        monkeypatch.setattr(sys, "argv", ["fleet", verb])
        cli.main()
        assert [line.split("°C, ")[1] for line in capsys.readouterr().out.split("\n") if "MiB" in line] == ["load could not be checked" if load is None else f"{load}%" for load in loads]


# ---- a model that ollama runs on the CPU, all or in part ----

GB = 10 ** 9
ON_CPU = {   # `size_vram` of a model of 5 GB, the load of the card, what is known, and the row under the name of the box
    "none-idle": (0, 0, None, "? big not known, runs on the CPU"), "none-busy": (0, 95, None, "? big not known, runs on the CPU"), "none-unread": (0, None, None, "? big not known, runs on the CPU"),
    "part-idle": (2 * GB, 0, None, "? big not known, runs partly on the CPU"), "part-below-the-limit": (5 * GB - 1, 19, None, "? big not known, runs partly on the CPU"),
    "part-busy": (2 * GB, 20, True, "▶ big busy"), "part-unread": (2 * GB, None, None, "? big not known, runs partly on the CPU"),
    "control-all-idle": (5 * GB, 0, False, "◍ big idle"), "control-all-busy": (5 * GB, 95, True, "▶ big busy"), "control-all-unread": (5 * GB, None, None, "? big could not be checked (nvidia-smi)"),
    "a-text-idle": ("x", 0, None, "? big not known, may run on the CPU"), "null-busy": (None, 95, None, "? big not known, may run on the CPU"), "true-idle": (True, 0, None, "? big not known, may run on the CPU"),
    "below-zero-idle": (-1, 0, None, "? big not known, may run on the CPU"), "a-list-idle": ([], 0, None, "? big not known, may run on the CPU"), "control-zero-as-text": ("0", 0, None, "? big not known, runs on the CPU"),
    "control-all-as-text": (str(5 * GB), 0, False, "◍ big idle"),
    "not-told-idle": ("", 0, None, "? big not known, may run on the CPU"), "not-told-busy": ("", 95, None, "? big not known, may run on the CPU"),
    "not-told-unread": ("", None, None, "? big not known, may run on the CPU")}
CPU_WHY = "runs at least partly on the CPU, so the GPU load does not say if it is idle"


@pytest.mark.parametrize("width", [80, 200])
@pytest.mark.parametrize("how", ON_CPU)
async def test_an_idle_card_does_not_make_a_model_on_the_cpu_idle(monkeypatch, how, width):
    """The panel said `idle`, and `u` stopped it at work. With a busy card it was at work, which is not known either."""
    app_module = pytest.importorskip("fleet_tui.app")
    from textual.content import Content
    from fleet_tui.models import FleetBox
    on_card, load, busy, row = ON_CPU[how]

    def run(args, **kw):
        if args[0] != "nvidia-smi" or load is None:
            raise FileNotFoundError(2, "No such file or directory")
        return SimpleNamespace(stdout=_asked(args, f"{load}, 0\n"), returncode=0)

    def web(url, **kw):
        if str(url).endswith(("/api/ps", "/api/tags")):
            model = {"name": "big", "size": 5 * GB, **({} if on_card == "" else {"size_vram": on_card})}
            return io.BytesIO(json.dumps({"models": [model]}).encode())
        raise OSError("nobody")
    monkeypatch.setattr(modelstate, "_util_cache", {})
    monkeypatch.setattr(modelstate.subprocess, "run", run)
    monkeypatch.setattr(modelstate.urllib.request, "urlopen", web)
    rows, sent, notes = modelstate.list_models(), [], []
    assert [(model.name, model.loaded, model.gb, model.busy) for model in rows] == [("big", True, 5.0, busy)]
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
    on_cpu = "on the CPU" in row
    assert lines[lines.index("local MODELS") + 1] == row
    why = CPU_WHY if "may run" not in row else "may run on the CPU, as ollama does not say how much of it is on a card"
    assert (f"1 loaded model (?) {why}" in lines) is on_cpu and ("could not be checked for GPU load" in "\n".join(lines)) is ("nvidia-smi" in row)
    assert sent == [["ollama", "stop", "big"]] * (busy is False) and len(notes) == 1
    assert notes[0].endswith(f" 1 left loaded: {why}") is on_cpu
    assert on_cpu is (f"[dim]{row.replace('big ', '')}[/]" in app_module.fmt.format_coding([], rows, load))


def test_the_reasons_of_several_models_are_counted_apart(monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    said, sent = [], []
    rows = modelstate.build_model_states([{"name": "a", "size": 9, "size_vram": 0}, {"name": "b", "size": 9, "size_vram": 3}, {"name": "c", "size": 9, "size_vram": 9}], [], 0, None)
    monkeypatch.setattr(modelstate, "list_models", lambda: rows)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: sent.append(args))
    app_module.FleetTUI.action_unload_idle_models(SimpleNamespace(notify=lambda message, **kw: said.append(message)))
    many = "run at least partly on the CPU, so the GPU load does not say if they are idle"
    assert (said, sent) == ([f"No idle models to unload. 1 left loaded: could not be checked for GPU load (nvidia-smi) · 2 left loaded: {many}"], [])
    assert app_module.fmt.format_models(rows).split("\n")[-2:] == ["[dim]1 loaded model (?) could not be checked for GPU load[/] (nvidia-smi)", f"[dim]2 loaded models (?) {many}[/]"]
    rows = modelstate.build_model_states([{"name": "a", "size_vram": 0}, {"name": "b"}, {"name": "c", "size": 9}, {"name": "d", "size_vram": 9}], [], 0, True)
    assert app_module.fmt.cpu_reasons(rows) == [(1, CPU_WHY), (2, "may run on the CPU, as ollama does not say how much of them is on a card")]


# ---- what `u` says if ollama does not answer, or cannot be told ----

PS = {"silent": (None, 1), "no-json": ("<html>", 1), "no-object": ("[]", 1), "no-models": ('{"error": "x"}', 1), "null": ('{"models": null}', 1), "no-list": ('{"models": {}}', 1),
      "control-none": ('{"models": []}', 0), "control-one": ('{"models": [{"name": "a", "size_vram": 9}]}', 0)}
UNREAD = "⚠ ollama did not answer with its loaded models, so none is unloaded."


@pytest.fixture
def key_u(monkeypatch):
    """What `u` says and sends. `answer` is that of /api/ps; a sidecar in `busy` is loaded beside, and `start` stands for Popen."""
    app_module = pytest.importorskip("fleet_tui.app")

    def press(answer, sidecars=(), start=None):
        said, sent = [], []

        def web(url, **kw):
            if answer is None or not str(url).endswith(("/api/ps", "/api/tags")):
                raise OSError("nobody")
            return io.BytesIO(answer.encode() if str(url).endswith("/api/ps") else b'{"models": []}')
        monkeypatch.setattr(modelstate.urllib.request, "urlopen", web)
        monkeypatch.setattr(modelstate, "read_sidecars", lambda: [{"name": "s", "port": 1, "busy": busy} for busy in sidecars])
        monkeypatch.setattr(modelstate, "_util_cache", {})
        monkeypatch.setattr(modelstate.subprocess, "run", lambda args, **kw: SimpleNamespace(stdout=_asked(args, "0, 0\n"), returncode=0))
        monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: start(args) if start and start(args) else sent.append(args[-1]))
        app_module.FleetTUI.action_unload_idle_models(SimpleNamespace(notify=lambda message, **kw: said.append((message, kw["severity"]))))
        return said, sent
    return press


@pytest.mark.parametrize("answer,unread", PS.values(), ids=PS)
def test_the_unload_key_says_that_ollama_did_not_answer(key_u, answer, unread):
    """It said `No idle models to unload.`, which nobody knew."""
    said, sent = key_u(answer)
    models = [{"name": "a", "size_vram": 9}] * (answer == PS["control-one"][0])
    assert (modelstate.read_ps(), getattr(modelstate.read_ps(), "unread", 0)) == (models, unread) and getattr(modelstate.list_models(), "unread", 0) == unread
    assert sent == ["a"] * len(models)
    assert said == [(UNREAD, "warning") if unread else ("▶ Sent `ollama stop` for idle models: a", "information") if models else ("No idle models to unload.", "warning")]


NAMELESS = {"list": '"name": []', "object": '"name": {}', "number": '"name": 5', "null": '"name": null', "empty": '"name": ""', "blank": '"name": " "', "missing": '"nme": "x"'}


@pytest.mark.parametrize("row", [*('{%s, "size": 5, "size_vram": 5}' % name for name in NAMELESS.values()), "5", "null", "[]"], ids=[*NAMELESS, "no-object", "no-row", "a-list"])
def test_a_row_of_ollama_without_a_name_is_no_model(key_u, row):
    """A name that is a list stopped the refresh, and for a row without one `u` sent `ollama stop ?`."""
    from fleet_tui.widgets.format import format_models
    line = "[yellow]⚠ ollama: 1 loaded-model row could not be used[/]"
    left = " 1 left loaded: ollama gives no usable name"
    assert key_u('{"models": [%s]}' % row) == ([("No idle models to unload." + left, "warning")], [])
    rows = modelstate.list_models()
    assert (rows, rows.unusable, rows.unread) == ([], 1, 0) and format_models(rows) == line
    assert key_u('{"models": [%s, {"name": "a", "size_vram": 9}]}' % row) == ([("▶ Sent `ollama stop` for idle models: a ·" + left, "information")], ["a"])
    rows = modelstate.list_models()
    assert ([model.name for model in rows], rows.unusable) == (["a"], 1) and format_models(rows).split("\n")[-1] == line
    assert line not in format_models(modelstate.build_model_states([{"name": "?", "size_vram": 9}], [], 0))   # CONTROL: a name that ollama does give


@pytest.fixture
def ollama(monkeypatch):
    """What ollama answers to /api/ps and to /api/tags; None for no answer. The one card is idle, and no sidecar runs."""
    def make(ps, tags):
        def web(url, **kw):
            answer = {"ps": ps, "tags": tags}.get(str(url).rsplit("/", 1)[1])
            if answer is None:
                raise OSError("nobody")
            return io.BytesIO(answer.encode())
        monkeypatch.setattr(modelstate, "_util_cache", {})
        monkeypatch.setattr(modelstate.subprocess, "run", lambda args, **kw: SimpleNamespace(stdout=_asked(args, "0, 0\n"), returncode=0))
        monkeypatch.setattr(modelstate.urllib.request, "urlopen", web)
    return make


NONE, ONE_ON_DISK = '{"models": []}', '{"models": [{"name": "a"}]}'


@pytest.mark.parametrize("ps,tags,first,last", [
    (None, None, "", "ollama did not answer: its models are not known"), (NONE, None, "", "ollama did not answer: its models on disk are not known"),
    (NONE, '{"models": 5}', "", "ollama did not answer: its models on disk are not known"), (None, NONE, "", "ollama did not answer: its loaded models are not known"),
    (None, ONE_ON_DISK, "[b]▶ IN-FLIGHT (0)[/b]", "ollama did not answer: its loaded models are not known"), (NONE, NONE, "(no models)", ""), (NONE, ONE_ON_DISK, "[b]▶ IN-FLIGHT (0)[/b]", "")],
    ids=["silent", "no-list-on-disk", "a-number-for-the-list", "no-list-of-the-loaded", "only-the-disk", "control-none", "control-one"])
def test_no_models_is_said_only_if_ollama_said_so(ollama, ps, tags, first, last):
    """It was `(no models)`, or a table with 0 loaded ones, whoever answered."""
    from fleet_tui.widgets.format import format_models
    ollama(ps, tags)
    lines = format_models(modelstate.list_models()).split("\n")
    assert ("did not answer" in lines[-1]) is bool(last) and (not last or lines[-1] == f"[dim]{last}[/]")
    assert lines[0].startswith(first) if first else len(lines) == 1


@pytest.mark.parametrize("ps,tags,shown", [
    (NONE, '{"models": [{}]}', ["on-disk"]), ('{"models": [{}]}', NONE, ["loaded-model"]), ('{"models": [5]}', '{"models": [5]}', ["loaded-model", "on-disk"]), (NONE, NONE, [])],
    ids=["on-disk", "loaded", "both", "control-both-lists-empty"])
def test_no_models_is_not_said_above_a_row_that_was_left_out(ollama, ps, tags, shown):
    """ollama did not say that it has none: it has one that cannot be named."""
    from fleet_tui.widgets.format import format_models
    ollama(ps, tags)
    lines = [f"[yellow]⚠ ollama: 1 {kind} row could not be used[/]" for kind in shown]
    assert format_models(modelstate.list_models()).split("\n") == (lines or ["(no models)"])


@pytest.mark.parametrize("row", [*('{%s, "size": 5}' % name for name in NAMELESS.values()), "5", "null", "[]"], ids=[*NAMELESS, "no-object", "no-row", "a-list"])
async def test_a_row_of_the_models_on_disk_without_a_name_is_counted(ollama, row):
    """A name that is a list stopped the refresh and `u`, and one row that is no object took all models on disk with it, and the window of `m` too."""
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.widgets.format import format_models
    ollama('{"models": [{"name": "big", "size": 5, "size_vram": 5}]}', '{"models": [%s, {"name": "a"}, {"name": "b", "details": "x"}, {"name": "big"}]}' % row)
    rows, line = modelstate.list_models(), "⚠ ollama: 1 on-disk row could not be used"
    assert [(model.name, model.loaded) for model in rows] == [("big", True), ("a", False), ("b", False)] and (rows.unusable, rows.disk_unusable) == (0, 1)
    table = format_models(rows).split("\n")
    assert "○ 2 on disk" in table[1] and table[-1] == f"[yellow]{line}[/]"
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(120, 40)) as pilot:
        app.action_models_list()
        await pilot.pause()
        said = [str(widget.render()) for widget in app.screen.query("#modalbody Static")]
    assert [text.split()[1] for text in said[:-1]] == ["a", "b", "big"] and said[-1] == line


def test_the_unload_key_names_the_sidecars_also_if_ollama_did_not_answer(key_u):
    assert key_u(None, [False, None]) == ([(UNREAD + " 1 left loaded: could not be checked for requests (ss) · 1 left loaded: a sidecar, which ollama does not run", "warning")], [])


def test_the_unload_key_says_which_stop_could_not_be_started(key_u):
    """It said `No idle models to unload.` if there is no program `ollama`, and nothing of one model among others."""
    def none(args):
        raise FileNotFoundError(2, "No such file or directory", "ollama")

    def not_b(args):
        if args[-1] == "[b]":
            raise OSError(7, "Argument list too long")
    two = '{"models": [{"name": "a", "size_vram": 9}, {"name": "[b]", "size_vram": 9}]}'
    assert key_u(two, start=none) == ([("⚠ `ollama stop` could not be started for: a, \\[b]", "warning")], [])
    assert key_u(two, [None], start=not_b) == ([("▶ Sent `ollama stop` for idle models: a · ⚠ `ollama stop` could not be started for: \\[b]"
                                                " · 1 left loaded: could not be checked for requests (ss)", "warning")], ["a"])
