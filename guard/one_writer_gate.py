#!/usr/bin/env python3
"""one_writer_gate.py — one coder per repository, enforced at edit-transaction start.

The shipped default for concurrent editing is that there is none: ONE coder per repo.
An edit pass opening against a working tree that carries ANOTHER job's dirty files
refuses to start — commit or stash between passes. The concurrent-region alternative in
specs/driver-lock-protocol.md is a reference design, not shipped; this gate is the
supported path.

TWO MECHANISMS, AND THE FIRST ONE IS THE GATE
    1. A LOCK, acquired atomically. A dirty-tree snapshot is not a gate: two jobs that
       both look at the same CLEAN tree both see nothing to refuse, both proceed, and both
       write. Measured — both calls returned "proceed" against one tree. So proceeding now
       requires winning `O_CREAT|O_EXCL` on a lock file that records OWNER, SCOPE (the
       claimed paths), pid and time; the winner holds it for the transaction and releases
       it afterwards. Exactly one contender can win, whatever the tree looks like.
    2. The dirty-tree refusal, evaluated UNDER the lock: a tree carrying files outside
       this job's claim means someone was editing without the lock, and that is still a
       refusal.

    A lock left behind by a dead process is reported STALE and is NOT broken automatically
    — an auto-breaking lock is a lock with a social off-switch. `--break-stale` clears one,
    and refuses unless the holder is shown to be GONE: only the kernel's "no such process"
    counts. A permission refusal means the process exists under another user; a record with
    no usable pid (one still being written, for example) or any other probe failure means
    nobody knows. Neither is cleared; the reason names the lock file, for a person to
    inspect. (Pids are reused; the check is a heuristic, and the record carries the creation
    time so an operator can judge.)

    Only the recorded owner can release a lock by name. A record without an owner has none
    who can, so that lock is a person's to inspect and remove. A transaction that ends in an
    error gives its lock back first; when that fails too, the output names the lock file.
    A lock file removed by hand while its owner still works is outside what this protects:
    a second job can then take the lock, and the first one's cleanup can remove it.

    WHOSE PID. The `--acquire` command exits before the work starts, so its own pid says
    nothing about the transaction: recording it made every lock read as stale at once, and
    the next job was told to break it. `--pid PID` names the process that lives as long as
    the transaction. Without it no pid is recorded and the holder is unknown: the lock is
    not stale, `--break-stale` will not clear it, and it ends when its owner releases it or
    a person removes the file. A Python caller of `acquire()` or `open_transaction()` is its
    own holder by default. The named process is looked up once, before the lock is taken. If
    it ends in between, the lock is stale from the start: `--status` says so, and
    `--break-stale` clears it.

THE REFUSAL NAMES ONLY REAL PATHS
    Verbatim from the version-control ledger, and never assembled. Blindly splitting every
    porcelain line on " -> " fabricated `bar.txt` — a path that did not exist — out of an
    untracked file literally named `foo -> bar.txt`. `--porcelain -z` gives each path in its
    own NUL-terminated field, with no quoting to strip. A refusal that garbles a path teaches
    its operator to ignore refusals, which is the social off-switch failure all over again.
    Deletions are named with their status letters, so a path that is dirty-because-absent
    does not read as a file you can go look at.

    Rename detection is turned off, whatever the repository's settings say. A rename is
    listed as what it does to the tree: the old name deleted, the new one added, and both
    count. The source of a copy is not touched by it, and counts only if it changed itself.

    Paths and status letters come from one listing. Asked for the letters a second time, git
    describes a tree that another process may have changed in between.

    Every new file is listed by its own path. Git's default collapses a new directory to
    one entry, and a repository setting can hide new files altogether; both hid another
    job's file. Ignored files stay out of scope: a file hidden by ANY ignore rule git
    applies, one from the user's own configuration included, is not listed.

    A submodule is listed by its own path when it has a new commit or a changed or untracked
    file, however deep, whatever `ignore` in `.gitmodules`, `submodule.<name>.ignore`,
    `diff.ignoreSubmodules` or `status.showUntrackedFiles` hide, here or in a submodule. So a
    claim names the submodule, not a file in it. Every submodule that is checked out is looked
    at; one whose repository git cannot use is CANNOT CHECK, naming it. Named limit: where a
    submodule is not checked out, git does not list what somebody put into its directory.

    Git skips what it may not read, prints a warning, and still reports success. Nothing is
    known about the files there, so such a listing is no listing: CANNOT CHECK, naming the
    directory. That is also the answer for one that turns out to be empty or this job's own.
    A directory that is ignored and holds no tracked file is never read and changes nothing.
    Named limit: an ignore file git may not read, below a directory with a line break in its
    name, is taken for such a skipped file, and the answer is CANNOT CHECK.

    A name that is not printable text is shown as its bytes, one space after the status
    letters where a printable name has two, so no two names print alike. In a note about a
    claim every name is quoted, and one shown as its bytes has a `b` before the quote.

    Claims are normalized against the repository root before comparison, so an absolute
    `--claim` matches git's root-relative reporting instead of refusing the job's own file.
    Symlinks are resolved in the root and in the directories leading to the claimed file,
    never in the last component: a claim on a symlink is not a claim on its target.
    A claim containing `.` or `..` can mean one file as written and another to the system
    (`link/../f`). It counts only when every part before the dots is an existing directory
    and both readings name the same file. Otherwise it authorizes nothing, and the output
    names the claim and says why.

THE REPOSITORY IS THE ONE GIVEN
    Git obeys variables such as GIT_DIR before it obeys `-C`. Under an inherited one the
    gate read, and locked, some other repository. Every git call here runs without the
    variables in REPO_LOCAL_ENV. The user's own git configuration still applies.

    The lock is in the git directory and nowhere else. Where git does not say which directory
    that is, there is no other place to look: a lock taken there would not be the one the
    next job sees.

Usage: one_writer_gate.py [--repo DIR] [--claim FILE ...] [--owner NAME] [--pid PID]
                          [--acquire | --release | --status | --break-stale] [--selftest]
  no mode flag   preflight only: reports what the gate WOULD say and reserves NOTHING.
  --acquire      take the lock and run the dirty-tree check under it; hold until --release.
                 --pid PID names the process that holds it for the transaction.
                 Only exit 0 means that the lock is held. A reader at the other end of a
                 pipe can get "proceed" from a command that then fails and gives it back.
  --release      release a lock this owner holds.

Exit codes: 0 proceed · 1 refuse (lock held elsewhere, a lock file that could not be
created, with the reason, or foreign dirty files, each named) · 2 CANNOT CHECK (not a
version-controlled tree, or git could not list all its changed files, or it did not name
the git directory for `--acquire` — absence of the ledger is never a pass). `--status`: 0
free · 1 held · 2 CANNOT CHECK (no repository git can read, or a lock file that is there
and could not be read). A lock file that was read and carries no usable record is held, by
nobody knows whom.
Gate: guard/tests/test_one_writer_gate.py, and guard/tests/test_one_writer_gate_inputs.py
for the listing, the environment, claims, the lock file and liveness. Red demos: OW1 blinds
the foreign-file detection; OW2 drops O_EXCL so both contenders acquire; OW3 restores the
blind " -> " split so a refusal fabricates a path.
"""
import argparse
import contextvars
import errno
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time

LOCK_NAME = "one-writer.lock"
OWN_PID = object()      # acquire()'s default holder: the calling process

# Variables that point git at a repository, index, object store or setting other than the
# ones `-C DIR` finds: `git rev-parse --local-env-vars`, plus GIT_NAMESPACE, which that list
# leaves out. The gate's tests compare this with the list the installed git prints.
REPO_LOCAL_ENV = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_CONFIG", "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS", "GIT_DIR", "GIT_GRAFT_FILE", "GIT_IMPLICIT_WORK_TREE",
    "GIT_INDEX_FILE", "GIT_NAMESPACE", "GIT_NO_REPLACE_OBJECTS", "GIT_OBJECT_DIRECTORY",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_WORK_TREE",
)


# What the selftest adds to the environment of its own git calls. A context variable, so no
# other thread of the process sees it.
_SELFTEST_ENV = contextvars.ContextVar("one_writer_gate_selftest_env", default={})


# ── the version-control ledger ──────────────────────────────────────────────────────────
def _git_env(**extra):
    """The caller's environment without the variables that would override `-C DIR`."""
    env = {k: v for k, v in os.environ.items() if k not in REPO_LOCAL_ENV}
    env.update(_SELFTEST_ENV.get(), **extra)
    return env


def _git(repo, *args, **env):
    """(returncode, stdout, stderr) of a git call about `repo`, with `env` in its environment.

    The variables in REPO_LOCAL_ENV are removed first. Everything else the caller inherited
    is kept, so the user's own git configuration, ignore rules included, still applies.
    Decoded the way Python decodes file names and arguments, so a name that is not valid
    text still compares equal to the same name given as a claim."""
    p = subprocess.run(["git", "-C", repo] + list(args), capture_output=True,
                       env=_git_env(**env))
    return p.returncode, os.fsdecode(p.stdout), os.fsdecode(p.stderr)


def _reason(err):
    """What git printed on a failure, as one printable line."""
    lines = [line.strip() for line in err.splitlines() if line.strip()]
    return shown("; ".join(lines)) or "git gave no reason"


def _line(out):
    """A path git printed, without the newline git adds. A name may end in white space."""
    return out.removesuffix("\n")


def repo_root(repo):
    """The repository root, or None when this is not a version-controlled tree."""
    rc, out, _ = _git(repo, "rev-parse", "--show-toplevel")
    if rc != 0:
        return None
    return _line(out) or None


def _parse_porcelain_z(blob):
    """(xy, path) per entry, from `git status --porcelain -z --no-renames`.

    -z is deliberate: it emits raw bytes with NO quoting, which the naive line parser got
    wrong. Without rename detection every entry is one field with exactly one path, which may
    itself contain " -> "."""
    entries = []
    for f in blob.split("\0"):
        if len(f) < 4:
            continue
        xy, path = f[:2], f[3:]
        entries.append((xy, path))
    return entries


# What `git status` prints, in the C locale, for something it skips and does not list: a
# directory it cannot open, and a tracked file it cannot look at because of the directory it
# is in. The first is cut off, reason and all, when the path is too long. The second is a bare
# "path: reason", where the path may be empty after a line break in a name.
_SKIPPED_DIRECTORY = re.compile(
    r"^warning: could not open directory '(.+?)(?:': ([^\n']*)$|\n?\Z)",
    re.MULTILINE | re.DOTALL)
_SKIPPED_FILE = re.compile(r"^(.*): (%s)$" % "|".join(
    sorted(re.escape(os.strerror(n)) for n in errno.errorcode)), re.MULTILINE)
# What stands before the reason in a message of git's own, about an ignore file for example:
# words, a quoted name, words. A path can be spelled like that too, so the form settles nothing:
# _unreachable() does.
_MESSAGE = re.compile(r"(?:warning|error|fatal): [a-z][a-z ]* '.*'(?: [a-z ]+)?")


def _directory(path):
    """The directory a file is in, as printed, or the file itself at the top."""
    return os.path.dirname(path) + "/" if os.path.dirname(path) else path


def _unreachable(repo):
    """[(directory, reason)] for the tracked files that cannot be looked at, which is what git
    skips. A file that is not there was looked at. Without the list of files nothing is known,
    and that is the answer. So it is for a repository `git status` looks into and the list does
    not: a submodule git does not call active, or one that .gitmodules does not name.

    Named limit: this looks after the listing, so a directory that became readable in between
    is not found."""
    top = repo_root(repo)
    if top is None:
        return [("the top of the repository", "")]
    rc, out, err = _git(top, "ls-files", "-z", "--recurse-submodules")
    if rc != 0:
        return [("the index", _reason(err))]
    found = []
    for path in filter(None, out.split("\0")):
        try:
            if stat.S_ISDIR(os.lstat(os.path.join(top, path)).st_mode):
                os.lstat(os.path.join(top, path, ".git"))       # none where it was never fetched
                found.append((path + "/", "a repository of its own, whose files were not listed"))
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OSError as exc:
            found.append((_directory(path), exc.strerror))
    return found


def _skipped(repo, err):
    """What git could not read while it listed the files, as one printable line, or ""."""
    skipped = _SKIPPED_DIRECTORY.findall(err)
    files = _SKIPPED_FILE.findall(_SKIPPED_DIRECTORY.sub("", err))
    skipped += [(_directory(path), why) for path, why in files if not _MESSAGE.fullmatch(path)]
    if any(_MESSAGE.fullmatch(path) for path, _ in files):
        skipped += _unreachable(repo)
    return ", ".join("%s could not be read (%s)" % (quoted(path), why or "git gave no reason")
                     for path, why in dict.fromkeys(skipped))


def _hidden_in_submodules(repo, listed):
    """([(xy, path)], "") for the submodules that hold a change and are not in `listed`, or
    ([], reason) when one could not be looked at. That goes for one in `listed` too: git lists
    it for one change, and says nothing about what it could not see beside it.

    `git status` starts another one in each submodule, and that one follows the settings it
    finds there: an ignored submodule of a submodule, or untracked files that are not shown,
    never reach the outer listing. So each submodule is listed here on its own."""
    top = repo_root(repo)
    if top is None:
        return [], "the top of the repository could not be read"
    rc, out, err = _git(top, "ls-files", "--stage", "-z")
    if rc != 0:
        return [], "the index could not be read (%s)" % _reason(err)
    found = []
    for entry in out.split("\0"):
        about, _, path = entry.partition("\t")
        sub = os.path.join(top, path)
        if not about.startswith("160000 ") or os.path.islink(sub):
            continue
        try:
            os.lstat(os.path.join(sub, ".git"))
        except (FileNotFoundError, NotADirectoryError):
            continue        # not checked out, so there is no repository to look into
        except OSError as exc:
            return [], "%s could not be read (%s)" % (quoted(path + "/"), exc.strerror)
        root = repo_root(sub)       # of a repository around it, when its own cannot be used
        try:
            own = root is not None and os.path.samefile(root, sub)
        except OSError:             # it went away since
            own = False
        if not own:
            return [], "%s could not be read (its .git names no repository)" % quoted(path + "/")
        entries, why = _list_dirty(sub)
        if entries is None:
            return [], "in the submodule %s: %s" % (quoted(path), why)
        if entries and path not in listed:
            found.append((" M", path))      # what git prints for it when nothing hides it
    return found, ""


def _list_dirty(repo):
    """(entries, "") as version control reports them, or (None, git's reason). A listing
    that leaves out what git could not read is none, and so is one that leaves out what a
    setting hides in a submodule."""
    rc, out, err = _git(repo, "status", "--porcelain", "-z", "--untracked-files=all",
                        "--no-renames", "--ignore-submodules=none",
                        LC_ALL="C")     # _skipped() reads the messages
    if rc != 0:
        return None, _reason(err)
    why = _skipped(repo, err)
    if why:
        return None, why
    entries = _parse_porcelain_z(out)
    hidden, why = _hidden_in_submodules(repo, {path for _xy, path in entries})
    return (None, why) if why else (entries + hidden, "")


def dirty_entries(repo):
    """[(xy, path), ...] as version control reports them, or None when it cannot."""
    return _list_dirty(repo)[0]


def cannot_check(repo, why=""):
    """The line for exit 2. `why` is the reason git gave when it could not list the files.
    check() does not hand it on; without it the line still says which of the two it is."""
    if why:
        return ("CANNOT CHECK — git could not list the changed files of %s: %s"
                % (shown(repo), why))
    if repo_root(repo) is not None:
        return ("CANNOT CHECK — git could not list the changed files of %s; the one-writer "
                "rule cannot be established here" % shown(repo))
    return ("CANNOT CHECK — %s is not a version-controlled tree; the one-writer rule "
            "cannot be established here" % shown(repo))


def dirty_files(repo):
    """Paths git reports as modified/untracked, or None when it cannot list them."""
    entries = dirty_entries(repo)
    if entries is None:
        return None
    return [path for _xy, path in entries]


def _resolve_directories(path):
    """`path` with symlinks resolved in its directories and its last component kept."""
    parent, leaf = os.path.split(path)
    return os.path.join(os.path.realpath(parent), leaf)


def _read_claim(base, claim):
    """(path, "") for a claim that names one file, or (None, reason) for one that does not.

    Without `.` or `..` there is one reading. With them, the text can be folded as written
    or followed the way the system does, and across a symlink, a file or a missing
    directory the two differ. Choosing either silently authorizes a file the job may not
    have meant, so they must agree."""
    claim = claim.rstrip(os.sep) or os.sep
    path = os.path.join(base, claim)
    parts = claim.split(os.sep)
    dots = (os.curdir, os.pardir)
    if not any(part in dots for part in parts):
        return _resolve_directories(path), ""
    for i, part in enumerate(parts):
        before = os.sep.join(parts[:i])
        if part in dots and not os.path.isdir(os.path.join(base, before)):
            return None, "%s before %r is not an existing directory" % (quoted(before), part)
    as_written = _resolve_directories(os.path.normpath(path))
    followed = (os.path.realpath(path) if parts[-1] in dots else _resolve_directories(path))
    if as_written != followed:
        return None, ("as written it names %s, but the system follows it to %s"
                      % (quoted(as_written), quoted(followed)))
    return as_written, ""


def read_claims(repo, claimed):
    """(names, unusable): the claims as the ledger names them, and [(claim, reason)] for
    each one that authorizes nothing.

    An absolute --claim never matched git's root-relative porcelain, so a job's own file
    was refused as foreign. Git reports a file under the resolved root and never beyond a
    symlink, so the directories are resolved. The last component is NOT: git reports a
    tracked symlink as itself, and resolving it would authorize the file it points at."""
    root = os.path.realpath(repo_root(repo) or repo)
    base = os.path.realpath(repo)
    names, unusable = set(), []
    for c in claimed:
        if not c:
            continue
        path, why = _read_claim(base, c)
        if path is None:
            unusable.append((c, why))
        else:
            names.add(os.path.relpath(path, root).replace(os.sep, "/"))
    return names, unusable


def normalize_claims(repo, claimed):
    """Claims as the ledger names them: root-relative, forward-slashed, normalized."""
    return read_claims(repo, claimed)[0]


def describe_unusable(unusable):
    """One line per claim that authorizes nothing, naming it and saying why. `unusable` as
    read_claims() returns it."""
    return ["NOTE: the claim %s authorizes nothing: %s" % (quoted(c), why)
            for c, why in unusable]


def check(repo, claimed, names=None):
    """Returns (rc, foreign, dirty). rc 0 proceed · 1 refuse · 2 cannot check.

    `names` is `claimed` as read_claims() already resolved it, for a caller that has done so.
    This is the dirty-tree arm ONLY. On its own it reserves nothing — see acquire()."""
    return _check(repo, claimed, names)[:3]


def _check(repo, claimed, names=None):
    """What check() returns, then git's reason when the files could not be listed, then the
    entries for describe(). All of it comes from one call: a second one can fail differently,
    or not at all, or find another tree."""
    entries, why = _list_dirty(repo)
    if entries is None:
        return 2, [], [], why, []
    dirty = [path for _xy, path in entries]
    claimed_set = normalize_claims(repo, claimed) if names is None else names
    foreign = [f for f in dirty if f.replace(os.sep, "/") not in claimed_set]
    return (1 if foreign else 0), foreign, dirty, "", entries


def no_command(text):
    """`text` as printed: a CI log reads `##[error]` or `##vso[...]` as a command, wherever it stands."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)


def shown(name):
    """A name as printed: itself when it is printable text, otherwise its bytes."""
    return no_command(name if name.isprintable() else repr(os.fsencode(name)))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", shown(self.prog))

    def error(self, message):
        super().error(shown(message))


def quoted(name):
    """A name inside a sentence, always in quotes: `'x'` for printable text and `b'x'` for
    bytes. The `b` stands outside the quotes, where no printable name can put one."""
    return no_command(repr(name if name.isprintable() else os.fsencode(name)))


def describe(repo, paths, entries=None):
    """Each path with its status letters and whether it is on disk, so a deletion does not
    read as a file the operator can go and look at.

    `entries` is the listing `paths` came from, as dirty_entries() returns it. Without it the
    files are listed again, and the letters are those of that later moment.

    The status letters are followed by two spaces for a printable name and by one for a
    name shown as bytes, so a file literally called `b'x'` cannot pass for the byte form.

    Git names files from the top of the repository, and `repo` can be a directory below it."""
    letters = {}
    for xy, path in (dirty_entries(repo) or [] if entries is None else entries):
        letters.setdefault(path, []).append(xy)     # two for a file deleted and new again
    up = _line(_git(repo, "rev-parse", "--show-cdup")[1])     # "" at the top
    out = []
    for p in paths:
        xy = letters[p].pop(0) if letters.get(p) else "??"
        # A link is there whether or not its target is.
        on_disk = os.path.lexists(os.path.join(repo, up, p))
        out.append("%s %s%s%s" % (xy, " " if p.isprintable() else "", shown(p),
                                  "" if on_disk else "   (deleted — not on disk)"))
    return out


# ── the lock ────────────────────────────────────────────────────────────────────────────
def _git_dir(repo):
    """(the git directory, "") or (None, git's reason)."""
    rc, out, err = _git(repo, "rev-parse", "--absolute-git-dir")
    if rc != 0 or not _line(out):
        return None, _reason(err)
    return _line(out), ""


def _find_lock(repo):
    """(the path of the lock file, "") or (None, why there is no such path)."""
    git_dir, why = _git_dir(repo)
    if git_dir is None:
        return None, ("git did not name the git directory of %s, where the lock would be: %s"
                      % (shown(repo), why))
    return os.path.join(git_dir, LOCK_NAME), ""


def lock_path(repo):
    """Inside the git directory, so taking the lock never dirties the working tree. None when
    git does not name that directory: any other place would be a second lock."""
    return _find_lock(repo)[0]


def _in_repository(repo):
    """Whether `repo` or a directory above it has a `.git` that git can use or that cannot be
    looked into. A directory of that name without a HEAD is no repository."""
    path = os.path.realpath(repo)
    while True:
        dot_git = os.path.join(path, ".git")
        try:
            os.lstat(os.path.join(dot_git, "HEAD"))
            return True
        except (FileNotFoundError, NotADirectoryError):
            if os.path.isfile(dot_git):     # it names a git directory somewhere else
                return True
        except OSError:
            return True
        if path == os.path.dirname(path):
            return False
        path = os.path.dirname(path)


def _read_lock(path):
    """(holder, why): the record in the lock file, {} when it carries none, or None when the
    file is not there, which alone is a free lock; and the reason when it is there and could
    not be read."""
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
    except (FileNotFoundError, NotADirectoryError) as exc:
        if not os.path.islink(path):
            return None, ""
        return {}, str(exc)     # a link to nothing: `--acquire` finds the name taken
    except OSError as exc:
        return {}, str(exc)
    except (ValueError, RecursionError):    # not UTF-8, not JSON, or nested too deeply
        return {}, ""
    return (record if isinstance(record, dict) else {}), ""


def held_by(repo):
    """The holder's record, or None. Only None means free. For a lock file that carries no
    usable record, or that could not be read, it is a record of nobody, `{"owner": None}`,
    so that `if not held_by(repo)` does not take a held lock for a free one. The same goes for
    a repository whose git directory git does not name. Where there is no repository there is
    no lock file either: that is None too, and not told apart here."""
    path = lock_path(repo)
    if path is None:
        return {"owner": None} if _in_repository(repo) else None
    holder = _read_lock(path)[0]
    if holder is None:
        return None
    return holder or {"owner": None}


def _liveness(pid):
    """"running", "gone" or "unknown". Only "no such process" is evidence of "gone"."""
    # Not int(pid): that turns 1.5 and true into pid 1, an unrelated process. 0 and below
    # address process groups, never one holder.
    if type(pid) is not int or pid <= 0:
        return "unknown"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "gone"
    except PermissionError:     # it exists, and belongs to another user
        return "running"
    except (OSError, OverflowError):
        return "unknown"
    return "running"


def _pid(holder):
    """The recorded pid as printed. A damaged record can hold any text there."""
    text = str(holder.get("pid"))
    return text if text.isprintable() else repr(text)


def _alive(pid):
    """False only when the holder is shown to be gone; "unknown" is not dead."""
    return _liveness(pid) != "gone"


def acquire(repo, owner, scope, pid=OWN_PID):
    """Atomically take the one-writer lock. Returns (True, record) or (False, holder).

    O_CREAT|O_EXCL is the whole mechanism: the kernel serializes the create, so exactly
    one of any number of simultaneous contenders gets the file.

    `scope` is the claimed paths, or a function that returns them. The function is called
    once the lock file exists and before its record is written.

    `pid` is the process that lives as long as the transaction: the caller by default, or
    None when nobody can say, which leaves the holder unknown and the lock never stale.

    A failure once the file exists removes it again and is raised. Without a git directory
    to put the file in there is no lock to take: (False, record), with the reason under
    "error", as for a file that cannot be created."""
    path, why = _find_lock(repo)
    if path is None:
        return False, {"owner": "<lock unusable>", "error": why}
    return _take(path, owner, scope, pid)


def _take(path, owner, scope, pid):
    """acquire(), for the lock file `path`."""
    record = {"owner": owner, "scope": None if callable(scope) else sorted(scope),
              "pid": os.getpid() if pid is OWN_PID else pid,
              "created": time.time()}
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(path, flags, 0o644)
    except FileExistsError:
        holder = _read_lock(path)[0] or {}
        holder.setdefault("owner", "<record not written yet>")
        holder["stale"] = not _alive(holder.get("pid"))
        return False, holder
    except OSError as exc:
        return False, {"owner": "<lock unusable>", "error": str(exc)}
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            if callable(scope):
                record["scope"] = sorted(scope())
            json.dump(record, fh)
    except BaseException as exc:
        _add_note(exc, _remove(path))       # without a record nobody could release it
        raise
    return True, record


def _remove(path):
    """Remove the lock file `path`. Returns "", or a line naming it when it is still there."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        return "the one-writer lock is still there and must be removed by hand: %s" % exc
    return ""


def _give_back(path, record):
    """_remove(), for a lock whose record was written, and only while it is still that one.
    It asks git nothing and raises nothing, because another error can be on its way."""
    holder, why = _read_lock(path)
    if holder is None:
        return ""
    if holder != json.loads(json.dumps(record)):
        return ("the one-writer lock %s was not given back: %s"
                % (shown(path), why or "it is no longer the one this job took"))
    return _remove(path)


def _add_note(exc, line):
    """Have `line`, if there is one, printed below `exc` without replacing it."""
    if line:
        exc.add_note(line)


def release(repo, owner):
    """Release a lock THIS owner holds. Returns (True, "") or (False, reason)."""
    path, why = _find_lock(repo)
    if path is None:
        return False, why
    holder, why = _read_lock(path)
    if holder is None:
        return False, "no lock is held; nothing to release"
    if why:
        return False, "the lock could not be read, so its owner is not known: %s" % why
    if holder.get("owner") is None:
        return False, ("the lock records no owner, so nobody can release it by name — inspect "
                       "%s, and remove it by hand only if nothing is using it" % shown(path))
    if holder.get("owner") != owner:
        return False, ("the lock is held by %r, not %r — releasing another owner's lock is "
                       "how a one-writer rule becomes a no-writer rule"
                       % (holder.get("owner"), owner))
    try:
        os.unlink(path)
    except OSError as exc:
        return False, "could not remove the lock: %s" % exc
    return True, ""


def break_stale(repo):
    """Clear a lock whose holder is gone. Refuses while it runs, and when nobody can tell."""
    path, why = _find_lock(repo)
    if path is None:
        return False, why
    holder = _read_lock(path)[0]
    if holder is None:
        return False, "no lock is held"
    state = _liveness(holder.get("pid"))
    if state == "running":
        return False, ("the holder (pid %s, owner %r) is still running — this is a live "
                       "lock, not a stale one" % (_pid(holder), holder.get("owner")))
    if state != "gone":
        return False, ("cannot tell whether the holder (pid %s, owner %r) is gone, so this "
                       "lock is not known to be stale — inspect %s, and remove it by hand "
                       "only if nothing is using it"
                       % (_pid(holder), holder.get("owner"), shown(path)))
    try:
        os.unlink(path)
    except OSError as exc:
        return False, "could not remove the lock: %s" % exc
    return True, ""


def open_transaction(repo, owner, claimed, pid=OWN_PID):
    """The shipped proceed path: take the lock, THEN check the tree under it.

    The claims are resolved once, after the lock is taken, so the recorded scope, the
    comparison and the notes cannot disagree when the tree changes.

    Returns (rc, lines, acquired). A refusal releases anything it took, and so does an
    error, before it is raised. `pid` as in acquire()."""
    if repo_root(repo) is None:
        return 2, [cannot_check(repo)], False
    names, unusable = set(), []

    def resolve():
        found, not_usable = read_claims(repo, claimed)
        names.update(found)
        unusable.extend(not_usable)
        return names

    path, why = _find_lock(repo)
    if path is None:
        return 2, ["CANNOT CHECK — %s" % why], False
    ok, holder = _take(path, owner, resolve, pid)
    if not ok:
        if "stale" not in holder:       # there is no holder: the file could not be created
            return 1, ["REFUSED — the one-writer lock could not be taken: %s"
                       % holder["error"]], False
        resolve()       # for the notes only: _take() did not get as far as calling it
        line = ("REFUSED — the one-writer lock is held by %r (pid %s)"
                % (holder.get("owner"), _pid(holder)))
        if holder["stale"]:
            line += "; that process is gone — inspect it and use --break-stale"
        return 1, [line] + describe_unusable(unusable), False
    try:
        rc, foreign, dirty, why, entries = _check(repo, claimed, names)
        if rc == 0:
            return 0, ["proceed — lock held by %r; %d dirty file(s), all claimed"
                       % (owner, len(dirty))] + describe_unusable(unusable), True
        if rc == 2:
            lines = [cannot_check(repo, why)]
        else:
            lines = ["REFUSED — the tree carries %d dirty file(s) outside this job's claim; "
                     "commit or stash between passes:" % len(foreign)]
            lines += ["  " + d for d in describe(repo, foreign, entries)]
            lines += describe_unusable(unusable)
    except BaseException as exc:
        _add_note(exc, _give_back(path, holder))
        raise
    left = _give_back(path, holder)
    return rc, lines + (["NOTE: " + left] if left else []), False


# ── teeth ───────────────────────────────────────────────────────────────────────────────
def _race(repo, n=8):
    """n threads contend for the lock at a barrier. Returns the number that acquired."""
    import threading
    barrier = threading.Barrier(n)
    won = []
    lock = threading.Lock()

    def contend(i):
        barrier.wait()
        ok, _ = acquire(repo, "job-%d" % i, ["f%d.txt" % i])
        if ok:
            with lock:
                won.append("job-%d" % i)

    # Each thread gets a copy of this context, so the selftest's environment reaches it.
    threads = [threading.Thread(target=contextvars.copy_context().run, args=(contend, i))
               for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return won


def selftest():
    """The checks below, run without the user's git configuration: a user-wide ignore rule
    would hide the planted files and report a working gate as broken. XDG_CONFIG_HOME is
    set as well because git reads `git/ignore` under it with no configuration at all. Only
    the git calls made here are given these values; `os.environ` is left as it is."""
    names = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "XDG_CONFIG_HOME")
    token = _SELFTEST_ENV.set({n: os.devnull for n in names})
    try:
        return _selftest()
    finally:
        _SELFTEST_ENV.reset(token)


def _selftest():
    """Teeth in a throwaway repo: exactly one of several contenders acquires; a second
    job is refused while the first holds; release lets the next in; a clean tree proceeds;
    a foreign dirty file refuses and is named; a claim given as an absolute path is this
    job's own; a refusal never names a path git did not report; a non-repo is CANNOT
    CHECK."""
    failures = []
    with tempfile.TemporaryDirectory() as d:
        env = _git_env(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

        def git(*a):
            return subprocess.run(["git", "-C", d] + list(a), capture_output=True,
                                  text=True, env=env)
        git("init", "-q", "--template=")    # the user's template can carry an ignore rule
        with open(os.path.join(d, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("committed\n")
        git("add", "a.txt")
        git("commit", "-qm", "base")

        won = _race(d)
        if len(won) != 1:
            failures.append("exactly one contender may acquire the lock; %d did (%r)"
                            % (len(won), won))
        rc, _, acquired = open_transaction(d, "second-job", ["a.txt"])
        if rc != 1 or acquired:
            failures.append("a second job must be REFUSED while the lock is held (rc=%d)" % rc)
        if won:
            ok, why = release(d, "not-the-owner")
            if ok:
                failures.append("releasing another owner's lock must be refused")
            ok, why = release(d, won[0])
            if not ok:
                failures.append("the holder must be able to release: %s" % why)
        rc, _, acquired = open_transaction(d, "third-job", ["a.txt"])
        if rc != 0 or not acquired:
            failures.append("a released lock must let the next job in (rc=%d)" % rc)
        release(d, "third-job")

        rc, foreign, _ = check(d, ["a.txt"])
        if rc != 0:
            failures.append("clean tree must proceed (rc=%d foreign=%r)" % (rc, foreign))
        with open(os.path.join(d, "other_job.txt"), "w", encoding="utf-8") as fh:
            fh.write("someone else's in-flight edit\n")
        rc, foreign, _ = check(d, ["a.txt"])
        if rc != 1 or foreign != ["other_job.txt"]:
            failures.append("foreign dirty file must refuse and be named "
                            "(rc=%d foreign=%r)" % (rc, foreign))
        rc, foreign, _ = check(d, ["a.txt", "other_job.txt"])
        if rc != 0:
            failures.append("a dirty file inside this job's claim must proceed (rc=%d)" % rc)
        rc, foreign, _ = check(d, [os.path.join(d, "a.txt"),
                                   os.path.join(d, "other_job.txt")])
        if rc != 0:
            failures.append("an ABSOLUTE claim names the same file as the ledger's "
                            "relative path (rc=%d foreign=%r)" % (rc, foreign))
        os.remove(os.path.join(d, "other_job.txt"))

        weird = "foo -> bar.txt"
        with open(os.path.join(d, weird), "w", encoding="utf-8") as fh:
            fh.write("a filename that contains the rename arrow\n")
        rc, foreign, _ = check(d, [])
        if foreign != [weird]:
            failures.append("a file literally named %r must be named verbatim, not split "
                            "into a path that does not exist (got %r)" % (weird, foreign))
        for f in foreign:
            if not os.path.exists(os.path.join(d, f)):
                failures.append("the refusal named %r, which is not on disk — a fabricated "
                                "path teaches the operator to ignore refusals" % f)
        os.remove(os.path.join(d, weird))

        git("mv", "a.txt", "renamed.txt")
        rc, foreign, _ = check(d, [])
        if sorted(foreign) != ["a.txt", "renamed.txt"]:
            failures.append("a rename must be named by both its paths (got %r)" % foreign)
    with tempfile.TemporaryDirectory() as empty:
        rc, _, _ = check(empty, [])
        if rc != 2:
            failures.append("a non-repo must be CANNOT CHECK, never a pass (rc=%d)" % rc)
    for f in failures:
        print("  FAIL  %s" % f)
    if failures:
        print("one-writer gate selftest: %d check(s) RED" % len(failures))
        return 1
    print("one-writer gate selftest: exactly one contender acquires, a second is refused "
          "until release, the refusal names only real paths, and an absolute claim is "
          "this job's own")
    return 0


def main():
    ap = Parser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--claim", nargs="*", default=[],
                    help="files this job owns (dirty inside the claim does not refuse)")
    ap.add_argument("--owner", default=None,
                    help="who is taking the lock (recorded in it). The default differs for "
                         "every call, so name the owner when you will use --release")
    ap.add_argument("--pid", type=int, default=None,
                    help="with --acquire: the process that holds the lock for the whole "
                         "transaction. Without it no pid is recorded, the holder is "
                         "unknown, and the lock ends only by --release or by hand")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--acquire", action="store_true",
                      help="take the lock and check under it; hold until --release")
    mode.add_argument("--release", action="store_true", help="release a lock this owner holds")
    mode.add_argument("--status", action="store_true", help="report who holds the lock")
    mode.add_argument("--break-stale", action="store_true",
                      help="clear a lock whose holder process is gone (refuses if it is "
                           "running, or if that cannot be established)")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    unnamed = args.owner is None
    if unnamed:
        args.owner = "one-writer-%d" % os.getpid()
    if args.pid is not None:
        if not args.acquire or args.selftest:
            ap.error("--pid only applies to --acquire, without --selftest")
        if args.pid <= 0:
            ap.error("--pid must be the pid of one process, not %d" % args.pid)
        if _liveness(args.pid) != "running":
            ap.error("--pid %d is not a running process, so it cannot hold the lock"
                     % args.pid)
    if args.selftest:
        return selftest()
    if args.status:
        git_dir, why = _git_dir(args.repo)
        if git_dir is None:
            print("CANNOT CHECK — git finds no repository it can read at %s, so there is no "
                  "lock to look at: %s" % (shown(args.repo), why))
            return 2
        holder, why = _read_lock(os.path.join(git_dir, LOCK_NAME))
        if why:
            print("CANNOT CHECK — the one-writer lock is there and could not be read: %s"
                  % no_command(why))
            return 2
        if holder is None:
            print("one-writer lock: free")
            return 0
        note = {"gone": " — holder process is GONE (stale)",
                "unknown": " — cannot tell whether the holder process is running"}
        print(no_command("one-writer lock held by %r (pid %s, scope %r)%s"
                         % (holder.get("owner"), _pid(holder), holder.get("scope"),
                            note.get(_liveness(holder.get("pid")), ""))))
        return 1
    if args.release:
        ok, why = release(args.repo, args.owner)
        print("released" if ok else no_command("NOT released — %s" % why))
        return 0 if ok else 1
    if args.break_stale:
        ok, why = break_stale(args.repo)
        print("stale lock cleared" if ok else no_command("NOT cleared — %s" % why))
        return 0 if ok else 1
    if args.acquire:
        rc, lines, acquired = open_transaction(args.repo, args.owner, args.claim, args.pid)
        if acquired and unnamed:
            # On the "proceed" line, which is the first; notes on the claims may follow it.
            same = "the same --repo, " if args.repo != "." else ""
            lines = ["%s; to release it: %s--release --owner %s"
                     % (lines[0], same, args.owner)] + lines[1:]
        try:
            # In one call: a note that cannot be shown must not follow a "proceed" that was. A pipe
            # that breaks half way can still have passed the "proceed" on; the usage text says so.
            print(no_command("\n".join(lines)), flush=True)
        except BaseException as exc:    # nobody was told "proceed", so nobody holds the lock
            if acquired:
                try:
                    why = release(args.repo, args.owner)[1]
                except OSError as again:
                    why = str(again)
                _add_note(exc, why and "NOT released — %s" % why)
            raise
        return rc
    if repo_root(args.repo) is None:
        rc, foreign, dirty, why, entries = 2, [], [], "", []
    else:
        rc, foreign, dirty, why, entries = _check(args.repo, args.claim)
    if rc == 2:
        print(cannot_check(args.repo, why))
    elif rc == 1:
        print("WOULD REFUSE — the tree carries %d dirty file(s) outside this job's claim; "
              "commit or stash between passes:" % len(foreign))
        for line in describe(args.repo, foreign, entries):
            print("  %s" % line)
    else:
        print("would proceed — no dirty files outside this job's claim (%d dirty, all "
              "claimed)" % len(dirty))
    if rc != 2:
        for line in describe_unusable(read_claims(args.repo, args.claim)[1]):
            print(line)
    print("NOTE: preflight only — this reserved NOTHING. Two jobs can both get this "
          "answer. Use --acquire to take the lock the transaction runs under.")
    return rc


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
