"""Codex-PC-Link bridge status — is Fleet's SSH tunnel to the Windows box's codex app-server up?

Pure headless reader (ZERO textual import). It only READS status — it never opens/closes the tunnel.
The link is: an SSH tunnel forwards Fleet 127.0.0.1:<port> -> the Windows codex app-server, which serves
/readyz (HTTP 200 when up). So: UP = the local port is listening AND /readyz returns 200; DOWN = the port
is listening but the app-server isn't ready; OFF = the tunnel isn't up; UNCHECKED = `ss` did not say whether
the port is listening; UNASKED = it is, and `curl` did not say what the app-server answers. Subprocess checks are CACHED (~12s) because the TUI refresh loop is ~1s and must never hammer ss/curl (crash-hardening rule).
Config: ~/.fleet_tui/codex_link.json  {"port": 4500, "host_label": "peer"}. Without that file there
is no link: state "disabled", nothing probed. A file that is there and cannot be read says nothing about the link:
state "unreadable", nothing probed either. The same holds for an "enabled" that is neither true nor false.
"""
import json
import os
import subprocess
import time

from fleet_tui.sources.inbox import regular

DEFAULT_HOST_LABEL = "peer"

CONFIG = os.path.expanduser("~/.fleet_tui/codex_link.json")
_cache = {"t": 0.0, "v": None}


def _config_path():
    return os.environ.get("FLEET_CODEX_LINK_CONFIG", CONFIG)


def _read_config():
    """(port, host_label, enabled) from the config; the defaults (4500, peer, True) if there is no file.
    enabled=False fully disables the bridge (no probing, omitted from the TUI). enabled=None: the file is there and
    could not be read, its port is no number or its "enabled" no boolean, so nothing may be probed because of it.
    Never raises."""
    try:
        with open(_config_path(), opener=regular) as f:
            d = json.load(f)
        if isinstance(d, dict) and not isinstance(d.get("port"), bool):   # int(True) is 1
            return (int(d.get("port", 4500)), str(d.get("host_label") or DEFAULT_HOST_LABEL),
                    d.get("enabled", True) if isinstance(d.get("enabled", True), bool) else None)
    except (FileNotFoundError, NotADirectoryError):
        return 4500, DEFAULT_HOST_LABEL, True
    except Exception:
        pass
    return 4500, DEFAULT_HOST_LABEL, None


def _port_listening(port) -> bool | None:
    """Is 127.0.0.1:<port> a local LISTEN socket (the forwarded tunnel end)? None if `ss` did not say: it is not installed,
    took too long, failed, or printed nothing, not even the heading it prints when there is no socket at all."""
    try:
        r = subprocess.run(["ss", "-ltn"], capture_output=True, text=True, timeout=4)
        # a whole word, as `ss` prints it: as a part of the text, port 80 would be found in 127.0.0.1:8080
        if f"127.0.0.1:{port}" in r.stdout.split():
            return True   # whatever the exit status
        return False if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def _readyz(port) -> int | None:
    """HTTP status of the app-server /readyz through the tunnel; 0 if nobody answered, for which `curl` prints 000. None if
    `curl` did not say: it is not installed, took longer than its own limit, or printed no number."""
    try:
        r = subprocess.run(
            ["curl", "-s", "-m", "3", "-o", os.devnull, "-w", "%{http_code}",
             f"http://127.0.0.1:{port}/readyz"],
            capture_output=True, text=True, timeout=5)
        return int(r.stdout)
    except Exception:
        return None


def _compute() -> dict:
    port, label, enabled = _read_config()
    if enabled is None:
        return {"state": "unreadable", "port": None, "host_label": label,
                "http_code": None, "detail": "codex_link.json could not be read; nothing is probed"}
    if not os.path.exists(_config_path()):
        return {"state": "disabled", "port": port, "host_label": label,
                "http_code": None, "detail": "not set up (no codex_link.json)"}
    if not enabled:
        # Disabled by owner (codex remote only works desktop-client↔desktop-client; parked).
        # Short-circuit: no ss/curl probing, and the bridges formatter omits the segment entirely.
        return {"state": "disabled", "port": port, "host_label": label,
                "http_code": None, "detail": "disabled (set enabled:true in codex_link.json to re-enable)"}
    listening = _port_listening(port)
    code = _readyz(port) if listening else 0
    if listening is None:
        state = "unchecked"
    elif code is None:
        state = "unasked"
    elif code == 200:
        state = "up"
    elif listening:
        state = "down"
    else:
        state = "off"
    detail = {"up": "app-server reachable", "down": "tunnel up, app-server not ready",
              "off": "tunnel down", "unchecked": "the port could not be checked (ss -ltn)",
              "unasked": "tunnel up, the app-server could not be checked (curl)"}[state]
    return {"state": state, "port": port, "host_label": label,
            "http_code": (code or None), "detail": detail}


def read_status(force: bool = False) -> dict:
    """Cached Codex-PC-Link status: {state: up|down|off|unchecked|unasked|disabled|unreadable, port, host_label, http_code, detail}.
    Safe default on any error; NEVER raises (the panel degrades to a muted cell)."""
    now = time.time()
    if not force and _cache["v"] is not None and now - _cache["t"] < 12:
        return _cache["v"]
    try:
        v = _compute()
    except Exception:
        v = {"state": "off", "port": 4500, "host_label": DEFAULT_HOST_LABEL, "http_code": None, "detail": "error"}
    _cache["t"] = now
    _cache["v"] = v
    return v
