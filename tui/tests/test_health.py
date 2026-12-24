"""Tests for the health source module."""

import os
import json
import re
import subprocess
from unittest.mock import patch, Mock

import pytest

from fleet_tui.sources import health
from fleet_tui.sources.health import (
    build_snapshot,
    read_fleet_doctor,
    read_ollama_ps,
    read_services,
    read_reliability_tail,
    snapshot
)
from fleet_tui.models import HealthSnapshot


@pytest.fixture(autouse=True)
def _clear_health_cache():
    """The readers memoize results; clear between tests so the safety tests aren't served a cached value."""
    health._cache.clear()
    yield
    health._cache.clear()


def test_build_snapshot_with_data():
    """Test building a snapshot with real data."""
    # Load fixtures
    fixture_dir = os.path.join(os.path.dirname(__file__), "fixtures")
    doctor_path = os.path.join(fixture_dir, "fleet-doctor.json")
    ps_path = os.path.join(fixture_dir, "ps_loaded.json")
    
    with open(doctor_path, 'r') as f:
        doctor = json.load(f)
    
    with open(ps_path, 'r') as f:
        ps = json.load(f)
    
    # Test building snapshot
    snap = build_snapshot(
        doctor,
        ps["models"],
        {"hermes-gateway": True}
    )
    
    # Assertions
    assert len(snap.critical_caps) == 2
    for cap in snap.critical_caps:
        assert "cap" in cap
        assert "ok" in cap
        assert "detail" in cap
    
    assert len(snap.loaded) == 2
    qwen_model = next((m for m in snap.loaded if m.name == "qwen3-coder:30b"), None)
    assert qwen_model is not None
    assert abs(qwen_model.gb - 18.6) < 0.1
    
    assert snap.services == {"hermes-gateway": True}


def test_build_snapshot_empty():
    """Test building a snapshot with empty data."""
    snap = build_snapshot({}, [], {})
    
    # Should return a valid HealthSnapshot
    assert isinstance(snap, HealthSnapshot)
    assert snap.loaded == []
    assert snap.critical_caps == []
    assert snap.services == {}
    assert snap.vram_note == ""


def test_loaded_includes_sidecars():
    # HEALTH's loaded list must count llama-server sidecars (else 'loaded: none' while a
    # resident sidecar like gemma4-vision :8336 holds VRAM — the owner-spotted discrepancy).
    sidecars = [{"name": "gemma4-e4b-q4-k-m", "port": 8336, "gb": 0.3}]
    snap = build_snapshot({}, [{"name": "qwen3.6:35b", "size": 23e9}], {}, sidecars=sidecars)
    names = [m.name for m in snap.loaded]
    assert "qwen3.6:35b" in names                              # ollama model still there
    assert any("8336" in n and "gemma4" in n for n in names)   # sidecar now counted
    # backward-compat: no sidecars arg → ollama-only, unchanged
    assert build_snapshot({}, [], {}).loaded == []


def test_vram_note():
    """Test vram note generation."""
    # Test with big model
    snap = build_snapshot({}, [{"name":"big","size":20_000_000_000}], {})
    assert snap.vram_note != ""
    
    # Test with small model
    snap = build_snapshot({}, [{"name":"small","size":1_000_000_000}], {})
    assert snap.vram_note == ""


def test_reader_safety_ollama():
    """Test that ollama reader handles errors gracefully."""
    with patch('urllib.request.urlopen') as mock_urlopen:
        mock_urlopen.side_effect = Exception("Network error")
        result = read_ollama_ps()
        assert result == []


def test_reader_safety_fleet_doctor():
    """Test that fleet-doctor reader handles errors gracefully."""
    with patch('subprocess.run') as mock_run:
        mock_run.side_effect = Exception("Process error")
        result = read_fleet_doctor()
        assert result == {}


def test_read_reliability_tail():
    """Test reading reliability tail."""
    # Test with a real file
    fixture_dir = os.path.join(os.path.dirname(__file__), "fixtures")
    reliability_path = os.path.join(fixture_dir, "FLEET_HEALTH_latest.txt")
    
    # This should not raise an exception even if the file doesn't exist
    result = read_reliability_tail(reliability_path, 3)
    assert isinstance(result, str)


def test_read_services(monkeypatch):
    """Configured units are probed verbatim; an invalid value configures none."""
    from fleet_tui.sources import health
    from types import SimpleNamespace
    calls = []
    def probe(cmd, **kwargs):
        calls.append(cmd[-1])
        return SimpleNamespace(stdout="active\n")
    monkeypatch.setattr(health.subprocess, "run", probe)
    health._cache.clear()
    monkeypatch.setenv("FLEET_TUI_SERVICES", '["synthetic-worker"]')
    assert read_services() == {"synthetic-worker": True}
    assert calls == ["synthetic-worker"]
    monkeypatch.setenv("FLEET_TUI_SERVICES", '[]')
    assert read_services() == {}
    assert calls == ["synthetic-worker"]
    for invalid in ('{bad', 'null', '42', '[null]', '[""]'):
        health._cache.clear()
        monkeypatch.setenv("FLEET_TUI_SERVICES", invalid)
        assert read_services() == {}
    assert calls == ["synthetic-worker"]
    assert read_services(["explicit-worker"]) == {"explicit-worker": True}


def test_empty_services_environment_disables_probes(monkeypatch):
    from fleet_tui.sources import health
    from types import SimpleNamespace
    calls = []

    def probe(cmd, **kwargs):
        calls.append(cmd[-1])
        return SimpleNamespace(stdout="active\n")

    monkeypatch.setattr(health.subprocess, "run", probe)
    health._cache.clear()
    monkeypatch.delenv("FLEET_TUI_SERVICES", raising=False)
    assert read_services() == {}, "a fresh machine must not be asked about anyone else's services"
    assert calls == []
    monkeypatch.setenv("FLEET_TUI_SERVICES", "")
    assert read_services() == {}
    assert calls == []
    assert read_services(["explicit-worker"]) == {"explicit-worker": True}
    assert calls == ["explicit-worker"]
    health._cache.clear()


def _views(monkeypatch, capsys):
    """Every text that lists services, for the current FLEET_TUI_SERVICES; nothing is up."""
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import __main__ as cli, digest
    from fleet_tui.widgets.format import format_health

    def probe(cmd, **kwargs):
        if cmd[0] == "systemctl":
            return SimpleNamespace(stdout="inactive\n", returncode=3)
        raise FileNotFoundError("fixture command unavailable")

    monkeypatch.setattr(health.subprocess, "run", probe)
    monkeypatch.setattr(health.urllib.request, "urlopen", Mock(side_effect=OSError("fixture")))
    health._cache.clear()
    snap = snapshot()
    monkeypatch.setattr(health, "snapshot", lambda: snap)
    monkeypatch.setattr(cli.cloud_legs, "cloud_snapshot", lambda *a, **k: [])
    texts = {"panel": format_health(snap), "digest": digest.build_digest()["raw"]}
    for name, command in (("status", cli.fleet_status), ("context", cli.fleet_context)):
        capsys.readouterr()
        command(SimpleNamespace(json=False))
        texts[name] = capsys.readouterr().out
    return texts


def test_every_view_says_that_no_service_is_configured(monkeypatch, capsys):
    monkeypatch.delenv("FLEET_TUI_SERVICES", raising=False)
    for name, text in _views(monkeypatch, capsys).items():
        assert "none set up" in text and "FLEET_TUI_SERVICES" in text, (name, text)
        assert "services: all up" not in text, (name, text)
        assert "hermes-gateway" not in text and "openrgb-server" not in text, (name, text)


def test_control_a_configured_service_still_shows_down(monkeypatch, capsys):
    monkeypatch.setenv("FLEET_TUI_SERVICES", '["synthetic-worker"]')
    views = _views(monkeypatch, capsys)
    for name, text in views.items():
        assert "synthetic-worker" in text and "none set up" not in text, (name, text)
    assert "services DOWN: synthetic-worker" in views["digest"]


def test_the_digest_does_not_call_unread_services_up(monkeypatch):
    from fleet_tui.fleet_cli import digest
    monkeypatch.setattr(health, "snapshot", Mock(side_effect=OSError("fixture")))
    lines = [line for line in digest.build_digest()["raw"].splitlines() if line.startswith("services")]
    assert lines == ["services: could not be read"]
    monkeypatch.setattr(health, "snapshot", lambda: HealthSnapshot(services={"synthetic-worker": True}))
    assert "services: all up" in digest.build_digest()["raw"].splitlines()   # control: a snapshot that was read


@pytest.mark.parametrize("services,warned", [
    ({}, False), ({"hermes-gateway": True}, False), ({"hermes-gateway": False}, True)])
def test_preflight_warns_only_about_a_gateway_it_probed(monkeypatch, tmp_path, services, warned):
    from fleet_tui.fleet_cli import preflight
    brief = tmp_path / "brief.md"
    brief.write_text("x")
    monkeypatch.setattr(preflight.health, "snapshot", lambda: HealthSnapshot(services=services))
    warnings = preflight.preflight("synthetic", str(brief))["warnings"]
    assert ("hermes-gateway service is not up" in warnings) is warned, warnings


def test_snapshot(monkeypatch):
    """Test the snapshot convenience function."""
    monkeypatch.setattr(health.subprocess, "run", Mock(side_effect=FileNotFoundError("fixture command unavailable")))
    # This should not raise any exceptions
    snap = snapshot()
    assert isinstance(snap, HealthSnapshot)


def test_read_disk(monkeypatch):
    monkeypatch.setattr(health.subprocess, "run", Mock(side_effect=FileNotFoundError("fixture command unavailable")))
    health._cache.clear()
    d = health.read_disk("/")          # a path that always exists
    assert d and d["total_gb"] > 0 and d["free_gb"] >= 0
    # bad path → safe {} (never raises)
    health._cache.clear()
    assert health.read_disk("/no/such/path/xyz") == {}
    # snapshot carries the disk fields through
    snap = snapshot()
    assert hasattr(snap, "disk_free_gb") and hasattr(snap, "disk_total_gb")


@pytest.mark.parametrize("available,shown", [("true", "[green]ok[/]"), ("false", "[red]FAIL[/]")] + [
    (value, "[yellow]unknown[/]") for value in ('"true"', '"false"', "null", "0", "1", '""')])
def test_a_critical_capability_is_ok_only_with_a_json_true(available, shown):
    from fleet_tui.widgets.format import format_health
    doctor = json.loads('{"capabilities": [{"capability": "c", "kind": "CRITICAL", "available": %s}]}' % available)
    snap = build_snapshot(doctor, [], {})
    assert snap.critical_caps[0]["ok"] is {"true": True, "false": False}.get(available)
    by_hand = HealthSnapshot(critical_caps=[{"cap": "c", "ok": json.loads(available)}])
    for one in (snap, by_hand):
        assert [line for line in format_health(one).splitlines() if line.startswith("critical")] == [f"critical: c {shown}"]


def _critical(monkeypatch, answer):
    """The critical line of HEALTH for what `fleet-doctor --json` does: print a text, or raise."""
    from fleet_tui.widgets.format import format_health
    result = Mock(side_effect=answer) if isinstance(answer, Exception) else Mock(return_value=Mock(stdout=answer))
    monkeypatch.setattr(health.subprocess, "run", result)
    health._cache.clear()
    lines = format_health(build_snapshot(read_fleet_doctor(), [], {})).splitlines()
    return [line for line in lines if line.startswith("critical")]


@pytest.mark.parametrize("answer", [PermissionError(13, "Permission denied"), subprocess.TimeoutExpired("fleet-doctor", 30), "", "no json",
                                    "null", "[]", "{}", '{"capabilities": null}', '{"capabilities": {"a": 1}}', "9" * 5000],
                         ids=["may-not-run", "timeout", "empty", "no-json", "null", "list", "no-capabilities", "null-list", "object", "long-number"])
def test_a_doctor_that_could_not_be_read_is_not_a_healthy_one(monkeypatch, answer):
    """There was no critical line, as after a healthy answer; a list stopped the snapshot."""
    assert _critical(monkeypatch, answer) == ["critical: [yellow]could not be read[/] (fleet-doctor --json)"]


NOT_READ, NOT_THERE = "critical: could not be read (fleet-doctor --json)", "critical: not checked, fleet-doctor is not installed"


@pytest.mark.parametrize("how,line,colour", [
    ("missing", NOT_THERE, "gray"), ("no-folder", NOT_THERE, "gray"),
    ("no-permission", NOT_READ, "yellow"), ("no-interpreter", NOT_READ, "yellow"), ("link-to-nothing", NOT_READ, "yellow"),
    ("fails", NOT_READ, "yellow"), ("quiet", None, "palegreen"), ("good", "critical: c ok", "palegreen")])
async def test_a_doctor_that_is_not_installed_is_no_doctor_that_fails(tmp_path, monkeypatch, how, line, colour):
    """Whoever does not have the program saw a yellow dot for ever. PATH is searched as the system does it; only the program
    itself is played here, as this suite starts none."""
    app_module = pytest.importorskip("fleet_tui.app")
    folder = tmp_path / "bin"
    monkeypatch.setenv("PATH", f"{tmp_path / 'none'}:{folder}")
    doctor = folder / "fleet-doctor"
    if how != "no-folder":
        folder.mkdir()
    if how == "link-to-nothing":
        doctor.symlink_to(tmp_path / "nothing")
    elif how not in ("missing", "no-folder"):
        doctor.write_text("#!/nowhere/sh\n")
        doctor.chmod(0o644 if how == "no-permission" else 0o755)
    cap = '{"capability": "c", "kind": "%s", "available": true}' % ("CRITICAL" if how == "good" else "leg")
    result = {"fails": Mock(stdout="Traceback"), "good": Mock(stdout='{"capabilities": [%s]}' % cap), "quiet": Mock(stdout='{"capabilities": [%s]}' % cap),
              "no-permission": PermissionError(13, "Permission denied")}.get(how, FileNotFoundError(2, "No such file or directory"))
    monkeypatch.setattr(health.subprocess, "run", Mock(side_effect=[result]))
    health._cache.clear()
    data = {**app_module.gather_data(), "health": build_snapshot(read_fleet_doctor(), [], {})}
    monkeypatch.setattr(app_module, "gather_data", lambda: data)
    app = app_module.FleetTUI()
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        app._alerts = set()
        app._apply(data)
        lines, title = str(app.query_one("#health").render()).split("\n"), app.query_one("#health").border_title
    assert [text for text in lines if text.startswith("critical")] == ([line] if line else [])
    assert re.findall(r"\[(?:b |dim )?(\w+)\]●", title) == [colour]


def test_a_capability_that_is_no_object_costs_only_itself_and_is_reported(monkeypatch):
    answer = '{"capabilities": [7, {"capability": "c", "kind": "CRITICAL", "available": true}]}'
    assert _critical(monkeypatch, answer) == ["critical: c [green]ok[/], the rest [yellow]could not be read[/] (fleet-doctor --json)"]


UNREAD = "the rest [yellow]could not be read[/] (fleet-doctor --json)"


@pytest.mark.parametrize("entry,shown", [
    ('{}', "[yellow]could not be read[/] (fleet-doctor --json)"),
    ('{"kind": "info", "available": true}', "[yellow]could not be read[/] (fleet-doctor --json)"),
    ('{"capability": " ", "kind": "info"}', "[yellow]could not be read[/] (fleet-doctor --json)"),
    ('{"kind": "CRITICAL", "available": false}', "(no usable name) [red]FAIL[/], " + UNREAD),
    ('{"capability": null, "kind": "CRITICAL", "available": true}', "(no usable name) [green]ok[/], " + UNREAD)],
    ids=["empty", "no-name", "blank-name", "critical-without-name", "critical-null-name"])
def test_a_capability_without_a_name_does_not_disappear(monkeypatch, entry, shown):
    assert _critical(monkeypatch, '{"capabilities": [%s]}' % entry) == ["critical: " + shown]


@pytest.mark.parametrize("kind", ["", ', "kind": null', ', "kind": ""', ', "kind": " "', ', "kind": 5', ', "kind": ["CRITICAL"]'])
def test_a_capability_without_a_kind_could_not_be_read(monkeypatch, kind):
    """It may be a critical one that is down, and there was no line."""
    entry = '{"capability": "c", "available": false%s}' % kind
    assert _critical(monkeypatch, '{"capabilities": [%s]}' % entry) == ["critical: [yellow]could not be read[/] (fleet-doctor --json)"]
    good = '{"capability": "d", "kind": "CRITICAL", "available": true}'
    assert _critical(monkeypatch, '{"capabilities": [%s, %s]}' % (good, entry)) == ["critical: d [green]ok[/], " + UNREAD]


async def test_the_health_panel_shows_a_capability_without_a_kind(monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    monkeypatch.setattr(health.subprocess, "run", Mock(return_value=Mock(stdout='{"capabilities": [{"capability": "c"}]}')))
    data = {**app_module.gather_data(), "health": build_snapshot(read_fleet_doctor(), [], {})}
    monkeypatch.setattr(app_module, "gather_data", lambda: data)
    app = app_module.FleetTUI()
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        app._apply(data)
        lines, title = str(app.query_one("#health").render()).split("\n"), app.query_one("#health").border_title
    assert "critical: could not be read (fleet-doctor --json)" in lines and "yellow" in title


def test_control_a_named_capability_that_is_not_critical_has_no_line(monkeypatch):
    assert _critical(monkeypatch, '{"capabilities": [{"capability": "x", "kind": "info"}, {"capability": "y", "kind": "leg"}]}') == []


def test_the_new_field_stands_behind_the_published_ones():
    """The order that was published, and with it what a call without keywords means."""
    import dataclasses
    published = """
        services loaded vram_note critical_caps reliability_tail gpu cpu_temp cpu_util ssd_temp ssd_ext_temp uptime
        xid disk_free_gb disk_total_gb ram_used_gb ram_total_gb ram_pct swap_used_gb swap_total_gb swap_pct""".split()
    assert [field.name for field in dataclasses.fields(HealthSnapshot)] == published + ["caps_unread", "no_doctor", "loaded_unusable", "loaded_unread"]


@pytest.mark.parametrize("answer,lines", [
    ('{"capabilities": []}', []), ('{"capabilities": [{"capability": "x", "kind": "info", "available": true}]}', []),
    ('{"capabilities": [{"capability": "c", "kind": "CRITICAL", "available": false}]}', ["critical: c [red]FAIL[/]"])],
    ids=["none", "none-critical", "critical"])
def test_control_an_answer_that_was_read_looks_as_before(monkeypatch, answer, lines):
    assert _critical(monkeypatch, answer) == lines

def test_a_doctor_that_is_not_installed_stays_so_while_the_answer_is_kept(tmp_path, monkeypatch):
    """The second answer comes from the cache: one call, and the same two fields."""
    monkeypatch.setenv("PATH", str(tmp_path))
    asked = Mock(side_effect=FileNotFoundError(2, "No such file or directory"))
    monkeypatch.setattr(health.subprocess, "run", asked)
    snaps = [build_snapshot(read_fleet_doctor(), [], {}) for _ in range(2)]
    assert [(snap.no_doctor, snap.caps_unread) for snap in snaps] == [(True, False)] * 2 and asked.call_count == 1

@pytest.mark.parametrize("line,shown", [
    ("Jan 1 Xid 79 " + "A" * 50 + " KERR", "Jan 1 Xid 79 " + "A" * 29 + "… KERR"),
    ("B" * 60 + " Xid 79 " + "A" * 50 + " KERR", "Xid 79 " + "A" * 35 + "… KERR"),
    ("Jan 1 Xid 79 KERR driver reset KERR", "Jan 1 Xid 79 KERR driver reset KERR"),
    ("Jan 1 Xid 79 KERR driver reset", "Jan 1 Xid 79 KERR driver reset"),
    ("Jan 1 KERR " + "A" * 60 + " Xid 79", "Xid 79"),
    ("A" * 60 + " GPU has fallen off the bus", "GPU has fallen off the bus"),
    ("Jan 1 Xid 79 KERR", "Jan 1 Xid 79 KERR"),
    ("Jan 1 KERR NVRM: Xid (PCI:0000:01:00): 79, pid=1234, GPU has fallen off the bus.", "NVRM: Xid (PCI:0000:01:00): 79, pid=1234, GPU ha"),
    ("Jan 1 KERR NVRM: Xid 79 KERR", "NVRM: Xid 79 KERR"),
    ("NVRM: Xid 79", "NVRM: Xid 79")],
    ids=["long-before-KERR", "far-and-long", "two-markers", "error-before-KERR", "far-after-KERR", "far-without-KERR",
         "control-short", "control-usual", "control-usual-two", "control-no-KERR"])
def test_the_gpu_error_that_is_shown_names_its_marker(tmp_path, monkeypatch, line, shown):
    """The line was cut before the word that made it one, or only what follows the first KERR was left."""
    log = tmp_path / "xid.log"
    log.write_text("all quiet\n" + line + "\n")
    monkeypatch.setenv("FLEET_TUI_GPU_FORENSICS_LOG", str(log))
    found = health.read_stability()["xid"]
    assert found == shown and len(found) <= 48


# ---- a row of ollama's loaded models that names none ----

GOOD = '{"name": "big", "size": 9000000000}'


@pytest.mark.parametrize("answer,models,count", [
    *((f'{{"models": [{row}, {GOOD}]}}', ["big"], 1) for row in ('{"size": 5}', '{"name": []}', '{"name": null}', '{"name": " "}', "5", "null", "[]")),
    ('{"models": [5, {}]}', [], 2), (f'{{"models": [{GOOD}]}}', ["big"], 0), ('{"models": []}', [], 0)],
    ids=["no-name", "a-list", "null", "blank", "a-number", "no-row", "an-empty-list", "two", "control-good", "control-none"])   # no list of models at all: tests/test_ollama_unread.py
def test_a_row_of_ollama_without_a_name_is_counted_and_not_shown(monkeypatch, capsys, answer, models, count):
    """HEALTH and the command line showed it as `?` or `[]`, and one that is no object stopped the refresh and both commands."""
    import io
    import sys
    from fleet_tui.fleet_cli import __main__ as cli
    from fleet_tui.widgets.format import format_health

    def web(url, **kw):
        if str(url).endswith("/api/ps"):
            return io.BytesIO(answer.encode())
        raise OSError("nobody")
    monkeypatch.setattr(health.subprocess, "run", Mock(side_effect=FileNotFoundError(2, "No such file or directory")))
    monkeypatch.setattr(health.urllib.request, "urlopen", web)
    monkeypatch.setattr(cli.jobs, "list_jobs", lambda: [])
    monkeypatch.setattr(cli.dispatch, "recent", lambda: [])
    monkeypatch.setattr(cli.cloud_legs, "cloud_snapshot", lambda rows: [])
    said = f"ollama: {count} loaded-model row{'s' * (count > 1)} could not be used"
    lines = re.sub(r"\[[^]]*\]", "", format_health(snapshot())).split("\n")
    alone = bool(count) and not models   # nothing but rows that could not be used: their line stands alone, without "none" above it
    at = next(number for number, line in enumerate(lines) if line.startswith("⚠ ollama: " if alone else "loaded: "))
    assert alone or lines[at] == "loaded: " + ("big 9.0GB" if models else "none")
    assert (not any(line.startswith("loaded: ") for line in lines)) is alone
    assert (lines[at + 1 - alone:at + 2 - alone] == [f"⚠ {said}"]) is bool(count)
    for verb, mark in (("status", "  "), ("context", "- ")):
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["fleet", verb])
        cli.main()
        block = capsys.readouterr().out.split("oaded models")[1].split("GPU usage")[0].strip(":\n# ").split("\n")
        rows = ["big (9.0 GB)"] * bool(models) or ["None"] * (verb == "context" and not count)
        assert [line.strip(" -") for line in block if line.strip()] == rows + [said] * bool(count)
        monkeypatch.setattr(sys, "argv", ["fleet", verb, "--json"])
        cli.main()
        assert json.loads(capsys.readouterr().out)["loaded_models"] == [{"name": "big", "gb": 9.0}] * bool(models)


# ---- a card that nvidia-smi could not read ----

NOTHING = dict.fromkeys(("used", "total", "temp", "util"))
COOL, HOT = {"used": 100, "total": 16000, "temp": 40, "util": 1}, {"used": 200, "total": 16000, "temp": 95, "util": 2}
ROW_COOL, ROW_HOT, NO_ROW = "100, 16000, 40, 1\n", "200, 16000, 95, 2\n", "[N/A], [N/A], [N/A], [N/A]\n"
GONE = "Unable to determine the device handle for GPU0000:01:00.0: GPU is lost.  Reboot the system to recover this GPU\n"
FAILED = "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that it is installed, loaded, and running.\n"
SMI = {   # what `nvidia-smi` prints and its exit status, the cards, and whether there may be others
    "first-card-unread": (NO_ROW + ROW_HOT, 0, [NOTHING, HOT], 0), "last-card-unread": (ROW_HOT + NO_ROW, 0, [HOT, NOTHING], 0),
    "words-in-the-place-of-values": ("[GPU is lost], ERR!, [Unknown Error], N/A\n" + ROW_HOT, 0, [NOTHING, HOT], 0),
    "no-used": ("[N/A], 16000, 95, 2\n", 0, [{**HOT, "used": None}], 0), "no-total": ("200, [N/A], 95, 2\n", 0, [{**HOT, "total": None}], 0),
    "no-temperature": ("200, 16000, [N/A], 2\n" + ROW_COOL, 0, [{**HOT, "temp": None}, COOL], 0), "no-load": ("200, 16000, 95, [N/A]\n", 0, [{**HOT, "util": None}], 0),
    "a-fraction-and-a-long-number": ("200, %s, 95, 2.5\n" % ("9" * 5000), 0, [{**HOT, "total": None, "util": None}], 0),
    "three-fields": ("200, 16000, 95\n" + ROW_COOL, 0, [{**HOT, "util": None}, COOL], 0),
    "two-fields": ("200, 16000\n" + ROW_HOT, 0, [NOTHING, HOT], 0), "one-field": ("200\n" + ROW_HOT, 0, [NOTHING, HOT], 0),
    "first-card-gone": (GONE + ROW_HOT, 15, [NOTHING, HOT], 1), "last-card-gone": (ROW_HOT + GONE, 15, [HOT, NOTHING], 1),
    "only-an-error": (GONE, 255, [NOTHING], 1), "fails-with-whole-rows": (ROW_COOL + ROW_HOT, 1, [COOL, HOT], 1),
    "a-warning-under-the-rows": (ROW_COOL + ROW_HOT + "WARNING: infoROM is corrupted at gpu 0000:XX:00.0\n", 14, [COOL, HOT], 1),
    "a-line-that-is-no-row": ("something else, and more, and more\n200, 16000, 95, 2, 0\n", 0, [HOT], 1),
    "its-own-number": ("200, 16000, 95, 2, 1\n", 0, [NOTHING, HOT], 0), "its-own-number-after-the-error-of-the-other": (GONE + "200, 16000, 95, 2, 0\n", 15, [HOT, NOTHING], 1),
    "card-0-gone-named-last": ("200, 16000, 95, 2, 1\n" + GONE, 15, [NOTHING, HOT], 1), "card-1-gone-named-last": ("100, 16000, 40, 1, 0\n200, 16000, 95, 2, 2\n" + GONE, 15, [COOL, NOTHING, HOT], 1),
    "card-0-without-a-value-named-last": ("200, 16000, 95, 2, 1\n" + NO_ROW, 0, [NOTHING, HOT], 0), "two-gone-and-one-place-free": ("200, 16000, 95, 2, 1\n" + GONE * 2, 15, [NOTHING, HOT, NOTHING], 1),
    "control-the-last-gone-after-a-number": ("200, 16000, 95, 2, 0\n" + GONE, 15, [HOT, NOTHING], 1), "control-gone-named-first": (GONE + "200, 16000, 95, 2, 1\n", 15, [NOTHING, HOT], 1),
    "control-gone-in-the-middle": (ROW_COOL + GONE + ROW_HOT, 15, [COOL, NOTHING, HOT], 1),
    "a-number-that-is-none": ("100, 16000, 40, 1, [N/A]\n200, 16000, 95, 2, 999999999\n", 0, [COOL, HOT], 0), "the-same-number-twice": ("100, 16000, 40, 1, 0\n200, 16000, 95, 2, 0\n", 0, [COOL, HOT], 0),
    "fails": (FAILED, 9, [], 1), "no-card": ("No devices were found\n", 6, [], 1), "silent": ("", 0, [], 1), "blank": ("\n \n", 0, [], 1),
    "control-both": (ROW_COOL + ROW_HOT, 0, [COOL, HOT], 0), "control-numbered": ("100, 16000, 40, 1, 0\n\n200, 16000, 95, 2, 1\n", 0, [COOL, HOT], 0), "control-below-zero": ("0, 1, -5, 0\n", 0, [dict(used=0, total=1, temp=-5, util=0)], 0)}
UNSURE = {"three-fields", "a-number-that-is-none", "the-same-number-twice"}   # those of SMI with a card that may stand under the number of another


def _numbered(text):
    """The rows of `text` that have their four values, with the number that nvidia-smi puts behind them; the other lines as they are."""
    lines = [line for line in text.split("\n") if line.strip()]
    own = any(line.count(",") == 4 for line in lines)   # a case that has numbers of its own is left as it is
    return "".join(f"{line}, {number}\n" if line.count(",") == 3 else f"{line}\n" for number, line in enumerate(lines)) if lines and not own else text


def _smi(monkeypatch, answer, status=0):
    """read_gpu() for what nvidia-smi does: print a text and end with a status, or raise."""
    if isinstance(answer, str):
        answer = _numbered(answer)
    result = Mock(side_effect=answer) if isinstance(answer, Exception) else Mock(return_value=Mock(stdout=answer, returncode=status))
    monkeypatch.setattr(health.subprocess, "run", result)
    health._cache.clear()
    gpu = health.read_gpu()
    assert result.call_args.args[0][0] == "nvidia-smi"
    return gpu


@pytest.mark.parametrize("how", SMI)
def test_a_card_that_could_not_be_read_keeps_its_place_and_takes_no_other_with_it(monkeypatch, how):
    """One value that is no number cost every card, and a short row or an error message gave the next card a wrong number."""
    from fleet_tui.widgets.format import format_health
    text, status, cards, unread = SMI[how]
    gpu = _smi(monkeypatch, text, status)
    assert gpu == cards and bool(getattr(gpu, "unread", 0)) is bool(unread)
    assert ("\ngpu: " in format_health(build_snapshot({}, [], {}, gpu=gpu))) is (bool(unread) or how in UNSURE)
    assert health.read_gpu() is gpu   # from the cache
    alerts = pytest.importorskip("fleet_tui.app")._compute_alerts([], build_snapshot({}, [], {}, gpu=gpu))
    assert alerts == [f"🔥 gpu{number} 95°C" for number, card in enumerate(cards) if card["temp"] == 95]


@pytest.mark.parametrize("card,shown", [({"used": 15900, "total": None}, "15.5/[dim]?[/]GB"), ({"used": None, "total": 16000}, "[dim]?[/]/15.6GB"), ({"used": 15900, "total": 16000}, "[red]15.5[/]/15.6GB")])
def test_control_the_used_memory_has_a_colour_only_beside_a_total(card, shown):
    from fleet_tui.widgets.format import _card
    assert _card({**card, "temp": 40, "util": 1}).split(" ")[0] == shown


def test_nvidia_smi_is_asked_for_the_number_of_each_card(monkeypatch):
    """Without it a card that is not listed at all gave its number to the next one."""
    _smi(monkeypatch, ROW_COOL)
    assert health.subprocess.run.call_args.args[0][1] == "--query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu,index"


@pytest.mark.parametrize("how,unread", [("missing", 0), ("no-folder", 0), ("closed-folder", 0), ("no-permission", 1), ("link-to-nothing", 1), ("hangs", 1), ("no-text", 1)])
def test_only_a_machine_without_the_program_has_nothing_to_read(tmp_path, monkeypatch, how, unread):
    """A machine without an NVIDIA card must not be warned; one whose nvidia-smi gives no answer looked just like it."""
    from fleet_tui.widgets import format as fmt
    folder = tmp_path / "bin"
    monkeypatch.setenv("PATH", f"{tmp_path / 'none'}:{folder}")
    if how != "no-folder":
        folder.mkdir()
    if how == "link-to-nothing":
        (folder / "nvidia-smi").symlink_to(tmp_path / "nothing")
    elif how not in ("missing", "no-folder", "closed-folder"):
        (folder / "nvidia-smi").write_text("")
    answer = {"closed-folder": PermissionError(13, "Permission denied"), "no-permission": PermissionError(13, "Permission denied"), "hangs": subprocess.TimeoutExpired("nvidia-smi", 8),
              "no-text": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x")}.get(how, FileNotFoundError(2, "No such file or directory"))
    gpu = _smi(monkeypatch, answer)
    lines = [line for line in fmt.format_health(build_snapshot({}, [], {}, gpu=gpu)).split("\n") if line.startswith("gpu")]
    assert (gpu, lines) == ([], ["gpu: [yellow]could not be read[/] (nvidia-smi)"] * unread)
    if unread:
        assert (fmt.gpu_gap_chip(gpu), fmt.gpu_gap_lines(gpu)) == ("gpu not read", ["[yellow]⚠ the cards could not be read (nvidia-smi): they raise no heat alert[/]"])


HOT_ROW, COOL_ROW, UNREAD_ROW = "0.2/15.6GB 95°C 2%", "0.1/15.6GB 40°C 1%", "could not be read (nvidia-smi)"
NOT_ALL = "gpu: perhaps not every card is listed (nvidia-smi)"
NOT_SURE = "gpu: two cards have the same number, or one has none (nvidia-smi)"
WRONG = "⚠ nvidia-smi gave two cards the same number, or one card none: a heat alert can name the wrong card"
BLIND = "⚠ the temperature of gpu%d could not be read (nvidia-smi): it raises no heat alert"
SHOWN = {   # what nvidia-smi says; the rows of HEALTH, the counters of the header, the colour of the dot, the lines of the window of the alerts
    "one-card-gone": (NO_ROW + ROW_HOT, 0, [f"gpu0: {UNREAD_ROW}", f"gpu1: {HOT_ROW}"], "⚠1 gpu0 temp not read", "red", [BLIND % 0]),
    "no-temperature": ("100, 16000, [N/A], 1\n" + ROW_COOL, 0, ["gpu0: 0.1/15.6GB ?°C 1%", f"gpu1: {COOL_ROW}"], "gpu0 temp not read", "yellow", [BLIND % 0]),
    "both-gone": (NO_ROW * 2, 0, [f"gpu0: {UNREAD_ROW}", f"gpu1: {UNREAD_ROW}"], "2 gpu temps not read", "yellow", [BLIND % 0, BLIND % 1]),
    "fails-with-a-row": (ROW_COOL, 1, [f"gpu0: {COOL_ROW}", NOT_ALL], "nvidia-smi failed", "yellow", ["⚠ perhaps nvidia-smi did not list every card: one that is missing raises no heat alert"]),
    "fails": (FAILED, 9, [f"gpu: {UNREAD_ROW}"], "gpu not read", "yellow", ["⚠ the cards could not be read (nvidia-smi): they raise no heat alert"]),
    "a-number-twice": ("100, 16000, 40, 1, 0\n200, 16000, 95, 2, 0\n", 0, [f"gpu0: {COOL_ROW}", f"gpu1: {HOT_ROW}", NOT_SURE], "⚠1 gpu numbers not sure", "red", [WRONG]),
    "no-number": ("100, 16000, 40, 1, 0\n100, 16000, 40, 1, [N/A]\n", 0, [f"gpu0: {COOL_ROW}", f"gpu1: {COOL_ROW}", NOT_SURE], "gpu numbers not sure", "yellow", [WRONG]),
    "a-number-twice-and-no-temperature": ("100, 16000, 40, 1, 0\n100, 16000, [N/A], 1, 0\n", 0, [f"gpu0: {COOL_ROW}", "gpu1: 0.1/15.6GB ?°C 1%", NOT_SURE], "gpu1 temp not read", "yellow", [BLIND % 1, WRONG]),
    "a-number-twice-and-fails": ("100, 16000, 40, 1, 0\n100, 16000, 40, 1, 0\n", 1, [f"gpu0: {COOL_ROW}", f"gpu1: {COOL_ROW}", NOT_ALL], "nvidia-smi failed", "yellow", ["⚠ perhaps nvidia-smi did not list every card: one that is missing raises no heat alert"]),
    "the-rest-unread": ("[N/A], [N/A], 40, [N/A]\n", 0, ["gpu0: ?/?GB 40°C ?%"], "✓clear", "gray", []),   # some cards never tell these: no alert depends on them
    "control-both": (ROW_COOL + ROW_COOL, 0, [f"gpu0: {COOL_ROW}", f"gpu1: {COOL_ROW}"], "✓clear", "gray", []),
    "control-none": (None, 0, [], "✓clear", "gray", [])}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("how", SHOWN)
async def test_the_monitor_shows_the_card_that_could_not_be_read(monkeypatch, tmp_path, how, width):
    """HEALTH had no card at all, the header said ✓clear, and nothing was said of the hot one."""
    app_module = pytest.importorskip("fleet_tui.app")
    text, status, rows, chips, colour, window = SHOWN[how]
    monkeypatch.setenv("PATH", str(tmp_path))
    snap = build_snapshot(health.NoDoctor(), [], {}, gpu=_smi(monkeypatch, FileNotFoundError(2, "x") if text is None else text, status))
    data = {**app_module.gather_data(), "health": snap, "inbox": [], "passback": [], "dispatches": [], "ops": [], "path_notices": {}, "alerts": app_module._compute_alerts([], snap)}
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._apply(data)
        app._cosmetic_tick()
        await pilot.pause()
        lines = [line for line in str(app.query_one("#health").render()).split("\n") if line.startswith("gpu")]
        header = "".join(part.text for part in app.query_one("HeaderTitle").render_line(0)).strip()
        dot = re.findall(r"\[(?:b |dim )?(\w+)\]●", str(app.query_one("#health").border_title))
        app.action_alerts()
        await pilot.pause()
        said = [str(widget.render()) for widget in app.screen.query("#modalbody Static")]
    assert (lines, dot) == (rows, [colour]) and header == f"Fleet TUI — v{app_module.VERSION}  {chips} · {app.theme}"
    assert said == [*window, "no alerts this session" + ("." if window else " — all clear.")]
    for number, card in enumerate(snap.gpu[:2]):   # what was not read is no 0 there either
        assert (app._trend[f"gpu{number}"][-1], app._trend[f"gpu{number}_t"][-1]) == (card["util"], card["temp"])


def test_the_command_line_says_null_and_names_what_was_not_read(monkeypatch, capsys, tmp_path):
    """It said nothing of any card."""
    import sys
    from fleet_tui.fleet_cli import __main__ as cli
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(cli.jobs, "list_jobs", lambda: [])
    monkeypatch.setattr(cli.dispatch, "recent", lambda: [])
    monkeypatch.setattr(cli.cloud_legs, "cloud_snapshot", lambda rows: [])
    whole, unread = "200/16000 MiB, 95°C, 2%", "could not be read (nvidia-smi)"
    for text, status, cards, lines, under in (
            (NO_ROW + ROW_HOT, 0, [NOTHING, HOT], [unread, whole], ""), (ROW_HOT, 1, [HOT], [whole], "perhaps not every card is listed (nvidia-smi)"),
            ("[N/A], [N/A], [N/A], 2\n[N/A], 16000, 95, 2\n", 0, [{**NOTHING, "util": 2}, {**HOT, "used": None}],
             ["memory could not be checked, temperature could not be checked, 2%", "?/16000 MiB, 95°C, 2%"], ""),
            ("100, 16000, 40, 1, 0\n200, 16000, 95, 2, 0\n", 0, [COOL, HOT], ["100/16000 MiB, 40°C, 1%", whole], "two cards have the same number, or one has none (nvidia-smi)"),
            (FAILED, 9, [], [], unread), (ROW_HOT, 0, [HOT], [whole], ""), (None, 0, [], [], "")):
        gpu = _smi(monkeypatch, FileNotFoundError(2, "No such file or directory") if text is None else text, status)
        snap = build_snapshot({}, [], {}, gpu=gpu)
        monkeypatch.setattr(health, "snapshot", lambda: snap)
        for verb, mark in (("status", "  "), ("context", "- ")):
            capsys.readouterr()
            monkeypatch.setattr(sys, "argv", ["fleet", verb, "--json"])
            cli.main()
            answer = json.loads(capsys.readouterr().out)
            assert answer.pop("gpu_unread") is bool(under)   # `"gpu": []` was the answer for no card and for none that was read
            assert list(answer) == ["services", "loaded_models", "gpu", "cpu_temp", "ssd_temp", "uptime", "disk_free_gb", "disk_total_gb",
                                    "running_jobs_count", "jobs_file_unread", "active_cloud_legs_count"]   # CONTROL: the others are as before
            found = answer["gpu"]
            assert found == cards and all(list(card) == ["used", "total", "temp", "util"] for card in found)
            monkeypatch.setattr(sys, "argv", ["fleet", verb])
            cli.main()
            out = capsys.readouterr().out
            block = out.split("GPU usage:\n" if verb == "status" else "### GPU usage\n")[1].split("CPU Temp")[0].split("\n")[:len(lines) + bool(under)]
            if text is None:   # no program: nothing is said of cards, or that there is none
                assert "Card 0" not in out and "nvidia-smi" not in out
                continue
            assert block == [f"{mark}Card {number}: {line}" for number, line in enumerate(lines)] + [mark + under] * bool(under)
            assert out.count("nvidia-smi") == "".join([*lines, under]).count("nvidia-smi")


@pytest.mark.parametrize("text,status,warning", [
    ("[N/A], [N/A], 40, 1\n", 0, "unread"), ("15900, 16000, 40, 1\n" + NO_ROW, 0, "unread"), ("15900, 16000, 40, 1\n", 1, "unread"), (FAILED, 9, "unread"),
    ("100, 16000, 40, 1\n" + NO_ROW, 0, ""), ("15900, 16000, 40, 1\n", 0, "full"), (ROW_COOL, 0, ""), (None, 0, "")],
    ids=["unread", "full-and-unread", "full-and-fails", "fails", "room-and-unread", "control-full", "control-room", "control-no-program"])
def test_the_preflight_says_that_the_room_on_a_card_is_not_known(monkeypatch, tmp_path, text, status, warning):
    """It said that all is clear. It says so still if another card has room."""
    from fleet_tui.fleet_cli import preflight
    monkeypatch.setenv("PATH", str(tmp_path))
    gpu = _smi(monkeypatch, FileNotFoundError(2, "x") if text is None else text, status)
    monkeypatch.setattr(preflight.health, "snapshot", lambda: build_snapshot({}, [], {}, gpu=gpu))
    said = [line for line in preflight.preflight("x", "y")["warnings"] if "VRAM" in line]
    assert said == {"unread": ["the VRAM of a GPU could not be read (nvidia-smi), and no other is known to have room"],
                    "full": ["all GPUs are >90% VRAM used — low headroom for dispatch"], "": []}[warning]
