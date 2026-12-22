"""Owner 'hand off' control — route a pending alert to whoever's responsible for it.

The TUI can't ACTION an alert itself (monitor, not orchestrator), so hand-off writes the alert to
the orchestrator action queue (the configured action queue, JSON-lines). The curation_reminder hook
surfaces that queue on the next orchestrator turn, so the orchestrator picks it up and either actions it or routes
it to the responsible agent/script. Owner-initiated only (a button press), never the refresh loop.
"""
from fleet_tui.paths import resolve
import json
import os
import shutil
import time
import uuid

ACTION_QUEUE = resolve("curation_dir", ".action_requests")
BLANK = " \t\r\n"   # JSON's whitespace; a line of nothing else is no line


def request_action(source: str, title: str, detail: str = "") -> bool:
    """Queue a pending alert for the orchestrator to action/route. Appends one JSON line; returns True on success.
    Deduped by (source,title): re-handing-off the same alert won't pile up duplicates.

    A line that is no JSON object stays where it is, byte for byte; a last line without a line feed gets one. The queue is written to a new file beside it,
    which then takes its place, so an interrupted write leaves the old queue."""
    if ACTION_QUEUE is None:
        return False
    try:
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M"), "source": str(source),
               "title": str(title)[:200], "detail": str(detail or "")[:500], "status": "requested"}
        queue = os.path.realpath(ACTION_QUEUE)   # a link stays a link
        as_bytes = {"encoding": "utf-8", "errors": "surrogateescape", "newline": "\n"}   # any byte comes back unchanged
        existing = []
        if os.path.exists(queue):
            with open(queue, "r+", **as_bytes) as f:   # "+": a queue that may not be written is refused
                for ln in f:
                    if not ln.strip(BLANK):
                        continue
                    try:
                        ln.encode()   # raises on a byte that is no text
                        e = json.loads(ln)
                        # drop any prior open request for the same (source,title) — this one supersedes it
                        if e.get("source") == rec["source"] and e.get("title") == rec["title"]:
                            continue
                        existing.append(json.dumps(e) + "\n")
                    except Exception:   # not ours to understand
                        existing.append(ln if ln.endswith("\n") else ln + "\n")
        existing.append(json.dumps(rec) + "\n")
        os.makedirs(os.path.dirname(queue), exist_ok=True)
        there = os.path.exists(queue)
        mode = os.stat(queue).st_mode & 0o777 if there else 0o666
        # its own for each call, as two may overlap; never open to more users than the queue is
        new = os.path.join(os.path.dirname(queue), f"action-queue-{uuid.uuid4().hex}.tmp")
        f = open(new, "x", opener=lambda name, flags: os.open(name, flags, mode), **as_bytes)
        try:   # from here on the file is this call's to remove
            with f:
                if there:
                    shutil.copymode(queue, new)   # what the umask took away
                f.writelines(existing)
                f.flush()
                os.fsync(f.fileno())
            os.replace(new, queue)
        except BaseException:
            if os.path.exists(new):
                os.remove(new)
            raise
        return True
    except Exception:
        return False


def pending_count() -> int:
    """How many alerts are currently handed-off / awaiting the orchestrator action. 0 on any error."""
    if ACTION_QUEUE is None:
        return 0
    try:
        if not os.path.exists(ACTION_QUEUE):
            return 0
        return sum(1 for ln in open(ACTION_QUEUE, encoding="utf-8", errors="replace", newline="\n") if ln.strip(BLANK))
    except Exception:
        return 0
