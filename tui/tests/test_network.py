"""Gate for sources/network.py (authored by the orchestrator; the local lane implements the source to pass THIS).
Bridge-status source: PC↔Fleet direct link + Telegram bridge. Pure build_network + safe readers."""
import re
from unittest.mock import Mock

import pytest

from fleet_tui.sources import network


ADDRESSES = {"pc_ip": "192.0.2.1", "link_ip": "192.0.2.2"}


def test_build_network_all_up():
    d = network.build_network(
        ip_addr="enp42s0 UP 198.51.100.10/22\nenx02deadbeef01 UP 192.0.2.2/24\n",
        pc_reachable=True,
        gateway=True,
        cron_list="  Name:  telegram-inbound\n  Script: telegram_poller_cron.sh\n",
        tg_seen_mtime=1750000000.0,
        **ADDRESSES,
    )
    assert d["pc"]["link_up"] is True and d["pc"]["reachable"] is True
    assert d["pc"]["ip"] == "192.0.2.1"
    assert d["telegram"]["gateway_up"] is True
    assert d["telegram"]["poller"] is True
    assert d["telegram"]["last_seen_mtime"] == 1750000000.0


def test_build_network_all_down():
    d = network.build_network(ip_addr="", pc_reachable=False, gateway=False, cron_list="", tg_seen_mtime=0,
                              **ADDRESSES)
    assert d["pc"]["link_up"] is False and d["pc"]["reachable"] is False
    assert d["pc"]["ip"] == "192.0.2.1"          # the address that was asked for, reported either way
    assert d["telegram"]["gateway_up"] is False and d["telegram"]["poller"] is False
    assert d["telegram"]["last_seen_mtime"] == 0.0


def test_link_up_but_pc_down():
    # link interface present but the PC itself unreachable (the current real state — PC off)
    d = network.build_network("x 192.0.2.2/24", pc_reachable=False, gateway=True,
                              cron_list="telegram-inbound", tg_seen_mtime=1.0, **ADDRESSES)
    assert d["pc"]["link_up"] is True and d["pc"]["reachable"] is False


def test_readers_never_raise(monkeypatch):
    monkeypatch.setattr(network.subprocess, "run", Mock(side_effect=FileNotFoundError("fixture command unavailable")))
    assert isinstance(network.read_ip_addr(), str)
    assert network.read_pc_reachable("192.0.2.1") in (True, False)     # TEST-NET, unroutable → False, no raise
    assert network.read_gateway() in (True, False)
    assert isinstance(network.read_cron_list(), str)
    assert network.read_telegram_seen_mtime("/no/such/file/xyz") == 0.0


def _record_runs(monkeypatch):
    """Every command the readers start, none of which runs."""
    from fleet_tui.sources import codex_link
    started = []

    def run(cmd, **kwargs):
        started.append(cmd)
        raise FileNotFoundError("fixture command unavailable")

    for module in (network, codex_link):
        monkeypatch.setattr(module.subprocess, "run", run)
    monkeypatch.setattr(codex_link, "_cache", {"t": 0.0, "v": None})
    return started


def _clear(monkeypatch, tmp_path):
    for name in ("FLEET_PC_IP", "FLEET_LINK_IP", "FLEET_TUI_SERVICES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(tmp_path / "absent.json"))


def _row(net):
    """The bridges line as HEALTH prints it, or None."""
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.widgets.format import format_health
    text = re.sub(r"\[/?[^\]]*\]", "", format_health(HealthSnapshot(), net=net))
    return next((line for line in text.splitlines() if line.startswith("bridges")), None)


@pytest.mark.parametrize("empty", [None, ""])
def test_nothing_set_up_is_neither_probed_nor_shown(monkeypatch, tmp_path, empty):
    from fleet_tui.sources import codex_link
    _clear(monkeypatch, tmp_path)
    if empty is not None:
        for name in ("FLEET_PC_IP", "FLEET_LINK_IP", "FLEET_TUI_SERVICES"):
            monkeypatch.setenv(name, empty)
    started = _record_runs(monkeypatch)
    net = {**network.status(), "codex": codex_link.read_status()}   # as app.gather_data builds it
    assert started == []
    assert "pc" not in net and "telegram" not in net, net
    assert _row(net) is None


@pytest.mark.parametrize("name,value,probed,row", [
    ("FLEET_TUI_SERVICES", '["other", "hermes-gateway"]', {"systemctl", "hermes"}, "bridges: telegram down"),
    ("FLEET_TUI_SERVICES", '["other"]', set(), None),
    ("FLEET_TUI_SERVICES", '{"hermes-gateway": 1}', set(), None),
    ("FLEET_TUI_SERVICES", "hermes-gateway", set(), None),
])
def test_one_bridge_set_up_probes_and_shows_only_that_one(monkeypatch, tmp_path, name, value, probed, row):
    _clear(monkeypatch, tmp_path)
    monkeypatch.setenv(name, value)
    started = _record_runs(monkeypatch)
    assert _row(network.status()) == row
    assert {cmd[0] for cmd in started} == probed


# Neither address is one the source could hold as a default.
PEER, OWN = "198.51.100.7", "198.51.100.8"
PING, INTERFACES = ["ping", "-c1", "-W1", PEER], ["ip", "-br", "addr"]


@pytest.mark.parametrize("peer,own,answers,probed,halves,row", [
    (PEER, None, True, [PING], (True, None), "bridges: PC up (link not set)"),
    (PEER, "", False, [PING], (False, None), "bridges: PC down (link not set)"),
    (None, OWN, True, [INTERFACES], (None, True), "bridges: PC not set (link up)"),
    ("", OWN, False, [INTERFACES], (None, False), "bridges: PC not set (link down)"),
    (PEER, OWN, True, [INTERFACES, PING], (True, True), "bridges: PC up"),
    (PEER, OWN, False, [INTERFACES, PING], (False, False), "bridges: PC down"),
])
def test_each_half_of_the_pc_link_is_probed_only_with_its_own_address(
        monkeypatch, tmp_path, peer, own, answers, probed, halves, row):
    from types import SimpleNamespace
    _clear(monkeypatch, tmp_path)
    for name, value in (("FLEET_PC_IP", peer), ("FLEET_LINK_IP", own)):
        if value is not None:
            monkeypatch.setenv(name, value)
    started = []

    def run(cmd, **kwargs):
        started.append(cmd)
        return SimpleNamespace(stdout=f"eth0 UP {OWN}/24\n" if answers else "", returncode=0 if answers else 1)

    monkeypatch.setattr(network.subprocess, "run", run)
    net = network.status()
    assert started == probed      # the whole command, so a ping to any other address fails here
    assert (net["pc"]["reachable"], net["pc"]["link_up"]) == halves
    assert net["pc"]["ip"] == (peer or None)
    assert _row(net) == row


@pytest.mark.parametrize("ping_answers,link_answers,row", [
    (False, True, "bridges: PC link-only"),
    (True, False, "bridges: PC up"),
])
def test_with_both_addresses_set_the_two_halves_answer_for_themselves(
        monkeypatch, tmp_path, ping_answers, link_answers, row):
    from types import SimpleNamespace
    _clear(monkeypatch, tmp_path)
    monkeypatch.setenv("FLEET_PC_IP", PEER)
    monkeypatch.setenv("FLEET_LINK_IP", OWN)

    def run(cmd, **kwargs):
        if cmd == PING:
            return SimpleNamespace(stdout="", returncode=0 if ping_answers else 1)
        assert cmd == INTERFACES
        return SimpleNamespace(stdout=f"eth0 UP {OWN}/24\n" if link_answers else "eth0 DOWN\n", returncode=0)

    monkeypatch.setattr(network.subprocess, "run", run)
    net = network.status()
    assert (net["pc"]["reachable"], net["pc"]["link_up"]) == (ping_answers, link_answers)
    assert _row(net) == row


def test_control_everything_set_up_reads_as_before(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from fleet_tui.sources import codex_link
    _clear(monkeypatch, tmp_path)
    monkeypatch.setenv("FLEET_PC_IP", "192.0.2.1")
    monkeypatch.setenv("FLEET_LINK_IP", "192.0.2.2")
    monkeypatch.setenv("FLEET_TUI_SERVICES", '["hermes-gateway"]')
    (tmp_path / "absent.json").write_text("{}")
    _record_runs(monkeypatch)
    monkeypatch.setattr(network.subprocess, "run",
                        lambda cmd, **kwargs: SimpleNamespace(stdout="active\n", returncode=0))
    net = {**network.status(), "codex": codex_link.read_status()}
    assert _row(net) == "bridges: PC up  ·  telegram up  ·  codex↔peer off"


def test_status_shape(monkeypatch):
    monkeypatch.setenv("FLEET_PC_IP", "192.0.2.1")
    monkeypatch.setenv("FLEET_TUI_SERVICES", '["hermes-gateway"]')
    monkeypatch.setattr(network.subprocess, "run", Mock(side_effect=FileNotFoundError("fixture command unavailable")))
    s = network.status()
    assert isinstance(s, dict) and "pc" in s and "telegram" in s
    assert set(s["pc"]) == {"link_up", "reachable", "ip"}
    assert set(s["telegram"]) == {"gateway_up", "poller", "last_seen_mtime"}


@pytest.mark.parametrize("listing,own,up", [
    ("eth0 UP 192.0.2.2/24", "192.0.2.2", True),
    ("lo UNKNOWN 127.0.0.1/8 ::1/128\neth0 UP 198.51.100.1/24 192.0.2.2/24 fe80::2/64", "192.0.2.2", True),
    ("eth0 UP 198.51.100.1/24 fe80::2/64", "fe80::2", True),
    ("eth0 UP 192.0.2.2/24", "192.0.2.2/24", True),       # with its prefix length, as `ip` prints it
    ("eth0 UP 192.0.2.2/24", " 192.0.2.2 ", True),
    ("eth0 UP 192.0.2.20/24", "192.0.2.2", False),
    ("eth0 UP 192.0.2.200/24 192.0.2.21/24", "192.0.2.2", False),
    ("eth0 UP 10.192.0.2.2/24", "192.0.2.2", False),
    ("eth0 UP fe80::22/64", "fe80::2", False),
    ("eth0 UP 2001:db8:fe80::2/64", "fe80::2", False),
    ("eth0 UP 192.0.2.2/24", "192.0.2.2/2", False),
    ("eth0 UP 192.0.2.2/24", " ", False),
    ("", "192.0.2.2", False),
])
def test_the_link_address_is_compared_as_a_whole(listing, own, up):
    assert network.build_network(listing, False, False, "", 0, link_ip=own)["pc"]["link_up"] is up
