"""Read a generic background-agent ledger without assuming a model-name mapping."""
import json
import math
import time
from pathlib import Path

from fleet_tui.sources.receipts import Rows, json_rows, screen_text

DEFAULT_LEDGER = Path.home() / ".fleet_tui" / "bg_agents.jsonl"


def _is_lane_ledger(data):
    """True for the JSON document sources/lanes.py reads: a box's one `ledger_path` feeds both readers."""
    try:
        doc = json.loads(data)
    except Exception:
        return False
    if isinstance(doc, dict):
        # An agent row may carry a `lanes` field of its own.
        return isinstance(doc.get("lanes"), list) and "key" not in doc and "state" not in doc
    return isinstance(doc, list) and (not doc or any(isinstance(row, dict) and row.get("lane") for row in doc))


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
        data = Path(path or DEFAULT_LEDGER).read_bytes()
    except Exception:
        return Rows()
    if _is_lane_ledger(data):
        return Rows()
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
