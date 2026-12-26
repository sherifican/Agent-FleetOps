"""Hermetic-friendly artifact-receipt reader for one or many configured boxes."""
import json
from decimal import Decimal
from pathlib import Path

from fleet_tui.models import ReceiptRow
from fleet_tui.sources.inbox import regular


class Rows(list):
    """A reader's rows: an ordinary list that also says how many rows were left out.

    `unusable` counts rows that are not blank and could not be used; `by_box` splits that count by box.
    `unread` counts files that are there and could not be read; the readers of receipts, downloads, background agents, jobs,
    boxes and playlists set it. The last three also count their entries in `unusable`. `unread_boxes` names the boxes whose
    receipts file that is.
    """

    def __init__(self, rows=(), unusable=0, by_box=None, unread=0, unread_boxes=()):
        super().__init__(rows)
        self.unusable = unusable
        self.by_box = dict(by_box or {})
        self.unread = unread
        self.unread_boxes = list(unread_boxes)


class _Written(float):
    """A JSON number with a fraction or an exponent, which also keeps the text it was written as."""

    def __new__(cls, text):
        number = super().__new__(cls, text)
        number.text = text
        return number


class _Time(str):
    """A recorded time as it is shown; `order` is the text it is sorted by."""

    def __new__(cls, text, order=""):   # a copy calls it with the text alone
        time = super().__new__(cls, text)
        time.order = order
        return time


def screen_text(value):
    """`value` as text that can be encoded: an escaped lone surrogate, legal in JSON, becomes "?".

    Two different values can look the same afterwards, so compare the values and not this text.
    """
    return str(value).encode("utf-8", "replace").decode("utf-8")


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
            # strict=False: raw control characters inside a string
            row = json.loads(text, strict=False, parse_float=_Written)
        except Exception:
            row = None
        yield row if isinstance(row, dict) else None


def _json_int(text):
    try:
        return int(text)
    except ValueError:   # over 4300 digits; Python would refuse the whole document
        return float(text)


def load_json(text):
    """json.loads() for a file that holds one document: a number too long for Python costs itself, not the file."""
    return json.loads(text, parse_int=_json_int)


def amount(value):
    """A recorded number; 0, which every reader takes as "none recorded", if it cannot be an amount.

    That is a boolean, NaN, infinity, a negative number, a text that is no number, or 10**19 and more, as in _size.
    A whole number written in digits, also as text, stays an int. "3.0" and "3e2" are floats, exact only up to 2**53.
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError:   # such as "0.5"
            pass
    try:
        number = value if isinstance(value, int) else float(value)
    except (TypeError, ValueError):
        return 0
    return number if 0 < number < 10 ** 19 else 0


def _first(raw, *keys):
    """The value of the first key that has one; a missing, null or "" key passes to the next."""
    return next((raw[key] for key in keys if raw.get(key) not in (None, "")), None)


def _whole(value):
    """A JSON number as an int. Raises unless the number, as it was written, is a whole one."""
    if isinstance(value, _Written):
        # The float is rounded: 1e-400 is 0.0 and 1.00000000000000000001 is 1.0.
        exact = Decimal(value.text)
        if not exact:
            return 0
        if exact.adjusted() > 18 or exact != exact.to_integral_value():   # 1e+999999999 would fill the memory
            raise ValueError("not a whole number")
        return int(exact)
    # bool is an int in Python, but false/true are neither an exit code nor a size.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("not a whole number")
    return value


def _exit_code(raw):
    """The recorded exit code as text, "" if none was recorded. Raises on a value that cannot be one."""
    rc = _first(raw, "rc", "exit_status")
    if rc is None:
        return ""
    return screen_text(rc if isinstance(rc, str) else _whole(rc))


def _size(raw):
    """The recorded size, 0 if none was recorded. Raises on a value that cannot be one."""
    size = _first(raw, "bytes", "size")
    if size is None:
        return 0
    size = int(size) if isinstance(size, str) else _whole(size)
    if not 0 <= size < 10 ** 19:   # the limit of _whole; the grid can neither divide nor fit a number of any length
        raise ValueError("not a size")
    return size


def _recorded(raw):
    """The recorded time. 0 is a time; false and an empty list or object are not.

    A number is shown as it was written. It is not sorted by that text: "1e9" would come above "1700000000".
    """
    ts = _first(raw, "ts", "timestamp")
    is_number = isinstance(ts, (int, float)) and not isinstance(ts, bool)
    order = screen_text(ts) if ts or is_number else ""
    return _Time(ts.text if isinstance(ts, _Written) else order, order)


def _status(rc, size):
    if str(rc) not in {"", "0"}:
        return "failed"
    if str(rc) == "0" and size == 0:
        return "empty"
    return "ok" if str(rc) == "0" else "unknown"


def read_receipts(path, box="local", limit=8):
    """Read JSONL receipts newest-first; bad rows are skipped and counted.
    No rows for a missing file; `unread` set for one that is there and could not be read.

    The keys are documented in tui/README.md under "Receipt fields".
    """
    try:
        rows, unusable = [], 0
        with open(path, "rb", opener=regular) as f:
            data = f.read()
        for raw in json_rows(data):
            try:
                # The dispatch wrapper records an absolute path; the grid has room for the file name.
                name = raw.get("name") or Path(str(raw.get("artifact_path") or "")).name
                if not name:
                    raise ValueError("no artifact name")
                size, rc = _size(raw), _exit_code(raw)
                # `box` picks the column, so it stays as recorded; the grid makes it safe where it is printed.
                rows.append(ReceiptRow(screen_text(name), box=str(raw.get("box") or box),
                                       model=screen_text(raw.get("model") or ""), rc=rc, bytes=size,
                                       ts=_recorded(raw), status=_status(rc, size)))
            except Exception:
                unusable += 1
        return Rows(sorted(rows, key=lambda row: row.ts.order, reverse=True)[:limit], unusable, {box: unusable})
    except (FileNotFoundError, NotADirectoryError):
        return Rows()
    except Exception:
        return Rows(unread=1)


def from_boxes(boxes, limit=8):
    rows, by_box = [], {}
    unread = []
    files = 0
    for box in boxes or []:
        if getattr(box, "receipts_path", ""):
            found = read_receipts(box.receipts_path, box.name, limit)
            rows.extend(found)
            by_box[box.name] = by_box.get(box.name, 0) + found.unusable
            files += found.unread
            if found.unread != 0 and box.name not in unread:
                unread.append(box.name)
    return Rows(sorted(rows, key=lambda row: row.ts.order, reverse=True)[:limit], sum(by_box.values()), by_box, unread=files, unread_boxes=unread)
