"""
Pure headless reader for the peer orchestrator->Fleet passback files.
"""
from fleet_tui.paths import resolve
from fleet_tui.sources.inbox import regular
import glob
import hashlib
import json
import os
import time

DOCS_GLOB = resolve("passback_docs_glob")
PC_GLOB   = resolve("comms_inbound_glob")
SEEN_FILE = os.path.expanduser("~/.fleet_tui/passback_seen.json")


def _load_seen():
    """Load seen state from JSON file. Return empty dict on any error."""
    try:
        with open(SEEN_FILE, "r", opener=regular) as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}   # a valid non-dict JSON must not break seen.get()
    except Exception:
        return {}


def _save_seen(d):
    """Save seen state to JSON file. Swallow all errors."""
    try:
        os.makedirs(os.path.dirname(SEEN_FILE), exist_ok=True)
        with open(SEEN_FILE, "w") as f:
            json.dump(d, f)
    except Exception:
        pass


_digests = {}   # path -> (what fstat() said of the file, the sha256 of its content); list_passback() forgets files that are gone


def _content(path):
    """The sha256 of the file's content, or None if it cannot be read. It is computed again only if the file is another one or
    was written since; ctime_ns is what a write changes even when the old mtime is put back."""
    try:
        with open(path, "rb", opener=regular) as f:
            st = os.fstat(f.fileno())      # before the read: a write during it counts as a change next time
            state = st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
            known = _digests.get(path)
            if known is None or known[0] != state:
                known = _digests[path] = state, hashlib.file_digest(f, "sha256").hexdigest()
            return known[1]
    except Exception:
        return None


def _key(path, mtime):
    """What the seen file has for a file as it is now: the sha256 of its content, or the text `unread:<time>`
    if it cannot be read."""
    return _content(path) or f"unread:{mtime}"


def _is_new(was, key, mtime):
    """Whether a file with this key differs from its entry `was` in the seen file. Earlier versions wrote a time there."""
    if was is None:
        return True
    return key != was if isinstance(was, str) else mtime > was


def _title(path):
    """Extract title from Markdown file. Return first heading or first line."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore", opener=regular) as f:
            # Read at most 4KB
            content = f.read(4096)
        
        # Find first Markdown heading
        for line in content.splitlines():
            if line.startswith("# "):
                return line[2:].strip()
            elif line.strip():
                return line.strip()
        
        # Fallback to basename without extension
        return os.path.splitext(os.path.basename(path))[0]
    except Exception:
        return os.path.splitext(os.path.basename(path))[0]


def _age(mtime, now=None):
    """Humanized age string."""
    if now is None:
        now = time.time()
    
    delta = now - mtime
    if delta < 60:
        return "just now"
    elif delta < 3600:
        return f"{int(delta // 60)}m ago"
    elif delta < 86400:
        return f"{int(delta // 3600)}h ago"
    else:
        return f"{int(delta // 86400)}d ago"


def list_passback():
    """List passback files newest-first with metadata."""
    if DOCS_GLOB is None and PC_GLOB is None:
        return []
    try:
        # Collect all matching files
        docs_files = glob.glob(DOCS_GLOB) if DOCS_GLOB is not None else []
        pc_files = glob.glob(PC_GLOB) if PC_GLOB is not None else []
        
        # Deduplicate by absolute path
        all_paths = set(docs_files + pc_files)
        
        # Get stats for each file
        items = []
        seen = _load_seen()
        
        for path in all_paths:
            try:
                mtime = os.stat(path).st_mtime
                key = _key(path, mtime)
                
                item = {
                    "path": path,
                    "name": os.path.basename(path),
                    "title": _title(path),
                    "mtime": mtime,
                    "age": _age(mtime),
                    "key": key,
                    "new": _is_new(seen.get(path), key, mtime)
                }
                items.append(item)
            except Exception:
                # Skip files that error on stat
                continue
        
        for gone in set(list(_digests)) - {item["path"] for item in items}:
            _digests.pop(gone, None)     # another thread may have been first

        # Sort newest first
        items.sort(key=lambda x: x["mtime"], reverse=True)
        
        return items
    except Exception:
        return []


def new_count():
    """Return number of new items."""
    try:
        return sum(1 for item in list_passback() if item.get("new"))
    except Exception:
        return 0


def mark_seen(path):
    """Mark a single file as seen."""
    try:
        seen = _load_seen()
        try:
            mtime = os.stat(path).st_mtime
        except Exception:
            # File gone, mark with current time
            mtime = time.time()
        
        seen[path] = _key(path, mtime)
        _save_seen(seen)
    except Exception:
        pass


def mark_all_seen():
    """Mark all current items as seen."""
    try:
        items = list_passback()
        seen = _load_seen()
        for item in items:
            seen[item["path"]] = item["key"]
        _save_seen(seen)
    except Exception:
        pass
