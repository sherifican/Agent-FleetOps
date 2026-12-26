"""Gate for the INPUTS guard/one_writer_gate.py decides from: the file listing, the
environment its git calls inherit, the spelling of a claim, the lock file it reads, and the
liveness of a holder.

Each red case is labelled with the direction the fault pushed the verdict:
    HIDDEN         a foreign file existed and the refusal did not name it, or let it pass
    RETARGETED     the gate read, or locked, a repository other than the one it was given
    FALSE REFUSAL  the job's own claimed file was refused as foreign
    BROKEN LOCK    a lock whose holder was not shown to be gone was reported stale, or cleared
    NOT MEASURED   something that could not be read was answered as free, or as a violation
Tests named `test_control_*` hold behaviour that was already right and must stay right.

Holder liveness is exercised only with `os.kill` patched, or on this process and on child
processes this file started and reaped itself. Nothing here signals another process.

Runs two ways: under pytest and standalone —
`python3 guard/tests/test_one_writer_gate_inputs.py`.
"""
import errno
import contextlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import one_writer_gate as gate  # noqa: E402

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "one_writer_gate.py")

# Every git call in this file, the gate's included, starts from an environment with no
# inherited GIT_* variable, so a fixture never lands in whatever repository the caller's
# environment points at, and without the user's git configuration, so an ignore rule or a
# setting on this machine cannot change a result. XDG_CONFIG_HOME is needed as well as the
# two config files: git reads `git/ignore` under it with no configuration at all.
_ISOLATED = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
_ISOLATED.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                 XDG_CONFIG_HOME=os.devnull)
_ENV = dict(_ISOLATED, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
_PATCH = mock.patch.dict(os.environ, _ISOLATED, clear=True)


def setup_function(_fn=None):
    _PATCH.start()


def teardown_function(_fn=None):
    _PATCH.stop()


def _git(d, *a):
    return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True,
                          env=_ENV, check=True).stdout


def _write(*parts, text="x\n"):
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _repo(parent, name="repo"):
    d = os.path.join(os.path.realpath(parent), name)
    os.makedirs(d)
    _git(d, "init", "-q")
    _write(d, "mine.txt", text="committed\n")
    _git(d, "add", "mine.txt")
    _git(d, "commit", "-qm", "base")
    return d


def _plant_lock(d, pid=4242, raw=None):
    """A lock file as another process would have left it."""
    path = os.path.join(d, ".git", gate.LOCK_NAME)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"owner": "job-a", "scope": [], "pid": pid, "created": 0.0})
                 if raw is None else raw)
    return path


def _kill_raises(exc):
    return mock.patch.object(gate.os, "kill", side_effect=exc)


# ── the file listing ────────────────────────────────────────────────────────────────────
def test_a_foreign_file_in_a_new_directory_is_named():
    """HIDDEN: git's default listing collapses a new directory to one `new/` entry, so the
    refusal named a directory and not the file outside the claim."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, "new", "mine.py")
        _write(d, "new", "theirs.py")
        rc, foreign, _ = gate.check(d, ["new/mine.py"])
    assert rc == 1
    assert foreign == ["new/theirs.py"], (
        "the refusal must name the file outside the claim, and only it: %r" % foreign)


def test_a_new_directory_holding_only_claimed_files_proceeds():
    """FALSE REFUSAL: the same collapse refused a job whose new directory was all its own."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, "new", "deep", "mine.py")
        rc, foreign, _ = gate.check(d, ["new/deep/mine.py"])
    assert rc == 0, "every new file is claimed, yet %r was refused" % foreign


def test_a_repository_setting_cannot_hide_new_files():
    """HIDDEN: `status.showUntrackedFiles=no` in the repository's config made a tree with
    another job's new file read as clean."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _git(d, "config", "status.showUntrackedFiles", "no")
        _write(d, "theirs.py")
        rc, foreign, _ = gate.check(d, [])
    assert (rc, foreign) == (1, ["theirs.py"])


def test_a_name_that_is_not_text_refuses_and_leaves_no_lock_behind():
    """A name that is not valid UTF-8 raised out of the listing, after the lock was taken
    and before it was given back. Listing every new file makes such names easier to meet."""
    raw = [b"caf\xe9.txt", b"new/caf\xe9.txt"]
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        os.makedirs(os.path.join(d, "new"))
        try:
            for name in raw:
                with open(os.path.join(os.fsencode(d), name), "wb"):
                    pass
        except OSError:
            return      # this filesystem only stores UTF-8 names; nothing to exercise
        p = subprocess.run([sys.executable, CLI, "--repo", d, "--acquire", "--owner", "j"],
                           capture_output=True, text=True,
                           env=dict(_ENV, PYTHONIOENCODING="utf-8:strict"))
        locked = os.path.exists(os.path.join(d, ".git", gate.LOCK_NAME))
        assert p.returncode == 1 and "Traceback" not in p.stderr, p.stderr
        rc_claimed, foreign, _ = gate.check(d, [os.fsdecode(name) for name in raw])
    assert "new/caf" in p.stdout, "the refusal must name the file: %r" % p.stdout
    assert not locked, "a refused transaction left its lock behind"
    assert rc_claimed == 0, "the job's own file was refused: %r" % foreign


def test_control_an_ignored_file_stays_out_of_scope():
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, ".git", "info", "exclude", text="build/\n")
        _write(d, "build", "out.o")
        rc, foreign, _ = gate.check(d, [])
    assert (rc, foreign) == (0, [])


@contextlib.contextmanager
def _mode(mode, *paths):
    """`paths` with these permissions, and back afterwards so that they can be removed."""
    if os.geteuid() == 0:
        raise unittest.SkipTest("run as root, which may read a directory of any mode")
    for path in paths:
        os.chmod(path, mode)
    try:
        yield
    finally:
        for path in reversed(paths):
            os.chmod(path, 0o755)


def _lock_file(d):
    return os.path.join(d, ".git", gate.LOCK_NAME)


def test_a_directory_git_may_not_read_is_cannot_check_and_is_named():
    """NOT MEASURED: git warns, lists the rest and reports success, so a changed file below
    the directory was not counted and the job proceeded."""
    wrong = {}
    for name, mode, plant in (
            ("a new file", 0, lambda d: _write(d, "secret", "theirs.py")),
            ("a changed file", 0, lambda d: _write(d, "secret", "old.py", text="changed\n")),
            # Its names can be read and nothing behind them: only the tracked file is skipped.
            ("a changed file, mode 400", 0o400,
             lambda d: _write(d, "secret", "old.py", text="changed\n")),
            # Ignored directories are not opened, and the tracked file is still the ledger's.
            ("a changed file, directory ignored", 0,
             lambda d: (_write(d, "secret", "old.py", text="changed\n"),
                        _write(d, ".git", "info", "exclude", text="secret/\n")))):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            _write(d, "secret", "old.py")
            _git(d, "add", "-A")
            _git(d, "commit", "-qm", "secret")
            plant(d)
            _write(d, "theirs too.py")      # a mixed run: what was not measured comes first
            with _mode(mode, os.path.join(d, "secret")):
                got = {"preflight": _cli(d), "--acquire": _cli(d, "--acquire"),
                       "claimed": _cli(d, "--acquire", "--claim", "secret/old.py",
                                       "secret/theirs.py", "theirs too.py")}
                three = gate.check(d, [])
            for call, (rc, out) in got.items():
                if (rc != 2 or "CANNOT CHECK" not in out
                        or out.count("'secret/' could not be read (Permission denied)") != 1):
                    wrong[(name, call)] = (rc, out)
            if three != (2, [], []) or os.path.lexists(_lock_file(d)):
                wrong[name] = (three, "lock left: %r" % os.path.lexists(_lock_file(d)))
    assert not wrong, wrong


def test_every_directory_git_may_not_read_is_named_as_it_is_called():
    """The names git's warning puts into its line as they are, a line break and a quote
    included, the top of the tree, and a directory below the one given."""
    names = ["plain", "two\nlines", "it's': odd", os.fsdecode(b"caf\xe9"), "sub/deep"]
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        try:
            for name in names:
                os.makedirs(os.path.join(d, name))
        except OSError:
            names = [n for n in names if n.isascii()]
        with _mode(0, *[os.path.join(d, n) for n in names]):
            for start in (d, os.path.join(d, "sub")):
                rc, out = _cli(start)
                missing = [n for n in names if gate.quoted(n + "/") + " could not" not in out]
                assert rc == 2 and not missing, (start, rc, missing, out)
        with _mode(0o300, d):
            rc, out = _cli(d)
    assert rc == 2 and "'.' could not be read" in out, (rc, out)


def test_a_name_that_reads_like_a_message_of_git_is_not_taken_for_one():
    """NOT MEASURED: git names a tracked file it cannot look at with no words of its own, so
    below a directory called `warning: archive` the line looked like a harmless warning. The
    same for a line break in a name, which starts a new line there. A path can also be spelled
    exactly like such a message. Asked from the top and from a directory below it."""
    lost = {}
    cases = [("archive", "old.py"), ("warning: archive", "old.py"), ("error: archive", "old.py"),
             ("fatal: archive", "old.py"), ("warning: archive/sub", "old.py"),
             ("warning: its 'old' archive", "old.py"), ("warning: unable to access 'x", "y'"),
             ("warning: unable to access 'x/sub", "y'"),
             ("a\nwarning: archive", "old.py"), ("archive", "old\n")]
    cases += [("a\n%s: cannot exec 'x" % word, "y'") for word in ("warning", "error", "fatal")]
    with tempfile.TemporaryDirectory() as t:
        for n, (parent, name) in enumerate(cases):
            for ignored in (False, True):       # ignored: then git has only this one line
                d = _repo(t, "repo %d %s" % (n, ignored))
                try:
                    _write(d, parent, name)
                except OSError:
                    continue        # this filesystem has no such names
                _git(d, "add", "-A")
                _git(d, "commit", "-qm", "archive")
                _write(d, parent, name, text="changed\n")
                if ignored:
                    _write(d, ".git", "info", "exclude", text="*\n")
                with _mode(0o400, os.path.join(d, parent.split("/")[0])):
                    os.mkdir(os.path.join(d, "below"))
                    for start in (d, os.path.join(d, "below")):
                        rc, out = _cli(start)
                        if rc != 2 or "could not be read (Permission denied)" not in out:
                            lost[(parent, name, ignored, start)] = (rc, out)
        for n, (parent, name, shown) in enumerate((
                ("warning: its 'old' archive", "old.py", "warning: its 'old' archive/"),
                ("warning: unable to access 'x", "y'", "sub/warning: unable to access 'x/"))):
            d, sub = _repo(t, "above%d" % n), _repo(t, "sub%d" % n)
            _write(sub, parent, name)
            _git(sub, "add", "-A")
            _git(sub, "commit", "-qm", "archive")
            _git(d, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", sub, "sub")
            _git(d, "commit", "-qm", "sub")
            old = _write(d, "sub", parent, name, text="changed\n")
            with _mode(0o400, os.path.dirname(old)):
                rc, out = _cli(d)
            if rc != 2 or gate.quoted(shown) + " could not be read" not in out:
                lost[("in a submodule", parent)] = (rc, out)
        # Repositories git looks into and leaves out of its list of the tracked files.
        for word in ("warning", "error", "fatal"):
            parent = "%s: cannot exec 'x" % word
            sub = _repo(t, "%s sub" % word)
            _write(sub, parent, "y'")
            _git(sub, "add", "-A")
            _git(sub, "commit", "-qm", "archive")
            for kind in ("not active", "not in .gitmodules"):
                d = _repo(t, "%s %s" % (word, kind))
                if kind == "not active":
                    _git(d, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add",
                         sub, "sub")
                    _git(d, "config", "submodule.sub.active", "false")
                else:
                    _git(t, "clone", "-q", sub, os.path.join(d, "sub"))
                    _git(d, "add", "sub")
                _git(d, "commit", "-qm", "sub")
                old = _write(d, "sub", parent, "y'", text="changed\n")
                with _mode(0o400, os.path.dirname(old)):
                    rc, out = _cli(d)
                if rc != 2 or "'sub/' could not be read (a repository of its own" not in out:
                    lost[(kind, word)] = (rc, out)
    assert not lost, lost


def test_control_a_submodule_that_was_never_fetched_is_no_repository_to_look_into():
    """Its directory is there and empty, and git does not look into it either."""
    with tempfile.TemporaryDirectory() as t:
        above, sub, d = _repo(t, "above"), _repo(t, "sub"), os.path.join(t, "clone")
        _git(above, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", sub, "sub")
        _git(above, "commit", "-qm", "sub")
        _git(t, "clone", "-q", above, d)
        assert os.listdir(os.path.join(d, "sub")) == [], "the submodule was fetched"
        with _mode(0, _write(d, ".git", "info", "exclude")):
            said = subprocess.run(["git", "-C", d, "status"], capture_output=True, text=True,
                                  env=dict(_ENV, LC_ALL="C")).stderr
            clean = gate.check(d, [])
            _write(d, "theirs.py")
            dirty = gate.check(d, [])
    assert "unable to access '.git/info/exclude': Permission denied" in said, said
    assert clean == (0, [], []) and dirty[:2] == (1, ["theirs.py"]), (clean, dirty)


def test_control_a_message_of_git_is_harmless_where_every_file_can_be_looked_at():
    """Whatever else is there: a directory whose name begins like the message, a deleted file,
    and a directory with a file in its place."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        for parts in (("gone", "f"), ("replaced", "f")):
            _write(d, *parts)
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", "files")
        exclude = _write(d, ".git", "info", "exclude")
        os.mkdir(os.path.join(d, "warning: unable to access '.git"))
        with _mode(0, exclude):
            said = subprocess.run(["git", "-C", d, "status"], capture_output=True, text=True,
                                  env=dict(_ENV, LC_ALL="C")).stderr
            clean = _cli(d)
            for name in ("gone", "replaced"):
                os.remove(os.path.join(d, name, "f"))
                os.rmdir(os.path.join(d, name))
            _write(d, "replaced")
            rc, foreign, _ = gate.check(d, [])
    assert set(said.splitlines()) == {
        "warning: unable to access '.git/info/exclude': Permission denied"}, said
    assert clean[0] == 0 and "would proceed" in clean[1], clean
    assert (rc, sorted(foreign)) == (1, ["gone/f", "replaced", "replaced/f"]), (rc, foreign)


def test_a_message_that_cannot_be_settled_is_cannot_check():
    """The tracked files are asked for to settle it. That call is a stand-in: an index git
    cannot read stops the listing before it. What a failed call had already printed is no
    answer either."""
    real, got = subprocess.run, {}
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        exclude = _write(d, ".git", "info", "exclude")
        for call in ("--recurse-submodules", "--show-toplevel"):
            def run(argv, *a, **kw):
                if call in argv:
                    return subprocess.CompletedProcess(argv, 128, b"part\0", b"fatal: NO ANSWER\n")
                return real(argv, *a, **kw)

            with _mode(0, exclude), mock.patch.object(gate.subprocess, "run", side_effect=run):
                got[call] = gate.check(d, [])[0], gate._list_dirty(d)[1]
    assert {rc for rc, _ in got.values()} == {2}, got
    assert "fatal: NO ANSWER" in got["--recurse-submodules"][1], got


def test_a_failed_listing_without_a_word_from_git_is_cannot_check():
    """A git that a signal ended has an exit status and nothing to say."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        for reason in ("git gave no reason", ""):
            with mock.patch.object(gate, "_git", lambda *_a, **_k: (-9, "", "")), \
                    mock.patch.object(gate, "_reason", lambda _err: reason):
                got = gate.check(d, []), gate.dirty_entries(d)
            assert got == ((2, [], []), None), (reason, got)
        with _listing_fails(_refused_once)[0]:
            rc, out = _main(d)
    assert rc == 2 and "fatal: THE FIRST REASON" in out, "what git did say is lost: %r" % out


def test_a_directory_with_too_long_a_path_is_cannot_check():
    """NOT MEASURED: git cannot open it, and cuts its warning off before the reason."""
    with tempfile.TemporaryDirectory() as t:
        d, part = _repo(t), "d" * 250
        here = os.open(d, os.O_RDONLY)
        for _ in range(17):         # step by step: the whole path is too long for one call
            os.mkdir(part, dir_fd=here)
            below = os.open(part, os.O_RDONLY, dir_fd=here)
            os.close(here)
            here = below
        os.close(os.open("theirs.py", os.O_CREAT | os.O_WRONLY, dir_fd=here))
        os.close(here)
        rc, out = _cli(d)
    assert rc == 2 and "CANNOT CHECK" in out and part + "/" + part in out, (rc, out[:300])


def test_a_warning_in_another_language_is_understood():
    """NOT MEASURED: git translates its warnings. The catalog here is a planted one, because
    a machine need not have any; the git and the directory are real."""
    catalog = {b"": b"Content-Type: text/plain; charset=UTF-8\n", b"warning: ": b"Warnung: ",
               b"could not open directory '%s'": b"nicht lesbar: '%s'"}
    listed = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split()
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        os.makedirs(os.path.join(d, "secret"))
        os.makedirs(os.path.join(t, "text", "xx", "LC_MESSAGES"))
        texts = sorted(catalog.items())
        tables, data = b"", b""
        for column in (0, 1):
            for pair in texts:
                tables += struct.pack("=2I", len(pair[column]),
                                      28 + 16 * len(texts) + len(data))
                data += pair[column] + b"\0"
        with open(os.path.join(t, "text", "xx", "LC_MESSAGES", "git.mo"), "wb") as fh:
            fh.write(struct.pack("=7I", 0x950412DE, 0, len(texts), 28, 28 + 8 * len(texts),
                                 0, 0) + tables + data)
        env = {"GIT_TEXTDOMAINDIR": os.path.join(t, "text"), "LANGUAGE": "xx"}
        with _mode(0, os.path.join(d, "secret")):
            for name in listed:
                if name.split(".")[0] in ("C", "POSIX"):
                    continue        # never translated
                env["LC_ALL"] = name
                if "nicht lesbar" in subprocess.run(
                        ["git", "-C", d, "status"], capture_output=True, text=True,
                        errors="replace", env=dict(_ENV, **env)).stderr:
                    break
            else:
                raise unittest.SkipTest("git does not translate in any locale found here")
            with mock.patch.dict(os.environ, env):
                rc, out = _cli(d)
    assert rc == 2 and "'secret/' could not be read" in out, (name, rc, out)


def test_control_what_git_need_not_read_and_other_messages_change_nothing():
    """An ignored directory without tracked files is not read. Git's other messages, here
    about an ignore file and from its trace, do not make a listing unusable."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, ".git", "info", "exclude", text="secret/\n")
        _write(d, "secret", "out.o")
        _write(d, "sub", ".gitignore")
        with _mode(0, os.path.join(d, "secret"), os.path.join(d, "sub", ".gitignore")):
            with mock.patch.dict(os.environ, {"GIT_TRACE": "1"}):
                said = subprocess.run(["git", "-C", d, "status"], capture_output=True,
                                      text=True, env=dict(os.environ, LC_ALL="C")).stderr
                rc, foreign, _ = gate.check(d, [])
                claimed = _cli(d, "--claim", "sub/.gitignore")[0]
        # Messages with an error of the system in them, about files that are not the tree's.
        _git(d, "config", "core.fsmonitor", "/nonexistent/hook")
        with mock.patch.dict(os.environ, {"GIT_TRACE": "/nonexistent/trace"}):
            also = subprocess.run(["git", "-C", d, "status"], capture_output=True, text=True,
                                  env=dict(os.environ, LC_ALL="C")).stderr
            still = gate.check(d, [])[:2]
    assert "sub/.gitignore': Permission denied" in said and "trace: " in said, said
    assert (rc, foreign, claimed) == (1, ["sub/.gitignore"], 0)
    assert "/hook': No such file" in also and "for tracing: No such file" in also, also
    assert still == (1, ["sub/.gitignore"]), still


# ── submodules ──────────────────────────────────────────────────────────────────────────
def _nested(t):
    """A repository with the submodule `mid`, which has the submodule `leaf`."""
    leaf, mid, d = _repo(t, "leaf-origin"), _repo(t, "mid-origin"), _repo(t, "top")
    for above, sub, name in ((mid, leaf, "leaf"), (d, mid, "mid")):
        _git(above, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", sub, name)
        _git(above, "commit", "-qm", name)
    _git(d, "-c", "protocol.file.allow=always", "submodule", "--quiet", "update", "--init", "--recursive")
    return d


def _setting(*where):
    """Writes a setting: the directory, then what `git config` is given."""
    return lambda d: _git(os.path.join(d, where[0]), "config", *where[1:])


def _in_gitmodules(directory, name, value):
    """Committed, and the new commit of a submodule too, so that nothing but the setting is new."""
    def put(d):
        where = os.path.join(d, directory)
        _git(where, "config", "-f", ".gitmodules", "submodule.%s.ignore" % name, value)
        _git(where, "commit", "-qam", "ignore")
        if directory:
            _git(d, "add", "-f", directory)
            _git(d, "commit", "-qm", "ignore")
    return put


HIDING = {
    "nothing": lambda d: None,
    ".gitmodules all": _in_gitmodules("", "mid", "all"),
    ".gitmodules dirty": _in_gitmodules("", "mid", "dirty"),
    ".gitmodules untracked": _in_gitmodules("", "mid", "untracked"),
    "submodule.mid.ignore": _setting("", "submodule.mid.ignore", "all"),
    "diff.ignoreSubmodules": _setting("", "diff.ignoreSubmodules", "all"),
    ".gitmodules of the submodule": _in_gitmodules("mid", "leaf", "all"),
    "submodule.leaf.ignore in the submodule": _setting("mid", "submodule.leaf.ignore", "all"),
    "diff.ignoreSubmodules in the submodule": _setting("mid", "diff.ignoreSubmodules", "all"),
    "status.showUntrackedFiles in the submodule": _setting("mid", "status.showUntrackedFiles", "no"),
    "status.showUntrackedFiles in the innermost": _setting("mid/leaf", "status.showUntrackedFiles", "no"),
}


def _new_commit(where):
    _write(where, "mine.txt", text="changed\n")
    _git(where, "commit", "-qam", "new")


CHANGE = {
    "a changed file": lambda where: _write(where, "mine.txt", text="changed\n"),
    "an untracked file": lambda where: _write(where, "theirs.py"),
    "a new commit": _new_commit,
}


def test_a_setting_cannot_hide_a_change_in_a_submodule():
    """HIDDEN: `git status` leaves out what `ignore` or another setting tells it to, and the gate
    said "would proceed". Every place of the setting against every change, in the submodule and
    in the one inside it; and with the setting alone nothing is changed."""
    wrong = {}
    with tempfile.TemporaryDirectory() as t:
        origin = _nested(os.path.realpath(t))
        for n, (where, hide) in enumerate(HIDING.items()):
            quiet = os.path.join(os.path.realpath(t), "quiet %d" % n)
            shutil.copytree(origin, quiet, symlinks=True)
            hide(quiet)
            if gate.check(quiet, []) != (0, [], []):
                wrong[(where, "nothing changed")] = gate.check(quiet, [])
            for at in ("mid", "mid/leaf"):
                for what, change in CHANGE.items():
                    d = os.path.join(os.path.realpath(t), "changed")
                    shutil.copytree(quiet, d, symlinks=True)
                    change(os.path.join(d, at))
                    got = gate._list_dirty(d), gate.check(d, ["mid"])[0]
                    if got != (([(" M", "mid")], ""), 0):
                        wrong[(where, at, what)] = got
                    shutil.rmtree(d)
    assert not wrong, wrong


def test_a_change_hidden_in_a_submodule_refuses_and_takes_no_lock():
    """Asked from the top and from a directory below it, for a change that only the submodule's
    own listing shows."""
    with tempfile.TemporaryDirectory() as t:
        d = _nested(os.path.realpath(t))
        _in_gitmodules("mid", "leaf", "all")(d)
        _write(d, "mid", "leaf", "mine.txt", text="changed\n")
        os.mkdir(os.path.join(d, "below"))
        for start in (d, os.path.join(d, "below")):
            for mode in ([], ["--acquire"]):
                rc, out = _cli(start, *mode)
                assert rc == 1 and "   M  mid\n" in out, (start, mode, rc, out)
                assert gate.held_by(d) is None, (start, mode)


def test_control_a_submodule_that_is_clean_or_not_there_to_read_is_no_change():
    """A clone has only its empty directory; one that was taken away is a deletion, as before."""
    with tempfile.TemporaryDirectory() as t:
        t = os.path.realpath(t)
        d, clone, linked = _nested(t), os.path.join(t, "clone"), os.path.join(t, "linked")
        os.utime(os.path.join(d, "mid", "mine.txt"), (1, 1))        # content the same
        _git(t, "clone", "-q", d, clone)
        _git(d, "worktree", "add", "-q", linked)
        assert os.listdir(os.path.join(clone, "mid")) == [], "the submodule was fetched"
        got = [gate.check(where, []) for where in (d, clone, linked)]
        _git(d, "submodule", "--quiet", "deinit", "-f", "mid")
        got.append(gate.check(d, []))
        os.rmdir(os.path.join(clone, "mid"))
        gone = gate._list_dirty(clone)
    assert got == [(0, [], [])] * 4 and gone == ([(" D", "mid")], ""), (got, gone)


def test_a_submodule_that_cannot_be_looked_at_is_cannot_check():
    """NOT MEASURED: a setting kept git from looking, so git had nothing to complain about. The
    submodule is named, and one inside another with the one it is in."""
    with tempfile.TemporaryDirectory() as t:
        t = os.path.realpath(t)
        origin, got = _nested(t), {}
        _setting("mid", "submodule.leaf.ignore", "all")(origin)
        for at in ("mid", "mid/leaf"):
            d = os.path.join(t, "no repository " + at.replace("/", " "))
            shutil.copytree(origin, d, symlinks=True)
            _git(os.path.join(d, os.path.dirname(at)), "update-index", "--assume-unchanged",
                 os.path.basename(at))
            os.remove(os.path.join(d, at, ".git"))
            os.mkdir(os.path.join(d, at, ".git"))
            got[at] = gate._list_dirty(d)
        real = subprocess.run

        def run(argv, *a, **kw):
            if "--stage" in argv:
                return subprocess.CompletedProcess(argv, 128, b"part\0", b"fatal: NO ANSWER\n")
            return real(argv, *a, **kw)
        with mock.patch.object(gate.subprocess, "run", side_effect=run):
            got["index"] = gate._list_dirty(origin)
    why = "'%s/' could not be read (its .git names no repository)"
    assert got == {"mid": (None, why % "mid"), "mid/leaf": (None, "in the submodule 'mid': " + why % "leaf"),
                   "index": (None, "the index could not be read (fatal: NO ANSWER)")}, got


def test_a_submodule_that_is_listed_is_looked_into_all_the_same():
    """NOT MEASURED: the job had changed the submodule and claimed it, so git listed it, and the
    gate did not look for what git had passed over inside. At both depths. Where all of it can be
    read, a submodule with several changes is listed once."""
    got = {}
    with tempfile.TemporaryDirectory() as t:
        t = os.path.realpath(t)
        inner = _repo(t, "inner-origin")
        origin = _nested(t)
        _git(os.path.join(origin, "mid/leaf"), "-c", "protocol.file.allow=always", "submodule", "--quiet",
             "add", inner, "inner")
        for where, name in (("mid/leaf", "inner"), ("mid", "leaf"), ("", "mid")):
            _git(os.path.join(origin, where), "add", "-A")
            _git(os.path.join(origin, where), "commit", "-qm", name)
        for lost, changed in (("mid/leaf", ["mid"]), ("mid/leaf/inner", ["mid/leaf"]),
                              ("mid/leaf/inner", ["mid", "mid/leaf"])):
            d = os.path.join(t, "case %d" % len(got))
            shutil.copytree(origin, d, symlinks=True)
            for where in changed:
                _write(d, where, "mine.txt", text="changed\n")
                _write(d, where, "new.txt")
            listed = gate._list_dirty(d), gate.check(d, ["mid"])[0]
            _git(os.path.join(d, os.path.dirname(lost)), "update-index", "--assume-unchanged",
                 os.path.basename(lost))
            os.remove(os.path.join(d, lost, ".git"))
            os.mkdir(os.path.join(d, lost, ".git"))
            got[(lost, *changed)] = listed, gate.check(d, ["mid"])[0], gate._list_dirty(d)[1]
    once = ([(" M", "mid")], ""), 0
    leaf = "'leaf/' could not be read (its .git names no repository)"
    inner = "in the submodule 'leaf': " + leaf.replace("leaf", "inner")
    assert got == {("mid/leaf", "mid"): (once, 2, "in the submodule 'mid': " + leaf),
                   ("mid/leaf/inner", "mid/leaf"): (once, 2, "in the submodule 'mid': " + inner),
                   ("mid/leaf/inner", "mid", "mid/leaf"): (once, 2, "in the submodule 'mid': " + inner)}, got


def test_a_submodule_that_goes_away_while_it_is_looked_at_is_cannot_check():
    with tempfile.TemporaryDirectory() as t:
        d = _nested(os.path.realpath(t))
        with mock.patch.object(gate.os.path, "samefile", side_effect=FileNotFoundError(errno.ENOENT, "gone")):
            assert gate.check(d, ["mid"])[0] == 2


def test_a_submodule_without_permission_is_cannot_check():
    """NOT MEASURED: git says nothing about a submodule it may not enter, and calls it clean."""
    with tempfile.TemporaryDirectory() as t:
        d = _nested(os.path.realpath(t))
        with _mode(0, os.path.join(d, "mid")):
            rc, out = _cli(d)
    assert rc == 2 and "'mid/' could not be read (Permission denied)" in out, (rc, out)


# ── renames, copies and status letters ──────────────────────────────────────────────────
def _rows(out):
    return [ln[2:] for ln in out.splitlines() if ln.startswith("  ")]


def test_both_paths_of_a_rename_are_counted():
    """HIDDEN: only the new name was, so a job that claimed it proceeded over another job's
    file that is gone. In the index and, with an intent to add, in the work tree."""
    gone = "D   mine.txt   (deleted — not on disk)"
    for staged, rows in ((True, ["A   moved.txt", gone]),
                         (False, [" A  moved.txt", " D  mine.txt   (deleted — not on disk)"])):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            os.rename(os.path.join(d, "mine.txt"), os.path.join(d, "moved.txt"))
            _git(d, "add", *(["-A"] if staged else ["-N", "moved.txt"]))
            _git(d, "config", "status.renames", "true")
            assert "R" in _git(d, "status", "--porcelain")[:2], "git sees no rename here"
            new, old = gate.check(d, ["moved.txt"]), gate.check(d, ["mine.txt"])
            both = gate.check(d, ["moved.txt", "mine.txt"])
            got = {mode: _rows(_cli(d, *mode)[1]) for mode in ((), ("--acquire",))}
        assert new[:2] == (1, ["mine.txt"]), new
        assert old[:2] == (1, ["moved.txt"]), old
        assert both[0] == 0 and sorted(both[2]) == ["mine.txt", "moved.txt"], both
        assert all(sorted(r) == sorted(rows) for r in got.values()), (rows, got)


def test_control_the_source_of_a_copy_is_not_counted():
    """Git finds a copy only where the source changed too, so the source here changes in the
    index as a file of its own, and is listed once, for that change."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        text = "".join("line %d\n" % i for i in range(50))
        _write(d, "source", text=text)
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", "source")
        _git(d, "config", "status.renames", "copies")
        _write(d, "copy", text=text)
        _write(d, "source", text=text + "more\n")
        _git(d, "add", "-A")
        assert "C  source -> copy" in _git(d, "status", "--porcelain"), "git sees no copy here"
        dirty = gate.check(d, [])[2]
    assert sorted(dirty) == ["copy", "source"], dirty


def test_the_letters_are_those_of_the_listing_the_files_came_from():
    """The letters were asked for with a second listing. Here another process commits one
    file and stages another right after the first listing: they were shown as `??` and `A `."""
    want = [" M  mine.txt", "??  theirs.py"]
    for mode in ((), ("--acquire",)):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            _write(d, "mine.txt", text="changed\n")
            _write(d, "theirs.py")
            real, seen = subprocess.run, []

            def run(argv, *a, **kw):
                done = real(argv, *a, **kw)
                if "status" in argv:
                    seen.append(argv)
                    if len(seen) == 1:
                        for step in (("commit", "-qm", "x", "mine.txt"), ("add", "theirs.py")):
                            real(["git", "-C", d] + list(step), env=_ENV, check=True)
                return done

            with mock.patch.object(gate.subprocess, "run", side_effect=run):
                rc, out = _main(d, *mode)
        assert (rc, _rows(out), len(seen)) == (1, want, 1), (mode, rc, out, len(seen))


def test_a_file_deleted_in_the_index_and_new_on_disk_shows_both_letters():
    """Git lists such a file twice. The letters were looked up by name, so both rows had the
    last ones."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _git(d, "rm", "-q", "--cached", "mine.txt")
        rows = _rows(_cli(d)[1])
        again = gate.describe(d, gate.dirty_files(d))
    assert rows == again == ["D   mine.txt", "??  mine.txt"], (rows, again)


# ── the inherited environment ───────────────────────────────────────────────────────────
def test_an_inherited_git_variable_cannot_change_the_verdict():
    """RETARGETED / HIDDEN: the repository given holds another job's new file and a second
    one is clean. With each of these variables inherited, the verdict must be about the
    first. Every case is tried and every wrong verdict reported."""
    wrong = []
    with tempfile.TemporaryDirectory() as t:
        d, other = _repo(t, "repo"), _repo(t, "other")
        _write(d, "theirs.py")
        ignore_all = _write(t, "ignore-all", text="*\n")
        cases = {
            "GIT_DIR": {"GIT_DIR": os.path.join(other, ".git")},
            "GIT_DIR + GIT_WORK_TREE": {"GIT_DIR": os.path.join(other, ".git"),
                                        "GIT_WORK_TREE": other},
            "GIT_WORK_TREE": {"GIT_WORK_TREE": other},
            "GIT_CONFIG_PARAMETERS": {
                "GIT_CONFIG_PARAMETERS": "'core.excludesFile'='%s'" % ignore_all},
            "GIT_CONFIG_COUNT": {"GIT_CONFIG_COUNT": "1",
                                 "GIT_CONFIG_KEY_0": "core.excludesFile",
                                 "GIT_CONFIG_VALUE_0": ignore_all},
            "GIT_INDEX_FILE": {"GIT_INDEX_FILE": os.path.join(t, "no-such-index")},
        }
        for name, env in cases.items():
            with mock.patch.dict(os.environ, env):
                got = gate.check(d, [])[:2]
            if got != (1, ["theirs.py"]):
                wrong.append("%s -> %r" % (name, got))
    assert not wrong, "an inherited variable changed the verdict: %s" % "; ".join(wrong)


def test_the_lock_is_taken_in_the_repository_that_was_given():
    """RETARGETED: under an inherited GIT_DIR the lock file landed in another repository,
    so two jobs on one tree could each hold "the" lock."""
    with tempfile.TemporaryDirectory() as t:
        d, other = _repo(t, "repo"), _repo(t, "other")
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(other, ".git")}):
            rc, lines, acquired = gate.open_transaction(d, "job-a", [])
        here = os.path.exists(os.path.join(d, ".git", gate.LOCK_NAME))
        there = os.path.exists(os.path.join(other, ".git", gate.LOCK_NAME))
        rc_second, _, _ = gate.open_transaction(d, "job-b", [])
    assert rc == 0 and acquired, lines
    assert here and not there, "lock in given repo: %r, in the other: %r" % (here, there)
    assert rc_second == 1, "a second job got the lock on the same tree"


def test_a_directory_outside_any_repository_is_still_cannot_check():
    """RETARGETED: an inherited GIT_DIR turned "cannot check" into a verdict about
    somewhere else."""
    with tempfile.TemporaryDirectory() as t:
        other = _repo(t, "other")
        plain = os.path.join(t, "plain")
        os.makedirs(plain)
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(other, ".git")}):
            rc, _, _ = gate.check(plain, [])
    assert rc == 2, "a directory that is not a repository must be CANNOT CHECK (rc=%d)" % rc


def test_every_variable_git_calls_repository_local_is_dropped():
    """RETARGETED, for every git call the gate makes and not only the variables above. The
    list is git's own, read from the installed git, plus the one it leaves out."""
    names = _git(os.path.dirname(CLI), "rev-parse", "--local-env-vars").split()
    assert "GIT_DIR" in names, "git's own list could not be read: %r" % names
    names.append("GIT_NAMESPACE")
    seen = []

    def record(argv, **kw):
        env = os.environ if kw.get("env") is None else kw["env"]
        seen.append((argv[3], sorted(n for n in names if n in env)))
        return subprocess.CompletedProcess(argv, 128, b"", b"")

    with mock.patch.dict(os.environ, {n: "planted" for n in names}):
        with mock.patch.object(gate.subprocess, "run", side_effect=record):
            for call in (gate.repo_root, gate.dirty_entries, gate.lock_path):
                call(".")
    assert len(seen) == 3, "expected one git call from each function: %r" % seen
    assert all(kept == [] for _, kept in seen), "still inherited: %r" % seen


def _snapshot(root):
    """Every path under `root`, git directory included, with its bytes. Read as files, so
    taking it cannot refresh an index."""
    out = {}
    for base, dirs, files in os.walk(root):
        for name in dirs:
            out[os.path.relpath(os.path.join(base, name), root)] = None
        for name in files:
            with open(os.path.join(base, name), "rb") as fh:
                out[os.path.relpath(os.path.join(base, name), root)] = fh.read()
    return out


def test_the_selftest_does_not_touch_an_inherited_repository():
    """RETARGETED: the selftest builds a throwaway repository and commits to it. Under an
    inherited GIT_DIR those commits went to the caller's repository, and with GIT_WORK_TREE
    beside it the caller's git directory was reconfigured too."""
    for names in (("GIT_DIR", "GIT_WORK_TREE"), ("GIT_DIR",), ("GIT_WORK_TREE",)):
        with tempfile.TemporaryDirectory() as t:
            other = _repo(t, "other")
            where = {"GIT_DIR": os.path.join(other, ".git"), "GIT_WORK_TREE": other}
            before = _snapshot(other)
            buf = io.StringIO()
            with mock.patch.dict(os.environ, {n: where[n] for n in names}):
                with contextlib.redirect_stdout(buf):
                    rc = gate.selftest()
            after = _snapshot(other)
        changed = sorted(k for k in set(before) | set(after)
                         if before.get(k, "absent") != after.get(k, "absent"))
        assert not changed, "with %s inherited the selftest changed %r" % (names, changed)
        assert rc == 0, "with %s inherited:\n%s" % (names, buf.getvalue())


def test_the_other_test_file_does_not_touch_an_inherited_repository():
    """RETARGETED: `test_one_writer_gate.py` built its fixtures with the environment it was
    started in, so under an inherited GIT_DIR it committed to the caller's repository. The
    repository inherited here is a scratch one."""
    other_file = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "test_one_writer_gate.py")
    touched, red = {}, {}
    for names in (("GIT_DIR", "GIT_WORK_TREE"), ("GIT_DIR",), ("GIT_WORK_TREE",),
                  ("GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")):
        with tempfile.TemporaryDirectory() as t:
            other = _repo(t, "other")
            where = {"GIT_DIR": os.path.join(other, ".git"), "GIT_WORK_TREE": other,
                     "GIT_INDEX_FILE": os.path.join(other, ".git", "index"),
                     "GIT_OBJECT_DIRECTORY": os.path.join(other, ".git", "objects")}
            before = _snapshot(other)
            p = subprocess.run([sys.executable, "-B", other_file], capture_output=True,
                               text=True, env=dict(_ISOLATED, **{n: where[n] for n in names}))
            after = _snapshot(other)
        changed = sorted(k for k in set(before) | set(after)
                         if before.get(k, "absent") != after.get(k, "absent"))
        if changed:
            touched[names] = changed
        if p.returncode != 0:
            red[names] = p.stdout + p.stderr
    assert not touched, "the tests changed the inherited repository: %r" % touched
    assert not red, red


def test_the_selftest_ignores_the_users_git_configuration():
    """A user-wide ignore rule applies to a real run, by contract. It must not turn the
    selftest red: that would report the gate as broken on a machine with such a rule."""
    with tempfile.TemporaryDirectory() as t:
        ignore_all = _write(t, "ignore-all", text="*\n")
        config = _write(t, "config", text="[core]\n\texcludesFile = %s\n" % ignore_all)
        _write(t, "xdg", "git", "ignore", text="*\n")
        broken = _write(t, "broken", text="[core\n")
        _write(t, "template", "info", "exclude", text="*\n")
        red = {}
        for name, env in (("GIT_CONFIG_GLOBAL", {"GIT_CONFIG_GLOBAL": config}),
                          ("GIT_CONFIG_SYSTEM", {"GIT_CONFIG_SYSTEM": config}),
                          ("XDG_CONFIG_HOME", {"XDG_CONFIG_HOME": os.path.join(t, "xdg")}),
                          ("unreadable configuration", {"GIT_CONFIG_GLOBAL": broken}),
                          ("GIT_TEMPLATE_DIR",
                           {"GIT_TEMPLATE_DIR": os.path.join(t, "template")})):
            buf = io.StringIO()
            with mock.patch.dict(os.environ, env):
                with contextlib.redirect_stdout(buf):
                    rc = gate.selftest()
                kept = {k: os.environ.get(k) for k in env} == env
            if rc != 0 or not kept:
                red[name] = (rc, "environment restored: %r" % kept)
    assert not red, "a user-wide ignore rule changed the selftest: %r" % red


def test_the_selftest_leaves_the_environment_of_the_process_alone():
    """The selftest replaced three variables in `os.environ` while it ran, so any other
    thread of a caller, and any process it started meanwhile, ran without the user's git
    configuration. Looked at from another thread at every git call the selftest makes."""
    mine = {"GIT_CONFIG_GLOBAL": "/mine/global", "GIT_CONFIG_SYSTEM": "/mine/system",
            "XDG_CONFIG_HOME": "/mine/xdg"}
    real, seen = subprocess.run, []

    def look():
        env = gate._git_env()
        return [{n: e.get(n) for n in mine} for e in (os.environ, env)]

    with ThreadPoolExecutor(1) as other, mock.patch.dict(os.environ, mine):
        other.submit(look).result()     # starts the thread before the selftest does

        def run(*a, **kw):
            seen.append((other.submit(look).result(),
                         [kw["env"].get(n) for n in mine]))
            return real(*a, **kw)

        with mock.patch.object(gate.subprocess, "run", side_effect=run), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rc = gate.selftest()
    assert rc == 0 and seen, out.getvalue()
    changed = [views for views, _ in seen if views != [mine, mine]]
    assert not changed, "seen from another thread: %r" % changed[0]
    exposed = [given for _, given in seen if given != [os.devnull] * 3]
    assert not exposed, "a git call of the selftest used the caller's: %r" % exposed


# ── the spelling of a claim ─────────────────────────────────────────────────────────────
def test_a_claim_through_a_symlinked_root_is_this_jobs_own_file():
    """FALSE REFUSAL: git reports paths under the resolved root, so a claim spelled
    through a symlink to it matched nothing, relative or absolute."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        link = os.path.join(t, "link")
        os.symlink(d, link)
        _write(d, "mine.txt", text="my own pass\n")
        relative = gate.check(link, ["mine.txt"])[:2]
        absolute = gate.check(link, [os.path.join(link, "mine.txt")])[:2]
        crossed = gate.check(d, [os.path.join(link, "mine.txt")])[:2]
    assert (relative, absolute, crossed) == ((0, []),) * 3, (relative, absolute, crossed)


def test_a_claim_through_a_symlinked_directory_names_the_real_file():
    """FALSE REFUSAL: git never reports a path beyond a symlink; it reports the file."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, "real", "f.txt")
        os.symlink("real", os.path.join(d, "alias"))
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", "alias")
        _write(d, "real", "f.txt", text="my own pass\n")
        rc, foreign, _ = gate.check(d, ["alias/f.txt"])
    assert rc == 0, "the claimed file was refused under its real name: %r" % foreign


def test_control_a_claim_on_a_symlink_does_not_cover_its_target():
    """Resolving the last component as well would turn a claim on a tracked symlink into
    permission for the file it points at: another job's edit would pass."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, "target.txt")
        os.symlink("target.txt", os.path.join(d, "link.txt"))
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", "link")
        _write(d, "target.txt", text="another job's edit\n")
        plain = gate.check(d, ["link.txt"])[:2]
        slash = gate.check(d, ["link.txt/"])[:2]
        own = gate.check(d, ["target.txt"])[:2]
    assert plain == slash == (1, ["target.txt"]), (plain, slash)
    assert own == (0, [])


def test_control_ordinary_spellings_of_a_claim_still_match():
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, "mine.txt", text="my own pass\n")
        os.makedirs(os.path.join(d, "sub"))
        got = {c: gate.check(d, [c])[0] for c in (
            "mine.txt", "mine.txt/", "./mine.txt", "sub/../mine.txt",
            os.path.join(d, "mine.txt"))}
        os.remove(os.path.join(d, "mine.txt"))
        got["deleted"] = gate.check(d, ["mine.txt"])[0]
        with mock.patch.object(gate.os, "getcwd", return_value=d):
            outside = gate.normalize_claims(d, ["/", "../elsewhere.txt"])
    assert set(got.values()) == {0}, got
    assert all(c.startswith("..") for c in outside), (
        "a claim outside the repository must stay outside it: %r" % outside)


def _claims_fixture(t):
    """Real directories, a link to a file and a link to a directory, all committed."""
    d = _repo(t)
    for path in ("target.txt", "victim", "secret.txt", "sub/target", "sub/victim",
                 "nested/secret.txt", "nested/dir/x", "a/b"):
        _write(d, *path.split("/"), text="committed\n")
    os.symlink("target.txt", os.path.join(d, "link.txt"))
    os.symlink("sub/target", os.path.join(d, "lnk"))
    os.symlink("nested/dir", os.path.join(d, "jump"))
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "fixture")
    return d


def _says_why(line, d, claim, no_directory):
    """`line` names the claim and gives the reason: `no_directory` is the part before the
    dots that is not one, or None for `jump/../secret.txt`, which names two files."""
    named, _, why = line.partition(" authorizes nothing: ")
    if claim not in named:
        return False
    if no_directory is not None:
        return no_directory in why and "is not an existing directory" in why
    written, _, followed = why.partition(", but the system follows it to ")
    return (os.path.join(d, "secret.txt") in written
            and os.path.join(d, "nested", "secret.txt") in followed)


def test_a_claim_with_two_readings_authorizes_nothing_and_is_named():
    """HIDDEN: a claim containing `.` or `..` can mean one file as written and another, or
    none, to the system. Picking a reading let another job's edit pass as this job's own.
    One dirty file per case, under each file either reading could name, and the reason: the
    part that is not a directory, or the two files the claim could mean."""
    cases = [("link.txt/.", "target.txt", "link.txt"),
             ("target.txt/.", "target.txt", "target.txt"),
             ("link.txt/x/..", "target.txt", "link.txt/x"),
             ("lnk/../victim", "sub/victim", "lnk"), ("lnk/../victim", "victim", "lnk"),
             ("nosuch/../victim", "victim", "nosuch"),
             ("sub/target/../victim", "sub/victim", "sub/target"),
             ("jump/../secret.txt", "secret.txt", None),
             ("jump/../secret.txt", "nested/secret.txt", None)]
    wrong = []
    for absolute in (False, True):
        for claim, dirty, no_directory in cases:
            with tempfile.TemporaryDirectory() as t:
                d = _claims_fixture(t)
                _write(d, *dirty.split("/"), text="another job's edit\n")
                given = os.path.join(d, claim) if absolute else claim
                verdict = gate.check(d, [given])[:2]
                rc, lines, acquired = gate.open_transaction(d, "job-a", [given])
                preflight = _cli(d, "--claim", given)
                acquire = _cli(d, "--acquire", "--claim", given)
                held = gate.held_by(d)
            if verdict != (1, [dirty]) or rc != 1 or acquired or held is not None:
                wrong.append("%s with %s dirty -> %r, transaction rc %d"
                             % (given, dirty, verdict, rc))
            if (preflight[0], acquire[0]) != (1, 1):
                wrong.append("%s with %s dirty -> preflight and --acquire exit %d and %d"
                             % (given, dirty, preflight[0], acquire[0]))
            for shown in ("\n".join(lines), preflight[1], acquire[1]):
                if not any(_says_why(ln, d, claim, no_directory)
                           for ln in shown.splitlines()):
                    wrong.append("%s: the refusal must name the claim and say why: %r"
                                 % (given, shown))
    assert not wrong, "\n".join(wrong)


def test_an_unusable_claim_is_also_named_when_the_tree_is_clean():
    """The job proceeds, but its lock does not cover the file it named; say so before the
    edit rather than at the next refusal."""
    for claim, no_directory in (("link.txt/.", "link.txt"), ("jump/../secret.txt", None)):
        with tempfile.TemporaryDirectory() as t:
            d = _claims_fixture(t)
            preflight = _cli(d, "--claim", claim)
            rc, out = _cli(d, "--acquire", "--owner", "job-a", "--claim", claim)
            holder = gate.held_by(d)
            says = [any(_says_why(ln, d, claim, no_directory) for ln in shown.splitlines())
                    for shown in (preflight[1], out)]
        assert (preflight[0], rc) == (0, 0) and holder["scope"] == [], (preflight, rc, holder)
        assert says == [True, True], (preflight, out)


def test_an_unusable_claim_is_also_named_when_another_job_holds_the_lock():
    """The refusal named the holder and kept quiet about the claim, so the job waited for
    the lock with a claim that would authorize nothing once it had it."""
    for claim, no_directory in (("link.txt/.", "link.txt"), ("jump/../secret.txt", None)):
        with tempfile.TemporaryDirectory() as t:
            d = _claims_fixture(t)
            gate.open_transaction(d, "job-a", [])
            rc, out = _cli(d, "--acquire", "--owner", "job-b", "--claim", claim, "victim")
            holder = gate.held_by(d)["owner"]
            lines = out.splitlines()
            says = [_says_why(ln, d, claim, no_directory) for ln in lines]
        assert rc == 1 and holder == "job-a" and "job-a" in lines[0], (rc, out)
        assert says == [False, True], "the claim that cannot be used, and only it: %r" % out


def test_the_claims_are_resolved_once_and_under_the_lock():
    """HIDDEN: the claims were resolved before the lock was taken and twice more after it.
    A link that moved in between gave the lock one scope and the comparison another: the
    job proceeded over a file its lock did not name. The link here moves as soon as the
    first resolution is done."""
    real, reads = gate.read_claims, []
    with tempfile.TemporaryDirectory() as t:
        d = _claims_fixture(t)
        _write(d, "nested", "f", text="another job's file\n")
        alias = os.path.join(d, "alias")
        _write(d, ".git", "info", "exclude", text="alias\n")
        os.symlink("sub", alias)

        def read(*a):
            reads.append(os.path.exists(gate.lock_path(d)))
            got = real(*a)
            if len(reads) == 1:
                os.unlink(alias)
                os.symlink("nested", alias)
            return got

        with mock.patch.object(gate, "read_claims", side_effect=read):
            rc, lines, acquired = gate.open_transaction(d, "job-a", ["alias/f"])
            held = gate.held_by(d)
            refused, reads[:] = list(reads), ["the link stays"]
            gate.open_transaction(d, "job-b", ["alias/f"])
            scope = gate.held_by(d)["scope"]
    assert (rc, acquired, held) == (1, False, None), (
        "proceeded with a scope of %r over nested/f" % (held or {}).get("scope"))
    assert any("nested/f" in ln for ln in lines), lines
    assert refused == [True] and reads[1:] == [True], (refused, reads)
    assert scope == ["nested/f"], scope


def test_a_refusal_is_written_down_before_the_lock_is_given_back():
    """The rows of a refusal were read after the release, when the next job may already be
    editing. A failure while they are read must still give the lock back."""
    for fails in (False, True):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            _write(d, "theirs.py")
            seen = []

            def describe(*_a):
                seen.append((gate.held_by(d) or {}).get("owner"))
                if fails:
                    raise OSError("planted")
                return ["row"]

            with mock.patch.object(gate, "describe", side_effect=describe):
                try:
                    rc = gate.open_transaction(d, "job-a", [])[0]
                except OSError:
                    rc = "raised"
            left = gate.held_by(d)
        assert (rc, left) == ("raised" if fails else 1, None), (rc, left)
        assert seen == ["job-a"], "the lock was released before the rows were read"


def test_control_a_claim_that_cannot_be_resolved_leaves_no_lock_behind():
    """BROKEN LOCK: the lock file exists while the claims are resolved and has no record
    yet, so a failure there would leave a lock that nobody owns."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        with mock.patch.object(gate, "read_claims", side_effect=ValueError("planted")):
            try:
                gate.open_transaction(d, "job-a", ["mine.txt"])
                raised = False
            except ValueError:
                raised = True
        left = os.path.exists(gate.lock_path(d))
    assert raised and not left, (raised, left)


def test_control_a_claim_with_one_reading_still_matches():
    wrong = []
    for claim, dirty in (("./victim", "victim"), ("././victim", "victim"),
                         ("a/./b", "a/b"), ("a/../victim", "victim"),
                         ("a/../sub/../victim", "victim"), ("nested/dir/../secret.txt",
                                                            "nested/secret.txt")):
        for absolute in (False, True):
            with tempfile.TemporaryDirectory() as t:
                d = _claims_fixture(t)
                _write(d, *dirty.split("/"), text="my own pass\n")
                got = gate.check(d, [os.path.join(d, claim) if absolute else claim])[:2]
                other = gate.check(d, ["a/b" if dirty != "a/b" else "victim"])[:2]
            if got != (0, []) or other != (1, [dirty]):
                wrong.append((claim, absolute, got, other))
    assert not wrong, wrong


def test_control_a_claim_from_a_subdirectory_may_climb_out_of_it():
    with tempfile.TemporaryDirectory() as t:
        d = _claims_fixture(t)
        _write(d, "victim", text="my own pass\n")
        got = gate.check(os.path.join(d, "a"), ["../victim"])[:2]
    assert got == (0, []), got


def test_control_a_deleted_file_in_a_deleted_directory_is_still_claimed_by_name():
    with tempfile.TemporaryDirectory() as t:
        d = _claims_fixture(t)
        os.remove(os.path.join(d, "a", "b"))
        os.rmdir(os.path.join(d, "a"))
        got = gate.check(d, ["a/b"])[:2]
    assert got == (0, []), got


# ── what a refusal prints ───────────────────────────────────────────────────────────────
def test_two_different_names_never_print_alike():
    """A name that is not printable text was escaped into something another file can be
    called, so two files printed as one. A name with a line break printed as two rows."""
    raw = [b"a\xff", b"a\\udcff", b"a\\xff", b"b'a\\xff'", b"two\n??  rows", "\u00e9 ok".encode()]
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        try:
            for name in raw:
                with open(os.path.join(os.fsencode(d), name), "wb"):
                    pass
        except OSError:
            return      # this filesystem only stores UTF-8 names; nothing to exercise
        rows = gate.describe(d, gate.dirty_files(d))
    assert len(rows) == len(raw) and len(set(rows)) == len(rows), rows
    assert all(row.isprintable() for row in rows), rows
    for name in raw[1:4] + raw[5:]:
        assert "??  " + name.decode() in rows, "%r must print as it is: %r" % (name, rows)


def test_a_claim_note_never_shows_two_claims_alike():
    """A claim shown as its bytes read like a claim that is literally spelled that way, so
    the note named a claim the job had not made. The second claim of each pair here is
    spelled exactly as the first one, or the part its reason names, was printed."""
    def note(d, claim):
        line, = [ln for ln in _cli(d, "--claim", claim)[1].splitlines()
                 if "authorizes nothing" in ln]
        assert line.isprintable(), line
        named, why = line.split(" authorizes nothing: ")
        return named.split("the claim ")[1], why.split(" before '..' is not")[0]

    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        for raw in (b"a\xff", b"two\nlines"):
            claimed, before = note(d, os.fsdecode(raw) + "/../f")
            imitated, _ = note(d, claimed)
            assert imitated != claimed, "two claims both print as %s" % claimed
            _, imitated = note(d, before + "/../f")
            assert imitated != before, "two parts both print as %s" % before


def test_a_refusal_from_a_subdirectory_looks_for_the_files_at_the_top():
    """Git names files from the top of the repository. Looked for below the directory given,
    each file that exists was printed as deleted. The lock is the repository's own."""
    with tempfile.TemporaryDirectory() as t:
        d = _claims_fixture(t)
        _write(d, "victim", text="another job's edit\n")
        _write(d, "nested", "new", text="another job's file\n")
        # On disk below the directory given, gone from the top.
        _write(d, "nested", "secret.txt", text="another job's edit\n")
        os.remove(os.path.join(d, "secret.txt"))
        want = [" M  nested/secret.txt", " D  secret.txt   (deleted — not on disk)",
                " M  victim", "??  nested/new"]
        got = {}
        for name, start in (("top", d), ("nested", os.path.join(d, "nested")),
                            ("nested/dir", os.path.join(d, "nested", "dir")),
                            ("a link to nested/dir", os.path.join(d, "jump"))):
            for mode in ((), ("--acquire",)):
                rc, out = _cli(start, *mode)
                rows = [ln[2:] for ln in out.splitlines() if ln.startswith("  ")]
                if (rc, rows) != (1, want):
                    got[(name,) + mode] = (rc, rows)
        _cli(os.path.join(d, "nested"), "--acquire", "--owner", "job-a", "--claim",
             "secret.txt", "new", "../secret.txt", "../victim")
        locks = [os.path.relpath(os.path.join(base, gate.LOCK_NAME), d)
                 for base, _, files in os.walk(d) if gate.LOCK_NAME in files]
    assert not got, "the rows must be %r, not %r" % (want, got)
    assert locks == [os.path.join(".git", gate.LOCK_NAME)], locks


def test_a_link_to_nothing_is_there_and_a_removed_one_is_deleted():
    """A new link whose target is missing was printed as deleted."""
    with tempfile.TemporaryDirectory() as t:
        d = _claims_fixture(t)
        os.symlink("nowhere", os.path.join(d, "nested", "dangling"))
        os.symlink("nowhere", os.path.join(d, "dangling"))
        os.unlink(os.path.join(d, "lnk"))
        got = {}
        for start in (".", "nested", "nested/dir"):
            out = _cli(os.path.join(d, start))[1]
            got[start] = [ln[2:] for ln in out.splitlines() if ln.startswith("  ")]
    want = [" D  lnk   (deleted — not on disk)", "??  dangling", "??  nested/dangling"]
    assert got == {start: want for start in got}, got


# ── what could not be read ──────────────────────────────────────────────────────────────
def test_a_lock_file_that_cannot_be_read_is_not_a_free_lock():
    """NOT MEASURED: `--status` said "free", exit 0, and `--release` and `--break-stale` said
    that no lock is held, for a lock file that was there and could not be opened."""
    def no_permission(path):
        with open(path, "w", encoding="utf-8"):
            pass
        os.chmod(path, 0)

    plants = {"a directory": os.mkdir, "a link to nothing": lambda p: os.symlink("no", p)}
    if os.geteuid() != 0:       # root may read it
        plants["no permission"] = no_permission
    wrong = []
    for name, plant in plants.items():
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            path = os.path.join(d, ".git", gate.LOCK_NAME)
            plant(path)
            got = {m: _cli(d, "--" + m) for m in ("status", "release", "break-stale",
                                                  "acquire")}
            kept, free = os.path.lexists(path), gate.held_by(d) is None
        rc, out = got["status"]
        if rc != 2 or "CANNOT CHECK" not in out or path not in out:
            wrong.append("%s: --status exits %d: %s" % (name, rc, out))
        for mode in ("release", "break-stale"):
            if got[mode][0] != 1 or path not in got[mode][1]:
                wrong.append("%s: --%s must name the file: %r" % (name, mode, got[mode]))
        if "could not be read" not in got["release"][1]:
            wrong.append("%s: --release must say what failed: %r" % (name, got["release"]))
        if got["acquire"][0] != 1 or not kept or free:
            wrong.append("%s: %r, still there: %r, read as free: %r"
                         % (name, got["acquire"], kept, free))
    assert not wrong, "\n".join(wrong)


def test_status_where_git_finds_no_repository_is_cannot_check():
    """NOT MEASURED: there is no lock to look at, and `--status` said "free", exit 0."""
    wrong = []
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "plain"))
        _write(t, "file")
        for name in ("plain", "absent", "file", os.fsdecode(b"absent\xff")):
            where = os.path.join(t, name)
            why = subprocess.run(["git", "-C", where, "rev-parse", "--git-dir"],
                                 capture_output=True, env=_ENV).stderr
            rc, out = _cli(where, "--status")
            if rc != 2 or "CANNOT CHECK" not in out or not why:
                wrong.append((name, rc, out))
                continue
            reason = b"; ".join(ln.strip() for ln in why.splitlines() if ln.strip())
            text = os.fsdecode(reason)
            if (text if text.isprintable() else repr(reason)) not in out:
                wrong.append((name, "git's reason is missing", out))
    assert not wrong, wrong


def test_a_read_error_on_the_lock_file_is_not_a_free_lock():
    """The file opens and the read fails, as on a damaged disk."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        path = _plant_lock(d)
        failing = mock.MagicMock()
        failing.__enter__.return_value.read.side_effect = OSError(5, "Input/output error", path)
        with mock.patch.object(gate, "open", return_value=failing, create=True):
            got = {m: _main(d, *m) for m in (("--status",), ("--release", "--owner", "job-a"),
                                             ("--break-stale",))}
            holder = gate.held_by(d)
        kept = os.path.exists(path)
    assert [rc for rc, _ in got.values()] == [2, 1, 1] and kept, (got, kept)
    assert all(path in out for _, out in got.values()), got
    assert "Input/output error" in got[("--status",)][1], got
    assert holder, "a lock that could not be read must not look free: %r" % (holder,)


def test_a_held_lock_never_looks_free_to_a_python_caller():
    """NOT MEASURED: `held_by()` gave `{}` for a lock file without a usable record, and
    `if not held_by(repo)` read that as free."""
    got = {}
    for raw in ("[]", "null", "{}", "", "a directory"):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            free = gate.held_by(d)
            if raw == "a directory":
                os.mkdir(os.path.join(d, ".git", gate.LOCK_NAME))
            else:
                _plant_lock(d, raw=raw)
            holder = gate.held_by(d)
        got[raw] = (free is None, bool(holder), holder is None)
    assert set(got.values()) == {(True, True, False)}, got


def test_a_lock_without_an_owner_cannot_be_released_by_name():
    """BROKEN LOCK: `release(repo, None)` matched the owner that was not recorded, said
    released, and removed the file."""
    wrong = {}
    for raw in ("null", "{}", "[]", '{"owner": null, "pid": 1}', "not JSON"):
        for owner in (None, "job-a"):
            with tempfile.TemporaryDirectory() as t:
                d = _repo(t)
                path = _plant_lock(d, raw=raw)
                ok, why = gate.release(d, owner)
                kept = os.path.exists(path)
            if ok or not kept or path not in why or "no owner" not in why:
                wrong[(raw, owner)] = (ok, kept, why)
    assert not wrong, wrong


def test_control_status_of_a_free_and_of_a_held_lock():
    """From the top, a subdirectory, the git directory and, with no work tree, a bare one."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        os.makedirs(os.path.join(d, "sub"))
        bare = os.path.join(t, "bare")
        _git(t, "init", "-q", "--bare", bare)
        places = (d, os.path.join(d, "sub"), os.path.join(d, ".git"))
        free = [_cli(p, "--status") for p in places + (bare,)]
        gate.acquire(d, "job-a", [])
        held = [_cli(p, "--status") for p in places]
    assert free == [(0, "one-writer lock: free\n")] * 4, free
    assert all(rc == 1 and "held by 'job-a'" in out for rc, out in held), held


def test_a_record_that_is_not_an_object_is_a_held_lock():
    """NOT MEASURED: a record of `null` read as "free", exit 0. The others raised, in
    `--status`, `--acquire`, `--release` and `--break-stale`, as did a file that is not
    UTF-8 or is nested too deeply. Each must get the answers of a file that is not JSON."""
    def answers(raw):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            path = _plant_lock(d, raw="")
            with open(path, "wb") as fh:
                fh.write(raw)
            got = {m: _cli(d, "--" + m, "--owner", "job-b") for m in (
                "status", "acquire", "release", "break-stale")}
            with open(path, "rb") as fh:
                kept = fh.read() == raw
            return {m: (rc, out.replace(d, "")) for m, (rc, out) in got.items()}, kept

    want, kept = answers(b"not JSON")
    assert kept and {m: rc for m, (rc, _) in want.items()} == {
        "status": 1, "acquire": 1, "release": 1, "break-stale": 1}, want
    assert "cannot tell" in want["status"][1] and "Traceback" not in str(want), want
    wrong = {}
    for raw in (b"[]", b'[{"owner": "job-b"}]', b"3", b"1.5", b'"x"', b"null", b"true",
                b"false", b'{"owner": "\xff"}', b"[" * 200000):
        got, kept = answers(raw)
        if (got, kept) != (want, True):
            wrong[raw[:24]] = (kept, {m: (got[m][0], got[m][1][-80:])
                                      for m in got if got[m] != want[m]})
    assert not wrong, wrong


def _listing_fails(fail, times=1):
    """`git status` calls answered by `fail()`, the first `times` of them; the rest are real."""
    real, seen = subprocess.run, []

    def run(argv, *a, **kw):
        if "status" in argv:
            seen.append(argv)
            if len(seen) <= times:
                return fail(argv)
        return real(argv, *a, **kw)

    return mock.patch.object(gate.subprocess, "run", side_effect=run), seen


def _refused_once(argv):
    return subprocess.CompletedProcess(argv, 128, b"", b"fatal: THE FIRST REASON\n")


def test_the_reason_printed_is_that_of_the_listing_that_failed():
    """The reason was asked for with a second listing. When only the first one fails, that
    one has no reason to give, and the first reason was lost."""
    got = {}
    for name, call in (("transaction", lambda d: gate.open_transaction(d, "job-a", [])[:2]),
                       ("--acquire", lambda d: _main(d, "--acquire")),
                       ("preflight", _main)):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            _write(d, "theirs.py")
            patch, seen = _listing_fails(_refused_once)
            with patch:
                rc, out = call(d)
            got[name] = (rc, "fatal: THE FIRST REASON" in str(out), len(seen),
                         os.path.lexists(os.path.join(d, ".git", gate.LOCK_NAME)))
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        patch, _ = _listing_fails(_refused_once)
        with patch:
            three = gate.check(d, [])
    assert set(got.values()) == {(2, True, 1, False)}, got
    assert three == (2, [], [])


def test_an_error_under_the_lock_gives_it_back_and_is_the_one_raised():
    """BROKEN LOCK: an error of the listing itself, or while the record was written, left
    the lock file behind. If it cannot be removed, the error says where it is."""
    def no_listing(argv):
        raise OSError(11, "THE FIRST ERROR")

    def stopped(argv):
        raise KeyboardInterrupt("THE FIRST ERROR")

    def in_the_listing(fail):
        return lambda: _listing_fails(fail)[0]

    def in_the_record():
        return mock.patch.object(gate.json, "dump", side_effect=OSError(28, "THE FIRST ERROR"))

    wrong = []
    for name, plant in (("listing", in_the_listing(no_listing)),
                        ("interrupted", in_the_listing(stopped)), ("record", in_the_record)):
        for removable in (True, False):
            with tempfile.TemporaryDirectory() as t:
                d = _repo(t)
                path = os.path.join(d, ".git", gate.LOCK_NAME)
                denied = mock.patch.object(gate.os, "unlink", side_effect=PermissionError(
                    13, "Permission denied", path))
                with plant(), (contextlib.nullcontext() if removable else denied):
                    try:
                        raised = gate.open_transaction(d, "job-a", [])
                    except BaseException as exc:
                        raised = exc
                left = os.path.exists(path)
            notes = " ".join(getattr(raised, "__notes__", []))
            if "THE FIRST ERROR" not in str(raised) or left == removable:
                wrong.append((name, removable, raised, "lock left: %r" % left))
            elif (path in notes) == removable:
                wrong.append((name, removable, "notes: %r" % notes))
    assert not wrong, wrong


def test_a_refusal_that_cannot_give_the_lock_back_says_so():
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, "theirs.py")
        path = os.path.join(d, ".git", gate.LOCK_NAME)
        with mock.patch.object(gate.os, "unlink", side_effect=PermissionError(13, "no", path)):
            rc, lines, acquired = gate.open_transaction(d, "job-a", [])
    assert (rc, acquired) == (1, False) and any("theirs.py" in ln for ln in lines), lines
    assert path in lines[-1], "the lock is still there and nobody was told: %r" % lines


def test_a_transaction_only_gives_back_the_lock_it_took():
    """BROKEN LOCK: if a person removed the lock and the next job took it meanwhile, the
    refusal must leave that one alone, also when both jobs use one name."""
    for owner in ("job-a", "job-b"):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            _write(d, "theirs.py")
            path = os.path.join(d, ".git", gate.LOCK_NAME)

            def describe(*_a):
                os.unlink(path)
                gate.acquire(d, owner, ["the next job"])
                return ["row"]

            with mock.patch.object(gate, "describe", side_effect=describe):
                rc, lines, _ = gate.open_transaction(d, "job-a", [])
            holder = gate.held_by(d) or {}
        assert holder.get("scope") == ["the next job"], (
            "the lock of the next job, %r, was removed: %r" % (owner, holder))
        assert rc == 1 and path in lines[-1], lines


def _acquire_into(d, encoding, *args):
    """What `--acquire` prints to an output that raises at a character it cannot encode. The command itself
    escapes such a character, so main() is called here without that."""
    raw = io.BytesIO()
    with contextlib.redirect_stdout(io.TextIOWrapper(raw, encoding=encoding)) as out, \
            mock.patch.object(sys, "argv", [CLI, "--repo", d, "--acquire", *args]):
        try:
            gate.main()
        except UnicodeEncodeError:
            out.flush()
            return raw.getvalue()
    raise AssertionError("everything was printed: %r" % raw.getvalue())


def test_a_proceed_that_cannot_be_printed_gives_the_lock_back():
    """BROKEN LOCK: the command failed, so its job did not start, and the lock stayed."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _acquire_into(d, "ascii")
        left = os.path.exists(os.path.join(d, ".git", gate.LOCK_NAME))
    assert not left, "a command that failed left its lock behind"


def test_the_command_takes_the_lock_whatever_its_output_can_encode():
    """It refused with a traceback, status 1, at the dash of its own "proceed" line, or at a name in a note."""
    for encoding, dash in (("ascii", b"\\u2014"), ("cp1252", b"\x97")):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            p = subprocess.run([sys.executable, CLI, "--repo", d, "--acquire", "--owner", "job-a",
                                "--claim", "\u65e5/../x"], capture_output=True,
                               env=dict(_ENV, PYTHONIOENCODING=encoding))
            holder = gate.held_by(d) or {}
        lines = p.stdout.splitlines()
        assert p.returncode == 0 and not p.stderr and holder.get("owner") == "job-a", (p, holder)
        assert lines[0].startswith(b"proceed " + dash + b" lock held by 'job-a'"), lines
        assert lines[1].startswith(b"NOTE: the claim '\\u65e5/../x' authorizes nothing"), lines


def test_nobody_reads_proceed_when_a_note_after_it_cannot_be_printed():
    """BROKEN LOCK: the lines were printed one by one, so a reader had "proceed" when the note
    on a claim failed and the lock was given back. The encoding here has the dash of the
    "proceed" line and not the name in the note."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        said = _acquire_into(d, "cp1252", "--claim", "\u65e5/../x")
        left = os.path.exists(_lock_file(d))
        printed = subprocess.run([sys.executable, CLI, "--repo", d, "--acquire", "--claim", "\u65e5/../x"],
                                 capture_output=True, env=dict(_ENV, PYTHONIOENCODING="utf-8"))
    assert not left, "a command that failed left its lock behind"
    assert said == b"", "a reader was told to proceed without a lock: %r" % said
    lines = printed.stdout.decode("utf-8").splitlines()
    assert printed.returncode == 0 and len(lines) == 2, printed
    assert lines[0].startswith("proceed") and lines[1].startswith("NOTE: the claim"), lines


def test_a_proceed_that_never_leaves_the_buffer_gives_the_lock_back():
    """BROKEN LOCK: on a full disk the write goes into a buffer and only the flush fails."""
    if not os.path.exists("/dev/full"):
        raise unittest.SkipTest("no /dev/full here, a file every flush to which fails")
    for encoding in ("utf-8", "ascii"):              # with ASCII the dash of the line is shown escaped
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            with open("/dev/full", "w", encoding="utf-8") as full:
                p = subprocess.run([sys.executable, CLI, "--repo", d, "--acquire"], stdout=full,
                                   stderr=subprocess.PIPE, text=True, env=dict(_ENV, PYTHONIOENCODING=encoding))
            left = os.path.exists(_lock_file(d))
        assert p.returncode != 0 and "No space left" in p.stderr, (encoding, p)
        assert not left, "a command that failed left its lock behind"


def test_a_lock_file_that_cannot_be_created_is_refused_with_the_reason():
    """The refusal said the lock is held by '<lock unusable>' and kept the reason back."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        path = os.path.join(d, ".git", gate.LOCK_NAME)
        with mock.patch.object(gate.os, "open", side_effect=OSError(
                30, "Read-only file system", path)):
            rc, out = _main(d, "--acquire")
    assert rc == 1 and "REFUSED" in out, (rc, out)
    assert "Read-only file system" in out and path in out and "held by" not in out, out


def test_a_directory_name_may_end_in_white_space():
    """RETARGETED: the end of a path git printed was stripped. The lock of a git directory
    called `meta ` was looked for in `meta`, here another repository's, and the claims of a
    tree called `w ` were compared from `w`."""
    wrong, tried = [], []
    for end, meta_end in ((" ", " "), ("\t", "\t"), ("\n", " "), (" \n", "")):
        # Git itself drops a line break from the end of a git directory's name.
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            _git(t, "init", "-q", "--separate-git-dir", os.path.join(t, "meta"),
                 os.path.join(t, "other"))
            d, meta = os.path.join(t, "w" + end), os.path.join(t, "meta" + meta_end)
            try:
                os.mkdir(d)
            except OSError:
                continue        # this filesystem has no such names
            if meta_end:
                _git(t, "init", "-q", "--separate-git-dir", meta, d)
            else:
                _git(t, "init", "-q", d)
                meta = os.path.join(d, ".git")
            _write(d, "mine.txt")
            got = (gate.repo_root(d), gate.lock_path(d))
            if got != (d, os.path.join(meta, gate.LOCK_NAME)):
                wrong.append(("w" + end, got))
            claimed = _main(d, "--acquire", "--owner", "job-a", "--claim", "mine.txt")
            again = _main(d, "--acquire", "--owner", "job-b", "--claim", "mine.txt")
            other = _main(os.path.join(t, "other"), "--status")
            if (claimed[0], again[0], other[0]) != (0, 1, 0) or "job-a" not in again[1]:
                wrong.append(("w" + end, claimed, again, other))
            tried.append(end)
    assert not wrong, wrong
    assert tried or os.name == "nt"


def test_a_lock_held_through_one_spelling_of_the_repository_is_held_through_all():
    with tempfile.TemporaryDirectory() as t:
        d = _claims_fixture(t)
        os.symlink(d, os.path.join(t, "link"))
        places = [d, os.path.join(d, "nested"), os.path.join(d, "jump"),
                  os.path.join(t, "link"), os.path.join(t, "link", "nested", "dir"),
                  os.path.join(d, "a", "..")]
        wrong = []
        for first in places:
            taken = gate.open_transaction(first, "job-a", [])
            for second in places:
                rc, lines, _ = gate.open_transaction(second, "job-b", [])
                status = _main(second, "--status")
                if rc != 1 or "job-a" not in lines[0] or status[0] != 1:
                    wrong.append((first, second, rc, lines, status))
            released = gate.release(places[-1], "job-a")
            if taken[0] != 0 or not released[0]:
                wrong.append((first, taken, released))
    assert not wrong, wrong


def test_every_mode_can_print_a_directory_name_that_is_not_text():
    """`--break-stale` printed the path of the lock as it is, and raised instead of giving
    the reason. Every mode, for each state of the lock, in a clean and in a dirty tree."""
    wrong = []
    with tempfile.TemporaryDirectory() as t:
        raw = os.path.join(os.fsencode(os.path.realpath(t)), b"r\xff")
        try:
            os.mkdir(raw)
        except OSError:
            return      # this filesystem only stores UTF-8 names; nothing to exercise
        d = _repo(os.fsdecode(raw))
        path = os.path.join(d, ".git", gate.LOCK_NAME)
        states = {"free": None, "no record": "[]", "held": json.dumps({"owner": "job-a"}),
                  "running": json.dumps({"owner": "job-a", "pid": os.getpid()}),
                  "pid not text": json.dumps({"owner": "job-a", "pid": "\ud800"}),
                  "a directory": None}
        for tree in ("clean", "dirty", "no listing"):
            if tree == "dirty":
                _write(d, os.fsdecode(b"theirs\xff"))
            elif tree == "no listing":
                _write(d, ".git", "index", text="this is not an index\n")
            for state, record in states.items():
                for mode in ((), ("--acquire",), ("--status",), ("--release",),
                             ("--break-stale",), ("--claim", os.fsdecode(b"n\xff/../f"))):
                    if state == "a directory":
                        os.mkdir(path)
                    elif record is not None:
                        _plant_lock(d, raw=record)
                    p = subprocess.run([sys.executable, CLI, "--repo", d, "--owner", "me"]
                                       + list(mode), capture_output=True,
                                       env=dict(_ENV, PYTHONIOENCODING="utf-8:strict"))
                    if p.stderr or not p.stdout or p.returncode not in (0, 1, 2):
                        wrong.append((tree, state, mode, p.stderr[-120:]))
                    answer = {"free": (0, b"lock: free"), "no record": (1, b"held by None"),
                              "held": (1, b"held by 'job-a'"), "running": (1, b"held by 'job-a'"),
                              "pid not text": (1, b"held by 'job-a'"),
                              "a directory": (2, b"could not be read")}[state]
                    if mode == ("--status",) and (p.returncode != answer[0]
                                                  or answer[1] not in p.stdout):
                        wrong.append((tree, state, mode, p.returncode, p.stdout))
                    if state != "free" and not os.path.exists(path):
                        wrong.append((tree, state, mode, "the lock is gone", p.stdout))
                    if state == "no record" and mode in (("--release",), ("--break-stale",)) \
                            and repr(os.fsencode(path)).encode() not in p.stdout:
                        wrong.append((tree, state, mode, "path missing", p.stdout))
                    if os.path.isdir(path):
                        os.rmdir(path)
                    elif os.path.exists(path):
                        os.unlink(path)
    assert not wrong, wrong


def test_a_repository_git_refuses_has_no_second_lock():
    """RETARGETED: git refuses a repository that belongs to somebody else, here by its own
    test switch. The lock was then looked for in the work tree: the holder's was not found,
    and `acquire()` took another one there."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        gate.open_transaction(d, "job-a", [])
        with mock.patch.dict(os.environ, {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}):
            said = subprocess.run(["git", "-C", d, "rev-parse", "--absolute-git-dir"],
                                  capture_output=True, text=True).stderr.splitlines()
            assert said and "dubious ownership" in said[0], "git did not refuse: %r" % said
            taken, record = gate.acquire(d, "job-b", [])
            path, holder = gate.lock_path(d), gate.held_by(d)
            got = {m: _cli(d, *m) for m in (("--release", "--owner", "job-a"),
                                            ("--break-stale",), ("--status",), ("--acquire",))}
        locks = [os.path.join(base, gate.LOCK_NAME) for base, _, files in os.walk(d)
                 if gate.LOCK_NAME in files]
        kept = gate.held_by(d)["owner"]
    assert not taken and said[0] in record["error"], (taken, record)
    assert locks == [_lock_file(d)] and kept == "job-a", (locks, kept)
    assert path is None and holder == {"owner": None}, (path, holder)
    assert [rc for rc, _ in got.values()] == [1, 1, 2, 2], got
    for mode in (("--release", "--owner", "job-a"), ("--break-stale",)):
        assert said[0] in got[mode][1] and "no lock is held" not in got[mode][1], got[mode]


def _no_git_directory():
    """A stand-in for a git that fails in the one call for the git directory."""
    real = subprocess.run

    def run(argv, *a, **kw):
        if "--absolute-git-dir" in argv:
            return subprocess.CompletedProcess(argv, 128, b"", b"fatal: THE REASON\n")
        return real(argv, *a, **kw)

    return mock.patch.object(gate.subprocess, "run", side_effect=run)


def test_without_a_git_directory_no_other_place_is_looked_at_for_a_lock():
    """Every path with the name of the lock that the gate opens, looks at or removes, through
    every way in: where git refuses the repository, and where only the call for the git
    directory fails. The control is the same calls once git names the directory again."""
    opened = []

    def recorded(real):
        def opener(path, *a, **kw):
            if os.path.basename(str(path)) == gate.LOCK_NAME:
                opened.append(str(path))
            return real(path, *a, **kw)
        return opener

    def every_way_in(d):
        for call in (gate.held_by, gate.break_stale, lambda r: gate.release(r, "job-a"),
                     lambda r: gate.acquire(r, "job-a", []),
                     lambda r: gate.open_transaction(r, "job-a", [])):
            call(d)
        for mode in ((), ("--status",), ("--release",), ("--break-stale",), ("--acquire",)):
            _main(d, *mode)
        seen, opened[:] = set(opened), []
        return seen

    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        # A lock another version may have left where the gate once looked. It is ignored, so
        # that no refusal has to look at it as a changed file.
        _write(d, gate.LOCK_NAME, text='{"owner": "job-a", "pid": null}')
        _write(d, ".git", "info", "exclude", text=gate.LOCK_NAME + "\n")
        with contextlib.ExitStack() as patches:
            patches.enter_context(mock.patch.object(gate, "open", recorded(open), create=True))
            for name in ("open", "stat", "lstat", "access", "unlink"):      # exists() is a stat
                patches.enter_context(
                    mock.patch.object(gate.os, name, recorded(getattr(os, name))))
            with mock.patch.dict(os.environ, {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}):
                refused = every_way_in(d)
            with _no_git_directory():
                failed = every_way_in(d)
            named = every_way_in(d)
        left = os.path.exists(os.path.join(d, gate.LOCK_NAME))
    assert refused == failed == set() and left, (refused, failed, left)
    assert named == {_lock_file(d)}, named


def test_a_transaction_without_a_git_directory_is_cannot_check():
    """RETARGETED: when only the call for the git directory fails, the lock was taken in the
    work tree. That call is a stand-in: no state of a repository makes git fail in it alone."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, ".git", "info", "exclude", text="*.lock\n")      # nothing else gives it away
        with _no_git_directory():
            rc, out = _main(d, "--acquire", "--owner", "job-a")
        locks = [base for base, _, files in os.walk(d) if gate.LOCK_NAME in files]
    assert (rc, locks) == (2, []), (rc, out, locks)
    assert "CANNOT CHECK" in out and "fatal: THE REASON" in out, out


def test_where_there_is_no_repository_there_is_no_lock():
    """held_by() is None only where there is no repository. A `.git` that cannot be used is
    one; a directory called `.git` with no HEAD in it is not. No lock is taken in either."""
    def broken(d):
        _write(d, ".git", text="gitdir: /nowhere\n")

    plants = {"plain": (os.makedirs, True), "file": (_write, True), "absent": (str, True),
              "stray": (lambda d: _write(d, ".git", "info", "exclude"), True),
              "broken link": (broken, False)}
    got = {}
    with tempfile.TemporaryDirectory() as t:
        for name, (plant, _) in plants.items():
            d = os.path.join(t, name)
            plant(d)
            taken, record = gate.acquire(d, "job-a", [])
            got[name] = (gate.held_by(d) is None, taken, record["owner"],
                         gate.release(d, "job-a")[0], gate.break_stale(d)[0])
        left = [base for base, _, files in os.walk(t) if gate.LOCK_NAME in files]
        want = {n: (free, False, "<lock unusable>", False, False)
                for n, (_, free) in plants.items()}
        assert (got, left) == (want, []), (got, left)
        d = _repo(t)
        gate.acquire(d, "job-a", [])
        with _mode(0, os.path.join(d, ".git")):
            holder = gate.held_by(d)
    assert holder == {"owner": None}, "a git directory nobody may read looks free: %r" % holder


def test_cannot_check_without_a_reason_does_not_deny_the_repository():
    """check() returns no reason, and the line then called a tree whose listing fails "not a
    version-controlled tree"."""
    with tempfile.TemporaryDirectory() as t:
        assert "is not a version-controlled tree" in gate.cannot_check(t)
        d = _repo(t)
        _write(d, ".git", "index", text="this is not an index\n")
        assert gate.check(d, []) == (2, [], [])
        line = gate.cannot_check(d)
        assert "could not list the changed files" in line and "not a version" not in line, line


def test_a_lock_that_cannot_be_created_is_the_answer_whatever_the_claims_do():
    """The claims were resolved for a note after the lock file could not be created, and an
    error there replaced the reason of the refusal."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)

        def fails(*_a, **_k):
            raise FileNotFoundError("git is gone")

        real_open, real_claims = os.open, gate.read_claims

        def read_only(path, *a, **k):
            if str(path).endswith(gate.LOCK_NAME):
                raise OSError(errno.EROFS, "Read-only file system", str(path))
            return real_open(path, *a, **k)

        os.open, gate.read_claims = read_only, fails
        try:
            rc, lines, acquired = gate.open_transaction(d, "job-a", ["a.txt"])
        finally:
            os.open, gate.read_claims = real_open, real_claims
        assert (rc, acquired, len(lines)) == (1, False, 1), lines
        assert "could not be taken" in lines[0] and "Read-only file system" in lines[0], lines


def test_a_path_git_prints_loses_only_the_newline_git_adds():
    """A directory name may itself end in a newline; the lock would go to another directory."""
    with mock.patch.object(gate, "_git", lambda *_a, **_k: (0, "/x/name \n\n", "")):
        assert gate._git_dir("/x") == ("/x/name \n", "")
        assert gate.repo_root("/x") == "/x/name \n"


def test_a_listing_git_cannot_make_is_cannot_check_and_leaves_no_lock_behind():
    """NOT MEASURED: `--acquire` on a damaged index refused, exit 1, over "0 dirty file(s)",
    and the preflight said the tree is not under version control."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        _write(d, ".git", "index", text="this is not an index\n")
        why = subprocess.run(["git", "-C", d, "status"], capture_output=True, text=True,
                             env=dict(_ENV, LC_ALL="C")).stderr.strip()
        acquire = _cli(d, "--acquire", "--owner", "job-a")
        left = os.path.lexists(os.path.join(d, ".git", gate.LOCK_NAME))
        preflight = _cli(d)
        _plant_lock(d)
        held = _cli(d, "--acquire", "--owner", "job-b")
    assert why and "\n" not in why, "the planted index did not stop git: %r" % why
    assert not left, "a transaction that could not be checked left its lock behind"
    for rc, out in (acquire, preflight):
        assert rc == 2 and "CANNOT CHECK" in out and why in out, (rc, out)
        assert "dirty file(s)" not in out and "not a version-controlled" not in out, out
    assert held[0] == 1 and "job-a" in held[1], (
        "a lock held by another job is a refusal, whatever the index: %r" % (held,))


# ── the holder's liveness ───────────────────────────────────────────────────────────────
def test_a_holder_we_may_not_signal_is_not_dead():
    """BROKEN LOCK: a permission refusal means the process EXISTS under another user. It
    was read as gone, and the live lock was cleared."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        path = _plant_lock(d)
        with _kill_raises(PermissionError(1, "Operation not permitted")):
            alive = gate._alive(4242)
            ok, why = gate.break_stale(d)
            _, lines, _ = gate.open_transaction(d, "job-b", [])
        kept = os.path.exists(path)
    assert alive, "_alive said dead for a process that exists"
    assert not ok and kept, "a live lock was cleared (%r)" % why
    assert "gone" not in " ".join(lines), "a live holder was reported gone: %r" % lines


def test_a_holder_that_cannot_be_identified_is_not_dead():
    """BROKEN LOCK: a record not written yet, one without a usable pid, and a liveness
    probe that fails for any other reason each read as "gone". The first of those is the
    ordinary state of a lock between its create and its write. Every case is reported."""
    esrch = ProcessLookupError(3, "No such process")
    cases = {
        "empty record": dict(raw="", exc=esrch),
        "half-written record": dict(raw='{"owner": "job-a", "pi', exc=esrch),
        "no pid": dict(raw='{"owner": "job-a"}', exc=esrch),
        "pid not a number": dict(pid="abc", exc=esrch),
        "pid null": dict(pid=None, exc=esrch),
        "pid a string of digits": dict(pid="4242", exc=esrch),
        "pid a fraction": dict(pid=4242.5, exc=esrch),
        "pid a whole float": dict(pid=4242.0, exc=esrch),
        "pid true": dict(pid=True, exc=esrch),
        "pid zero": dict(pid=0, exc=esrch),
        "pid negative": dict(pid=-7, exc=esrch),
        "pid out of range": dict(pid=2 ** 80, exc=OverflowError("too large")),
        "probe fails otherwise": dict(pid=4242, exc=OSError(22, "Invalid argument")),
    }
    wrong = []
    for name, case in cases.items():
        exc = case.pop("exc")
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            path = _plant_lock(d, **case)
            with _kill_raises(exc):
                try:
                    ok, why = gate.break_stale(d)
                    _, lines, _ = gate.open_transaction(d, "job-b", [])
                except OverflowError as e:
                    ok, why, lines = False, "raised %r" % e, ["gone"]
            if ok or not os.path.exists(path) or "gone" in " ".join(lines):
                wrong.append("%s (cleared=%r, %s)" % (name, ok, lines))
            elif "still running" in why or path not in why:
                wrong.append("%s: the reason must not claim the holder is running, and "
                             "must name the file to inspect: %r" % (name, why))
    assert not wrong, "read as a dead holder: %s" % "; ".join(wrong)


def test_only_a_positive_integer_is_probed():
    """`int()` turned 1.5 and true into pid 1, so a damaged record was answered with the
    state of an unrelated process."""
    with mock.patch.object(gate.os, "kill") as kill:
        got = {repr(p): gate._liveness(p)
               for p in (1.5, True, False, "12", None, 0, -1, [7], float("nan"))}
        probed = list(kill.call_args_list)
        usable = gate._liveness(4242)
    assert set(got.values()) == {"unknown"} and not probed, (got, probed)
    assert usable == "running"


def _cli(d, *args):
    p = subprocess.run([sys.executable, CLI, "--repo", d] + list(args),
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def test_linked_worktrees_each_have_their_own_lock():
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(tmp)
        first, second = [os.path.join(tmp, name) for name in ("first", "second")]
        for tree in (first, second):
            _git(repo, "worktree", "add", "-q", "--detach", tree)
        paths = [os.path.join(_git(tree, "rev-parse", "--absolute-git-dir").strip(), "one-writer.lock")
                 for tree in (first, second)]
        assert paths[0] != paths[1]
        for tree, owner, path in zip((first, second), ("first-job", "second-job"), paths):
            rc, out = _cli(tree, "--acquire", "--owner", owner)
            assert rc == 0 and os.path.isfile(path), out
        rc, out = _cli(first, "--acquire", "--owner", "other-job")
        assert rc == 1 and "first-job" in out, out
        rc, out = _cli(first, "--release", "--owner", "first-job")
        assert rc == 0 and not os.path.exists(paths[0]) and os.path.isfile(paths[1]), out
        rc, out = _cli(second, "--release", "--owner", "second-job")
        assert rc == 0 and not os.path.exists(paths[1]), out


def _main(d, *args):
    """The command line in this process, so that a call can be patched."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), \
            mock.patch.object(sys, "argv", [CLI, "--repo", d] + list(args)):
        rc = gate.main()
    return rc, out.getvalue()


def test_a_lock_taken_by_a_command_that_has_exited_is_not_stale():
    """BROKEN LOCK: `--acquire` recorded the pid of the command itself, which has exited
    before the transaction starts. The lock read as GONE, the next job was told to break
    it, and then both jobs edited one tree."""
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        first = _cli(d, "--acquire", "--owner", "job-a")
        pid = (gate.held_by(d) or {}).get("pid", "absent")
        status = _cli(d, "--status")
        second = _cli(d, "--acquire", "--owner", "job-b")
        broken = _cli(d, "--break-stale")
        third = _cli(d, "--acquire", "--owner", "job-b")
        holder = (gate.held_by(d) or {}).get("owner")
        wrong_owner = _cli(d, "--release", "--owner", "job-b")
        released = _cli(d, "--release", "--owner", "job-a")
        fourth = _cli(d, "--acquire", "--owner", "job-b")
        _cli(d, "--release", "--owner", "job-b")
        unnamed = _cli(d, "--acquire")
        given = (gate.held_by(d) or {}).get("owner")
        plain = _cli(d, "--release")
        as_told = _cli(d, *unnamed[1].split("to release it: the same --repo, ")[-1].split())
        after = _cli(d, "--status")
        with_pid = _cli(d, "--acquire", "--pid", str(os.getpid()))
        _cli(d, *with_pid[1].split("the same --repo, ")[-1].split())
        inside = subprocess.run([sys.executable, CLI, "--acquire"], cwd=d, capture_output=True,
                                text=True)
        told_inside = _cli(d, *inside.stdout.split("to release it: ")[-1].split())
        noted = _cli(d, "--acquire", "--claim", "missing/../f.txt")
        told_noted = _cli(d, *noted[1].splitlines()[0].split("the same --repo, ")[-1].split())
    assert first[0] == 0 and pid is None, (first, pid)
    assert status[0] == 1 and "GONE" not in status[1] and "cannot tell" in status[1], status
    assert second[0] == 1 and "job-a" in second[1] and "--break-stale" not in second[1], second
    assert broken[0] == 1 and "NOT cleared" in broken[1], broken
    assert third[0] == 1 and holder == "job-a", (third, holder)
    assert wrong_owner[0] == 1 and released[0] == 0 and fourth[0] == 0, (
        wrong_owner, released, fourth)
    # Without --owner the recorded name differs for every call, so the command prints it.
    # It stands on the "proceed" line, because nobody may be told to proceed before it is written.
    assert first == (0, "proceed — lock held by 'job-a'; 0 dirty file(s), all claimed\n"), first
    assert unnamed == (0, "proceed — lock held by %r; 0 dirty file(s), all claimed; to release it: "
                          "the same --repo, --release --owner %s\n" % (given, given)), unnamed
    assert plain[0] == 1 and as_told == (0, "released\n") and after[0] == 0, (
        plain, as_told, after)
    start = r"proceed — lock held by '(one-writer-\d+)'; 0 dirty file\(s\), all claimed; to release it: "
    assert re.fullmatch(start + r"the same --repo, --release --owner \1\n", with_pid[1]), with_pid
    assert re.fullmatch(start + r"--release --owner \1\n", inside.stdout), inside
    assert told_inside == (0, "released\n"), told_inside
    # A claim that cannot be used adds a note after the "proceed" line. The options stay on the first.
    head, _, note = noted[1].partition("\n")
    assert noted[0] == 0 and "authorizes nothing" in note and "--release" not in note, noted
    assert re.fullmatch(start + r"the same --repo, --release --owner \1", head), noted
    assert told_noted == (0, "released\n"), told_noted


def test_a_named_holder_process_decides_whether_the_lock_is_stale():
    """BROKEN LOCK: with `--pid`, the process that lives as long as the transaction is the
    one that is probed: live while it runs, stale and clearable once it is gone."""
    child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                             stdin=subprocess.PIPE)
    try:
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            taken = _cli(d, "--acquire", "--owner", "job-a", "--pid", str(child.pid))
            pid = (gate.held_by(d) or {}).get("pid")
            running = _cli(d, "--status")
            refused = _cli(d, "--break-stale")
            child.stdin.close()
            child.wait()
            gone = _cli(d, "--status")
            told = _cli(d, "--acquire", "--owner", "job-b")
            cleared = _cli(d, "--break-stale")
            free = gate.held_by(d) is None
            born_stale = _cli(d, "--acquire", "--owner", "job-b", "--pid", str(child.pid))
            still_free = gate.held_by(d) is None
    finally:
        child.stdin.close()
        child.wait()
    assert taken[0] == 0 and pid == child.pid, (taken, pid)
    assert running[0] == 1 and "GONE" not in running[1] and "cannot" not in running[1], running
    assert refused[0] == 1 and "still running" in refused[1], refused
    assert "GONE" in gone[1] and "--break-stale" in told[1], (gone, told)
    assert cleared[0] == 0 and free, cleared
    assert born_stale[0] == 2 and still_free, (
        "a lock naming a process that does not exist is stale from birth: %r" % (born_stale,))


def test_the_lock_document_states_what_the_lock_does_not_do():
    """The document says that a release compares the owner name only and that the lock does not
    write-protect the tree. If the program changes, the document has to change with it."""
    text = " ".join((Path(__file__).resolve().parents[2] / "specs" / "driver-lock-protocol.md")
                    .read_text(encoding="utf-8").split())
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        first = _cli(d, "--acquire", "--owner", "job-a")
        ended = _cli(d, "--release", "--owner", "job-a")
        second = _cli(d, "--acquire", "--owner", "job-b")
        other = _cli(d, "--release", "--owner", "job-a")
        kept = (gate.held_by(d) or {}).get("owner")
        late = _cli(d, "--release", "--owner", "job-b")
        again = _cli(d, "--acquire", "--owner", "job-b")
        old = _cli(d, "--release", "--owner", "job-b")
        free = gate.held_by(d) is None
        third = _cli(d, "--acquire", "--owner", "job-c", "--pid", str(os.getpid()))
        wrong = _cli(d, "--release", "--owner", "job-a")
        stray = Path(d) / "written-without-the-lock.txt"
        stray.write_text("x")
        held = (gate.held_by(d) or {}).get("owner")
        written = stray.read_text()
    assert [r[0] for r in (first, ended, second, late, again, third)] == [0] * 6
    assert other[0] == 1 and kept == "job-b", (other, kept)
    assert wrong[0] == 1, wrong
    assert held == "job-c" and written == "x", (held, written)
    assert old[0] == 0 and free, old
    for said in ("It does not write-protect the tree: a job that does not ask can still change "
                 "files, and so can one whose lock was released.",
                 "`--release` compares the owner name and nothing else.",
                 "So give every acquisition its own owner name, and release it once."):
        assert text.count(said) == 1, said


def test_an_unusable_pid_option_is_a_usage_error_and_takes_no_lock():
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        got = {a: _cli(d, *a) for a in (
            ("--acquire", "--pid", "0"), ("--acquire", "--pid", "-5"),
            ("--acquire", "--pid", "abc"), ("--acquire", "--pid", str(2 ** 80)), ("--status", "--pid", str(os.getpid())),
            ("--pid", str(os.getpid())), ("--selftest", "--pid", "0"),
            ("--selftest", "--acquire", "--pid", "0"),
            ("--selftest", "--acquire", "--pid", str(os.getpid())))}
        free = gate.held_by(d) is None
    assert free and all(rc == 2 and "--pid" in out and "unrecognized" not in out
                        for rc, out in got.values()), got


def test_control_a_library_caller_is_its_own_holder():
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        ok, record = gate.acquire(d, "job-a", [])
        gate.release(d, "job-a")
        gate.open_transaction(d, "job-b", [])
        opened = gate.held_by(d)
    assert ok and record["pid"] == os.getpid() and opened["pid"] == os.getpid()


def test_status_says_which_of_the_three_states_it_found():
    """BROKEN LOCK: `--status` printed GONE for a holder it could not identify, and for one
    it was not permitted to signal. All three states are a held lock, so all exit 1."""
    got = {}
    for name, exc in (("gone", ProcessLookupError(3, "No such process")),
                      ("running", PermissionError(1, "Operation not permitted")),
                      ("unknown", OSError(22, "Invalid argument"))):
        with tempfile.TemporaryDirectory() as t:
            d = _repo(t)
            _plant_lock(d)
            buf = io.StringIO()
            with _kill_raises(exc), contextlib.redirect_stdout(buf), \
                    mock.patch.object(sys, "argv", [CLI, "--repo", d, "--status"]):
                rc = gate.main()
        got[name] = (rc, "GONE" in buf.getvalue(), "cannot tell" in buf.getvalue())
    assert got == {"gone": (1, True, False), "running": (1, False, False),
                   "unknown": (1, False, True)}, got


def test_control_a_holder_that_no_longer_exists_is_stale_and_can_be_cleared():
    with tempfile.TemporaryDirectory() as t:
        d = _repo(t)
        path = _plant_lock(d)
        with _kill_raises(ProcessLookupError(3, "No such process")):
            alive = gate._alive(4242)
            _, lines, _ = gate.open_transaction(d, "job-b", [])
            ok, why = gate.break_stale(d)
        cleared = not os.path.exists(path)
    assert not alive
    assert "gone" in " ".join(lines) and "--break-stale" in " ".join(lines), lines
    assert ok and cleared, why


def test_control_a_real_child_is_alive_until_it_is_reaped():
    """The same two answers from the kernel rather than a patch, on a child started here."""
    child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                             stdin=subprocess.PIPE)
    try:
        while_running = gate._alive(child.pid)
    finally:
        child.stdin.close()
        child.wait()
    assert while_running and not gate._alive(child.pid)


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        setup_function()
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except unittest.SkipTest as exc:
            print("  skip  %s: %s" % (fn.__name__, exc))
        except Exception as exc:  # a crash in one check must not hide the others
            failures += 1
            print("  FAIL  %s: %s: %s" % (fn.__name__, type(exc).__name__, exc))
        finally:
            teardown_function()
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print("ONE WRITER GATE INPUTS HAVE TEETH - ALL CHECKS PASSED")
