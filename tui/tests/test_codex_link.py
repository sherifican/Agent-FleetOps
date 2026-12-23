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
    # subprocess blowing up must degrade to "not known", never raise
    def boom(*a, **k):
        raise OSError("no ss/curl")
    monkeypatch.setattr(cl.subprocess, "run", boom)
    assert cl._port_listening(4500) is None
    assert cl._readyz(4500) is None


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


# ---- an `ss` that did not say whether the port is listening ----

HEADING = "State  Recv-Q Send-Q Local Address:Port  Peer Address:Port\n"
LISTED = HEADING + "LISTEN 0      128        127.0.0.1:4500       0.0.0.0:*\n"
NOT_SAID = {"not-installed": FileNotFoundError(2, "No such file or directory", "ss"), "not-allowed": PermissionError(13, "Permission denied"),
            "too-slow": cl.subprocess.TimeoutExpired("ss", 4), "no-text": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x"),
            "failed": (1, ""), "failed-after-the-heading": (1, HEADING), "nothing": (0, ""), "blank": (0, "\n")}


async def _bridge(monkeypatch, answer, curl=(0, "200"), width=120):
    """The bridge's status and its row in the HEALTH panel for what `ss` and `curl` do, the programs started, and the alerts."""
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.models import HealthSnapshot
    started = []

    def run(command, **options):
        started.append(command[0])
        said = curl if command[0] == "curl" else answer
        if isinstance(said, Exception):
            raise said
        return type("Result", (), {"stdout": said[1], "returncode": said[0]})
    with monkeypatch.context() as patch:
        patch.setattr(cl.subprocess, "run", run)
        _reset()
        status = cl.read_status()
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._apply({**app_module.gather_data(), "health": HealthSnapshot(), "network": {"codex": status}})
        row = [line for line in str(app.query_one("#health").render()).split("\n") if line.startswith("bridges")]
        return status, row, started, app._alerts


@pytest.mark.parametrize("answer", NOT_SAID.values(), ids=NOT_SAID)
async def test_a_port_that_could_not_be_checked_is_not_called_off(monkeypatch, answer):
    """Without a usable `ss` the row said "off", as for a tunnel that is down."""
    status, row, started, alerts = await _bridge(monkeypatch, answer)
    assert status == {"state": "unchecked", "port": 4500, "host_label": "test-peer", "http_code": None,
                      "detail": "the port could not be checked (ss -ltn)"}
    assert row == ["bridges: codex↔test-peer port could not be checked (ss -ltn)"]
    assert started == ["ss"] and not alerts   # nothing more to wait for, and no alert


@pytest.mark.parametrize("answer,state", [((0, HEADING), "off"), ((0, LISTED), "up"), ((1, LISTED), "up")],
                         ids=["no-socket", "listed", "listed-and-failed"])
async def test_control_an_ss_that_answers_is_believed(monkeypatch, answer, state):
    status, row, started, alerts = await _bridge(monkeypatch, answer)
    assert status["state"] == state and row == [f"bridges: codex↔test-peer {state}"] and not alerts
    assert started == ["ss"] + ["curl"] * (state == "up")


# ---- a `curl` that did not say what the app-server answers ----

NOT_ASKED = {"not-installed": FileNotFoundError(2, "No such file or directory", "curl"), "not-allowed": PermissionError(13, "Permission denied"),
             "too-slow": cl.subprocess.TimeoutExpired("curl", 5), "no-text": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x"),
             "failed": (2, ""), "killed": (-9, ""), "nothing": (0, ""), "no-number": (0, "x")}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("curl", NOT_ASKED.values(), ids=NOT_ASKED)
async def test_an_app_server_that_could_not_be_asked_is_not_called_down(monkeypatch, curl, width):
    """Without a usable `curl` the row said "down", as for an app-server that does not answer."""
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.widgets import format as fmt
    status, row, started, alerts = await _bridge(monkeypatch, (0, LISTED), curl, width)
    assert status == {"state": "unasked", "port": 4500, "host_label": "test-peer", "http_code": None,
                      "detail": "tunnel up, the app-server could not be checked (curl)"}
    assert row == ["bridges: codex↔test-peer app-server could not be checked (curl)"]
    marked = [line for line in fmt.format_health(HealthSnapshot(), net={"codex": status}).split("\n") if line.startswith("bridges")]
    assert marked == ["bridges: codex↔test-peer [yellow]app-server could not be checked[/] (curl)"]   # as for `ss`
    assert started == ["ss", "curl"] and not alerts


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("curl,state,code", [((0, "200"), "up", 200), ((0, "503"), "down", 503), ((7, "000"), "down", None), ((28, "000"), "down", None)],
                         ids=["ready", "not-ready", "nobody-answers", "answers-too-late"])
async def test_control_a_curl_that_answers_is_believed(monkeypatch, curl, state, code, width):
    """`curl` prints 000 if no answer came."""
    status, row, _, alerts = await _bridge(monkeypatch, (0, LISTED), curl, width)
    assert (status["state"], status["http_code"], row, alerts) == (state, code, [f"bridges: codex↔test-peer {state}"], set())
