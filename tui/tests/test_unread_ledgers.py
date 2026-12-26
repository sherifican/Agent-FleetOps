"""A receipts or downloads file that is there and cannot be read is named; it does not look like an empty one."""
import json
import os

import pytest
from rich.text import Text

from fleet_tui.models import FleetBox
from fleet_tui.sources import downloads, receipts
from fleet_tui.widgets import format as fmt

RECEIPT = json.dumps({"name": "a.md", "model": "m", "rc": 0, "bytes": 5, "ts": "2026-01-01T00:00:00Z"})
DOWNLOAD = json.dumps({"file": "a.gguf", "agent": "x", "ts": 5})


def _plain(markup):
    return Text.from_markup(markup).plain


def _unreadable(tmp_path, how):
    path = tmp_path / how
    if how == "folder":
        path.mkdir()
    elif how == "pipe":
        os.mkfifo(path)
    else:
        path.symlink_to(path)   # a link to itself
    return str(path)


@pytest.mark.parametrize("read", [receipts.read_receipts, downloads.read_downloads])
@pytest.mark.parametrize("how", ["folder", "pipe", "loop"])
def test_a_file_that_cannot_be_read_sets_unread(tmp_path, read, how):
    found = read(_unreadable(tmp_path, how))
    assert (list(found), found.unusable, found.unread) == ([], 0, 1)


@pytest.mark.parametrize("read, row", [(receipts.read_receipts, RECEIPT), (downloads.read_downloads, DOWNLOAD)])
def test_a_missing_an_empty_and_a_good_file_leave_unread_at_0(tmp_path, read, row):
    (tmp_path / "file").write_text("")
    (tmp_path / "good").write_text(row + "\nnope\n")
    (tmp_path / "dangling").symlink_to(tmp_path / "missing")   # a link to a file that is not there is a missing file
    for path, rows, unusable in ((tmp_path / "missing", 0, 0), (tmp_path / "file" / "below", 0, 0), (tmp_path / "dangling", 0, 0),
                                 (tmp_path / "file", 0, 0), (tmp_path / "good", 1, 1)):
        found = read(str(path))
        assert (len(found), found.unusable, found.unread) == (rows, unusable, 0), path


def test_the_receipts_note_names_each_box_under_the_grid(tmp_path):
    good = tmp_path / "good"
    good.write_text(RECEIPT + "\nnope\n")
    desk = FleetBox(name="desk", receipts_path=str(good))
    rack = FleetBox(name="rack[b]", receipts_path=_unreadable(tmp_path, "folder"))
    edge = FleetBox(name="edge", receipts_path=_unreadable(tmp_path, "loop"))   # the third box has no column
    found = receipts.from_boxes([desk, rack, edge])
    assert (found.unusable, found.unread, found.by_box) == (1, 2, {"desk": 1, "rack[b]": 0, "edge": 0})
    lines = _plain(fmt.format_receipt_grid(found, [desk, rack, edge])).split("\n")
    assert "a.md" in lines[1]
    assert lines[-3:] == ["⚠ desk: 1 receipt row could not be used", "⚠ rack[b]: receipts file could not be read",
                          "⚠ edge: receipts file could not be read"]
    assert not any("│" in line for line in lines[-3:])


def test_one_box_alone_has_its_note_too(tmp_path):
    desk = FleetBox(name="desk", receipts_path=_unreadable(tmp_path, "folder"))
    assert _plain(fmt.format_receipt_grid(receipts.from_boxes([desk]), [desk])) == (
        "desk RECEIPTS\nn/a\n⚠ desk: receipts file could not be read")


def test_two_boxes_with_one_name_are_both_counted(tmp_path):
    boxes = [FleetBox(name="desk", receipts_path=_unreadable(tmp_path, how)) for how in ("folder", "loop")]
    found = receipts.from_boxes(boxes)
    assert found.unread == 2
    assert _plain(fmt.format_receipt_grid(found, boxes)).count("could not be read") == 1


def test_a_good_grid_has_no_note(tmp_path):
    (tmp_path / "good").write_text(RECEIPT + "\n")
    desk = FleetBox(name="desk", receipts_path=str(tmp_path / "good"))
    rack = FleetBox(name="rack", receipts_path=str(tmp_path / "missing"))
    assert "⚠" not in fmt.format_receipt_grid(receipts.from_boxes([desk, rack]), [desk, rack])


@pytest.mark.parametrize("count", [1, 2])
def test_downloads_say_how_many_files_could_not_be_read(tmp_path, count):
    good = tmp_path / "good"
    good.write_text(DOWNLOAD + "\nnope\n")
    boxes = [FleetBox(name="desk", downloads_path=str(good))]
    boxes += [FleetBox(name=how, downloads_path=_unreadable(tmp_path, how)) for how in ("folder", "loop")[:count]]
    found = downloads.from_boxes(boxes)
    assert (len(found), found.unusable, found.unread) == (1, 1, count)
    assert _plain(fmt.format_downloads(found)).split("\n")[1:] == [
        "⚠ 1 download row could not be used",
        "⚠ 1 download file could not be read" if count == 1 else "⚠ 2 download files could not be read"]


def test_a_downloads_file_that_boxes_share_counts_once(tmp_path):
    folder, loop = _unreadable(tmp_path, "folder"), _unreadable(tmp_path, "loop")
    boxes = [FleetBox(name=str(i), downloads_path=path) for i, path in enumerate((folder, folder, loop, folder, loop))]
    found = downloads.from_boxes(boxes)
    assert found.unread == 2
    assert _plain(fmt.format_downloads(downloads.from_boxes(boxes[:2]))) == "downloads: n/a\n⚠ 1 download file could not be read"


def test_downloads_without_a_row_keep_na_above_the_note(tmp_path):
    found = downloads.from_boxes([FleetBox(name="desk", downloads_path=_unreadable(tmp_path, "folder"))])
    assert _plain(fmt.format_downloads(found)) == "downloads: n/a\n⚠ 1 download file could not be read"
    assert fmt.format_downloads([]) == "[dim]downloads: n/a[/]"
