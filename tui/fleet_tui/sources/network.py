"""Pure readers for network-bridge status in the Fleet fleet."""
from fleet_tui.paths import resolve
from fleet_tui.sources import health
import os
import subprocess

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


def read_pc_reachable(ip: str) -> bool:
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


def _has_address(ip_addr: str, address: str) -> bool:
    """Whether `ip -br addr` lists exactly this address. It prints each one with its prefix length: 192.0.2.2/24."""
    return any(address.strip() in (word, word.partition("/")[0]) for word in ip_addr.split())


def build_network(ip_addr: str, pc_reachable: bool, gateway: bool, cron_list: str, tg_seen_mtime: float,
                  pc_ip: str = "", link_ip: str = "") -> dict:
    """PURE (no I/O). Returns EXACTLY the specified shape. The PC link has two halves: `reachable`
    belongs to `pc_ip`, `link_up` to `link_ip`. A half without an address is None: not set, which
    is neither up nor down."""
    return {
        "pc": {
            "link_up": _has_address(ip_addr, link_ip) if link_ip else None,
            "reachable": bool(pc_reachable) if pc_ip else None,
            "ip": pc_ip or None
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
    nobody set up is neither probed nor reported, so no view can call it up or down. The same holds
    for each half of the PC link: only an address that is set is looked for."""
    pc_ip, link_ip = os.environ.get("FLEET_PC_IP") or "", os.environ.get("FLEET_LINK_IP") or ""
    pc = bool(pc_ip or link_ip)
    telegram = "hermes-gateway" in health.configured_services()
    found = build_network(
        read_ip_addr() if link_ip else "",
        read_pc_reachable(pc_ip) if pc_ip else False,
        read_gateway() if telegram else False,
        read_cron_list() if telegram else "",
        read_telegram_seen_mtime() if telegram else 0,
        pc_ip=pc_ip, link_ip=link_ip
    )
    return {name: found[name] for name, set_up in (("pc", pc), ("telegram", telegram)) if set_up}
