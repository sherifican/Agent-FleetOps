"""Rollback rows for guard/artifact_txn.py.

Two faults are pinned here. Rollback used to read "is there a .prev file?" as "did this path exist
before the commit?", so a .prev left by an older transaction brought a deleted file back. And it
copied .prev over the live file in place, although the spec allows only os.replace on a live path.

Rows marked CONTROL also pass on the source that had both faults. They pin behaviour that the fix
must keep.
"""
import os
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


# ── a path that did not exist before the commit ────────────────────────────────────────────────

def test_failed_commit_does_not_bring_back_a_file_deleted_before_it(tmp_path):
    path = _deleted_path_with_an_older_prev(tmp_path)
    other = _write(tmp_path / "b.txt", V0)
    txn = Transaction()
    txn.stage(path, V2)
    txn.stage(other, V2)
    os.remove(other + ".dl.tmp")  # the second replace fails after the first one landed
    with pytest.raises(TransactionError):
        txn.commit()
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
    with pytest.raises(OSError):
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
        with pytest.raises(OSError, match="disk full"):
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


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
