"""Research Playlists — a thin panel over the owner's video-research pipeline source queues.

Reads the configured playlists (default: the "AI Stuff" YouTube playlist) and lets the owner request a
"check for new videos + stage them for the research team" with one click. The button does NOT run any
orchestration in the TUI (the TUI is not an orchestrator): `request_check()` writes a REQUEST intent to a
FILE under ~/.fleet_tui/research_requests/ (which surfaces to the orchestrator, who runs the actual check→stage flow)
and stamps last_checked. Owner-initiated only; no shell injection (intent goes in a JSON file). Pure readers
+ one thin request-writer, mirroring sources/dispatch.py.
"""
import json
import os
import datetime

from fleet_tui.models import Playlist
from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import Rows

CONFIG = os.path.expanduser("~/.fleet_tui/research_playlists.json")
STATE = os.path.expanduser("~/.fleet_tui/research_playlists_state.json")   # last-checked per playlist
REQUEST_DIR = os.path.expanduser("~/.fleet_tui/research_requests")         # under ~ (trusted root)
UNREAD = "research_playlists.json could not be read"   # what the views of the command line say if `unread` of read_playlists() is set


def _config_path():
    return os.environ.get("FLEET_RESEARCH_PLAYLISTS", CONFIG)


def _state_path():
    return os.environ.get("FLEET_RESEARCH_STATE", STATE)


def _request_dir():
    return os.environ.get("FLEET_RESEARCH_REQUEST_DIR", REQUEST_DIR)


def _read_state() -> dict | None:
    """Read the sidecar last-checked state: {} if there is no file, None if it is there and could not be read or holds no
    object. Never raises."""
    try:
        with open(_state_path(), opener=regular) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except Exception:   # also a RecursionError, for a file nested too deeply
        return None


def _last_checked(state: dict, name: str) -> str | None:
    """The recorded time of the last check of a playlist: "" if none is recorded, None if its entry is no object or the time in
    it is no text, so that it is not known."""
    entry = state.get(name, {})
    if not isinstance(entry, dict):
        return None
    checked = entry.get("last_checked")
    return "" if checked is None else checked if isinstance(checked, str) else None


def read_playlists() -> list:
    """Read the configured playlists -> list[Playlist], merging last_checked/last_result from the state
    sidecar. A missing config gives []; one that is there and could not be read, or whose playlists are no list, an empty
    Rows with `unread` set. An entry that is no object or has no name is left out and counted in `unusable`. `state_unread`
    of the rows says that the sidecar could not be read, so that no last check is known. NEVER raises (degrade to an empty
    panel)."""
    try:
        with open(_config_path(), opener=regular) as f:
            data = json.load(f)
        found = data.get("playlists", [])
        if not isinstance(found, list):
            return Rows(unread=1)
        state = _read_state()
        out = Rows()
        out.state_unread = state is None
        state = state or {}
        for p in found:
            name = p.get("name") if isinstance(p, dict) else None
            name = "" if name is None else str(name).strip()
            if not name:
                out.unusable += 1
                continue
            st = state.get(name, {}) if isinstance(state.get(name), dict) else {}
            out.append(Playlist(
                name=name,
                url=str(p.get("url", "")),
                kind=str(p.get("kind", "youtube")),
                last_checked=_last_checked(state, name),
                last_result=str(st.get("last_result", "")),
            ))
        return out
    except (FileNotFoundError, NotADirectoryError):
        return []
    except Exception:
        return Rows(unread=1)


def snapshot() -> list:
    """Convenience: the current playlist records (list[Playlist])."""
    return read_playlists()


def _stamp_checked(name: str, ts: str) -> None:
    """Record last_checked for a playlist in the state sidecar. Best-effort; never raises. A sidecar that could not be read
    stays as it is: written anew, it would hold this one playlist and nothing of the others."""
    try:
        sp = _state_path()
        st = _read_state()
        if st is None:
            return
        entry = st.get(name) if isinstance(st.get(name), dict) else {}
        entry["last_checked"] = ts
        st[name] = entry
        text = json.dumps(st)   # before the file is opened, which empties it
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        with open(sp, "w") as f:
            f.write(text)
    except (OSError, RecursionError):   # what can be read may still be nested too deeply to be written
        pass


def request_check(name: str, url: str = "") -> str:
    """Owner-initiated (button): write a 'check this playlist for new videos + stage them' REQUEST intent to
    a JSON file under the request dir, and stamp last_checked. Returns the request-file path (or "" on error).
    Does NOT run the check itself — the intent surfaces to the orchestrator, who runs the check->stage flow.
    """
    try:
        rd = _request_dir()
        os.makedirs(rd, exist_ok=True)
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
        safe = "".join(c if c.isalnum() else "-" for c in name)[:40].strip("-") or "playlist"
        path = os.path.join(rd, f"{safe}_{ts.replace(':', '-')}.json")
        with open(path, "w") as f:
            json.dump({
                "playlist": name,
                "url": url,
                "requested": ts,
                "pending": True,
                "action": "check_playlist_and_stage",
            }, f)
        _stamp_checked(name, ts)
        return path
    except OSError:
        return ""


def pending_requests() -> list:
    """List pending check-requests (for a surfacing hook / the orchestrator to process). Safe default []; never raises."""
    try:
        rd = _request_dir()
        out = []
        for fn in sorted(os.listdir(rd)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(rd, fn)) as f:
                    d = json.load(f)
                if isinstance(d, dict) and d.get("pending"):
                    out.append(d)
            except (ValueError, OSError, RecursionError):   # no JSON, no text, a number too long, or nested too deeply
                continue
        return out
    except OSError:
        return []
