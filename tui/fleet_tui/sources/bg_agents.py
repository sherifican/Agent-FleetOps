"""Read a generic background-agent ledger without assuming a model-name mapping."""
import json
import math
import time
from pathlib import Path

from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import Rows, json_rows, screen_text

DEFAULT_LEDGER = Path.home() / ".fleet_tui" / "bg_agents.jsonl"


def _not_agent_rows(data):
    """The count for a file that is one JSON document and not agent rows; None for any other file.

    A box's one `ledger_path` also feeds sources/lanes.py. The lane document that module reads counts 0. Any
    other array counts as one unusable row, however many lines it takes, and its elements are not agents.
    """
    try:
        doc = json.loads(data)
    except Exception:
        return None
    if isinstance(doc, dict):
        # An agent row may carry a `lanes` field of its own.
        return 0 if isinstance(doc.get("lanes"), list) and "key" not in doc and "state" not in doc else None
    if isinstance(doc, list):
        objects = all(isinstance(row, dict) and "key" not in row and "state" not in row for row in doc)
        return 0 if objects and (not doc or any(row.get("lane") for row in doc)) else 1
    return None


def _seconds(value):
    """A recorded time as a finite number. Raises for a missing, boolean, non-numeric or non-finite one."""
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("not a time")
    return float(value)


def read_bg_agents(path=None, ttl_s=3600):
    """Return current ledger rows; the recorded model is rendered verbatim or as ``unknown``.

    A row that is not a readable object, or lacks a key, a known state or (when running) a usable time,
    is skipped and counted. Finished and expired rows were understood, so they are not counted.
    """
    running, finished, unusable = {}, set(), 0
    try:
        with open(path or DEFAULT_LEDGER, "rb", opener=regular) as f:
            data = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return Rows()
    except Exception:
        return Rows(unread=1)
    count = _not_agent_rows(data)
    if count is not None:
        return Rows((), count)
    now = time.time()   # after the read, or a row written just before it would lie in the future
    for row in json_rows(data):
        try:
            if not row.get("key"):
                raise ValueError("no key")
            if row.get("state") in {"done", "finished", "cancelled"}:
                finished.add(str(row["key"]))
            elif row.get("state") in {"running", "active"}:
                age = now - _seconds(row.get("ts"))
                if age < 0:
                    raise ValueError("recorded in the future")
                running[str(row["key"])] = (age, row)
            else:
                raise ValueError("unknown state")
        except Exception:
            unusable += 1
    out = []
    for key, (age, row) in running.items():
        if key in finished or age > ttl_s:
            continue
        out.append({"name": screen_text(row.get("model") or "unknown"), "kind": "cloud", "agent": True,
                    "activity": screen_text(row.get("label") or "")[:60], "age_s": int(age)})
    return Rows(sorted(out, key=lambda row: row["age_s"]), unusable)
