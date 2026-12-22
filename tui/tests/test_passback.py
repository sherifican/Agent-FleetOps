"""orchestrator-authored gate for Wave 5 — the peer orchestrator passback inbox source.
Pure headless reader (glob + mtime + a small seen-state JSON); no textual. Never raises."""
import os
import json
import signal
import time
from contextlib import contextmanager

import pytest

from fleet_tui.sources import passback


def _mk(path, text, mtime):
    with open(path, "w") as f:
        f.write(text)
    os.utime(path, (mtime, mtime))


def _wire(tmp_path, monkeypatch):
    docs = tmp_path / "Documents"; docs.mkdir()
    pc = tmp_path / "pc-passback"; pc.mkdir()
    seen = tmp_path / "seen.json"
    monkeypatch.setattr(passback, "DOCS_GLOB", str(docs / "PASSBACK_*.md"))
    monkeypatch.setattr(passback, "PC_GLOB", str(pc / "PC_CLAUDE_*.md"))
    monkeypatch.setattr(passback, "SEEN_FILE", str(seen))
    return docs, pc, seen


def test_newest_first_and_title_extraction(tmp_path, monkeypatch):
    docs, pc, _ = _wire(tmp_path, monkeypatch)
    now = time.time()
    _mk(docs / "PASSBACK_a.md", "# Title A heading\n\nbody", now - 300)
    _mk(pc / "PC_CLAUDE_b.md", "\n\nfirst non-empty line B\n", now - 100)   # no heading → first non-empty
    _mk(docs / "PASSBACK_c.md", "# Title C\n", now - 50)                    # newest
    items = passback.list_passback()
    assert [i["title"] for i in items] == ["Title C", "first non-empty line B", "Title A heading"]
    assert all("path" in i and "age" in i and "new" in i for i in items)


def test_new_flag_and_ack(tmp_path, monkeypatch):
    docs, pc, seen = _wire(tmp_path, monkeypatch)
    now = time.time()
    _mk(docs / "PASSBACK_x.md", "# X", now - 10)
    items = passback.list_passback()
    assert items[0]["new"] is True                 # never seen → new
    passback.mark_seen(items[0]["path"])           # ack it
    assert passback.list_passback()[0]["new"] is False
    # modifying the file after it was seen → new again
    _mk(docs / "PASSBACK_x.md", "# X v2", now + 100)
    assert passback.list_passback()[0]["new"] is True


def test_mark_all_seen(tmp_path, monkeypatch):
    docs, pc, _ = _wire(tmp_path, monkeypatch)
    now = time.time()
    _mk(docs / "PASSBACK_1.md", "# one", now - 20)
    _mk(pc / "PC_CLAUDE_2.md", "# two", now - 10)
    assert passback.new_count() == 2
    passback.mark_all_seen()
    assert passback.new_count() == 0
    assert len(passback.list_passback()) == 2      # still visible, just not "new"


def test_missing_dirs_and_corrupt_seen_never_raise(tmp_path, monkeypatch):
    # globs point at nonexistent dirs; seen file is corrupt
    monkeypatch.setattr(passback, "DOCS_GLOB", str(tmp_path / "nope" / "PASSBACK_*.md"))
    monkeypatch.setattr(passback, "PC_GLOB", str(tmp_path / "nope2" / "PC_CLAUDE_*.md"))
    seen = tmp_path / "corrupt.json"; seen.write_text("{not json")
    monkeypatch.setattr(passback, "SEEN_FILE", str(seen))
    assert passback.list_passback() == []
    assert passback.new_count() == 0
    passback.mark_all_seen()                        # must not raise even with nothing to mark


def _new():
    return {item["name"]: item["new"] for item in passback.list_passback()}


@pytest.fixture(params=["mark_all_seen", "mark_seen"])
def mark(request):
    """Both ways to mark the one file as seen."""
    return passback.mark_all_seen if request.param == "mark_all_seen" else lambda: passback.mark_seen(passback.list_passback()[0]["path"])


@pytest.mark.parametrize("shift", [0, -500, 500], ids=["same-time", "older", "newer"])
def test_other_content_is_new_whatever_the_file_time_says(tmp_path, monkeypatch, mark, shift):
    """Only a later time counted, so a file replaced by an older one never showed as new."""
    docs, _, _ = _wire(tmp_path, monkeypatch)
    now = time.time()
    _mk(docs / "PASSBACK_x.md", "# X\n" + "a" * 9000 + "1", now)
    mark()
    assert _new() == {"PASSBACK_x.md": False} and passback.new_count() == 0
    time.sleep(0.02)             # as below
    _mk(docs / "PASSBACK_x.md", "# X\n" + "a" * 9000 + "2", now + shift)     # same size, same title, one other character
    assert _new() == {"PASSBACK_x.md": True} and passback.new_count() == 1
    mark()
    assert _new() == {"PASSBACK_x.md": False}


def test_the_same_content_with_another_time_is_not_new(tmp_path, monkeypatch, mark):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    _mk(docs / "PASSBACK_x.md", "# X", 1000)
    mark()
    _mk(docs / "PASSBACK_x.md", "# X", 2000)
    assert _new() == {"PASSBACK_x.md": False}


def test_a_file_never_seen_is_new_even_with_the_time_zero(tmp_path, monkeypatch):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    _mk(docs / "PASSBACK_x.md", "# X", 0)
    assert _new() == {"PASSBACK_x.md": True}


def test_the_seen_file_of_an_earlier_version_keeps_its_marks_and_takes_the_contents(tmp_path, monkeypatch):
    """The first time after the update nothing seen comes back as new; once the list was opened, the content decides."""
    docs, _, seen = _wire(tmp_path, monkeypatch)
    times = {}
    for name, was in (("seen", 1000), ("changed-since", 900), ("never-seen", None)):
        path = docs / f"PASSBACK_{name}.md"
        _mk(path, "# " + name, 1000)
        if was is not None:
            times[str(path)] = was
    seen.write_text(json.dumps({**times, "/gone.md": 5.5}))
    assert _new() == {"PASSBACK_seen.md": False, "PASSBACK_changed-since.md": True, "PASSBACK_never-seen.md": True}
    assert json.loads(seen.read_text()) == {**times, "/gone.md": 5.5}         # looking at the marks writes nothing
    passback.mark_all_seen()
    assert set(_new().values()) == {False} and json.loads(seen.read_text())["/gone.md"] == 5.5
    _mk(docs / "PASSBACK_seen.md", "# replaced", 500)
    assert _new() == {"PASSBACK_seen.md": True, "PASSBACK_changed-since.md": False, "PASSBACK_never-seen.md": False}


def test_a_file_that_cannot_be_read_stays_in_the_list_and_can_be_marked(tmp_path, monkeypatch, mark):
    docs, _, seen = _wire(tmp_path, monkeypatch)
    path = docs / "PASSBACK_x.md"
    _mk(path, "# X", 1000)
    mark()
    path.chmod(0)
    assert _new() == {"PASSBACK_x.md": True}          # nobody knows whether it is still what was seen
    mark()
    assert _new() == {"PASSBACK_x.md": False} and json.loads(seen.read_text()) == {str(path): "unread:1000.0"}
    os.utime(path, (500, 500))
    assert _new() == {"PASSBACK_x.md": True}


@pytest.mark.parametrize("shift", [0, -500, 500], ids=["same-time", "older", "newer"])
def test_a_file_marked_while_it_could_not_be_read_is_new_once_it_can(tmp_path, monkeypatch, mark, shift):
    """Its time stood for it, so content that nobody had seen was not new unless its time was later."""
    docs, _, _ = _wire(tmp_path, monkeypatch)
    path = docs / "PASSBACK_x.md"
    _mk(path, "# X", 1000)
    path.chmod(0)
    mark()
    assert _new() == {"PASSBACK_x.md": False}
    path.chmod(0o600)
    _mk(path, "# Y", 1000 + shift)
    assert _new() == {"PASSBACK_x.md": True}
    mark()
    assert _new() == {"PASSBACK_x.md": False}


def test_a_file_that_was_gone_when_it_was_marked_is_new_when_it_comes_back(tmp_path, monkeypatch):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    passback.mark_seen(str(docs / "PASSBACK_x.md"))
    _mk(docs / "PASSBACK_x.md", "# X", 1000)
    assert _new() == {"PASSBACK_x.md": True}


@pytest.fixture
def hashed(monkeypatch):
    """The names of the files whose whole content was read, in order."""
    names, real = [], passback.hashlib.file_digest

    def digest(f, name):
        names.append(os.path.basename(f.name))
        return real(f, name)
    monkeypatch.setattr(passback.hashlib, "file_digest", digest)
    monkeypatch.setattr(passback, "_digests", {}, raising=False)
    return names


def test_a_file_is_hashed_again_only_after_a_change(tmp_path, monkeypatch, hashed):
    """Every refresh read every file in full."""
    docs, _, _ = _wire(tmp_path, monkeypatch)
    for name in "ab":
        _mk(docs / f"PASSBACK_{name}.md", "# " + name, 1000)
    for _ in range(3):
        assert _new() == {"PASSBACK_a.md": True, "PASSBACK_b.md": True}
    passback.mark_all_seen()
    assert _new() == {"PASSBACK_a.md": False, "PASSBACK_b.md": False}
    assert sorted(hashed) == ["PASSBACK_a.md", "PASSBACK_b.md"]


@pytest.mark.parametrize("change", ["text", "text-old-time", "replaced-old-time", "longer", "time", "link"])
def test_control_every_change_of_a_file_is_noticed(tmp_path, monkeypatch, change):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    path = docs / "PASSBACK_x.md"
    _mk(tmp_path / "one", "# X1", 1000)
    _mk(tmp_path / "two", "# X2", 1000)
    path.symlink_to(tmp_path / "one") if change == "link" else _mk(path, "# X1", 1000)
    passback.mark_all_seen()
    assert _new() == {"PASSBACK_x.md": False}
    time.sleep(0.02)             # more than a tick of the clock that older kernels take ctime from
    if change == "link":
        path.unlink()
        path.symlink_to(tmp_path / "two")
    elif change == "replaced-old-time":
        os.replace(tmp_path / "two", path)
    else:
        _mk(path, {"longer": "# X1 and more", "time": "# X1"}.get(change, "# X2"), 2000 if change in ("text", "time") else 1000)
    assert _new() == {"PASSBACK_x.md": change != "time"} == _new()


def test_the_digest_of_a_file_that_is_gone_is_forgotten(tmp_path, monkeypatch, hashed):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    for name in "abc":
        _mk(docs / f"PASSBACK_{name}.md", "# " + name, 1000)
    passback.list_passback()
    assert len(passback._digests) == 3
    (docs / "PASSBACK_a.md").unlink()
    (docs / "PASSBACK_b.md").unlink()
    (docs / "PASSBACK_b.md").symlink_to(tmp_path / "nowhere")     # still in the folder, but nothing behind it
    passback.list_passback()
    assert list(passback._digests) == [str(docs / "PASSBACK_c.md")]


def test_control_a_file_that_may_no_longer_be_read_has_no_digest(tmp_path, monkeypatch):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    path = docs / "PASSBACK_x.md"
    _mk(path, "# X", 1000)
    assert passback.list_passback()[0]["key"] != "unread:1000.0"
    path.chmod(0)
    assert passback.list_passback()[0]["key"] == "unread:1000.0"


@contextmanager
def _at_most(seconds):
    """Fail instead of waiting for ever. A BaseException, as the readers swallow every other."""
    class TooLong(BaseException):
        pass

    def stop(*args):
        raise TooLong
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    except TooLong:
        pytest.fail(f"still reading after {seconds} s")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


@pytest.mark.parametrize("kind", ["device", "pipe", "link-to-a-pipe"])
def test_what_is_no_regular_file_is_listed_by_name_and_never_read(tmp_path, monkeypatch, mark, kind):
    """A link to /dev/zero was read without end, and a pipe waited for a writer."""
    docs, _, seen = _wire(tmp_path, monkeypatch)
    path = docs / "PASSBACK_x.md"
    if kind == "device":
        path.symlink_to("/dev/zero")
    elif kind == "pipe":
        os.mkfifo(path)
    else:
        os.mkfifo(tmp_path / "pipe")
        path.symlink_to(tmp_path / "pipe")
    with _at_most(2):
        item, = passback.list_passback()
        assert (item["title"], item["new"]) == ("PASSBACK_x", True)
        mark()
        assert _new() == {"PASSBACK_x.md": False}
    # and not the digest of nothing, which is what a pipe without a writer gives
    assert json.loads(seen.read_text()) == {str(path): f"unread:{os.stat(path).st_mtime}"}


def test_control_a_link_to_a_regular_file_is_read(tmp_path, monkeypatch, mark):
    docs, _, _ = _wire(tmp_path, monkeypatch)
    _mk(tmp_path / "there", "# There", 1000)
    (docs / "PASSBACK_x.md").symlink_to(tmp_path / "there")
    assert [item["title"] for item in passback.list_passback()] == ["There"]
    mark()
    _mk(tmp_path / "there", "# Then", 1000)
    assert _new() == {"PASSBACK_x.md": True}


def test_a_read_that_fails_early_leaves_no_descriptor_open(tmp_path, monkeypatch):
    path = tmp_path / "x.md"
    path.write_text("# X")
    called = []

    def fail(fd):
        called.append(fd)
        raise OSError(5, "Input/output error")
    before = os.listdir("/proc/self/fd")
    with monkeypatch.context() as patch:
        patch.setattr(passback.os, "fstat", fail)
        for _ in range(5):
            assert passback._content(path) is None and passback._title(path) == "x"
    assert len(called) == 10 and len(os.listdir("/proc/self/fd")) == len(before)
