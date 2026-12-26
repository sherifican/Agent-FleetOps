"""Read acquisition rows whose box attribution comes from the ledger, never a personal path heuristic."""
from fleet_tui.models import DownloadRow
from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import Rows, json_rows, screen_text


def read_downloads(path, default_box="local", limit=8):
    """Read JSONL downloads newest-first; bad rows are skipped and counted. No rows for a missing file; `unread` set for one
    that is there and could not be read. A row whose `ts` is `true` or `false` is a bad one, as one with a text that is no
    number: neither is a time."""
    try:
        rows, unusable = [], 0
        with open(path, "rb", opener=regular) as f:
            data = f.read()
        for raw in json_rows(data):
            try:
                if not raw.get("file"):
                    raise ValueError("no file name")
                if isinstance(raw.get("ts"), bool):   # int(True) is 1
                    raise ValueError("no time")
                rows.append(DownloadRow(screen_text(raw["file"]), screen_text(raw.get("box") or default_box),
                                        screen_text(raw.get("source") or ""), screen_text(raw.get("agent") or ""),
                                        screen_text(raw.get("kind") or ""), int(raw.get("ts", 0) or 0)))
            except Exception:
                unusable += 1
        return Rows(sorted(rows, key=lambda row: row.ts, reverse=True)[:limit], unusable)
    except (FileNotFoundError, NotADirectoryError):
        return Rows()
    except Exception:
        return Rows(unread=1)


def from_boxes(boxes, limit=8):
    rows, unusable, unread = [], 0, set()
    for box in boxes or []:
        if getattr(box, "downloads_path", ""):
            found = read_downloads(box.downloads_path, box.name, limit)
            rows.extend(found)
            unusable += found.unusable
            if found.unread:
                unread.add(box.downloads_path)
    return Rows(sorted(rows, key=lambda row: row.ts, reverse=True)[:limit], unusable, unread=len(unread))
