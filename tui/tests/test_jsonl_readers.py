"""The JSONL readers behind the MODELS panel: receipts, downloads and background agents.

One row costs at most itself, and a row that could not be used is counted where the data is shown.
"""
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.cells import cell_len
from rich.text import Text

from fleet_tui.models import (DeviceLabel, FleetBox, FocusState, HealthSnapshot, LaneState, ModelState, ReceiptRow,
                              ThroughputRow)
from fleet_tui.sources import bg_agents, boxes as box_config, downloads, receipts
from fleet_tui.widgets import format as fmt

try:
    from fleet_tui.app import gather_data   # taken at import: conftest replaces the module attribute
except ImportError:
    gather_data = None

# Every character str.splitlines() breaks on besides "\n".
SEPARATORS = ["\r", "\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]
SEPARATOR_IDS = [f"U+{ord(char):04X}" for char in SEPARATORS]


def _receipt(name):
    return {"name": name, "rc": "0", "bytes": 5, "ts": "2026-01-01"}


def _download(name):
    return {"file": name, "agent": "worker", "ts": 2}


def _agent(name):
    return {"key": name, "state": "running", "ts": time.time() - 5, "model": name, "label": "task"}


READERS = {
    "receipts": (receipts.read_receipts, _receipt, lambda row: row.name),
    "downloads": (downloads.read_downloads, _download, lambda row: row.file),
    "bg_agents": (bg_agents.read_bg_agents, _agent, lambda row: row["name"]),
}


@pytest.fixture(params=sorted(READERS))
def reader(request, tmp_path):
    """(read bytes -> rows, make a row, name of a row) for each of the three readers."""
    read, make, name = READERS[request.param]
    path = tmp_path / "rows.jsonl"

    def from_bytes(data):
        path.write_bytes(data)
        return read(path)
    return from_bytes, make, name


def _unusable(rows):
    """The count; 0 when the reader returned a list that carries none."""
    return getattr(rows, "unusable", 0)


def _raw(row):
    """A writer that does not escape: json.dumps(ensure_ascii=False), control characters left raw."""
    text = json.dumps(row, ensure_ascii=False)
    return re.sub(r"\\u00(0b|1c|1d|1e|85)|\\([fr])",
                  lambda m: chr(int(m[1], 16)) if m[1] else {"f": "\f", "r": "\r"}[m[2]], text).encode("utf-8")


# --- one record per "\n" ---

@pytest.mark.parametrize("char", SEPARATORS, ids=SEPARATOR_IDS)
def test_a_record_holding_a_line_separator_stays_one_record(reader, char):
    read, make, name = reader
    held = f"left{char}right"
    raw = _raw(make(held))
    assert char.encode("utf-8") in raw, "the fixture must hold the character itself, not an escape"
    rows = read(raw + b"\n" + _raw(make("plain")) + b"\n")
    assert sorted(map(name, rows)) == sorted([held, "plain"])
    assert _unusable(rows) == 0


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"], ids=["LF", "CRLF"])
def test_line_endings_and_blank_rows_are_not_counted(reader, ending):
    read, make, name = reader
    rows = read(ending.join([b"", _raw(make("one")), b"", b"  \t ", _raw(make("two"))]))
    assert sorted(map(name, rows)) == ["one", "two"]
    assert _unusable(rows) == 0


# --- a bad row costs itself, and is counted ---

@pytest.mark.parametrize("bad", [b'{"name":"\xff"}', b"\xff", b"not json", b"[1]", b"null", b"{}", b'{"cut":',
                                 b"[" * 100000],
                         ids=["bad-byte-in-row", "bad-byte", "not-json", "list", "null", "no-name", "cut", "nested"])
def test_a_bad_row_costs_only_itself_and_is_counted(reader, bad):
    read, make, name = reader
    rows = read(b"\n".join([_raw(make("one")), bad, _raw(make("two"))]) + b"\n")
    assert sorted(map(name, rows)) == ["one", "two"]
    assert _unusable(rows) == 1


def test_a_file_with_only_bad_rows_is_empty_but_counted(reader):
    read, _, _ = reader
    rows = read(b"\xff\nnot json\n")
    assert rows == [] and _unusable(rows) == 2


def test_a_bad_row_beyond_the_display_limit_is_counted(reader):
    read, make, name = reader
    good = [_raw(make(f"row{n}")) for n in range(12)]
    rows = read(b"\n".join(good + [b"nope"]))
    # Receipts and downloads show the newest 8. Background agents have no limit.
    assert len(rows) == (12 if make is _agent else 8) and _unusable(rows) == 1


def test_an_escaped_lone_surrogate_is_shown_encodable(reader):
    read, make, name = reader
    # json.dumps writes a file name that is not valid UTF-8 as a lone surrogate escape.
    rows = read(json.dumps(make("caf\udce9 \U0001f600")).encode("ascii"))
    assert [name(row) for row in rows] == ["caf? \U0001f600"]
    str(rows).encode("utf-8")


def test_a_missing_or_unreadable_file_is_an_empty_plain_result(tmp_path):
    for read, _, _ in READERS.values():
        for path in (tmp_path / "missing", tmp_path):
            rows = read(path)
            assert isinstance(rows, list) and rows == []
            assert rows.unusable == 0


def _receipt_grid(rows):
    return fmt.format_receipt_grid(rows, [FleetBox(name=rows[0].box)])


@pytest.mark.parametrize("read,row,shown,show", [
    # The recorded box stays as it is, because it picks the column. It is made safe where it is printed.
    (receipts.read_receipts, dict.fromkeys(("name", "box", "model", "rc", "ts"), "x\udc80"),
     ("name", "model", "rc", "ts"), _receipt_grid),
    (receipts.read_receipts, dict.fromkeys(("artifact_path", "exit_status", "timestamp"), "x\udc80"),
     ("name", "rc", "ts"), _receipt_grid),
    (downloads.read_downloads, dict.fromkeys(("file", "box", "source", "agent", "kind"), "x\udc80"),
     ("file", "box", "source", "agent", "kind"), fmt.format_downloads),
    (bg_agents.read_bg_agents, {**_agent("a"), "model": "x\udc80", "label": "x\udc80"}, ("name", "activity"),
     lambda rows: fmt.format_cloud_legs(rows, 0)),
], ids=["receipts", "wrapper", "downloads", "bg_agents"])
def test_every_shown_text_field_is_encodable(tmp_path, read, row, shown, show):
    path = tmp_path / "rows.jsonl"
    path.write_text(json.dumps(row), encoding="utf-8")
    rows = read(path)
    result, = rows
    result = result if isinstance(result, dict) else vars(result)
    assert {key: result[key] for key in shown} == dict.fromkeys(shown, "x?")
    printed = show(rows)
    assert "x?" in printed
    printed.encode("utf-8")


# --- receipts: exit codes ---

def _read_receipt(tmp_path, **fields):
    path = tmp_path / "receipts.jsonl"
    path.write_text(json.dumps(fields) + "\n", encoding="utf-8")
    return receipts.read_receipts(path)


@pytest.mark.parametrize("rc,size,status", [
    (0, 5, "ok"), (0, 0, "empty"), (0.0, 5, "ok"), ("0", 5, "ok"), ("0", 0, "empty"),
    (3, 5, "failed"), (-15, 5, "failed"), ("3", 5, "failed"), ("killed", 5, "failed"),
    (None, 5, "unknown"), ("", 5, "unknown")])
def test_receipt_status_follows_the_exit_code(tmp_path, rc, size, status):
    row, = _read_receipt(tmp_path, name="a", rc=rc, bytes=size)
    assert row.status == status


def test_a_receipt_without_an_exit_code_is_unknown(tmp_path):
    row, = _read_receipt(tmp_path, name="a", bytes=5)
    assert (row.status, row.rc) == ("unknown", "")


@pytest.mark.parametrize("rc", [False, True, 1.5, float("nan"), [], {}, [0]], ids=repr)
def test_a_value_that_is_not_an_exit_code_is_counted_not_shown(tmp_path, rc):
    rows = _read_receipt(tmp_path, name="a", rc=rc, bytes=5)
    assert rows == [] and _unusable(rows) == 1


def _read_raw_receipt(tmp_path, text):
    path = tmp_path / "receipts.jsonl"
    path.write_text(text, encoding="utf-8")
    return receipts.read_receipts(path)


@pytest.mark.parametrize("written", ["1e-400", "-1e-400", "1.00000000000000000000001", "0.5", "1e400", "1e+999999999"])
def test_an_exit_code_is_decided_from_the_number_as_written(tmp_path, written):
    rows = _read_raw_receipt(tmp_path, '{"name":"a","rc":%s,"bytes":5}' % written)
    assert rows == [] and _unusable(rows) == 1


@pytest.mark.parametrize("written,rc", [("0.0", "0"), ("-0.0", "0"), ("0e5", "0"), ("0e99", "0"), ("3.0", "3"), ("1e1", "10")])
def test_a_whole_exit_code_may_be_written_with_a_point_or_exponent(tmp_path, written, rc):
    row, = _read_raw_receipt(tmp_path, '{"name":"a","rc":%s,"bytes":5}' % written)
    assert (row.rc, row.status) == (rc, "ok" if rc == "0" else "failed")


# --- receipts: size and time ---

@pytest.mark.parametrize("fields,size", [
    ({"bytes": None, "size": 5}, 5), ({"bytes": "", "size": 5}, 5), ({"size": 5}, 5), ({"bytes": 0, "size": 5}, 0),
    ({"bytes": 7, "size": 5}, 7), ({"bytes": "5"}, 5), ({"bytes": 5.0}, 5), ({"bytes": None}, 0), ({}, 0)], ids=str)
def test_the_size_is_the_first_key_with_a_value(tmp_path, fields, size):
    row, = _read_receipt(tmp_path, name="a", rc=0, **fields)
    assert (row.bytes, row.status) == (size, "ok" if size else "empty")


@pytest.mark.parametrize("size", [False, True, 0.9, -1, -0.5, "-1", "0.9", "big", [], {}, float("nan")], ids=repr)
@pytest.mark.parametrize("key", ["bytes", "size"])
def test_a_value_that_is_not_a_size_is_counted_not_shown(tmp_path, key, size):
    rows = _read_receipt(tmp_path, **{"name": "a", "rc": 0, key: size})
    assert rows == [] and _unusable(rows) == 1


@pytest.mark.parametrize("ts,shown", [(0, "0"), (0.0, "0.0"), (5, "5"), (None, "later"), ("", "later")])
def test_a_time_of_zero_is_a_value(tmp_path, ts, shown):
    row, = _read_receipt(tmp_path, name="a", rc=0, ts=ts, timestamp="later")
    assert row.ts == shown


@pytest.mark.parametrize("key", ["bytes", "size"])
def test_a_size_is_decided_from_the_number_as_written(tmp_path, key):
    rows = _read_raw_receipt(tmp_path, '{"name":"a","rc":0,"%s":1e-400}' % key)
    assert rows == [] and _unusable(rows) == 1


@pytest.mark.parametrize("written", ["1e-400", "0.0", "-0.0", "1.50", "1.7e9", "1E400", "5"])
def test_a_numeric_time_is_shown_as_written(tmp_path, written):
    row, = _read_raw_receipt(tmp_path, '{"name":"a","rc":0,"bytes":5,"ts":%s}' % written)
    assert row.ts == written


def test_a_time_written_with_an_exponent_is_sorted_by_its_value(tmp_path):
    written = ["1e-400", "1800000000", "1.7e9", "1e9", "1600000000"]
    path = tmp_path / "receipts.jsonl"
    path.write_text("".join('{"name":"a","rc":0,"bytes":5,"ts":%s}\n' % ts for ts in written), encoding="utf-8")
    newest_first = ["1800000000", "1.7e9", "1600000000", "1e9", "1e-400"]
    assert [row.ts for row in receipts.read_receipts(path)] == newest_first
    assert [row.ts for row in receipts.from_boxes([FleetBox(receipts_path=str(path))])] == newest_first


# --- receipts: the keys templates/dispatch-wrapper.sh.template writes ---

WRAPPER = {"artifact_path": "/work/out/RESULT.md", "bytes": 5, "sha256": "ab", "exit_status": 0,
           "lane": "some-model some-cli high", "timestamp": "2026-02-03T04:05:06Z", "outcome": "ok"}


def test_a_dispatch_wrapper_receipt_is_read(tmp_path):
    row, = _read_receipt(tmp_path, **WRAPPER)
    assert (row.name, row.rc, row.bytes, row.ts, row.status) == \
        ("RESULT.md", "0", 5, "2026-02-03T04:05:06Z", "ok")
    # `lane` is what was asked for. The wrapper does not record which model answered.
    assert row.model == ""


@pytest.mark.parametrize("code,outcome", [(124, "timeout"), (143, "partial"), (1, "empty"), (2, "usage")])
def test_a_failed_wrapper_run_is_failed(tmp_path, code, outcome):
    row, = _read_receipt(tmp_path, **dict(WRAPPER, exit_status=code, outcome=outcome))
    assert row.status == "failed"


def test_the_short_keys_win_when_both_are_present(tmp_path):
    row, = _read_receipt(tmp_path, **WRAPPER, name="short", rc=7, ts="2026-09-09")
    assert (row.name, row.rc, row.ts, row.status) == ("short", "7", "2026-09-09", "failed")


def test_a_short_key_without_a_value_does_not_hide_the_wrapper_key(tmp_path):
    row, = _read_receipt(tmp_path, **dict(WRAPPER, exit_status=3), name="", rc=None, ts="")
    assert (row.name, row.rc, row.ts) == ("RESULT.md", "3", WRAPPER["timestamp"])


def test_a_receipt_with_no_artifact_is_counted(tmp_path):
    rows = _read_receipt(tmp_path, **dict(WRAPPER, artifact_path=None))
    assert rows == [] and _unusable(rows) == 1


def test_the_wrapper_template_still_writes_these_keys():
    template = Path(__file__).resolve().parents[2] / "templates" / "dispatch-wrapper.sh.template"
    written = re.findall(r'^    "(\w+)":', template.read_text(encoding="utf-8"), re.MULTILINE)
    assert set(written) == set(WRAPPER)


# --- background agents ---

def _read_agents(tmp_path, *rows):
    path = tmp_path / "agents.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return bg_agents.read_bg_agents(path)


@pytest.mark.parametrize("bad", [
    {"key": "b", "state": ["running"]}, {"key": "b", "state": "queued", "ts": 1}, {"key": "b"},
    {"key": "b", "state": "running"}, {"key": "b", "state": "running", "ts": "noon"},
    {"key": "b", "state": "running", "ts": float("nan")}, {"key": "b", "state": "running", "ts": 10 ** 400},
    {"key": "b", "state": "running", "ts": True}, {"key": "b", "state": "running", "ts": 9e12},
], ids=["state-list", "state-unknown", "state-missing", "ts-missing", "ts-text", "ts-nan", "ts-huge", "ts-bool",
        "ts-future"])
def test_an_agent_row_that_cannot_be_used_is_counted(tmp_path, bad):
    rows = _read_agents(tmp_path, _agent("a"), bad)
    assert [row["name"] for row in rows] == ["a"] and _unusable(rows) == 1


def test_a_bad_agent_row_does_not_replace_the_good_one(tmp_path):
    rows = _read_agents(tmp_path, _agent("a"), dict(_agent("a"), ts="noon"))
    assert [row["name"] for row in rows] == ["a"] and _unusable(rows) == 1


def test_finished_and_expired_agents_are_not_counted(tmp_path):
    rows = _read_agents(tmp_path, _agent("a"), {"key": "a", "state": "done"}, dict(_agent("b"), ts=1))
    assert rows == [] and _unusable(rows) == 0


def test_agent_keys_are_matched_as_decoded(tmp_path):
    """Two keys that only look alike once made safe for the screen are two agents."""
    rows = _read_agents(tmp_path, dict(_agent("job?"), model="helper"), {"key": "job\udc80", "state": "done"},
                        dict(_agent("x\udc80"), model="gone"), {"key": "x\udc80", "state": "done"})
    assert [row["name"] for row in rows] == ["helper"] and _unusable(rows) == 0


def test_a_row_written_just_before_the_read_is_not_in_the_future(tmp_path, monkeypatch):
    path, clock, real = tmp_path / "agents.jsonl", [1000.0], open

    def written_just_before_the_read(name, mode="r", *more, **options):
        if name == path and mode == "rb":
            path.write_text(json.dumps(dict(_agent("a"), ts=1001)), encoding="utf-8")
            clock[0] = 1002.0
        return real(name, mode, *more, **options)
    for where in ("builtins.open", "io.open"):
        monkeypatch.setattr(where, written_just_before_the_read)
    monkeypatch.setattr(bg_agents, "time", SimpleNamespace(time=lambda: clock[0]))
    rows = bg_agents.read_bg_agents(path)
    assert [(row["name"], row["age_s"]) for row in rows] == [("a", 1)] and _unusable(rows) == 0


def test_an_agent_row_with_a_lanes_field_is_an_agent_row(tmp_path):
    rows = _read_agents(tmp_path, dict(_agent("a"), lanes=[]))
    assert [row["name"] for row in rows] == ["a"] and _unusable(rows) == 0


@pytest.mark.parametrize("bad", [{"key": "a", "lanes": []}, {"state": "running", "ts": 1, "lanes": []},
                                 [{"key": "a", "state": "running", "ts": 1}]], ids=["no-state", "no-key", "list"])
def test_a_single_bad_agent_row_is_not_taken_for_a_lane_ledger(tmp_path, bad):
    rows = _read_agents(tmp_path, bad)
    assert rows == [] and _unusable(rows) == 1


@pytest.mark.parametrize("extra", [[42], [None], [{"key": "a"}], [{"state": "running"}], [_agent("a")]],
                         ids=["number", "null", "key", "state", "agent"])
@pytest.mark.parametrize("lane", [{"lane": "coder"}, None], ids=["lane", "no-lane"])
@pytest.mark.parametrize("between", [" ", "\n"], ids=["one-line", "a-line-each"])
def test_an_array_that_is_not_a_lane_ledger_is_one_bad_row(tmp_path, extra, lane, between):
    path = tmp_path / "agents.jsonl"
    elements = f",{between}".join(json.dumps(row) for row in ([lane] if lane else []) + extra)
    path.write_text(f"[{between}{elements}{between}]\n", encoding="utf-8")
    rows = bg_agents.read_bg_agents(path)
    assert rows == [] and _unusable(rows) == 1


@pytest.mark.parametrize("array", [[dict(_agent("a"), lane="coder")], [{"note": "no lane"}]], ids=["agent-with-lane", "no-lane"])
def test_an_array_of_objects_that_are_not_lanes_is_one_bad_row(tmp_path, array):
    rows = _read_agents(tmp_path, array)
    assert rows == [] and _unusable(rows) == 1


@pytest.mark.parametrize("ledger", [{"lanes": [{"lane": "coder", "admits": 2}]}, [{"lane": "coder"}],
                                    [{"lane": "coder"}, {"note": "no lane"}], []],
                         ids=["object", "list", "list-with-another-object", "empty"])
@pytest.mark.parametrize("indent", [None, 2])
def test_a_lane_ledger_is_not_an_agent_ledger(tmp_path, ledger, indent):
    """`ledger_path` also feeds the lanes reader; its JSON document must not look like bad agent rows."""
    path = tmp_path / "lanes.json"
    path.write_text(json.dumps(ledger, indent=indent), encoding="utf-8")
    rows = bg_agents.read_bg_agents(path)
    assert rows == [] and _unusable(rows) == 0


# --- the count is shown with the data ---

def _write(path, *rows):
    path.write_bytes(b"\n".join(rows) + b"\n")
    return str(path)


def test_receipt_counts_are_named_under_the_grid(tmp_path):
    """A count never shifts a column, and a box without a column still has its count shown."""
    def row(name, box):
        return json.dumps(dict(_receipt(name), box=box)).encode()
    desk = FleetBox(name="desk", receipts_path=_write(tmp_path / "one", row("left.md", "desk"), b"\xff", b"nope"))
    rack = FleetBox(name="rack", receipts_path=_write(tmp_path / "two", row("right.md", "rack")))
    # The third box has no column. Its good row names the first box.
    edge = FleetBox(name="edge[b]", receipts_path=_write(tmp_path / "three", row("third.md", "desk"), b"nope"))
    desk_note, edge_note = "desk: 2 receipt rows could not be used", r"edge\[b]: 1 receipt row could not be used"
    for shown, notes in (([desk, rack, edge], [desk_note, edge_note]), ([desk, rack], [desk_note]),
                         ([desk], [desk_note]), ([rack], [])):
        lines = fmt.format_receipt_grid(receipts.from_boxes(shown), shown).split("\n")
        grid, below = (lines[:-len(notes)], lines[-len(notes):]) if notes else (lines, [])
        assert "could not be used" not in "\n".join(grid)
        assert [note in line and "│" not in line for note, line in zip(notes, below)] == [True] * len(notes)
        if len(shown) > 1:
            assert "left.md" in grid[1] and "right.md" in grid[1]


def _columns(rows, boxes):
    """The grid as printed text: the cells left and right of the separator, and its position in every line."""
    lines = [Text.from_markup(line).plain for line in fmt.format_receipt_grid(rows, boxes).split("\n")]
    grid = [line for line in lines if "│" in line]
    return ([line.split("│")[0] for line in grid], [line.split("│")[1] for line in grid],
            {line.index("│") for line in grid})


def test_a_box_name_is_compared_as_written_and_made_safe_where_printed(tmp_path):
    """Two boxes whose names print alike stay two boxes, each with its own receipts and count."""
    def row(name, **box):
        return json.dumps({**_receipt(name), **box}).encode()
    one = FleetBox(name="edge\udc80", receipts_path=_write(tmp_path / "one", row("one.md"), b"nope"))
    two = FleetBox(name="edge?", receipts_path=_write(
        tmp_path / "two", row("two.md"), row("sent.md", box="edge\udc80"), b"nope", b"nope"))
    rows = receipts.from_boxes([one, two])
    left, right, _ = _columns(rows, [one, two])
    left, right = "\n".join(left), "\n".join(right)
    assert "one.md" in left and "sent.md" in left and "two.md" not in left
    assert "two.md" in right and "one.md" not in right and "sent.md" not in right
    text = fmt.format_receipt_grid(rows, [one, two])
    assert text.count("edge? RECEIPTS") == 2
    assert "edge?: 1 receipt row could" in text and "edge?: 2 receipt rows could" in text
    # The same name in the panel's other headings.
    text += fmt.format_box_models([one], {}) + fmt.format_lanes([LaneState("coder", 1, {one.name: 1})], [one])
    assert "edge? MODELS" in text and "edge?:1 +1E" in text
    text.encode("utf-8")


def test_the_second_box_has_its_count_shown(tmp_path):
    desk = FleetBox(name="desk", receipts_path=_write(tmp_path / "one", json.dumps(_receipt("a")).encode()))
    rack = FleetBox(name="rack", receipts_path=_write(tmp_path / "two", b"nope"))
    lines = fmt.format_receipt_grid(receipts.from_boxes([desk, rack]), [desk, rack]).split("\n")
    assert "rack: 1 receipt row could not be used" in lines[-1]
    assert sum("could not be used" in line for line in lines) == 1


@pytest.mark.parametrize("left,right", [(["a", "a-much-longer-name.md"], ["b"]), (["a"], ["b", "c", "d"]), ([], ["b"])],
                         ids=["left-longer", "right-longer", "left-empty"])
def test_the_separator_keeps_its_position(left, right):
    boxes = [FleetBox(name="desk"), FleetBox(name="rack")]
    rows = [ReceiptRow(name, box, "", "0", 5, "2026-01-01", "ok")
            for box, names in (("desk", left), ("rack", right)) for name in names]
    cells, _, positions = _columns(rows, boxes)
    assert len(cells) == 1 + max(len(left), len(right))
    # A left cell is 58 characters and a space follows it.
    assert positions == {59}


async def _painted(markup, width=300):
    """The lines a Textual Static shows for `markup`, as strips of coloured text."""
    app_module, widgets = pytest.importorskip("textual.app"), pytest.importorskip("textual.widgets")

    class Shown(app_module.App):
        def compose(self):
            yield widgets.Static(markup, id="grid")

    app = Shown()
    async with app.run_test(size=(width, 30)) as pilot:
        await pilot.pause()
        grid = app.query_one("#grid")
        return [grid.render_line(line) for line in range(grid.size.height)]


CELLS = {   # receipt name, model, time, box name -> model and name as painted, in full or up to the cut
    "plain": ("a.md", "", "2026-01-01", "desk", "a.md"),
    "plain-cut": ("n" * 80, "", "2026-01-01", "desk", "n" * 39 + "…"),
    "fits-exactly": ("n" * 40, "", "2026-01-01", "desk", "n" * 40),
    "wide": ("\u5831\u544a.md", "\u6a21\u578b", "2026-01-01", "desk", "\u6a21\u578b \u5831\u544a.md"),
    "wide-cut": ("\u5831" * 25, "", "2026-01-01", "desk", "\u5831" * 19 + " …"),
    "wide-time": ("a.md", "", "\u5e74" * 10, "desk", "a.md"),
    "combining": ("cafe\u0301.md", "", "2026-01-01", "desk", "cafe\u0301.md"),
    "tag": ("[b]x[/b].md", "[red]", "[b]", "desk", "[red] [b]x[/b].md"),
    "tag-cut": ("[b]" * 30, "", "2026-01-01", "desk", "[b]" * 13 + "…"),
    "digit-bracket": ("[1].md", "", "2026-01-01", "desk", "[1].md"),
    "capital-bracket": ("[B].md", "[Q4]", "2026-01-01", "desk", "[Q4] [B].md"),
    "open-bracket": ("a[", "m[", "[", "desk", "m[ a["),
    "not-a-style": ("[link='", "", "2026-01-01", "desk", "[link='"),
    "backslash": ("a\\", "m\\", "2026\\", "desk", "m\\ a\\"),
    "backslash-bracket": ("\\[b]", "", "2026-01-01", "desk", "\\[b]"),
    "backslash-close": ("\\[/]", "", "2026-01-01", "desk", "\\[/]"),
    "backslash-tag-text": ("\\[b]x", "", "2026-01-01", "desk", "\\[b]x"),
    "two-backslashes": ("a\\\\[b]", "", "2026-01-01", "desk", "a\\\\[b]"),
    "line-break": ("a\nb\tc", "", "2026\n01", "desk", "a b c"),
    "long-model": ("a.md", "m" * 80, "2026-01-01", "desk", "m" * 34 + "… a.md"),
    "long-both": ("n" * 80, "m" * 80, "2026-01-01", "desk", "m" * 30 + "… nnnnnnn…"),
    "ends-in-joiner": ("a\u200d", "", "2026-01-01", "desk", "a\u200d"),
    "joiners": ("\u200d\ufe0f" + "\u5831" * 60, "m\u200d", "2026\u200d", "desk\u200d", "m\u200d " + "\u5831" * 22 + " …"),
    "line-breaks-and-long-model": ("a\n\n\nb", "m" * 80, "2026-01-01", "desk", "m" * 33 + "… a   b"),
    "joiner-only": ("\u200d", "m", "2026-01-01", "desk", "m ?"),
    "selectors-only": ("\ufe0f\ufe0f", "\u200d", "2026-01-01", "desk", "?"),
    "other-selector-only": ("\ufe0e", "\ufe0e", "2026-01-01", "desk", "?"),
    "zero-width-only": ("\u200b", "\u200b", "2026-01-01", "desk", "?"),
    "zero-width-and-blank": ("\u200b \u200b", "\u200b\n\u200b", "2026-01-01", "desk", "?"),
    "joiner-inside": ("\u200b\u200da", "", "2026-01-01", "desk", "\u200b\u200da"),
    "blank-only": (" \n", "\t ", "2026-01-01", "desk", "?"),
    "no-time": ("a.md", "", "", "desk", "a.md"),
    "wide-box": ("a.md", "", "2026-01-01", "\u673a\u5668", "a.md"),
    "long-box": ("a.md", "", "2026-01-01", "d" * 80, "a.md"),
    "bracket-box": ("a.md", "", "2026-01-01", "[B] [1] [b]\\", "a.md"),
}


@pytest.mark.parametrize("cell", CELLS)
async def test_the_separator_stands_in_one_cell_on_every_painted_line(cell):
    """And each side shows the whole receipt: model, name, size and time."""
    name, model, ts, box, shown = CELLS[cell]
    boxes = [FleetBox(name=box), FleetBox(name="rack")]
    rows = [ReceiptRow(name, box, model, "0", 2048, ts, "ok"), ReceiptRow("b.md", box, "", "0", 5, "2026-01-02", "ok")]
    rows += [ReceiptRow(name, "rack", model, "0", 3 << 20, ts, "ok"), ReceiptRow("c.md", "rack", "n", "0", 9000, "2026-01-03", "ok")]
    rows += [ReceiptRow(f"r{n}.md", "rack", "", "0", 5, "2026-01-04", "ok") for n in range(2)]
    lines = [strip.text for strip in await _painted(fmt.format_receipt_grid(rows, boxes))]
    assert len(lines) == 5   # heading, two receipts on the left, two more on the right
    assert [cell_len(line.partition("│")[0]) if "│" in line else None for line in lines] == [59] * 5
    left, right = zip(*[line.split(" │ ") for line in lines])
    assert left[0].rstrip() == ("d" * 48 + "…" if cell == "long-box" else box) + " RECEIPTS"
    assert right[0].rstrip() == "rack RECEIPTS"

    def parts(line, start):
        assert line.startswith(start + "  ")   # nothing but space between the name and the size
        return line[len(start):].strip()
    when = ts.replace("\n", " ")
    assert parts(left[1], shown) == f"2.0KB {when}".rstrip() and parts(right[1], shown) == f"3.0MB {when}".rstrip()
    assert parts(left[2], "b.md") == "0.0KB 2026-01-02" and parts(right[2], "n c.md") == "8.8KB 2026-01-03"
    assert [parts(right[n + 3], f"r{n}.md") for n in range(2)] == ["0.0KB 2026-01-04"] * 2
    assert left[3].strip() == left[4].strip() == ""


async def test_the_parts_of_a_receipt_keep_their_colours():
    color = pytest.importorskip("textual.color").Color
    boxes = [FleetBox(name="desk"), FleetBox(name="rack")]
    rows = [ReceiptRow("good.md", "desk", "alpha", "0", 2048, "2026-01-01", "ok"),
            ReceiptRow("bad.md", "rack", "beta", "3", 3 << 20, "2026-01-02", "failed")]
    heading, line = await _painted(fmt.format_receipt_grid(rows, boxes))
    found = {segment.text.strip(): tuple(segment.style.color.triplet) for segment in line if segment.text.strip()}
    plain = found.pop("2026-01-01 │")
    assert plain == found.pop("2026-01-02")
    expected = {"alpha": "cyan", "good.md": "green", "2.0KB": "green", "beta": "cyan", "bad.md": "red", "3.0MB": "dodgerblue"}
    assert found == {text: color.parse(name).rgb for text, name in expected.items()}
    assert plain not in found.values()
    assert [segment.text for segment in heading if segment.style.bold] == ["desk RECEIPTS", "rack RECEIPTS"]


@pytest.mark.parametrize("name", ["plain", "[B]", "[1]", "[link='", "a[", "a\\", "\\[/]", "\\[b]x", "a\\\\[b]", "[b]x[/b]"])
def test_a_name_is_not_markup_in_the_rest_of_the_panel(name):
    """Read as Textual reads it. `escape()` is for Rich and leaves some of these as tags."""
    def shown(markup):
        return [line.rstrip() for line in content.Content.from_markup(markup).plain.split("\n")]
    content = pytest.importorskip("textual.content")
    assert shown(fmt.format_unusable(1, "receipt ", name)) == [f"⚠ {name}: 1 receipt row could not be used"]
    assert shown(fmt.format_box_models([FleetBox(name=name)], {})) == [f"{name} MODELS", "n/a"]
    row = SimpleNamespace(file=name, agent=name, box=name)
    assert shown(fmt.format_downloads([row, row])) == [f"{name} {name} {name}"] * 2


def test_an_ordinary_download_row_is_three_coloured_names_and_nothing_else():
    row = SimpleNamespace(file="model.gguf", agent="curl", box="desk")
    assert fmt.format_downloads([row]) == "[gray]model.gguf[/] [cyan]curl[/] [gold]desk[/]"


def test_a_line_break_in_a_lane_or_download_name_does_not_start_a_new_row():
    name = "a\nb\r\u2028c"
    row = SimpleNamespace(file=name, agent=name, box=name)
    assert fmt.format_downloads([row]) == "[gray]a b  c[/] [cyan]a b  c[/] [gold]a b  c[/]"
    lines = fmt.format_lanes([LaneState(name, 1, {"desk": 1})], [FleetBox(name="desk")]).split("\n")
    assert len(lines) == 2 and lines[1].startswith("a b  c 1  desk:1"), lines


def test_a_line_break_in_a_model_name_does_not_start_a_new_row():
    assert "\n" not in fmt._model_cell("a\nb\x1b[31m:7b")
    assert fmt._model_cell("a\nb:7b") == fmt._model_cell("a b:7b")


async def _painted_text(markup):
    return [strip.text.rstrip() for strip in await _painted(markup)]


# Written name -> as a model is shown: the part up to the last "/" is dropped as a registry path.
MARKUP_NAMES = {"[link='": "[link='", "[B]": "[B]", "\\[/]": "]", "a\\": "a\\", "\\[b]x": "\\[b]x"}


@pytest.mark.parametrize("name", MARKUP_NAMES)
async def test_a_name_in_the_lanes_line_is_not_markup(name):
    boxes = [FleetBox(name=name), FleetBox(name="rack")]
    lanes = [LaneState("coder", 3, {name: 1, "rack": 2}), LaneState(name, 0, {})]
    first = name[0].upper()
    assert await _painted_text(fmt.format_lanes(lanes, boxes)) == [
        "LANES", f"coder 3  {name}:1 +1{first}  rack:2 +2R", f"{name} 0  {name}:0  rack:0"]


@pytest.mark.parametrize("name,shown", MARKUP_NAMES.items())
async def test_a_model_name_is_not_markup(name, shown):
    rows = [ModelState(name, loaded=True, gb=5, busy=True), ModelState(name, loaded=True, gb=6, idle_in="4m")]
    box = FleetBox(name="desk", device_labels={"gpu": DeviceLabel("D", "purple")})
    down = ModelState(name, device="gpu", port=8123, state="down")
    assert await _painted_text(fmt.format_box_models([box], {"desk": [rows[1], down]})) == [
        "desk MODELS", f"◍ {shown} idle", f"× {shown} D :8123 down"]
    assert (await _painted_text(fmt.format_models(rows)))[1] == f"● {shown} 5GB".ljust(30) + f"◍ {shown} 6GB (4m)".ljust(30) + "—"
    # A cell too long for its column is cut to 30, here after the name and at its last character.
    for long, cut in ((name + "n" * 40, (shown + "n" * 40)[:28]), ("n" * 27 + name[-1] + "n", "n" * 27 + name[-1])):
        both = [ModelState(long, loaded=True, gb=5, busy=busy) for busy in (True, False)]
        assert (await _painted_text(fmt.format_models(both)))[1] == f"● {cut}◍ {cut}—"


async def test_the_model_and_lane_rows_keep_their_text_and_colours():
    parse = pytest.importorskip("textual.color").Color.parse
    box = FleetBox(name="desk", device_labels={"gpu": DeviceLabel("D", "purple")})
    row = ModelState("qwen-x", loaded=True, gb=5, busy=True, device="gpu", port=8123, state="busy", wake_on_use=True)
    models = [row, ModelState("gemma-y", loaded=True, gb=6, idle_in="4m"), ModelState("on-disk")]
    markup = "\n".join((fmt.format_models(models),
                        fmt.format_box_models([box], {"desk": [row]}, {"desk": {"qwen-x": ThroughputRow("qwen-x", 22.5, "desk")}}),
                        fmt.format_lanes([LaneState("coder", 2, {"desk": 2})], [box])))
    strips = await _painted(markup)
    assert [strip.text.rstrip() for strip in strips] == [
        "▶ IN-FLIGHT (1)".ljust(30) + "◍ LOADED (1)".ljust(30) + "○ IDLE (1)",
        "● qwen-x 5GB".ljust(30) + "◍ gemma-y 6GB (4m)".ljust(30) + "○ 1 on disk",
        "desk MODELS", "▶ qwen-x D :8123 busy 22.5 tok/s wake on use", "LANES", "coder 2  desk:2 +2D"]
    plain = strips[0]._segments[-1].style.color.triplet

    def coloured(strip):
        return {segment.text.strip(): tuple(segment.style.color.triplet) for segment in strip
                if segment.text.strip() and segment.style.color.triplet != plain and not segment.style.dim}
    assert coloured(strips[1]) == {"qwen-x": parse("cyan").rgb, "gemma-y": parse("green").rgb}
    found = coloured(strips[3])
    assert {text: found[text] for text in ("▶", "qwen-x", "D")} == {
        "▶": parse("yellow").rgb, "qwen-x": parse("cyan").rgb, "D": parse("purple").rgb}
    assert coloured(strips[5]) == {}


# Written value -> as shown on its one line.
MARKUP_VALUES = {"[link='": "[link='", "[B]": "[B]", "\\[/]": "\\[/]", "a\\": "a\\", "\\[b]x": "\\[b]x", "a\n\x1bb": "a  b"}


def _badge_row(tmp_path, **label):
    """The markup of one model row whose device label was read from boxes.json."""
    path = tmp_path / "boxes.json"
    path.write_text(json.dumps([{"name": "desk", "kind": "local", "device_labels": {"gpu": label}}]), encoding="utf-8")
    row = ModelState("m", loaded=True, device="gpu")
    return fmt.format_box_models(box_config.read_boxes(path), {"desk": [row]}).split("\n", 1)[1]


@pytest.mark.parametrize("color", ["cyan", "nosuch", "red]"])
@pytest.mark.parametrize("badge,shown", [*MARKUP_VALUES.items(), ("1234567[b]", "1234567[")])
async def test_a_device_badge_is_not_markup(tmp_path, badge, shown, color):
    assert await _painted_text(_badge_row(tmp_path, badge=badge, color=color)) == [f"◍ m {shown} idle"]


@pytest.mark.parametrize("color", ["nosuch", "bold nosuch", "red]", "red]x[b", "red][green", "red][/][green", "[/", "[link='",
                                   "red\\", "\x1b", "", "  ", None, 5, True, 1.5, ["red"], {"red": 1}], ids=repr)
async def test_a_badge_without_a_usable_colour_is_printed_plain(tmp_path, color):
    row, after = await _painted(_badge_row(tmp_path, badge="D", color=color) + "\nafter")
    assert row.text.rstrip() == "◍ m D idle"
    styles = {segment.text.strip(): segment.style for segment in (*row, *after) if segment.text.strip()}
    badge, plain = next(style for text, style in styles.items() if text == "D"), styles["after"]
    assert (badge.color, badge.bgcolor, bool(badge.bold)) == (plain.color, plain.bgcolor, False)


@pytest.mark.parametrize("color,painted,bold", [
    ("purple", "purple", False), ("#f00", "red", False), ("rgb(1,2,3)", "rgb(1,2,3)", False), (" red ", "red", False),
    ("bold red", "red", True), ("red on blue", "red", False), ("$primary", "#0178d4", False), ("red\x07", "red", False)])
async def test_a_colour_or_style_that_textual_knows_stays_the_tag(tmp_path, color, painted, bold):
    parse = pytest.importorskip("textual.color").Color.parse
    markup = _badge_row(tmp_path, badge="D", color=color)
    assert f" [{color}]D[/] [dim]idle[/]" in markup
    row, = await _painted(markup)
    badge, = [segment.style for segment in row if segment.text.strip() == "D"]
    assert (tuple(badge.color.triplet), bool(badge.bold)) == (parse(painted).rgb, bold)


@pytest.mark.parametrize("value,shown", MARKUP_VALUES.items())
async def test_a_cloud_leg_is_not_markup(value, shown):
    started = time.time() - 2 * 3600 - 60
    legs = [{"name": value}, {"name": value, "activity": "work"}, {"name": value, "started": started}, {"name": "codex", "activity": value},
            {"name": value, "activity": value, "started": started}, {"name": "codex", "activity": "n" * 59 + value, "started": started}]
    lines = ["☁ CLOUD", f"☁ {shown}", f"☁ {shown} · work", f"☁ {shown} · 2h", f"☁ codex · {shown}", f"☁ {shown} · {shown} · 2h",
             "☁ codex · " + "n" * 59 + shown[0] + " · 2h"]   # an activity is cut to 60 characters
    assert await _painted_text(fmt.format_cloud_legs(legs)) == lines
    assert [line[1:] for line in (await _painted_text(fmt.format_cloud_legs(legs, 3)))[1:]] == [line[1:] for line in lines[1:]]


@pytest.mark.parametrize("value,shown", MARKUP_VALUES.items())
async def test_a_background_agent_from_the_ledger_is_not_markup(tmp_path, value, shown):
    path = tmp_path / "agents.jsonl"
    path.write_text(json.dumps(dict(_agent("a"), model=value, label=value)) + "\n", encoding="utf-8")
    assert await _painted_text(fmt.format_cloud_legs(bg_agents.read_bg_agents(path))) == ["☁ CLOUD", f"☁ {shown} · {shown}"]


def test_ordinary_cloud_rows_keep_their_markup():
    legs = [{"name": "codex", "activity": "fleet dispatch", "started": time.time() - 2 * 3600 - 60}, {"name": "grok", "activity": "b"}, {"name": "kimi"}]
    assert fmt.format_cloud_legs(legs).split("\n") == [
        "[b]☁ CLOUD[/b]", "[cyan]☁[/] [cyan]codex[/] · fleet dispatch · [dim]2h[/]", "[cyan]☁[/] [cyan]grok[/] · b", "[cyan]☁[/] [cyan]kimi[/]"]


def test_a_long_right_heading_is_cut_and_the_heading_of_a_single_box_is_not():
    long = FleetBox(name="d" * 80)
    assert ("d" * 48 + "… RECEIPTS") in fmt.format_receipt_grid([], [FleetBox(name="desk"), long])
    assert ("d" * 80 + " RECEIPTS") in fmt.format_receipt_grid([], [long])


def test_a_box_without_receipts_shows_na_under_its_heading(tmp_path):
    desk, rack = FleetBox(name="desk"), FleetBox(name="rack")
    row = ReceiptRow("a.md", "desk", "", "0", 5, "2026-01-01", "ok")

    def shown(rows, boxes):
        return [Text.from_markup(line).plain.split() for line in fmt.format_receipt_grid(rows, boxes).split("\n")]
    assert shown([], [desk]) == [["desk", "RECEIPTS"], ["n/a"]]
    receipt = ["a.md", "0.0KB", "2026-01-01"]
    heads = ["desk", "RECEIPTS", "│", "rack", "RECEIPTS"]
    assert shown([row], [desk, rack]) == [heads, [*receipt, "│", "n/a"]]
    assert shown([], [desk, rack]) == [heads, ["n/a", "│", "n/a"]]
    # Control: a box with receipts never shows it.
    assert shown([row], [desk]) == [["desk", "RECEIPTS"], receipt]


@pytest.mark.parametrize("key", ["bytes", "size"])
@pytest.mark.parametrize("size", ["9" * 400, '"' + "9" * 400 + '"', "1" + "0" * 19], ids=["number", "text", "20-digits"])
def test_a_size_too_long_to_show_costs_its_own_row(tmp_path, key, size):
    bad = f'{{"name":"bad.md","rc":0,"{key}":{size}}}'.encode()
    path = _write(tmp_path / "one", bad, json.dumps(_receipt("good.md")).encode())
    desk = FleetBox(name="desk", receipts_path=path)
    rows = receipts.from_boxes([desk])
    assert [row.name for row in rows] == ["good.md"] and rows.by_box == {"desk": 1}
    text = fmt.format_receipt_grid(rows, [desk])
    assert "good.md" in text and "desk: 1 receipt row could not be used" in text


def test_the_longest_size_and_a_long_exit_code_and_time_are_used(tmp_path):
    """Neither an exit code nor a time is divided, so 400 digits of them are shown like any other."""
    path = _write(tmp_path / "one", b'{"name":"size","rc":0,"bytes":' + b"9" * 19 + b"}",
                  b'{"name":"rc","rc":' + b"9" * 400 + b',"bytes":5}', b'{"name":"ts","rc":0,"bytes":5,"ts":' + b"9" * 400 + b"}")
    rows = receipts.read_receipts(path, "desk")
    assert {row.name: row.status for row in rows} == {"size": "ok", "rc": "failed", "ts": "ok"} and rows.unusable == 0
    text = fmt.format_receipt_grid(rows, [FleetBox(name="desk")])
    assert "9536743164062.5MB" in text and "9" * 10 in text


def test_the_downloads_list_shows_the_count(tmp_path):
    good = json.dumps(_download("sample.bin")).encode()
    boxes = [FleetBox(name="desk", downloads_path=_write(tmp_path / "one", good, b"nope")),
             FleetBox(name="rack", downloads_path=_write(tmp_path / "two", b"\xff"))]
    shown = fmt.format_downloads(downloads.from_boxes(boxes))
    assert "sample.bin" in shown and "2 download rows could not be used" in shown
    assert "1 download row could not be used" in fmt.format_downloads(downloads.from_boxes(boxes[1:]))


def test_no_count_is_shown_when_every_row_was_used(tmp_path):
    boxes = [FleetBox(name="desk", receipts_path=_write(tmp_path / "one", json.dumps(_receipt("a")).encode()),
                      downloads_path=_write(tmp_path / "two", json.dumps(_download("b")).encode()))]
    assert "could not be used" not in fmt.format_receipt_grid(receipts.from_boxes(boxes), boxes)
    assert "could not be used" not in fmt.format_downloads(downloads.from_boxes(boxes))
    assert "could not be used" not in fmt.format_downloads([])


async def test_the_models_panel_shows_every_count_from_the_real_gather(tmp_path, monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    # One ledger before and one after the ledger whose agents are shown hold a bad row too.
    boxes = [{"name": "desk", "kind": "local", "ledger_path": _write(tmp_path / "a", b"nope"),
              "receipts_path": _write(tmp_path / "b", json.dumps(_receipt("x")).encode(), b"\xff")},
             {"name": "rack", "kind": "remote",
              "ledger_path": _write(tmp_path / "c", json.dumps(_agent("helper")).encode(), b"\xff"),
              "downloads_path": _write(tmp_path / "d", b"\xff", b"nope", b"nope")},
             {"name": "edge", "kind": "remote",
              "ledger_path": _write(tmp_path / "e", json.dumps(_agent("hidden")).encode(), b"nope")}]
    config = tmp_path / "boxes.json"
    config.write_text(json.dumps(boxes), encoding="utf-8")
    monkeypatch.setattr(app_module.boxes, "CONFIG_PATH", config)
    # Everything that would look at this machine, as in test_app.py.
    for source, name, value in (
            ("jobs", "list_jobs", []), ("inbox", "list_inbox", []), ("health", "snapshot", HealthSnapshot()),
            ("modelstate", "list_models", []), ("modelstate", "read_gpu_util", 0), ("dispatch", "recent", []),
            ("cloud_legs", "cloud_snapshot", []), ("focus", "read_state", FocusState()),
            ("network", "status", {"pc": {}, "telegram": {}}), ("codex_link", "read_status", {})):
        monkeypatch.setattr(getattr(app_module, source), name, lambda *args, value=value: value)
    monkeypatch.setattr(app_module, "_net_cache", {"t": 0.0, "v": None})
    snapshot = gather_data()
    assert [row["name"] for row in snapshot["bg_agents"]] == ["helper"]
    monkeypatch.setattr(app_module, "gather_data", lambda: snapshot)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._data = snapshot
        app._paint()
        await pilot.pause()
        text = str(app.query_one("#models").render())
    assert "helper" in text and "hidden" not in text
    assert "3 background-agent rows could not be used" in text
    assert "desk: 1 receipt row could not be used" in text and "3 download rows could not be used" in text
