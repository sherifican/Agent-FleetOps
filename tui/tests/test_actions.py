"""Gate for sources/actions.py — the owner 'hand off' queue. No textual; no real Telegram/subprocess."""
import json
import os
from types import SimpleNamespace

import pytest

from fleet_tui.sources import actions


def test_request_action_appends_json_line(tmp_path, monkeypatch):
    q = tmp_path / ".action_requests"
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(q))
    assert actions.request_action("automation", "supply-chain-scan FAILED", "rc=1 scanner crash") is True
    lines = [json.loads(l) for l in q.read_text().splitlines() if l.strip()]
    assert len(lines) == 1
    assert lines[0]["source"] == "automation"
    assert "supply-chain-scan FAILED" in lines[0]["title"]
    assert lines[0]["status"] == "requested"
    assert actions.pending_count() == 1


def test_dedup_same_source_title(tmp_path, monkeypatch):
    q = tmp_path / ".action_requests"
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(q))
    actions.request_action("backup", "off-box backup ALERT", "detail v1")
    actions.request_action("backup", "off-box backup ALERT", "detail v2")   # supersedes, not duplicates
    actions.request_action("hive", "HIVE drift", "x")                        # distinct → separate
    assert actions.pending_count() == 2
    recs = [json.loads(l) for l in q.read_text().splitlines() if l.strip()]
    backup = [r for r in recs if r["source"] == "backup"]
    assert len(backup) == 1 and backup[0]["detail"] == "detail v2"           # kept the latest


def test_missing_queue_and_errors_are_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(tmp_path / "nope" / ".action_requests"))
    assert actions.pending_count() == 0
    # request into a fresh (creatable) dir still works
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(tmp_path / "sub" / ".action_requests"))
    assert actions.request_action("github", "action item", "") is True
    assert actions.pending_count() == 1


A, B = b'{"source": "a", "title": "t"}\n', b'{"source": "b", "title": "t"}\n'
FOREIGN = {"list": b"[1, 2]\n", "text": b'"x"\n', "null": b"null\n", "number": b"5\n", "no-json": b"  note to self \t\n",
           "cut-off": b'{"source": "n", "ti\n', "no-text": b"caf\xe9 \xff\x00\n", "odd-byte-in-an-object": b'{"title": "caf\xe9"}\n',
           "nested": b"[" * 100_000 + b"\n",
           "long-number": b'{"n": ' + b"9" * 5000 + b"}\n", "next-line": b"\xc2\x85\n", "byte-order-mark": b"\xef\xbb\xbf{}\n",
           "windows-line-end": b"note\r\n"}


def _queue(tmp_path, monkeypatch, content):
    path = tmp_path / "queue"
    path.write_bytes(content)
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(path))
    return path


@pytest.mark.parametrize("line", FOREIGN.values(), ids=FOREIGN)
@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_line_that_is_no_object_blocks_nothing_and_stays_in_its_place(tmp_path, monkeypatch, line, position):
    """It made every later request fail, or it was dropped by the next one."""
    lines = [A, B]
    lines.insert(position, line)
    path = _queue(tmp_path, monkeypatch, b"".join(lines))
    assert actions.pending_count() == 3
    assert actions.request_action("n", "new") is True
    *before, last = path.read_bytes().splitlines(keepends=True)
    assert before == lines and json.loads(last)["title"] == "new"
    # A second one replaces the first, and an older line of the same source and title goes as well.
    assert actions.request_action("n", "new") is True and actions.request_action("a", "t") is True
    lines.remove(A)
    assert path.read_bytes().startswith(b"".join(lines)) and actions.pending_count() == 4
    assert [entry.name for entry in tmp_path.iterdir()] == ["queue"]


def test_a_foreign_last_line_without_a_line_end_gets_one(tmp_path, monkeypatch):
    path = _queue(tmp_path, monkeypatch, A + b"half a li")
    assert actions.request_action("n", "new") is True
    assert path.read_bytes().startswith(A + b"half a li\n{") and actions.pending_count() == 3


@pytest.mark.parametrize("line", [b"note\r", b"note\r" + A[:-1], b"\r\rnote\r\r"], ids=["at-the-end", "before-an-object", "several"])
@pytest.mark.parametrize("end", [b"", b"\n"], ids=["cut-off", "whole"])
def test_only_a_line_feed_ends_a_line(tmp_path, monkeypatch, line, end):
    """A carriage return counted as one too, so the new request was put behind "note" in the same line."""
    path = _queue(tmp_path, monkeypatch, B + line + end)
    assert actions.pending_count() == 2 and actions.request_action("n", "new") is True
    first, second, new, rest = path.read_bytes().split(b"\n")
    assert (first + b"\n", second, rest) == (B, line, b"") and json.loads(new)["title"] == "new"
    assert actions.pending_count() == 3


def test_two_calls_that_overlap_do_not_share_a_new_file(tmp_path, monkeypatch):
    """Both wrote to one name, so one could put the empty, half-written file of the other in place of the queue."""
    path = _queue(tmp_path, monkeypatch, A)
    replace, names = os.replace, []

    def second_call_first(new, old):
        names.append(new)
        with open(new, "rb") as f:   # whole before it takes the place of the queue
            assert f.read().startswith(A) and os.stat(new).st_size > len(A)
        if len(names) == 1:
            assert actions.request_action("n", "second") is True
        replace(new, old)
    monkeypatch.setattr(actions.os, "replace", second_call_first)
    assert actions.request_action("n", "first") is True and len(set(names)) == 2
    # The call that ends last wins: it does not know of the other's request.
    assert path.read_bytes().startswith(A) and [json.loads(line)["title"] for line in path.read_bytes().splitlines()] == ["t", "first"]
    assert [entry.name for entry in tmp_path.iterdir()] == ["queue"]


def test_a_call_removes_no_file_it_did_not_make(tmp_path, monkeypatch):
    path = _queue(tmp_path, monkeypatch, A)
    monkeypatch.setattr(actions.uuid, "uuid4", lambda: SimpleNamespace(hex="same"))
    other = tmp_path / "action-queue-same.tmp"
    other.write_bytes(B)
    assert actions.request_action("n", "new") is False
    assert other.read_bytes() == B and path.read_bytes() == A


def test_a_queue_with_a_long_name_can_be_replaced(tmp_path, monkeypatch):
    path = tmp_path / ("q" * 230)
    path.write_bytes(A)
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(path))
    assert actions.request_action("n", "new") is True and path.read_bytes().startswith(A)


@pytest.mark.parametrize("step", ["write", "replace"])
def test_an_interrupted_rewrite_leaves_the_old_queue(tmp_path, monkeypatch, step):
    path = _queue(tmp_path, monkeypatch, A + B)

    def fails(*args):
        raise OSError("no space left")
    monkeypatch.setattr(actions.os, "fsync" if step == "write" else "replace", fails)
    assert actions.request_action("n", "new") is False
    assert path.read_bytes() == A + B and [entry.name for entry in tmp_path.iterdir()] == ["queue"]


def test_the_old_queue_is_whole_until_the_new_one_takes_its_place(tmp_path, monkeypatch):
    """A process that is killed runs no handler, so look at the queue at the moment before it is replaced."""
    path = _queue(tmp_path, monkeypatch, A + B)
    replace, seen = os.replace, []
    monkeypatch.setattr(actions.os, "replace", lambda new, old: (seen.append((path.read_bytes(), os.path.dirname(new))), replace(new, old)))
    assert actions.request_action("n", "new") is True
    assert seen == [(A + B, str(tmp_path))] and path.read_bytes().startswith(A + B)


@pytest.mark.parametrize("mode", [0o600, 0o666], ids=oct)
def test_the_new_file_is_never_more_readable_than_the_queue(tmp_path, monkeypatch, mode):
    path = _queue(tmp_path, monkeypatch, A)
    path.chmod(mode)
    copymode, seen = actions.shutil.copymode, []

    def look(old, new):
        """The first step after the file is made."""
        seen.append(os.stat(new).st_mode & 0o777)
        copymode(old, new)
        seen.append((os.stat(new).st_mode & 0o777, os.stat(new).st_size))
    monkeypatch.setattr(actions.shutil, "copymode", look)
    before = os.umask(0o022)
    try:
        assert actions.request_action("n", "new") is True
    finally:
        os.umask(before)
    assert seen == [mode & ~0o022, (mode, 0)] and path.stat().st_mode & 0o777 == mode


def test_control_blank_lines_are_dropped_and_not_counted(tmp_path, monkeypatch):
    path = _queue(tmp_path, monkeypatch, A + b"\n \t\r\n" + B)
    assert actions.pending_count() == 2 and actions.request_action("n", "new") is True
    assert path.read_bytes().startswith(A + B + b"{") and actions.pending_count() == 3


def test_control_the_queue_keeps_its_mode_and_its_link(tmp_path, monkeypatch):
    path = _queue(tmp_path, monkeypatch, A)
    path.chmod(0o640)
    (tmp_path / "link").symlink_to(path)
    monkeypatch.setattr(actions, "ACTION_QUEUE", str(tmp_path / "link"))
    assert actions.request_action("n", "new") is True
    assert (tmp_path / "link").is_symlink() and path.stat().st_mode & 0o777 == 0o640 and len(path.read_bytes().splitlines()) == 2


def test_control_a_queue_that_may_not_be_written_is_refused(tmp_path, monkeypatch):
    path = _queue(tmp_path, monkeypatch, A)
    path.chmod(0o400)
    assert actions.request_action("n", "new") is False and path.read_bytes() == A
