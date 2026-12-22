"""Gate for the INPUTS guard/one_writer_gate.py decides from: the file listing, the
environment its git calls inherit, the spelling of a claim, and the liveness of a holder.

Each red case is labelled with the direction the fault pushed the verdict:
    HIDDEN         a foreign file existed and the refusal did not name it, or let it pass
    RETARGETED     the gate read, or locked, a repository other than the one it was given
    FALSE REFUSAL  the job's own claimed file was refused as foreign
    BROKEN LOCK    a lock whose holder was not shown to be gone was reported stale, or cleared
Tests named `test_control_*` hold behaviour that was already right and must stay right.

Holder liveness is exercised only with `os.kill` patched, or on a child process this file
started and reaped itself. Nothing here signals another process.

Runs two ways: under pytest and standalone —
`python3 guard/tests/test_one_writer_gate_inputs.py`.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import one_writer_gate as gate  # noqa: E402

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "one_writer_gate.py")

# The fixture's own git calls start from an environment with no GIT_* variable at all, so
# a fixture never lands in whatever repository the caller's environment points at.
_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
_ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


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


# ── the inherited environment ───────────────────────────────────────────────────────────
def test_an_inherited_git_variable_cannot_change_the_verdict():
    """RETARGETED / HIDDEN: the repository given holds another job's new file and a second
    one is clean. Whatever git variable the caller inherited, the verdict must be about
    the first. Every variable is tried and every wrong verdict reported."""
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


def test_the_selftest_does_not_write_into_an_inherited_repository():
    """RETARGETED: the selftest builds a throwaway repository and commits to it. Under an
    inherited GIT_DIR those commits went to the caller's repository."""
    with tempfile.TemporaryDirectory() as t:
        other = _repo(t, "other")
        before = _git(other, "rev-parse", "HEAD")
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(other, ".git")}):
            with contextlib.redirect_stdout(buf):
                rc = gate.selftest()
        after = _git(other, "rev-parse", "HEAD")
    assert after == before, "the selftest committed to the repository in GIT_DIR"
    assert rc == 0, buf.getvalue()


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
            "mine.txt", "mine.txt/", "./mine.txt", "sub/../mine.txt", "absent/../mine.txt",
            os.path.join(d, "mine.txt"))}
        os.remove(os.path.join(d, "mine.txt"))
        got["deleted"] = gate.check(d, ["mine.txt"])[0]
        with mock.patch.object(gate.os, "getcwd", return_value=d):
            outside = gate.normalize_claims(d, ["/", "../elsewhere.txt"])
    assert set(got.values()) == {0}, got
    assert all(c.startswith("..") for c in outside), (
        "a claim outside the repository must stay outside it: %r" % outside)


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
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except Exception as exc:  # a crash in one check must not hide the others
            failures += 1
            print("  FAIL  %s: %s: %s" % (fn.__name__, type(exc).__name__, exc))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print("ONE WRITER GATE INPUTS HAVE TEETH - ALL CHECKS PASSED")
