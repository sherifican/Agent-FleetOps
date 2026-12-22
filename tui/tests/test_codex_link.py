"""Hermetic tests for sources/codex_link.py — the Codex-PC-Link bridge status reader.
No live network: the port/readyz probes are monkeypatched; config path redirected to tmp."""
import json

import pytest

from fleet_tui.sources import codex_link as cl


def _reset():
    cl._cache["v"] = None
    cl._cache["t"] = 0.0


@pytest.fixture(autouse=True)
def _enabled_config(monkeypatch, tmp_path):
    """Default the reader to an ENABLED tmp config so tests never read the real
    ~/.fleet_tui/codex_link.json (now owner-disabled). Tests that need a different
    config just set FLEET_CODEX_LINK_CONFIG themselves — their setenv wins."""
    cfg = tmp_path / "default_codex_link.json"
    cfg.write_text(json.dumps({"port": 4500, "host_label": "test-peer", "enabled": True}))
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(cfg))


def test_up(monkeypatch, tmp_path):
    _reset()
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"port": 4599, "host_label": "test-peer"}))
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(cfg))
    monkeypatch.setattr(cl, "_port_listening", lambda p: True)
    monkeypatch.setattr(cl, "_readyz", lambda p: 200)
    s = cl.read_status(force=True)
    assert s["state"] == "up"
    assert s["port"] == 4599 and s["host_label"] == "test-peer" and s["http_code"] == 200


def test_down_listening_but_not_ready(monkeypatch):
    _reset()
    monkeypatch.setattr(cl, "_port_listening", lambda p: True)
    monkeypatch.setattr(cl, "_readyz", lambda p: 503)
    assert cl.read_status(force=True)["state"] == "down"


def test_off_not_listening(monkeypatch):
    _reset()
    monkeypatch.setattr(cl, "_port_listening", lambda p: False)
    monkeypatch.setattr(cl, "_readyz", lambda p: 0)
    s = cl.read_status(force=True)
    assert s["state"] == "off" and s["http_code"] is None


def test_never_raises_on_bad_config(monkeypatch, tmp_path):
    _reset()
    bad = tmp_path / "bad.json"
    bad.write_text("{ not json")
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(bad))
    monkeypatch.setattr(cl, "_port_listening", lambda p: False)
    s = cl.read_status(force=True)
    assert s["state"] == "unreadable" and s["port"] is None and s["host_label"] == "peer"
    bad.unlink()
    assert cl._read_config() == (4500, "peer", True)
    bad.write_text('{"host_label": "", "enabled": false}')
    assert cl._read_config() == (4500, "peer", False)


def test_disabled_short_circuits(monkeypatch, tmp_path):
    # enabled:false → state "disabled", and NO ss/curl probing happens
    _reset()
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"port": 4500, "host_label": "test-peer", "enabled": False}))
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(cfg))
    probed = {"n": 0}
    monkeypatch.setattr(cl, "_port_listening", lambda p: probed.__setitem__("n", probed["n"] + 1) or True)
    monkeypatch.setattr(cl, "_readyz", lambda p: 200)
    s = cl.read_status(force=True)
    assert s["state"] == "disabled" and s["http_code"] is None
    assert probed["n"] == 0   # disabled must not touch the network


def test_without_a_config_file_there_is_no_link(monkeypatch, tmp_path):
    # Nobody set the bridge up: not "off", and no probe to find that out.
    _reset()
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(tmp_path / "absent.json"))
    monkeypatch.setattr(cl, "_port_listening", lambda p: pytest.fail("probed a link nobody set up"))
    assert cl.read_status(force=True)["state"] == "disabled"


def test_cached(monkeypatch):
    _reset()
    calls = {"n": 0}

    def pl(p):
        calls["n"] += 1
        return False

    monkeypatch.setattr(cl, "_port_listening", pl)
    monkeypatch.setattr(cl, "_readyz", lambda p: 0)
    cl.read_status(force=True)   # computes (call 1)
    cl.read_status()             # cached, no new probe
    assert calls["n"] == 1


def test_probe_helpers_never_raise(monkeypatch):
    # subprocess blowing up must degrade to False/0, never raise
    def boom(*a, **k):
        raise OSError("no ss/curl")
    monkeypatch.setattr(cl.subprocess, "run", boom)
    assert cl._port_listening(4500) is False
    assert cl._readyz(4500) == 0


def _ss(monkeypatch, *addresses):
    out = "State  Recv-Q Send-Q Local Address:Port  Peer Address:PortProcess\n" + "".join(
        f"LISTEN 0      128    {a.ljust(24)} 0.0.0.0:*\n" for a in addresses)
    monkeypatch.setattr(cl.subprocess, "run", lambda *a, **k: type("Result", (), {"stdout": out, "returncode": 0}))


@pytest.mark.parametrize("port,listening", [(80, False), (8, False), (808, False), (450, False), (8080, True), (4500, True),
                                            (80800, False), (0, False)])
def test_a_port_is_compared_whole(monkeypatch, port, listening):
    _ss(monkeypatch, "127.0.0.1:8080", "127.0.0.1:4500")
    assert cl._port_listening(port) is listening


def test_a_longer_port_does_not_put_the_bridge_up_for_a_shorter_one(monkeypatch, tmp_path):
    _reset()
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"port": 80}))
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(cfg))
    _ss(monkeypatch, "127.0.0.1:8080")
    monkeypatch.setattr(cl, "_readyz", lambda p: pytest.fail("asked a port nobody listens on"))
    assert cl.read_status(force=True)["state"] == "off"


@pytest.mark.parametrize("address", ["0.0.0.0:4500", "[::]:4500", "192.0.2.1:4500", "127.0.0.1:14500"])
def test_control_only_the_local_tunnel_end_counts(monkeypatch, address):
    _ss(monkeypatch, address)
    assert cl._port_listening(4500) is False


UNREADABLE = {"no-json": b"{ not json", "empty": b"", "list": b"[1]", "null": b"null", "no-text": b"\xff", "nested": b"[" * 100_000,
              "long-number": b'{"port": ' + b"9" * 5000 + b"}", "off-with-a-bad-port": b'{"enabled": false, "port": "x"}',
              "null-port": b'{"port": null}', "endless-port": b'{"port": Infinity}', "true-as-port": b'{"port": true}', "false-as-port": b'{"port": false}',
              "off-with-true-as-port": b'{"enabled": false, "port": true}',
              "off-with-false-as-port": b'{"enabled": false, "port": false}'}


def _status(monkeypatch, tmp_path, content):
    """The status for a settings file with this content, and the ports that were asked."""
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.widgets import format as fmt
    _reset()
    path, asked = tmp_path / "c.json", []
    if content is not None:
        path.write_bytes(content)
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(path))
    monkeypatch.setattr(cl.subprocess, "run", lambda *args, **kw: pytest.fail("started a program"))
    monkeypatch.setattr(cl, "_port_listening", lambda port: asked.append(port) or False)
    status = cl.read_status()
    row = [line for line in fmt.format_health(HealthSnapshot(), net={"codex": status}).split("\n") if line.startswith("bridges")]
    return status, asked, row


@pytest.mark.parametrize("content", UNREADABLE.values(), ids=UNREADABLE)
def test_settings_that_cannot_be_read_are_reported_and_nothing_is_probed(monkeypatch, tmp_path, content):
    """They counted as a bridge that is set up on the default port."""
    status, asked, row = _status(monkeypatch, tmp_path, content)
    assert status == {"state": "unreadable", "port": None, "host_label": "peer", "http_code": None,
                      "detail": "codex_link.json could not be read; nothing is probed"}
    assert asked == [] and row == ["bridges: codex [yellow]settings could not be read[/]"]


def test_a_settings_file_that_may_not_be_opened_is_not_a_missing_one(monkeypatch, tmp_path):
    (tmp_path / "c.json").mkdir()
    status, asked, row = _status(monkeypatch, tmp_path, None)
    assert status["state"] == "unreadable" and asked == [] and len(row) == 1
    (tmp_path / "c.json").rmdir()
    (tmp_path / "c.json").write_text("{}")
    (tmp_path / "c.json").chmod(0)
    status, asked, row = _status(monkeypatch, tmp_path, None)
    assert status["state"] == "unreadable" and asked == [] and len(row) == 1


@pytest.mark.parametrize("content,state,asked,row", [
    (None, "disabled", [], []), (b'{"enabled": false}', "disabled", [], []),
    (b"{}", "off", [4500], ["bridges: codex↔peer [gray]off[/]"]),
    (b'{"port": "4599", "host_label": "x"}', "off", [4599], ["bridges: codex↔x [gray]off[/]"])], ids=["missing", "off", "empty-object", "set-up"])
def test_control_readable_and_missing_settings_are_as_before(monkeypatch, tmp_path, content, state, asked, row):
    status, ports, shown = _status(monkeypatch, tmp_path, content)
    assert (status["state"], ports, shown) == (state, asked, row)


@pytest.mark.parametrize("enabled", ['"false"', '"true"', "null", "0", "1", '""'])
def test_an_enabled_that_is_no_boolean_probes_nothing(monkeypatch, tmp_path, enabled):
    """"false" counted as enabled, and the port was probed."""
    status, asked, row = _status(monkeypatch, tmp_path, b'{"port": 4599, "enabled": %s}' % enabled.encode())
    assert asked == [] and status["state"] == "unreadable"
    assert row == ["bridges: codex [yellow]settings could not be read[/]"]


def test_control_a_json_true_is_enabled(monkeypatch, tmp_path):
    status, asked, _ = _status(monkeypatch, tmp_path, b'{"port": 4599, "enabled": true}')
    assert asked == [4599] and status["state"] == "off"
