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
