"""Per-box serving throughput records. Identical model names are never merged across boxes."""
from fleet_tui.models import ThroughputRow
from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import amount, load_json


def read_throughput(boxes):
    out = {}
    for box in boxes or []:
        rows = {}
        try:
            path = getattr(box, "throughput_path", "")
            raw = {}
            if path:
                with open(path, encoding="utf-8", opener=regular) as f:
                    raw = load_json(f.read())
            if not isinstance(raw, dict):
                raw = {}
            for name, value in raw.items():
                record = value if isinstance(value, dict) else {}
                rate = float(amount(record.get("tok_s")))
                if rate > 0:
                    rows[str(name)] = ThroughputRow(str(name), rate, box.name, str(record.get("ts") or ""))
        except Exception:
            rows = {}
        out[getattr(box, "name", "local")] = rows
    return out
