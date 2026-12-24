"""Configuration-only inventory of the fleet's boxes.

The source is deliberately file-only: a remote box is represented by paths that an owner has
mounted or relayed locally.  The monitor never opens a network connection merely to discover a box.
"""
from __future__ import annotations

import os
from pathlib import Path

from fleet_tui.models import DeviceLabel, FleetBox, ModelState
from fleet_tui.sources.inbox import regular
from fleet_tui.sources.receipts import Rows, amount, load_json

CONFIG_PATH = Path.home() / ".fleet_tui" / "boxes.json"
UNREAD = "boxes.json could not be read"   # what the views of the command line say if `unread` of read_boxes() is set


def _label(raw):
    if not isinstance(raw, dict):
        return DeviceLabel()
    return DeviceLabel(str(raw.get("badge", "") or "")[:8],
                       str(raw.get("color", "") or "")[:32], float(amount(raw.get("power_cap_w"))))


def _path(raw, key):
    """A path field as text. Only `~` alone or before the first `/` is expanded, never `~name` or a variable."""
    text = str(raw.get(key, "") or "")
    return os.path.expanduser(text) if text == "~" or text.startswith("~/") else text


def _box(raw):
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name", "") or "").strip()
    kind = str(raw.get("kind", "") or "").strip().lower()
    if not name or kind not in {"local", "remote"}:
        return None
    labels = raw.get("device_labels", {})
    labels = {str(key): _label(value) for key, value in labels.items()} if isinstance(labels, dict) else {}
    return FleetBox(name=name, kind=kind,
                    receipts_path=_path(raw, "receipts_path"),
                    models_path=_path(raw, "models_path"),
                    health_path=_path(raw, "health_path"),
                    ledger_path=_path(raw, "ledger_path"),
                    downloads_path=_path(raw, "downloads_path"),
                    throughput_path=_path(raw, "throughput_path"),
                    device_labels=labels)


def read_boxes(path=None):
    """Return configured boxes, or a useful zero-config single local box. Never raises. `unusable` of the rows counts the
    entries that are no box: no object, or one without a name or one of the two kinds.

    A file that is there and could not be read, or whose boxes are no list, gives that local box too, with `unread` set: the
    models of this machine are asked for here and do not come from the file. What else the file names is not known then.
    """
    try:
        with open(path or CONFIG_PATH, encoding="utf-8", opener=regular) as f:
            raw = load_json(f.read())
        rows = raw.get("boxes", []) if isinstance(raw, dict) else raw
        if isinstance(rows, list):
            out = [_box(row) for row in rows]
            out = [row for row in out if row is not None]
            return Rows(out or [FleetBox()], unusable=len(rows) - len(out))
    except (FileNotFoundError, NotADirectoryError):
        return [FleetBox()]
    except Exception:
        pass
    return Rows([FleetBox()], unread=1)


def read_models(box, local_models=()):
    """Read a box's relayed model state, with local process-derived rows supplied by the caller.

    A relay is JSON data only.  Invalid rows are ignored so a partial remote file cannot take down
    the local monitor.  Sidecar state is kept as data rather than inferred from a service name.
    """
    if getattr(box, "kind", "local") == "local" and not getattr(box, "models_path", ""):
        return list(local_models or [])
    try:
        with open(box.models_path, encoding="utf-8", opener=regular) as f:
            raw = load_json(f.read())
        rows = raw.get("models", raw) if isinstance(raw, dict) else raw
        out = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not row.get("name"):
                continue
            state = str(row.get("state", "") or "").lower()
            if state not in {"", "busy", "idle", "asleep", "down"}:
                state = ""
            busy = row.get("busy", state == "busy")
            if busy is None and state:   # a usable state counts first; without one a null stays: not known
                busy = state == "busy"
            out.append(ModelState(name=str(row["name"]), loaded=bool(row.get("loaded", state in {"busy", "idle"})),
                                  gb=float(amount(row.get("gb"))), busy=None if busy is None else bool(busy),
                                  device=str(row.get("device", "") or ""), port=int(amount(row.get("port"))),
                                  state=state, wake_on_use=bool(row.get("wake_on_use", False))))
        return out
    except Exception:
        return []
