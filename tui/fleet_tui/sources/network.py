"""Pure readers for network-bridge status in the Fleet fleet."""
from fleet_tui.paths import resolve
from fleet_tui.sources import health
import os
import subprocess

# RFC5737 documentation addresses stand in for the one of the pair that is not set. With neither
# set there is no PC link: status() then leaves "pc" out and probes nothing for it.
PC_IP = os.environ.get("FLEET_PC_IP") or "192.0.2.1"
LINK_IP = os.environ.get("FLEET_LINK_IP") or "192.0.2.2"
TELEGRAM_SEEN = resolve("curation_dir", ".telegram_seen")


def read_ip_addr() -> str:
    """Read stdout of `ip -br addr` (subprocess, timeout 5); `""` on any error."""
    try:
        result = subprocess.run(
            ["ip", "-br", "addr"],
            capture_output=True,
            text=True,
            timeout=5
        )
        return result.stdout
    except Exception:
        return ""


def read_pc_reachable(ip: str = PC_IP) -> bool:
    """`ping -c1 -W1 <ip>` returncode == 0; `False` on any error."""
    try:
        result = subprocess.run(
            ["ping", "-c1", "-W1", ip],
            capture_output=True,
            timeout=5
        )
        return result.returncode == 0
    except Exception:
        return False


def read_gateway() -> bool:
    """`systemctl --user is-active hermes-gateway` stdout stripped == "active"; `False` on error."""
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", "hermes-gateway"],
            capture_output=True,
            text=True,
            timeout=5
        )
        return result.stdout.strip() == "active"
    except Exception:
        return False


def read_cron_list() -> str:
    """stdout of `hermes cron list` (timeout 10); `""` on any error."""
    try:
        result = subprocess.run(
            ["hermes", "cron", "list"],
            capture_output=True,
            text=True,
            timeout=10
        )
        return result.stdout
    except Exception:
        return ""


def read_telegram_seen_mtime(path: str = TELEGRAM_SEEN) -> float:
    """`os.path.getmtime(path)`; `0.0` on any error."""
    if path is None:
        return 0.0
    try:
        return os.path.getmtime(path)
    except Exception:
        return 0.0


def build_network(ip_addr: str, pc_reachable: bool, gateway: bool, cron_list: str, tg_seen_mtime: float) -> dict:
    """PURE (no I/O). Returns EXACTLY the specified shape."""
    return {
        "pc": {
            "link_up": (LINK_IP in ip_addr),
            "reachable": bool(pc_reachable),
            "ip": PC_IP
        },
        "telegram": {
            "gateway_up": bool(gateway),
            "poller": ("telegram-inbound" in cron_list),
            "last_seen_mtime": float(tg_seen_mtime or 0)
        }
    }


def status() -> dict:
    """build_network(...) reduced to the bridges that are set up: "pc" when FLEET_PC_IP or
    FLEET_LINK_IP has a value, "telegram" when FLEET_TUI_SERVICES lists hermes-gateway. A bridge
    nobody set up is neither probed nor reported, so no view can call it up or down."""
    pc = bool(os.environ.get("FLEET_PC_IP") or os.environ.get("FLEET_LINK_IP"))
    telegram = "hermes-gateway" in health.configured_services()
    found = build_network(
        read_ip_addr() if pc else "",
        read_pc_reachable() if pc else False,
        read_gateway() if telegram else False,
        read_cron_list() if telegram else "",
        read_telegram_seen_mtime() if telegram else 0
    )
    return {name: found[name] for name, set_up in (("pc", pc), ("telegram", telegram)) if set_up}
