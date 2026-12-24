"""Gate: sidecars report their REAL VRAM (from the llama-server process) instead of a 0.0 placeholder."""
import io
import json
import types

import pytest

from fleet_tui.sources import modelstate


def test_read_sidecars_attaches_gb_from_process(monkeypatch):
    # sidecar endpoint responds; a matching llama-server proc uses 144 MiB on GPU
    class _R:
        def __init__(s, b): s._b = b.encode()
        def read(s): return s._b
        def __enter__(s): return s
        def __exit__(s, *a): return False
    monkeypatch.setattr(modelstate.urllib.request, "urlopen",
                        lambda url, timeout=0: _R('{"data":[{"id":"gemma4-e4b-q4-k-m"}]}') if "8336" in str(url) else (_ for _ in ()).throw(OSError()))
    # stub the port->VRAM resolver to return 144 MiB for :8336
    monkeypatch.setattr(modelstate, "_sidecar_vram_mb", lambda port: 144 if port == 8336 else 0)
    monkeypatch.setattr(modelstate, "_sidecar_busy", lambda port: False)
    recs = modelstate.read_sidecars()
    r = next(x for x in recs if x["port"] == 8336)
    assert r.get("gb", 0) > 0, "sidecar should carry real VRAM, not 0"
    assert round(r["gb"], 1) == 0.1   # 144 MiB ≈ 0.1 GB


def test_build_uses_sidecar_gb():
    states = modelstate.build_model_states([], [], 1.0, gpu_busy=True,
                                           sidecars=[{"name": "gemma4-e4b-q4-k-m", "port": 8336, "gb": 0.1}])
    s = [x for x in states if "8336" in x.name][0]
    assert s.gb == 0.1 and s.loaded is True


def test_sidecar_vram_safe_on_error(monkeypatch):
    modelstate._sidecar_vram_cache.clear()   # bypass any live value cached by an app-integration test
    monkeypatch.setattr(modelstate.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert modelstate._sidecar_vram_mb(8336) is None   # never raises; not known is not 0


def test_sidecar_vram_SUMS_across_gpus_and_pids(monkeypatch):
    """A sidecar that spans BOTH cards shows the SAME pid on two nvidia-smi rows (live :8336 did:
    148 + 146 MiB). It must SUM them, not take the first — and it must ignore unrelated pids and
    tolerate pgrep returning multiple pids (sum all matching)."""
    import types
    def fake_run(cmd, capture_output=False, text=False, timeout=None):
        if cmd and cmd[0] == "pgrep":
            return types.SimpleNamespace(returncode=0, stdout="3235632\n3235633\n")   # two pids
        if cmd and cmd[0] == "nvidia-smi":
            # our pids on two GPUs + one unrelated process that must NOT be counted
            return types.SimpleNamespace(returncode=0,
                stdout="3235632, 148\n999999, 5000\n3235632, 146\n3235633, 60\n")
        return types.SimpleNamespace(returncode=1, stdout="")
    monkeypatch.setattr(modelstate.subprocess, "run", fake_run)
    modelstate._sidecar_vram_cache.clear()
    assert modelstate._sidecar_vram_mb(8336) == 354   # 148 + 146 + 60 ; the 5000 (pid 999999) excluded


# What `pgrep` and `nvidia-smi` answer, as (text, exit status) or None if there is no such program, and the memory in MiB
ANSWERS = {"no-process": (("", 1), ("111, 900\n", 0), None), "pgrep-is-missing": (None, ("111, 900\n", 0), None), "pgrep-is-blank": (("\n", 0), ("111, 900\n", 0), None),
           "nvidia-smi-is-missing": (("7\n", 0), None, None), "nvidia-smi-fails": (("7\n", 0), ("7, 900\n", 9), None), "no-number": (("7\n", 0), ("7, [N/A]\n", 0), None),
           "no-number-on-one-card": (("7\n", 0), ("7, 900\n7, [N/A]\n", 0), None),
           "control-no-number-of-another": (("7\n", 0), ("7, 2048\n8, [N/A]\n", 0), 2048), "control-on-no-card": (("7\n", 0), ("8, 900\n", 0), 0), "control-no-process-on-a-card": (("7\n", 0), ("\n", 0), 0)}


@pytest.mark.parametrize("pgrep,smi,expected", ANSWERS.values(), ids=ANSWERS)
def test_a_memory_that_was_not_read_is_not_0(monkeypatch, capsys, pgrep, smi, expected):
    """It was 0, and the panels, `fleet status` and `fleet context` said `0.0GB`."""
    from fleet_tui.fleet_cli import __main__ as cli
    from fleet_tui.sources import health
    from fleet_tui.widgets import format as fmt

    def run(args, **kw):
        answer = {"pgrep": pgrep, "nvidia-smi": smi}.get(args[0])
        if answer is None or args[0] == "nvidia-smi" and "--query-compute-apps=pid,used_memory" not in args:
            raise FileNotFoundError(2, "No such file or directory")
        return types.SimpleNamespace(stdout=answer[0], returncode=answer[1])

    def web(url, **kw):
        if ":8336/v1/models" in str(url):
            return io.BytesIO(b'{"data": [{"id": "vision"}]}')
        raise OSError("nobody")
    monkeypatch.setattr("subprocess.run", run)
    monkeypatch.setattr("urllib.request.urlopen", web)
    for cache in ("_sidecar_vram_cache", "_sidecar_busy_cache", "_util_cache"):
        monkeypatch.setattr(modelstate, cache, {})
    monkeypatch.setattr(health, "_cache", {})
    gb = None if expected is None else expected / 1024
    assert modelstate._sidecar_vram_mb(8336) == expected == modelstate._sidecar_vram_mb(8336)   # also from the cache
    row, = modelstate.list_models()
    snap = health.snapshot()
    shown = "?GB" if gb is None else f"{gb}GB"
    assert (row.gb, [model.gb for model in snap.loaded]) == (gb, [gb])
    assert f"[/] {shown}" in next(line for line in fmt.format_health(snap).split("\n") if "vision (:8336)" in line)
    assert f"vision (:8336)[/] {shown} " in fmt.format_models([row]) and f" {shown}" in fmt.format_coding([], [row], None)
    text = "memory could not be read" if gb is None else f"{gb} GB"
    for command in (cli.fleet_status, cli.fleet_context):
        assert command(types.SimpleNamespace(json=True)) in (0, None)
        assert json.loads(capsys.readouterr().out)["loaded_models"] == [{"name": "vision (:8336)", "gb": gb}]
        assert command(types.SimpleNamespace(json=False)) in (0, None)
        assert f"vision (:8336) ({text})\n" in capsys.readouterr().out
