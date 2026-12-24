"""Fail-closed external fleet paths; the authors' instance is tui/paths.example.json.

Environment FLEET_TUI_<KEY> wins over paths.json in XDG_CONFIG_HOME/fleet_tui
(or ~/.config/fleet_tui). There are no shipped external defaults. Invalid or
absent values return None, including during headless imports. Sources resolve
constants at startup; restart after editing configuration. The TUI's own state
under ~/.fleet_tui/ and ~/.config/fleet_tui stays application-owned and unchanged.
OS interfaces such as /proc and /sys are not fleet-layout configuration.
"""
import errno
import json
import os
import stat
from pathlib import Path

KEYS = (
    'curation_dir', 'hermes_cron_dir', 'hermes_state_db', 'research_dir',
    'comms_inbound_glob', 'passback_docs_glob', 'gpu_forensics_log',
    'hive_alert', 'reliability_file', 'external_ssd_temp', 'disk_path',
    'screenshots_dir',
)

PANEL_KEYS = {
    'jobs': ('hermes_cron_dir',),
    'health': ('hermes_state_db', 'reliability_file', 'external_ssd_temp',
               'gpu_forensics_log', 'disk_path', 'curation_dir'),
    'posture': ('curation_dir',),
    'inbox': ('curation_dir', 'hive_alert', 'comms_inbound_glob', 'passback_docs_glob'),
    'research_playlists': ('curation_dir',),  # external notification script only
}


def regular(path, flags) -> int:
    """An opener for open() that takes only a regular file: a pipe cannot make it wait, and a device may never end."""
    fd = os.open(path, flags | os.O_NONBLOCK, 0o666)     # the mode open() itself creates a file with
    try:
        mode = os.fstat(fd).st_mode
        if stat.S_ISDIR(mode):
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR))
        if not stat.S_ISREG(mode):
            raise OSError(errno.EINVAL, "Not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _read_config():
    try:
        root = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
        with open(Path(root) / 'fleet_tui' / 'paths.json', encoding='utf-8', opener=regular) as f:
            data = json.loads(f.read())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RuntimeError):
        return {}


def resolve(key: str, *parts: str) -> str | None:
    """Resolve a known key and optional child components; unknown keys are bugs."""
    if key not in KEYS:
        raise KeyError(key)
    env = 'FLEET_TUI_' + key.upper()
    value = os.environ[env] if env in os.environ else _read_config().get(key)
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        return None
    try:
        return os.path.join(os.path.expanduser(value), *parts)
    except (OSError, ValueError, RuntimeError):
        return None


def where_to_set(key: str) -> str:
    """`key` and where its value belongs, as plain text. While the environment has a value, a blank one too, paths.json is not used."""
    env = 'FLEET_TUI_' + key.upper()
    if env in os.environ:
        return f'{key} ({env} has no usable value; while it is set, paths.json is not read)'
    return f"{key} (set {env}, or {key} in {os.environ.get('XDG_CONFIG_HOME') or '~/.config'}/fleet_tui/paths.json)"


def missing(keys=KEYS) -> list[str]:
    return [key for key in keys if resolve(key) is None]


def notice(keys) -> str:
    """Accept missing key names (not paths or markup); return Textual markup."""
    return '\n'.join(f'[dim]not configured: {key}[/]' for key in keys if key in KEYS)


def panel_notices() -> dict[str, str]:
    absent = set(missing())
    return {panel: notice([key for key in keys if key in absent])
            for panel, keys in PANEL_KEYS.items()}
