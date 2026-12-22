"""passback_send_check: every file in the outbox is accounted for, whatever its name or order.

Two ways a local file used to leave the report without a word:

  * the local side was keyed by bare file name, so of two files with one name in two
    sub-directories only the one walked last was compared, and the verdict followed the walk order;
  * a file or sub-directory that could not be read was skipped.

Every arm uses a temporary outbox and a stub script in place of the recipient shell. Nothing here
contacts another machine. The arms marked "Control" also pass on the source before the fix.
"""
import builtins
import hashlib
import importlib.util
import json
import os
import pathlib
import sys

import pytest

CHECKER = pathlib.Path(__file__).resolve().parent.parent / "passback_send_check.py"
BUCKETS = ("sent", "unsent", "diverged", "ambiguous", "unverifiable_pre_convention")

both_orders = pytest.mark.parametrize("backwards", [False, True], ids=["a-then-b", "b-then-a"])


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class Rig:
    """The checker module aimed at a temporary outbox and a stub recipient."""

    def __init__(self, tmp_path, monkeypatch, capsys):
        self.tmp_path, self.monkeypatch, self.capsys = tmp_path, monkeypatch, capsys
        self.outbox = tmp_path / "outbox"
        self.outbox.mkdir()
        spec = importlib.util.spec_from_file_location("psc_under_test", CHECKER)
        self.psc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.psc)
        monkeypatch.setattr(self.psc, "OUTBOX", str(self.outbox))
        self.recipient_unreachable()

    def put(self, rel, data):
        path = self.outbox / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def _stub(self, body):
        script = self.tmp_path / "stub_recipient.sh"
        script.write_text("#!/bin/sh\n" + body)
        script.chmod(0o755)
        self.monkeypatch.setattr(self.psc, "PCSH", str(script))

    def recipient_unreachable(self):
        self._stub("exit 1\n")

    def recipient_holds(self, *pairs):
        """The recipient lists bare names, as the real query does."""
        listing = self.tmp_path / "listing.txt"
        listing.write_text("".join(f"{name}\t{_sha(data).upper()}\n" for name, data in pairs))
        self._stub(f'cat "{listing}"\n')

    def walk_order(self, backwards):
        real = os.walk

        def ordered(top, *args, **kwargs):
            for root, dirs, names in real(top, *args, **kwargs):
                dirs.sort(reverse=backwards)
                names.sort(reverse=backwards)
                yield root, dirs, names

        self.monkeypatch.setattr(self.psc.os, "walk", ordered)

    def refuse_open(self, path):
        real = builtins.open

        def guarded(target, *args, **kwargs):
            if str(target) == str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(target, *args, **kwargs)

        self.monkeypatch.setattr(self.psc, "open", guarded, raising=False)

    def fail_on_close(self, path):
        """Every byte is read, then closing the file reports an I/O error."""
        real = builtins.open

        class Handle:
            def __init__(self, fh):
                self.fh, self.read = fh, fh.read

            def __enter__(self):
                return self

            def close(self):
                self.fh.close()
                raise OSError(5, "Input/output error", str(path))

            def __exit__(self, *_exc):
                self.close()

        def guarded(target, *args, **kwargs):
            fh = real(target, *args, **kwargs)
            return Handle(fh) if str(target) == str(path) else fh

        self.monkeypatch.setattr(self.psc, "open", guarded, raising=False)

    def refuse_listing(self, path):
        real = os.scandir

        def guarded(target="."):
            if str(target) == str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(target)

        self.monkeypatch.setattr(os, "scandir", guarded)

    def run(self, *flags):
        self.monkeypatch.setattr(sys, "argv", ["passback_send_check.py", *flags])
        rc = self.psc.main()
        cap = self.capsys.readouterr()
        return rc, cap.out, cap.err

    def report(self):
        rc, out, _err = self.run("--json")
        doc = json.loads(out)
        assert doc["exit"] == rc
        return rc, doc


def _rows(out, state):
    """path -> the rest of its line, for every text row that carries this state."""
    found = {}
    for line in out.splitlines():
        head, _sep, rest = line.partition("  — ")
        if head.startswith(f"  ⛔ {state}  "):
            found[head[len(f"  ⛔ {state}  "):]] = rest
    return found


def _states_of(doc, path):
    return [state for state in (*BUCKETS, "unreadable") if path in doc[state]]


@pytest.fixture
def rig(tmp_path, monkeypatch, capsys):
    return Rig(tmp_path, monkeypatch, capsys)


# ── one name, two sub-directories ─────────────────────────────────────────────


@both_orders
@pytest.mark.parametrize("held, other", [("a", "b"), ("b", "a")])
def test_a_shared_name_held_for_one_file_only_is_not_clean(rig, backwards, held, other):
    rig.put("a/note.md", b"from a\n")
    rig.put("b/note.md", b"from b\n")
    rig.recipient_holds(("note.md", f"from {held}\n".encode()))
    rig.walk_order(backwards)
    rc, doc = rig.report()
    assert rc == 2, doc
    assert doc["sent"] == [f"{held}/note.md"]
    assert doc["ambiguous"] == [f"{other}/note.md"]
    assert doc["diverged"] == []


@both_orders
def test_a_shared_name_the_recipient_holds_in_neither_version_is_a_violation(rig, backwards):
    rig.put("a/note.md", b"from a\n")
    rig.put("b/note.md", b"from b\n")
    rig.recipient_holds(("note.md", b"older text\n"))
    rig.walk_order(backwards)
    rc, doc = rig.report()
    assert rc == 1, doc
    assert doc["diverged"] == ["a/note.md", "b/note.md"]


@both_orders
def test_identical_files_sharing_a_name_are_both_sent(rig, backwards):
    rig.put("a/note.md", b"same\n")
    rig.put("b/note.md", b"same\n")
    rig.recipient_holds(("note.md", b"same\n"))
    rig.walk_order(backwards)
    rc, doc = rig.report()
    assert rc == 0, doc
    assert doc["sent"] == ["a/note.md", "b/note.md"]


@both_orders
def test_a_shared_name_the_recipient_lacks_is_not_pushed_for_both(rig, backwards):
    rig.put("a/note.md", b"from a\n")
    rig.put("b/note.md", b"from b\n")
    rig.recipient_holds(("else.md", b"x"))
    rig.walk_order(backwards)
    rc, doc = rig.report()
    assert rc == 0, doc
    assert doc["unsent"] == ["a/note.md", "b/note.md"]


def test_the_undecided_file_is_named_even_when_quiet(rig):
    rig.put("a/note.md", b"from a\n")
    rig.put("b/note.md", b"from b\n")
    rig.recipient_holds(("note.md", b"from a\n"))
    rc, out, _err = rig.run("--quiet")
    assert rc == 2
    assert "b/note.md" in out
    assert "a/note.md" not in out


@both_orders
def test_every_file_lands_in_exactly_one_bucket(rig, backwards):
    planted = {
        "a/note.md": b"1", "b/note.md": b"2", "c/note.md": b"3",
        "top.md": b"4", "a/gone.md": b"5", "b/REPLY_2026-07-01.md": b"6", "c/changed.md": b"7",
    }
    for rel, data in planted.items():
        rig.put(rel, data)
    rig.recipient_holds(("note.md", b"2"), ("top.md", b"4"), ("changed.md", b"old"))
    rig.walk_order(backwards)
    _rc, doc = rig.report()
    landed = [rel for bucket in BUCKETS for rel in doc.get(bucket, [])]
    assert sorted(landed) == sorted(planted)


# ── a file that could not be read ─────────────────────────────────────────────


@pytest.fixture(params=["permission", "dangling-link", "directory"])
def unread(request, rig):
    """One readable, matching file and one path that cannot be read. Returns the latter's key."""
    rig.put("ok.md", b"fine\n")
    rig.recipient_holds(("ok.md", b"fine\n"))
    if request.param == "permission":
        rig.refuse_open(rig.put("sub/locked.md", b"secret\n"))
        return "sub/locked.md"
    if request.param == "dangling-link":
        (rig.outbox / "sub").mkdir()
        (rig.outbox / "sub" / "gone.md").symlink_to(rig.tmp_path / "no-such-file")
        return "sub/gone.md"
    rig.put("shut/inside.md", b"unseen\n")
    rig.refuse_listing(rig.outbox / "shut")
    return "shut"


def test_an_unread_path_is_listed_and_exits_2(rig, unread):
    rc, doc = rig.report()
    assert rc == 2, doc
    assert list(doc["unreadable"]) == [unread]
    assert doc["sent"] == ["ok.md"]


def test_an_unread_path_is_named_even_when_quiet(rig, unread):
    rc, out, _err = rig.run("--quiet")
    assert rc == 2
    assert unread in out


def test_an_unread_path_does_not_hide_a_diverged_file(rig, unread):
    rig.put("changed.md", b"new\n")
    rig.recipient_holds(("ok.md", b"fine\n"), ("changed.md", b"old\n"))
    rc, out, _err = rig.run("--quiet")
    assert rc == 2, "not everything was checked, and 2 dominates 1"
    assert "DIVERGED  changed.md" in out
    assert unread in out


def test_an_unread_path_is_named_when_the_recipient_is_unreachable(rig, unread):
    rig.recipient_unreachable()
    rc, _out, err = rig.run()
    assert rc == 2
    assert unread in err


def test_an_outbox_with_nothing_readable_names_what_it_could_not_read(rig):
    rig.refuse_open(rig.put("only.md", b"x"))
    rc, _out, err = rig.run()
    assert rc == 2
    assert "only.md" in err


def test_a_file_that_fails_on_close_is_unreadable_and_nothing_else(rig):
    rig.fail_on_close(rig.put("sub/note.md", b"text\n"))
    rig.put("ok.md", b"fine\n")
    rig.recipient_holds(("note.md", b"text\n"), ("ok.md", b"fine\n"))
    rc, doc = rig.report()
    assert rc == 2, doc
    assert _states_of(doc, "sub/note.md") == ["unreadable"]
    assert _states_of(doc, "ok.md") == ["sent"]


def test_an_unread_path_is_in_no_other_state(rig, unread):
    _rc, doc = rig.report()
    assert _states_of(doc, unread) == ["unreadable"]


def test_the_reason_a_path_was_not_read_is_printed(rig):
    rig.refuse_open(rig.put("sub/locked.md", b"x"))
    rig.put("shut/inside.md", b"x")
    rig.refuse_listing(rig.outbox / "shut")
    (rig.outbox / "sub" / "gone.md").symlink_to(rig.tmp_path / "no-such-file")
    rig.put("ok.md", b"fine\n")
    rig.recipient_holds(("ok.md", b"fine\n"))
    _rc, out, _err = rig.run("--quiet")
    rows = _rows(out, "UNREADABLE")
    assert sorted(rows) == ["shut", "sub/gone.md", "sub/locked.md"]
    assert rows["shut"].startswith("Permission denied;")
    assert rows["sub/locked.md"].startswith("Permission denied;")
    assert rows["sub/gone.md"].startswith("No such file or directory;")


# ── an unread file that shares its name with a readable one ───────────────────


def test_a_readable_file_is_not_called_diverged_when_the_match_may_be_unread(rig):
    """The recipient may hold the copy that could not be read. DIVERGED would invite overwriting it."""
    rig.refuse_open(rig.put("a/note.md", b"the one that was sent\n"))
    rig.put("b/note.md", b"from b\n")
    rig.put("c/note.md", b"from c\n")
    rig.recipient_holds(("note.md", b"the one that was sent\n"))
    rc, doc = rig.report()
    assert rc == 2, doc
    assert doc["diverged"] == []
    assert doc["ambiguous"] == ["b/note.md", "c/note.md"]
    rc, out, _err = rig.run("--quiet")
    assert rc == 2
    rows = _rows(out, "AMBIGUOUS")
    assert sorted(rows) == ["b/note.md", "c/note.md"]
    assert all("a/note.md" in rest for rest in rows.values()), out


@pytest.mark.parametrize("obstacle", ["other-name", "directory", "directory-of-the-same-name"])
def test_control_only_an_unread_file_of_the_same_name_makes_a_difference_ambiguous(rig, obstacle):
    rig.put("b/note.md", b"new\n")
    if obstacle == "other-name":
        rig.refuse_open(rig.put("a/else.md", b"x"))
    else:
        shut = "a" if obstacle == "directory" else "a/note.md"
        rig.put(f"{shut}/inside.md", b"x")
        rig.refuse_listing(rig.outbox / shut)
    rig.recipient_holds(("note.md", b"old\n"))
    rc, doc = rig.report()
    assert rc == 2, doc
    assert doc["diverged"] == ["b/note.md"]
    assert doc["ambiguous"] == []


def test_control_an_unread_file_of_the_same_name_changes_neither_a_match_nor_an_absence(rig):
    rig.refuse_open(rig.put("a/note.md", b"x"))
    rig.put("b/note.md", b"held\n")
    rig.put("b/gone.md", b"not held\n")
    (rig.outbox / "a" / "gone.md").symlink_to(rig.tmp_path / "no-such-file")
    rig.recipient_holds(("note.md", b"held\n"))
    rc, doc = rig.report()
    assert rc == 2, doc
    assert doc["sent"] == ["b/note.md"]
    assert doc["unsent"] == ["b/gone.md"]
    assert doc["ambiguous"] == doc["diverged"] == []


# ── what the text report says ─────────────────────────────────────────────────


def test_an_ambiguous_and_a_diverged_file_are_both_printed_when_quiet(rig):
    rig.put("a/deep/note.md", b"from a\n")
    rig.put("b/deep/note.md", b"from b\n")
    rig.put("c/deep/changed.md", b"new\n")
    rig.recipient_holds(("note.md", b"from a\n"), ("changed.md", b"old\n"))
    rc, out, _err = rig.run("--quiet")
    assert rc == 2
    assert list(_rows(out, "AMBIGUOUS")) == ["b/deep/note.md"]
    assert list(_rows(out, "DIVERGED")) == ["c/deep/changed.md"]


def test_text_rows_carry_the_exact_path_from_the_outbox(rig):
    rig.refuse_open(rig.put("c/deep/locked.md", b"x"))
    rig.put("d/deep/unsent.md", b"x")
    rig.put("ok.md", b"fine\n")
    rig.recipient_holds(("ok.md", b"fine\n"))
    _rc, out, _err = rig.run()
    assert list(_rows(out, "UNREADABLE")) == ["c/deep/locked.md"]
    assert "      · d/deep/unsent.md" in out.splitlines()


def test_an_empty_outbox_is_unmeasured(rig):
    rig.recipient_holds(("else.md", b"x"))
    rc, _out, err = rig.run()
    assert rc == 2
    assert "nothing was checked" in err


def test_many_not_pushed_files_still_exit_0(rig):
    """The not-pushed set is a printed scope limit, whatever its size."""
    for i in range(40):
        rig.put(f"replies/{i:02d}.md", b"x")
    rig.put("ok.md", b"fine\n")
    rig.recipient_holds(("ok.md", b"fine\n"))
    rc, out, _err = rig.run()
    assert rc == 0, out
    assert "NOT-PUSHED 40 file(s)" in out


# ── controls ──────────────────────────────────────────────────────────────────


def test_control_a_distinct_name_in_a_sub_directory_still_matches(rig):
    rig.put("replies/one.md", b"1")
    rig.put("two.md", b"2")
    rig.recipient_holds(("one.md", b"1"), ("two.md", b"2"))
    rc, _out, _err = rig.run()
    assert rc == 0


def test_control_a_distinct_name_that_differs_is_a_violation(rig):
    rig.put("replies/one.md", b"1")
    rig.recipient_holds(("one.md", b"0"))
    rc, out, _err = rig.run("--quiet")
    assert rc == 1
    assert "one.md" in out


def test_control_only_the_file_name_decides_pre_convention(rig):
    """A dated sub-directory must not move a file out of the NOT-PUSHED list."""
    rig.put("2026-07-01/plain.md", b"1")
    rig.put("replies/REPLY_2026-07-01.md", b"2")
    rig.recipient_holds(("else.md", b"x"))
    rc, doc = rig.report()
    assert rc == 0
    assert [os.path.basename(p) for p in doc["unsent"]] == ["plain.md"]
    assert [os.path.basename(p) for p in doc["unverifiable_pre_convention"]] == ["REPLY_2026-07-01.md"]
