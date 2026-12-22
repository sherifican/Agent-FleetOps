"""Hermetic-friendly artifact-receipt reader for one or many configured boxes."""
import json
from pathlib import Path

from fleet_tui.models import ReceiptRow


class Rows(list):
    """A reader's rows: an ordinary list that also says how many rows were left out.

    `unusable` counts rows that are not blank and could not be used; `by_box` splits that count by box.
    """

    def __init__(self, rows=(), unusable=0, by_box=None):
        super().__init__(rows)
        self.unusable = unusable
        self.by_box = dict(by_box or {})


def json_rows(data):
    """Yield one value per row of JSONL bytes: the object, or None if the row is not a readable object.

    A row ends at "\n" only, because a JSON writer may leave the other characters str.splitlines()
    breaks on (U+2028, U+0085, ...) unescaped inside a string. Each row is decoded on its own, so one bad
    byte costs that row and no other. Blank rows are skipped.
    """
    for line in data.split(b"\n"):
        try:
            text = line.decode("utf-8")
            if not text.strip():
                continue
            row = json.loads(text, strict=False)   # strict=False: raw control characters inside a string
            if "\\ud" in text.lower():
                # An escaped lone surrogate is legal JSON but cannot be encoded for the screen: show "?".
                row = json.loads(json.dumps(row, ensure_ascii=False).encode("utf-8", "replace"))
        except Exception:
            row = None
        yield row if isinstance(row, dict) else None


def _first(raw, *keys):
    """The value of the first key that has one; a missing, null or "" key passes to the next."""
    return next((raw[key] for key in keys if raw.get(key) not in (None, "")), None)


def _exit_code(raw):
    """The recorded exit code as text, "" if none was recorded. Raises on a value that cannot be one."""
    rc = _first(raw, "rc", "exit_status")
    if rc is None:
        return ""
    if isinstance(rc, float) and rc.is_integer():
        rc = int(rc)
    # bool is an int in Python, but false/true do not say how a process ended.
    if isinstance(rc, bool) or not isinstance(rc, (int, str)):
        raise ValueError("not an exit code")
    return str(rc)


def _status(rc, size):
    if str(rc) not in {"", "0"}:
        return "failed"
    if str(rc) == "0" and size == 0:
        return "empty"
    return "ok" if str(rc) == "0" else "unknown"


def read_receipts(path, box="local", limit=8):
    """Read JSONL receipts newest-first; bad rows are skipped and counted, unavailable paths are empty.

    The keys are documented in tui/README.md under "Receipt fields".
    """
    try:
        rows, unusable = [], 0
        for raw in json_rows(Path(path).read_bytes()):
            try:
                # The dispatch wrapper records an absolute path; the grid has room for the file name.
                name = raw.get("name") or Path(str(raw.get("artifact_path") or "")).name
                if not name:
                    raise ValueError("no artifact name")
                size = int(raw.get("bytes", raw.get("size", 0)) or 0)
                rc = _exit_code(raw)
                rows.append(ReceiptRow(str(name), box=str(raw.get("box") or box),
                                       model=str(raw.get("model") or ""), rc=rc, bytes=max(0, size),
                                       ts=str(_first(raw, "ts", "timestamp") or ""),
                                       status=_status(rc, max(0, size))))
            except Exception:
                unusable += 1
        return Rows(sorted(rows, key=lambda row: row.ts, reverse=True)[:limit], unusable, {box: unusable})
    except Exception:
        return Rows()


def from_boxes(boxes, limit=8):
    rows, by_box = [], {}
    for box in boxes or []:
        if getattr(box, "receipts_path", ""):
            found = read_receipts(box.receipts_path, box.name, limit)
            rows.extend(found)
            by_box[box.name] = by_box.get(box.name, 0) + found.unusable
    return Rows(sorted(rows, key=lambda row: row.ts, reverse=True)[:limit], sum(by_box.values()), by_box)
