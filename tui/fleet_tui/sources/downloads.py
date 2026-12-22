"""Read acquisition rows whose box attribution comes from the ledger, never a personal path heuristic."""
from pathlib import Path

from fleet_tui.models import DownloadRow
from fleet_tui.sources.receipts import Rows, json_rows


def read_downloads(path, default_box="local", limit=8):
    """Read JSONL downloads newest-first; bad rows are skipped and counted, unavailable paths are empty."""
    try:
        rows, unusable = [], 0
        for raw in json_rows(Path(path).read_bytes()):
            try:
                if not raw.get("file"):
                    raise ValueError("no file name")
                rows.append(DownloadRow(str(raw["file"]), str(raw.get("box") or default_box),
                                        str(raw.get("source") or ""), str(raw.get("agent") or ""),
                                        str(raw.get("kind") or ""), int(raw.get("ts", 0) or 0)))
            except Exception:
                unusable += 1
        return Rows(sorted(rows, key=lambda row: row.ts, reverse=True)[:limit], unusable)
    except Exception:
        return Rows()


def from_boxes(boxes, limit=8):
    rows, unusable = [], 0
    for box in boxes or []:
        if getattr(box, "downloads_path", ""):
            found = read_downloads(box.downloads_path, box.name, limit)
            rows.extend(found)
            unusable += found.unusable
    return Rows(sorted(rows, key=lambda row: row.ts, reverse=True)[:limit], unusable)
