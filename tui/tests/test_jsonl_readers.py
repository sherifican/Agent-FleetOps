"""The JSONL readers behind the MODELS panel: receipts, downloads and background agents.

One row costs at most itself, and a row that could not be used is counted where the data is shown.
"""
import json
import re
import time
from pathlib import Path

import pytest

from fleet_tui.models import FleetBox
from fleet_tui.sources import bg_agents, downloads, receipts
from fleet_tui.widgets import format as fmt

# Every character str.splitlines() breaks on besides "\n" and "\r".
SEPARATORS = [" ", " ", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]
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
    return re.sub(r"\\u00(0b|1c|1d|1e|85)|\\f",
                  lambda m: chr(int(m.group(1), 16)) if m.group(1) else "\x0c", text).encode("utf-8")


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


@pytest.mark.parametrize("ledger", [{"lanes": [{"lane": "coder", "admits": 2}]}, [{"lane": "coder"}], []],
                         ids=["object", "list", "empty"])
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


def test_the_receipt_grid_shows_the_count_under_its_own_box(tmp_path):
    good = json.dumps(_receipt("fine.md")).encode()
    boxes = [FleetBox(name="desk", receipts_path=_write(tmp_path / "one", good, b"\xff", b"nope")),
             FleetBox(name="rack", kind="remote", receipts_path=_write(tmp_path / "two", good, b"nope"))]
    for shown, (desk, rack) in ((boxes, (2, 1)), (boxes[:1], (2, None))):
        lines = fmt.format_receipt_grid(receipts.from_boxes(shown), shown).split("\n")
        cells = [line.split(" │ ") for line in lines]
        assert f"{desk} rows could not be used" in cells[1][0]
        if rack:
            assert f"{rack} row could not be used" in cells[1][1]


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


async def test_the_models_panel_shows_all_three_counts(tmp_path, monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    # The first ledger holds no agent, only a bad row; the agent comes from the second one.
    boxes = [FleetBox(name="desk", ledger_path=_write(tmp_path / "a", b"nope"),
                      receipts_path=_write(tmp_path / "b", json.dumps(_receipt("x y")).encode(), b"\xff")),
             FleetBox(name="rack", ledger_path=_write(tmp_path / "c", json.dumps(_agent("helper")).encode(), b"\xff"),
                      downloads_path=_write(tmp_path / "d", b"\xff", b"nope", b"nope"))]
    snapshot = dict(app_module.gather_data(), boxes=boxes, receipts=receipts.from_boxes(boxes),
                    downloads=downloads.from_boxes(boxes), bg_agents=app_module._read_bg_agents(boxes))
    monkeypatch.setattr(app_module, "gather_data", lambda: snapshot)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._data = snapshot
        app._paint()
        await pilot.pause()
        text = str(app.query_one("#models").render())
    assert "helper" in text
    assert "2 background-agent rows could not be used" in text
    assert "1 row could not be used" in text and "3 download rows could not be used" in text
