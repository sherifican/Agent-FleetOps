"""Rollback rows for guard/artifact_txn.py.

Two faults are pinned here. Rollback used to read "is there a .prev file?" as "did this path exist
before the commit?", so a .prev left by an older transaction brought a deleted file back. And it
copied .prev over the live file in place, although the spec allows only os.replace on a live path.
Later sections pin a second commit of a path that fails, one path that cannot be restored while the
others are, which error leaves a `with` block, what happens to a file staged after the commit, and which
file a relative path or a second spelling means.

Rows marked CONTROL also pass on the source that had both faults. They pin behaviour that the fix
must keep.
"""
import os
import re
import shutil
import stat
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard.artifact_txn import Transaction, TransactionError  # noqa: E402

V0, V1, V2 = "version zero\n", "version one\n", "version two\n"


def _write(path, content, mode=0o644):
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)
    return str(path)


def _state(path):
    """(content, permission bits), or None for a path that does not exist."""
    if not os.path.lexists(path):
        return None
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read(), stat.S_IMODE(os.stat(path).st_mode)


def _commit(path, content):
    with Transaction() as txn:
        txn.stage(path, content)
        txn.commit()


def _path_with_an_older_prev(tmp_path, mode=0o755):
    """A path that holds V1 after an earlier transaction, whose .prev holds V0."""
    path = _write(tmp_path / "a.txt", V0, mode)
    _commit(path, V1)
    assert _state(path + ".prev") == (V0, mode)
    return path


def _deleted_path_with_an_older_prev(tmp_path):
    path = _path_with_an_older_prev(tmp_path)
    os.remove(path)
    return path


def _fail_replace_once(patch, target):
    """Make the next os.replace onto target fail; every other replace, and later ones, are real."""
    error = OSError(f"injected replace failure for {os.path.basename(target)}")
    real_replace = os.replace
    pending = [error]

    def replace(src, dst, *args, **kwargs):
        if pending and os.fspath(dst) == target:
            raise pending.pop()
        return real_replace(src, dst, *args, **kwargs)

    patch.setattr(os, "replace", replace)
    return error


# ── a path that did not exist before the commit ────────────────────────────────────────────────

def test_failed_commit_does_not_bring_back_a_file_deleted_before_it(tmp_path, monkeypatch):
    path = _deleted_path_with_an_older_prev(tmp_path)
    other = _write(tmp_path / "b.txt", V0)
    txn = Transaction()
    txn.stage(path, V2)
    txn.stage(other, V2)
    error = _fail_replace_once(monkeypatch, other)  # after the first replace landed
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert caught.value.__context__ is error
    assert _state(path) is None, "the path did not exist before this transaction"
    assert _state(other) == (V0, 0o644)


def test_explicit_rollback_does_not_bring_back_a_file_deleted_before_it(tmp_path):
    path = _deleted_path_with_an_older_prev(tmp_path)
    txn = Transaction()
    txn.stage(path, V2)
    txn.commit()
    assert txn.rollback() == [path]
    assert _state(path) is None


def test_a_missing_prev_is_not_read_as_a_file_that_never_existed(tmp_path):
    """The other direction: the file did exist, and its .prev was removed before the rollback."""
    path = _write(tmp_path / "a.txt", V0)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    os.remove(path + ".prev")
    with pytest.raises(TransactionError, match="a.txt.prev"):
        txn.rollback()
    assert _state(path) == (V1, 0o644), "with nothing to restore from, the live file must stay"


# ── the live path is only ever replaced ────────────────────────────────────────────────────────

def test_rollback_never_copies_onto_a_live_path(tmp_path, monkeypatch):
    path = _write(tmp_path / "a.txt", V0)
    real_copy2 = shutil.copy2

    def copy2(src, dst, *args, **kwargs):
        if os.fspath(dst) == path:
            raise AssertionError("copy2 was aimed at a live path")
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", copy2)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    txn.rollback()
    assert _state(path) == (V0, 0o644)


def test_a_reader_holding_the_committed_file_open_keeps_a_whole_file(tmp_path):
    """The same rule without naming a copy function: any in-place write changes what is read here."""
    path = _write(tmp_path / "a.txt", V0)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    with open(path, encoding="utf-8") as reader:
        txn.rollback()
        assert reader.read() == V1
    assert _state(path) == (V0, 0o644)


def test_a_restore_that_fails_part_way_leaves_live_whole_and_can_be_retried(tmp_path, monkeypatch):
    path = _write(tmp_path / "a.txt", V0)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()

    def torn_copy(src, dst, *args, **kwargs):
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(V0[:4])
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copy2", torn_copy)
        with pytest.raises(TransactionError, match="disk full"):
            txn.rollback()
    assert _state(path) == (V1, 0o644), "a torn restore must not reach the live path"
    assert not os.path.exists(path + ".dl.tmp"), "the torn restore copy must not be left behind"
    assert txn.rollback() == [path]
    assert _state(path) == (V0, 0o644)


# ── permission bits after a rollback ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("mode", [0o755, 0o644, 0o700, 0o600])
def test_control_rollback_restores_content_and_mode(tmp_path, mode):
    """CONTROL."""
    path = _write(tmp_path / "a.txt", V0, mode)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    os.chmod(path, 0o666)  # so that an unchanged mode cannot pass for a restored one
    txn.rollback()
    assert _state(path) == (V0, mode)


@pytest.mark.parametrize("mode", [0o444, 0o555])
def test_rollback_restores_a_read_only_file(tmp_path, mode):
    """An in-place copy cannot open a read-only live file (root can, so root sees a control)."""
    path = _write(tmp_path / "a.txt", V0, mode)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    txn.rollback()
    assert _state(path) == (V0, mode)


# ── what happens to a .prev left by an older transaction ───────────────────────────────────────

def test_control_older_prev_is_replaced_when_the_path_exists(tmp_path):
    """CONTROL. One step of history: the commit overwrites it and a rollback does not bring it back."""
    path = _path_with_an_older_prev(tmp_path)
    os.chmod(path, 0o700)
    txn = Transaction()
    txn.stage(path, V2)
    txn.commit()
    assert _state(path) == (V2, 0o700)
    assert _state(path + ".prev") == (V1, 0o700)
    txn.rollback()
    assert _state(path) == (V1, 0o700)
    assert _state(path + ".prev") == (V1, 0o700)


def test_older_prev_is_left_alone_when_the_path_did_not_exist(tmp_path):
    path = _deleted_path_with_an_older_prev(tmp_path)
    txn = Transaction()
    txn.stage(path, V2)
    txn.commit()
    assert _state(path)[0] == V2
    assert _state(path + ".prev") == (V0, 0o755), "after the commit"
    txn.rollback()
    assert _state(path) is None
    assert _state(path + ".prev") == (V0, 0o755), "after the rollback"


def test_control_rollback_after_two_commits_of_one_path_undoes_the_latest(tmp_path):
    """CONTROL. The path was created by the first commit, so the second commit's record decides."""
    path = str(tmp_path / "a.txt")
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    txn.stage(path, V2)
    txn.commit()
    txn.rollback()
    assert _state(path)[0] == V1
    assert _state(path + ".prev")[0] == V1


def test_control_a_failed_commit_also_undoes_an_earlier_commit_of_the_same_transaction(
        tmp_path, monkeypatch):
    """CONTROL. The undo covers everything this Transaction has committed so far."""
    first = _write(tmp_path / "a.txt", V0, 0o700)
    created = str(tmp_path / "b.txt")
    later = _write(tmp_path / "c.txt", V0)
    txn = Transaction()
    txn.stage(first, V1)
    txn.stage(created, V1)
    txn.commit()
    txn.stage(later, V1)
    error = _fail_replace_once(monkeypatch, later)
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert caught.value.__context__ is error
    assert _state(first) == (V0, 0o700)
    assert _state(created) is None
    assert _state(later) == (V0, 0o644)


# ── one path cannot be restored ────────────────────────────────────────────────────────────────

def _fail_restore(patch, *paths):
    """Make the restore of each path fail with its own error; return those errors by path."""
    errors = {path: OSError(f"injected for {os.path.basename(path)}") for path in paths}
    real_copy2 = shutil.copy2

    def copy2(src, dst, *args, **kwargs):
        for path, error in errors.items():
            if os.fspath(src) == path + ".prev":
                raise error
        return real_copy2(src, dst, *args, **kwargs)

    patch.setattr(shutil, "copy2", copy2)
    return errors


def _fail_remove(patch, target):
    error = OSError("injected remove failure")
    real_remove = os.remove

    def remove(path, *args, **kwargs):
        if os.fspath(path) == target:
            raise error
        return real_remove(path, *args, **kwargs)

    patch.setattr(os, "remove", remove)
    return error


def _existing(tmp_path, names):
    return [_write(tmp_path / f"{name}.txt", V0, 0o755) for name in names]


def _no_tmp_left(tmp_path):
    return not [name for name in os.listdir(tmp_path) if name.endswith(".dl.tmp")]


def test_explicit_rollback_continues_past_a_failed_middle_path(tmp_path, monkeypatch):
    a, b, c = _existing(tmp_path, "abc")
    d = _write(tmp_path / "d.txt", V0)
    txn = Transaction()
    for path in (a, b, c):
        txn.stage(path, V1)
    txn.commit()
    txn.stage(d, V1)  # staged, never committed
    with monkeypatch.context() as patch:
        errors = _fail_restore(patch, b)
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    assert (_state(a), _state(c)) == ((V0, 0o755), (V0, 0o755))
    assert _state(b) == (V1, 0o755), "the failed path keeps the whole committed content"
    assert _state(b + ".prev") == (V0, 0o755)
    assert _no_tmp_left(tmp_path)
    message = str(caught.value)
    assert b in message and "injected for b.txt" in message
    assert a not in message and c not in message and d not in message
    assert caught.value.__cause__ is errors[b]

    _write(tmp_path / "a.txt", "edited after the rollback\n")
    assert txn.rollback() == [b], "a second call retries only what is left"
    assert _state(b) == (V0, 0o755)
    assert _state(a)[0] == "edited after the rollback\n"
    assert txn.rollback() == []


def test_failed_commit_continues_past_a_failed_middle_path(tmp_path, monkeypatch):
    a, b, c, d, e = _existing(tmp_path, "abcde")
    txn = Transaction()
    for path in (a, b, c, d, e):
        txn.stage(path, V1)
    with monkeypatch.context() as patch:
        error = _fail_replace_once(patch, d)  # a, b and c land; d fails; e is never reached
        _fail_restore(patch, b)
        with pytest.raises(TransactionError) as caught:
            txn.commit()
    assert [_state(path) for path in (a, c, d, e)] == [(V0, 0o755)] * 4
    assert _state(b) == (V1, 0o755)
    assert _state(b + ".prev") == (V0, 0o755)
    assert _no_tmp_left(tmp_path)
    message = str(caught.value)
    assert "Commit failed" in message and str(error) in message, "names the commit failure"
    assert b in message and "injected for b.txt" in message, "names the path left behind"
    assert a not in message and c not in message and e not in message
    assert caught.value.__cause__ is error, "the commit failure came first"
    assert txn.rollback() == [b]
    assert _state(b) == (V0, 0o755)


def test_a_failed_delete_of_the_middle_path_does_not_stop_the_others(tmp_path, monkeypatch):
    a, c = _existing(tmp_path, "ac")
    b = str(tmp_path / "b.txt")
    txn = Transaction()
    for path in (a, b, c):
        txn.stage(path, V1)
    txn.commit()
    with monkeypatch.context() as patch:
        error = _fail_remove(patch, b)
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    assert (_state(a), _state(c)) == ((V0, 0o755), (V0, 0o755))
    assert _state(b)[0] == V1
    assert b in str(caught.value) and caught.value.__cause__ is error
    assert txn.rollback() == [b]
    assert _state(b) is None


def test_every_failed_path_is_named_and_the_first_error_is_the_cause(tmp_path, monkeypatch):
    a, b, c, d = _existing(tmp_path, "abcd")
    txn = Transaction()
    for path in (a, b, c, d):
        txn.stage(path, V1)
    txn.commit()
    with monkeypatch.context() as patch:
        errors = _fail_restore(patch, b, d)
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    message = str(caught.value)
    assert b in message and d in message and a not in message and c not in message
    assert caught.value.__cause__ is errors[b]
    assert txn.rollback() == [b, d]
    assert [_state(path) for path in (a, b, c, d)] == [(V0, 0o755)] * 4


def test_a_tmp_that_cannot_be_removed_is_named_and_the_others_are_removed(tmp_path, monkeypatch):
    a, b, c = _existing(tmp_path, "abc")
    txn = Transaction()
    for path in (a, b, c):
        txn.stage(path, V1)
    with monkeypatch.context() as patch:
        error = _fail_remove(patch, b + ".dl.tmp")
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    assert b + ".dl.tmp" in str(caught.value) and caught.value.__cause__ is error
    assert [os.path.exists(path + ".dl.tmp") for path in (a, b, c)] == [False, True, False]
    txn.rollback()
    assert _no_tmp_left(tmp_path)


def test_an_incomplete_rollback_still_closes_the_transaction(tmp_path, monkeypatch):
    a, b, c = _existing(tmp_path, "abc")
    txn = Transaction()
    for path in (a, b, c):
        txn.stage(path, V1)
    txn.commit()
    with monkeypatch.context() as patch:
        _fail_restore(patch, b)
        with pytest.raises(TransactionError):
            txn.rollback()
    with pytest.raises(TransactionError, match="Cannot commit after rollback"):
        txn.commit()


def test_a_path_committed_twice_is_restored_and_returned_once(tmp_path, monkeypatch):
    """A single failure must not be reported next to a success for the same path."""
    path = _write(tmp_path / "a.txt", V0)
    txn = Transaction()
    for content in (V1, V2):
        txn.stage(path, content)
        txn.commit()
    with monkeypatch.context() as patch:
        _fail_restore(patch, path)
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    assert str(caught.value).count("was not returned") == 1
    assert txn.rollback() == [path]
    assert _state(path) == (V1, 0o644)


@pytest.mark.parametrize("fault", ["later error", "failed commit"])
def test_leaving_the_block_names_both_the_error_and_the_path_left(tmp_path, monkeypatch, fault):
    a, b, c, d = _existing(tmp_path, "abcd")
    later_error = RuntimeError("later error")
    with monkeypatch.context() as patch:
        _fail_restore(patch, b)
        with pytest.raises(TransactionError) as caught:
            with Transaction() as txn:
                for path in (a, b, c, d):
                    txn.stage(path, V1)
                if fault == "failed commit":
                    commit_error = _fail_replace_once(patch, d)
                txn.commit()
                raise later_error
    message = str(caught.value)
    assert b in message
    assert message.count("was not returned") == 1
    assert ("Commit failed" if fault == "failed commit" else "later error") in message
    assert caught.value.__cause__ is (commit_error if fault == "failed commit" else later_error)
    assert [_state(path)[0] for path in (a, b, c, d)] == [V0, V1, V0, V0]
    assert _no_tmp_left(tmp_path)
    assert txn.rollback() == [b]


# ── a second commit of a path that does not finish ─────────────────────────────────────────────

def _committed_once(tmp_path, before):
    """a.txt committed as V1 by an open transaction, with V2 staged. An older .prev is on disk."""
    path = str(tmp_path / "a.txt")
    _write(tmp_path / "a.txt.prev", "older transaction\n")
    if before == "existed":
        _write(tmp_path / "a.txt", V0, 0o750)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    os.chmod(path, 0o700)
    txn.stage(path, V2)
    return txn, path


def _before(before):
    """What the live path and its .prev must hold once the failed second commit is undone."""
    if before == "existed":
        return (V0, 0o750), (V0, 0o750)
    return None, ("older transaction\n", 0o644)


both_starts = pytest.mark.parametrize("before", ["existed", "absent"])


@both_starts
def test_second_commit_whose_live_replace_fails_returns_to_the_first_state(
        tmp_path, monkeypatch, before):
    txn, path = _committed_once(tmp_path, before)
    error = _fail_replace_once(monkeypatch, path)
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert caught.value.__context__ is error
    assert (_state(path), _state(path + ".prev")) == _before(before)
    assert _no_tmp_left(tmp_path)


@both_starts
def test_second_commit_whose_snapshot_is_torn_returns_to_the_first_state(
        tmp_path, monkeypatch, before):
    txn, path = _committed_once(tmp_path, before)
    real_copy2 = shutil.copy2
    error = OSError("disk full")

    def copy2(src, dst, *args, **kwargs):
        if os.fspath(src) == path:
            with open(dst, "w", encoding="utf-8") as fh:
                fh.write(V1[:4])
            raise error
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", copy2)
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert caught.value.__context__ is error
    assert (_state(path), _state(path + ".prev")) == _before(before)
    assert _no_tmp_left(tmp_path)


@both_starts
def test_second_commit_whose_new_prev_cannot_be_placed_returns_to_the_first_state(
        tmp_path, monkeypatch, before):
    """The live replace has landed here, but neither .prev nor the record has moved on."""
    txn, path = _committed_once(tmp_path, before)
    error = _fail_replace_once(monkeypatch, path + ".prev")
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert caught.value.__context__ is error
    assert (_state(path), _state(path + ".prev")) == _before(before)
    assert _no_tmp_left(tmp_path)


def test_second_commit_whose_staged_tmp_is_missing_returns_to_the_first_state(tmp_path):
    """Fails at the chmod of the tmp, before the live replace."""
    txn, path = _committed_once(tmp_path, "existed")
    os.remove(path + ".dl.tmp")
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert isinstance(caught.value.__context__, FileNotFoundError)
    assert (_state(path), _state(path + ".prev")) == _before("existed")


def test_control_first_commit_fails_before_the_live_replace_when_prev_cannot_be_written(
        tmp_path, monkeypatch):
    """CONTROL. Neither a copy nor a replace onto .prev works here."""
    path = _write(tmp_path / "a.txt", V0)
    error = _fail_replace_once(monkeypatch, path + ".prev")
    real_copy2, real_replace, replaced = shutil.copy2, os.replace, []

    def copy2(src, dst, *args, **kwargs):
        if os.fspath(dst) == path + ".prev":
            raise error
        return real_copy2(src, dst, *args, **kwargs)

    def replace(src, dst, *args, **kwargs):
        replaced.append(os.fspath(dst))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", copy2)
    monkeypatch.setattr(os, "replace", replace)
    txn = Transaction()
    txn.stage(path, V1)
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert caught.value.__context__ is error
    assert path not in replaced, "the live path must not be replaced without a snapshot"
    assert _state(path) == (V0, 0o644)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only file")
def test_control_a_read_only_older_prev_stops_a_new_transaction(tmp_path):
    """CONTROL."""
    path = _write(tmp_path / "a.txt", V0, 0o444)
    _commit(path, V1)
    txn = Transaction()
    txn.stage(path, V2)
    with pytest.raises(TransactionError) as caught:
        txn.commit()
    assert isinstance(caught.value.__context__, PermissionError)
    assert (_state(path), _state(path + ".prev")) == ((V1, 0o444), (V0, 0o444))


# ── the copy that a restore works from ─────────────────────────────────────────────────────────

def test_a_restore_leaves_another_file_at_the_tmp_name_alone(tmp_path):
    path = _write(tmp_path / "a.txt", V0)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    other = _write(tmp_path / "a.txt.dl.tmp", "somebody else's\n", 0o600)
    assert txn.rollback() == [path]
    assert _state(path) == (V0, 0o644)
    assert _state(other) == ("somebody else's\n", 0o600)


def test_a_restore_never_works_in_a_file_that_already_exists(tmp_path, monkeypatch):
    """Occupy the name one restore used, then restore again: a fixed name is overwritten."""
    path = _write(tmp_path / "a.txt", V0)
    real_copy2, used = shutil.copy2, []

    def copy2(src, dst, *args, **kwargs):
        if os.fspath(src) == path + ".prev":
            used.append(os.fspath(dst))
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", copy2)
    for _ in range(2):
        txn = Transaction()
        txn.stage(path, V1)
        txn.commit()
        if used:
            with open(used[0], "w", encoding="utf-8") as fh:
                fh.write("somebody else's\n")
        assert txn.rollback() == [path]
        assert _state(path) == (V0, 0o644)
    assert os.path.dirname(used[0]) == str(tmp_path), "os.replace needs the same filesystem"
    assert _state(used[0])[0] == "somebody else's\n"


def test_a_failed_copy_and_a_failed_removal_of_that_copy_are_both_named(tmp_path, monkeypatch):
    path = _write(tmp_path / "a.txt", V0)
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    copies, copy_error = [], OSError("copy interrupted")

    def copy2(src, dst, *args, **kwargs):
        copies.append(os.fspath(dst))
        raise copy_error

    def remove(target, *args, **kwargs):
        raise PermissionError("cleanup denied")

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copy2", copy2)
        patch.setattr(os, "remove", remove)
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    message = str(caught.value)
    assert "copy interrupted" in message and "cleanup denied" in message
    assert path in message and copies[0] in message
    assert caught.value.__cause__ is copy_error
    assert txn.rollback() == [path]
    assert _state(path) == (V0, 0o644)
    assert _no_tmp_left(tmp_path), "the retry also removes the copy that was left"


# ── only "not found" means absent ──────────────────────────────────────────────────────────────

@pytest.mark.skipif(os.geteuid() == 0, reason="root can look up any path")
def test_a_directory_without_access_does_not_make_its_files_absent(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    created, staged = str(sub / "a.txt"), str(sub / "b.txt")
    txn = Transaction()
    txn.stage(created, V1)
    txn.commit()
    txn.stage(staged, V1)
    sub.chmod(0)
    try:
        with pytest.raises(TransactionError) as caught:
            txn.rollback()
    finally:
        sub.chmod(0o700)
    assert created in str(caught.value) and staged + ".dl.tmp" in str(caught.value)
    assert isinstance(caught.value.__cause__, PermissionError)
    assert txn.rollback() == [created]
    assert os.listdir(sub) == []


def test_control_a_created_file_that_is_already_gone_counts_as_returned(tmp_path):
    """CONTROL."""
    path = str(tmp_path / "a.txt")
    txn = Transaction()
    txn.stage(path, V1)
    txn.commit()
    os.remove(path)
    assert txn.rollback() == [path]


# ── which error leaves a with block ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("leaving", [KeyboardInterrupt(), SystemExit(3)], ids=["interrupt", "exit"])
def test_an_incomplete_rollback_does_not_replace_an_interrupt_or_an_exit(
        tmp_path, monkeypatch, leaving):
    a, b, c = _existing(tmp_path, "abc")
    with monkeypatch.context() as patch:
        _fail_restore(patch, b)
        with pytest.raises(type(leaving)) as caught:
            with Transaction() as txn:
                for path in (a, b, c):
                    txn.stage(path, V1)
                txn.commit()
                raise leaving
    assert caught.value is leaving
    assert getattr(leaving, "code", 3) == 3
    assert len(leaving.__notes__) == 1
    assert "Rollback incomplete" in leaving.__notes__[0] and b in leaving.__notes__[0]
    assert [_state(path)[0] for path in (a, b, c)] == [V0, V1, V0]


def test_control_a_complete_rollback_lets_the_original_error_through(tmp_path):
    """CONTROL."""
    path = _write(tmp_path / "a.txt", V0)
    error = RuntimeError("later error")
    with pytest.raises(RuntimeError) as caught:
        with Transaction() as txn:
            txn.stage(path, V1)
            txn.commit()
            raise error
    assert caught.value is error and not hasattr(error, "__notes__")
    assert _state(path) == (V0, 0o644)


def test_control_an_interrupt_during_commit_rolls_back_only_what_was_recorded(tmp_path, monkeypatch):
    """CONTROL for a named limit: b was replaced, but the interrupt came before it was recorded."""
    a, b, c = _existing(tmp_path, "abc")
    real_replace = os.replace

    def replace(src, dst, *args, **kwargs):
        real_replace(src, dst, *args, **kwargs)
        if os.fspath(dst) == b:
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        with Transaction() as txn:
            for path in (a, b, c):
                txn.stage(path, V1)
            txn.commit()
    assert [_state(path)[0] for path in (a, b, c)] == [V0, V1, V0]
    assert _no_tmp_left(tmp_path)


@pytest.mark.parametrize("left", ["", "c"], ids=["nothing left", "one path left"])
def test_the_error_that_leaves_the_block_describes_what_the_second_rollback_left(
        tmp_path, monkeypatch, left):
    """commit() leaves b and c behind; leaving the block returns b, and c in one of the two cases."""
    a, b, c, d = _existing(tmp_path, "abcd")
    with monkeypatch.context() as patch:
        commit_error = _fail_replace_once(patch, d)
        with pytest.raises(TransactionError) as caught:
            with Transaction() as txn:
                for path in (a, b, c, d):
                    txn.stage(path, V1)
                with monkeypatch.context() as first_rollback:
                    _fail_restore(first_rollback, b, c)
                    try:
                        txn.commit()
                    except TransactionError as error:
                        assert b in str(error) and c in str(error)
                        raise
                    finally:
                        first_rollback.undo()
                        if left:
                            _fail_restore(patch, c)
    message = str(caught.value)
    assert message.startswith(f"Commit failed: {commit_error}")
    assert caught.value.__cause__ is commit_error
    assert b not in message
    assert ("Rollback incomplete" in message) == (c in message) == bool(left)
    assert [_state(path)[0] for path in (a, b, c, d)] == [V0, V0, V1 if left else V0, V0]


# ── a file staged after the commit ─────────────────────────────────────────────────────────────

@pytest.fixture
def own_dir(tmp_path):
    """The suite's isolation puts directories of its own in tmp_path; this one is listed whole."""
    path = tmp_path / "own"
    path.mkdir()
    return path


def test_a_file_staged_after_the_commit_is_cleaned_up_and_nothing_else_changes(own_dir):
    """Leaving the block kept its tmp file, although the block promises to leave none lying around."""
    a = _write(own_dir / "a.txt", V0, 0o640)
    with Transaction() as txn:
        txn.stage(a, V1)
        txn.commit()
        txn.stage(a, V2)
        txn.stage(str(own_dir / "new.txt"), V2)
    assert sorted(os.listdir(own_dir)) == ["a.txt", "a.txt.prev"]
    assert _state(a) == (V1, 0o640) and _state(a + ".prev") == (V0, 0o640)


def test_a_late_tmp_that_cannot_be_removed_is_named_and_the_commit_stays(own_dir, monkeypatch):
    a = _write(own_dir / "a.txt", V0)
    late, other = str(own_dir / "late.txt"), str(own_dir / "other.txt")
    real_remove = os.remove

    def remove(path, *args, **kwargs):
        if path == late + ".dl.tmp":
            raise PermissionError(13, "injected removal failure")
        return real_remove(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "remove", remove)
        with pytest.raises(TransactionError) as caught:
            with Transaction() as txn:
                txn.stage(a, V1)
                txn.commit()
                txn.stage(late, V2)
                txn.stage(other, V2)
    assert late + ".dl.tmp" in str(caught.value) and "injected removal failure" in str(caught.value)
    assert isinstance(caught.value.__cause__, PermissionError)
    assert sorted(os.listdir(own_dir)) == ["a.txt", "a.txt.prev", "late.txt.dl.tmp"]
    assert _state(a)[0] == V1 and _state(a + ".prev")[0] == V0


def test_control_a_file_staged_after_the_commit_can_still_be_committed(tmp_path):
    a, b = _existing(tmp_path, "ab")
    with Transaction() as txn:
        txn.stage(a, V1)
        txn.commit()
        txn.stage(b, V1)
        assert txn.commit() == [b]
    assert [_state(path)[0] for path in (a, b)] == [V1, V1]


# ── two files of one transaction that would share a name ───────────────────────────────────────

@pytest.mark.parametrize("first, second", [
    ("a.txt.dl.tmp", "a.txt"), ("a.txt", "a.txt.dl.tmp"), ("a.txt.prev", "a.txt"), ("a.txt", "a.txt.prev"),
], ids=["tmp-then-path", "path-then-tmp", "prev-then-path", "path-then-prev"])
@pytest.mark.parametrize("committed", [True, False], ids=["committed", "staged"])
def test_a_name_another_file_of_the_transaction_uses_is_refused_before_anything_is_written(
        own_dir, first, second, committed):
    """Staging a.txt wrote over a committed a.txt.dl.tmp, and leaving the block then removed it."""
    txn = Transaction()
    txn.stage(str(own_dir / first), V1)
    if committed:
        txn.commit()
    before = {name: _state(str(own_dir / name)) for name in os.listdir(own_dir)}
    with pytest.raises(TransactionError) as caught:
        txn.stage(str(own_dir / second), V2)
    assert str(caught.value).startswith(f"Cannot stage {own_dir / second}: {own_dir / first} is in this")
    assert {name: _state(str(own_dir / name)) for name in os.listdir(own_dir)} == before
    assert txn.commit() == ([] if committed else [str(own_dir / first)]), "the refused file is not staged"
    assert _state(str(own_dir / first))[0] == V1


def test_a_shared_name_is_seen_through_another_spelling_of_the_directory(own_dir, monkeypatch):
    os.symlink(str(own_dir), str(own_dir / "linked"))
    monkeypatch.chdir(own_dir)
    txn = Transaction()
    txn.stage("a.txt.dl.tmp", V1)
    for spelled in (str(own_dir / "linked" / "a.txt"), "./a.txt", str(own_dir / "a.txt")):
        with pytest.raises(TransactionError, match="a.txt.dl.tmp is in this transaction"):
            txn.stage(spelled, V2)


def test_control_names_that_only_look_alike_are_staged_together(own_dir):
    (own_dir / "sub").mkdir()
    names = ["a.txt", "a.txt.bak", "a.txt.dl", "b.txt.dl.tmp", "b.txt.prev.txt", os.path.join("sub", "a.txt.dl.tmp")]
    paths = sorted(str(own_dir / name) for name in names)
    with Transaction() as txn:
        for path in paths * 2:
            txn.stage(path, V1)
        assert txn.commit() == paths
        txn.stage(paths[0], V2)
        assert txn.commit() == paths[:1]
    assert [_state(path)[0] for path in paths] == [V2] + [V1] * 5


def test_control_somebody_elses_file_at_the_tmp_name_is_still_overwritten(own_dir):
    """A documented limit: only the files of this transaction are compared."""
    path, foreign = str(own_dir / "a.txt"), _write(own_dir / "a.txt.dl.tmp", V0)
    _commit(path, V1)
    assert _state(path)[0] == V1 and _state(foreign) is None


# ── a file is pinned when it is staged ─────────────────────────────────────────────────────────

@pytest.fixture
def two_dirs(own_dir, monkeypatch):
    """The working directory is the first. The second holds unrelated files under all three names."""
    first, second = own_dir / "first", own_dir / "second"
    for path in (first, second):
        path.mkdir()
    for name in ("x", "x.dl.tmp", "x.prev"):
        _write(second / name, "unrelated " + name)
    monkeypatch.chdir(first)
    return first, second


def _contents(directory):
    return {name: _state(os.path.join(directory, name))[0] for name in sorted(os.listdir(directory))}


@pytest.mark.parametrize("existed", [True, False], ids=["existed", "new"])
@pytest.mark.parametrize("end", ["commit", "error", "late-stage", "no-commit"])
def test_a_chdir_does_not_move_a_relative_path(two_dirs, existed, end):
    """Commit and rollback looked the path up again: a later error deleted x in the new directory."""
    first, second = two_dirs
    if existed:
        _write(first / "x", V0)
    before, unrelated = _contents(first), _contents(second)
    txn = Transaction()
    try:
        with txn:
            txn.stage("x", V1)
            if end in ("error", "late-stage"):
                assert txn.commit() == ["x"]
            if end == "late-stage":
                txn.stage("x", V2)
            os.chdir(second)
            if end == "commit":
                txn.verify("x", lambda content: content == V1)
                assert txn.commit() == ["x"]
            if end == "error":
                raise ValueError("later error")
    except ValueError as error:
        assert str(error) == "later error"
    assert _contents(second) == unrelated
    prev = {"x.prev": V0} if existed else {}
    assert _contents(first) == {"commit": {"x": V1, **prev}, "late-stage": {"x": V1, **prev},
                                "error": {**before, **prev}, "no-commit": before}[end]


def test_the_same_relative_path_in_two_directories_is_two_files(two_dirs):
    first, second = two_dirs
    with Transaction() as txn:
        txn.stage("x", V1)
        os.chdir(second)
        txn.stage("x", V2)
        txn.verify("x", lambda content: content == V2)
        os.chdir(first)
        txn.verify("x", lambda content: content == V1)
        os.chdir("..")
        with pytest.raises(TransactionError, match="Cannot verify unstaged path: x"):
            txn.verify("x", lambda content: True)
        assert txn.commit() == ["x", "x"]
        assert _state(str(first / "x"))[0] == V1 and _state(str(second / "x"))[0] == V2
        assert txn.rollback() == ["x", "x"]
    assert _contents(first) == {} and _contents(second)["x"] == "unrelated x"


@pytest.mark.parametrize("second_spelling", ["./a.txt", "absolute", "linked/a.txt"])
@pytest.mark.parametrize("commit_between", [False, True], ids=["staged-twice", "committed-twice"])
def test_a_second_spelling_is_the_same_file(own_dir, monkeypatch, second_spelling, commit_between):
    """The commit failed on the second spelling, and its .prev already held the first one's text."""
    monkeypatch.chdir(own_dir)
    a = _write(own_dir / "a.txt", V0, 0o640)
    os.symlink(str(own_dir), str(own_dir / "linked"))
    again = a if second_spelling == "absolute" else second_spelling

    def fill(txn):
        txn.stage("a.txt", V1)
        if commit_between:
            assert txn.commit() == ["a.txt"]
        txn.stage(again, V2)
        txn.verify("a.txt", lambda content: content == V2)
        assert txn.commit() == [again]

    before_the_last_commit = V1 if commit_between else V0
    with pytest.raises(ValueError, match="later error"):
        with Transaction() as txn:
            fill(txn)
            raise ValueError("later error")
    assert _state(a) == (before_the_last_commit, 0o640), "as after the same spelling twice"
    _write(own_dir / "a.txt", V0, 0o640)
    with Transaction() as txn:
        fill(txn)
    assert _state(a) == (V2, 0o640) and _state(a + ".prev") == (before_the_last_commit, 0o640)
    assert sorted(os.listdir(own_dir)) == ["a.txt", "a.txt.prev", "linked"]


@pytest.mark.parametrize("committed", [False, True], ids=["staged", "committed"])
def test_a_shared_name_is_still_seen_after_a_chdir(two_dirs, committed):
    """The names of a staged file were worked out again in the new directory, so nothing matched and the
    file at the tmp name was overwritten."""
    first, second = two_dirs
    if not committed:
        _write(first / "a.txt.dl.tmp", V0)
    txn = Transaction()
    txn.stage("a.txt.dl.tmp", V1)
    if committed:
        txn.commit()
    before = _contents(first)
    assert before["a.txt.dl.tmp"] == (V1 if committed else V0)
    os.chdir(second)
    with pytest.raises(TransactionError) as caught:
        txn.stage(str(first / "a.txt"), V2)
    assert str(caught.value).startswith(f"Cannot stage {first / 'a.txt'}: a.txt.dl.tmp is in this transaction")
    assert _contents(first) == before


def test_messages_keep_the_spelling_of_the_caller(two_dirs, monkeypatch):
    first, _second = two_dirs
    _write(first / "x", V0)
    txn = Transaction()
    txn.stage("x", V1)
    txn.commit()
    txn.stage("y", V1)
    os.remove("x.prev")
    monkeypatch.setattr(os, "remove", _refuse_removal)
    with pytest.raises(TransactionError) as caught:
        txn.rollback()
    assert "Rollback incomplete: x was not returned to its earlier state: " in str(caught.value)
    assert "; y.dl.tmp was not removed: " in str(caught.value)


def _refuse_removal(path, *_args, **_kwargs):
    raise PermissionError(13, "injected removal failure")


def test_control_an_ordinary_transaction_returns_the_paths_as_given_and_in_their_order(own_dir, monkeypatch):
    monkeypatch.chdir(own_dir)
    (own_dir / "sub").mkdir()
    paths = ["./b", "a", "sub/../c", str(own_dir / "d")]
    txn = Transaction()
    for path in paths:
        txn.stage(path, V1)
    assert txn.commit() == sorted(paths) == txn.rollback()
    assert os.listdir(own_dir) == ["sub"]


def test_control_a_path_that_is_a_link_is_replaced_and_its_target_is_not(own_dir):
    """Only the directory is resolved. The last name stays as given, so the link is the file."""
    target = _write(own_dir / "target", V0)
    os.symlink(target, str(own_dir / "link"))
    with Transaction() as txn:
        txn.stage(str(own_dir / "link"), V1)
        txn.stage(target, V2)
        txn.commit()
    assert not os.path.islink(own_dir / "link")
    assert _contents(own_dir) == {"link": V1, "link.prev": V0, "target": V2, "target.prev": V0}


# ── the spec's fault table ─────────────────────────────────────────────────────────────────────

def test_every_covered_row_of_the_fault_table_names_a_test_that_exists():
    here = os.path.dirname(os.path.abspath(__file__))
    spec = os.path.join(os.path.dirname(here), "specs", "SPEC_artifact_txn.md")
    with open(spec, encoding="utf-8") as fh:
        table = fh.read().split("## Fault table")[1].split("## Hard rules")[0]
    rows = [line for line in table.splitlines() if line.startswith("|")][2:]
    assert rows
    known = set()
    for name in ("test_artifact_txn.py", "test_artifact_txn_rollback.py"):
        with open(os.path.join(here, name), encoding="utf-8") as fh:
            known.update(re.findall(r"^def (test_\w+)", fh.read(), re.M))
    for row in rows:
        fault, outcome, shown_by = [cell.strip() for cell in row.strip("|").split("|")]
        named = re.findall(r"`(test_\w+)`", shown_by)
        assert named or outcome.startswith("Not covered"), f"no test shows: {fault}"
        assert set(named) <= known, f"unknown test for: {fault}"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
