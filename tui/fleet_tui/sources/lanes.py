"""Union admission ledgers by box; no machine name has semantic meaning here."""
from fleet_tui.models import LaneState
from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import amount, load_json


def read_lanes(boxes):
    grouped = {}
    for box in boxes or []:
        path = getattr(box, "ledger_path", "")
        if not path:
            continue
        try:
            with open(path, encoding="utf-8", opener=regular) as f:
                raw = load_json(f.read())
            rows = raw.get("lanes", raw) if isinstance(raw, dict) else raw
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict) or not row.get("lane"):
                    continue
                lane = grouped.setdefault(str(row["lane"]), LaneState(str(row["lane"])))
                count = int(amount(row.get("admits", row.get("live"))))
                lane.live += count
                lane.admits_by_box[box.name] = count
        except Exception:
            continue
    return sorted(grouped.values(), key=lambda row: row.lane)
