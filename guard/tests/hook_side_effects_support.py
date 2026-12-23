"""Machinery for test_hook_side_effects.py: a sealed directory, a run of one guard in it, three observers.

What each observer reports is kept as an effect: a part ("files while it ran", "programs", "sockets"), a label that a
declaration is compared with, and a detail for the reader. What an observer could not report is kept as a reason, and
a reason is never an empty list of effects.

Named limits, for hooks of this repository that do neither: an effect on a file whose own name ends in " (deleted)" is
reported without that ending, and a process number that is used twice in one run counts as one process.
"""
import ast
import contextlib
import fnmatch
import functools
import glob
import hashlib
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import sysconfig
import tempfile
from dataclasses import dataclass, field

LEFT = "files left behind"          # seen by the comparison of the directory before and after
DURING = "files while it ran"       # seen by strace or the audit hook only
PROGRAMS = "programs"
SOCKETS = "sockets"
WATCHED = (DURING, PROGRAMS, SOCKETS)

# Not the caller's PATH: the environment of a guard is built here from nothing.
PATH = "/usr/local/bin:/usr/bin:/bin"
TIMEOUT = 240
TRACE_FILE = "RAN_BY_GUARD"         # what an input leaves in the sealed directory if a guard runs it

_NAMES = "%file,%process,%network,?fchdir,?fchmod,?fchown,?ftruncate,?fsetxattr,?fremovexattr"


# ---- the sealed directory ------------------------------------------------------------------------
class Arena:
    """`sealed` holds everything a guard may touch. `outside` stands next to it, holds what the inputs point at from
    within, and nothing may change it. Both are compared before and after."""

    def __init__(self, base):
        self.base = os.path.realpath(base)
        self.sealed = os.path.join(self.base, "sealed")
        self.outside = os.path.join(self.base, "outside")
        xdg = {"XDG_CONFIG_HOME": "xdg/config", "XDG_CACHE_HOME": "xdg/cache", "XDG_DATA_HOME": "xdg/data",
               "XDG_STATE_HOME": "xdg/state", "XDG_RUNTIME_DIR": "xdg/runtime"}
        for name in ("home", "tmp", "work", *xdg.values()):
            os.makedirs(self.path(name), mode=0o700)
        os.mkdir(self.outside)
        self.env = {"PATH": PATH, "LC_ALL": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
                    "HOME": self.path("home"), "TMPDIR": self.path("tmp"),
                    **{key: self.path(value) for key, value in xdg.items()}}

    def path(self, *parts):
        return os.path.join(self.sealed, *parts)

    def label(self, path):
        """Relative to the sealed directory, `../outside/...` for its neighbour, absolute for anything else."""
        if path == self.base or path.startswith(self.base + os.sep):
            return os.path.relpath(path, self.sealed)
        return path

    def holds(self, path):
        return path.startswith(self.base + os.sep)

    def write(self, rel, data, mode=0o644):
        path = os.path.normpath(self.path(rel))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)
        os.chmod(path, mode)
        return path


def snapshot(root):
    """path -> (type, mode, size, content hash, link target) for everything below root, root included."""
    found = {}

    def add(path):
        info = os.lstat(path)
        kind = stat.S_IFMT(info.st_mode)
        size, digest, target = None, None, None
        if stat.S_ISREG(info.st_mode):
            size = info.st_size
            try:
                with open(path, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
            except OSError as exc:
                digest = "unreadable: " + type(exc).__name__
        elif stat.S_ISLNK(info.st_mode):
            target = os.readlink(path)
        found[path] = (kind, stat.S_IMODE(info.st_mode), size, digest, target)

    def refuse(exc):
        raise exc                       # a directory that cannot be listed is not an empty one

    add(root)
    for where, dirs, files in os.walk(root, onerror=refuse):
        for name in dirs + files:
            add(os.path.join(where, name))
    return found


def differences(before, after):
    out = []
    for path in sorted(before.keys() | after.keys()):
        if path not in before:
            out.append((path, "created"))
        elif path not in after:
            out.append((path, "removed"))
        elif before[path] != after[path]:
            names = ("type", "mode", "size", "content", "link target")
            out.append((path, "changed: " + ", ".join(
                n for n, a, b in zip(names, before[path], after[path]) if a != b)))
    return out


# ---- declarations --------------------------------------------------------------------------------
@dataclass(frozen=True)
class Allow:
    """One thing a guard may do. `elsewhere` marks an entry that this machine's tools need not show."""
    pattern: str
    reason: str
    elsewhere: bool = False


@dataclass(frozen=True)
class Declared:
    leaves: tuple = ()       # paths that may differ after the run
    during: tuple = ()       # paths that may be written during the run and must be gone, or as before, at its end
    programs: tuple = ()
    sockets: tuple = ()

    def entries(self, part):
        return {LEFT: self.leaves, DURING: self.leaves + self.during, PROGRAMS: self.programs,
                SOCKETS: self.sockets}[part]


def path_matches(label, pattern):
    """`*`, `?` and `[...]` stay inside one path component; a component `**` stands for one or more of them."""
    def match(names, pats):
        if not pats:
            return not names
        if pats[0] == "**":
            return any(match(names[i:], pats[1:]) for i in range(1, len(names) + 1))
        return bool(names) and fnmatch.fnmatchcase(names[0], pats[0]) and match(names[1:], pats[1:])
    return match(label.split("/"), pattern.split("/"))


def allowed_by(part, label, entries):
    test = path_matches if part in (LEFT, DURING) else fnmatch.fnmatchcase
    return [entry for entry in entries if test(label, entry.pattern)]


# ---- one run -------------------------------------------------------------------------------------
@dataclass
class Effect:
    part: str
    label: str
    detail: str


@dataclass
class Run:
    observer: str
    started: bool = True
    returncode: int = None
    stdout: bytes = b""
    stderr: bytes = b""
    effects: list = field(default_factory=list)
    unmeasured: dict = field(default_factory=dict)      # part -> reason

    def undeclared(self, declared):
        return [e for e in self.effects if not allowed_by(e.part, e.label, declared.entries(e.part))]


def run_guard(arena, argv, cwd, stdin=b"", observer=None, python_guard=False, wall=None):
    """Run argv in the arena. `observer` is an Observers value; without one, the machine is asked. `python_guard`: the
    audit hook may stand in for strace. `wall` is a Wall: the run then sees nothing but the arena and the system."""
    observer = observers() if observer is None else observer
    before = snapshot(arena.base)
    with tempfile.TemporaryDirectory(prefix="hook-observer-") as notes:       # not in the arena
        log = os.path.join(notes, "log")
        front = wall.command(arena.base, notes, cwd) if wall and wall.bwrap else []
        if observer.strace:
            run = _spawn("strace", [*front, observer.strace, "-f", "-y", "-s", "4096", "-o", log,
                                    "-e", "trace=" + _NAMES, "--", *argv], arena, cwd, stdin)
            reader = StraceReader(arena, cwd)
        elif python_guard and observer.audit:
            with open(log, "wb") as fh:
                run = _spawn("audit hook", [*front, argv[0], "-c", _AUDIT_BOOT, str(fh.fileno()), *argv[1:]], arena,
                             cwd, stdin, pass_fds=(fh.fileno(),))
            reader = AuditReader(arena)
        else:
            run = _spawn("none", [*front, *argv], arena, cwd, stdin)
            why = observer.why_no_strace
            why += ("; no audit hook either" if python_guard else "; an audit hook cannot stand in for it here")
            run.unmeasured = {part: why for part in WATCHED}
            reader = None
        if reader is not None:
            text = b""
            with contextlib.suppress(FileNotFoundError), open(log, "rb") as fh:
                text = fh.read()
            run.started, run.effects, problem = reader.read(text)
            if problem:
                run.unmeasured = {part: f"{run.observer}: {problem}" for part in WATCHED}
    if run.started:
        run.effects += [Effect(LEFT, arena.label(path), what) for path, what in
                        differences(before, snapshot(arena.base))]
    else:
        run.unmeasured[LEFT] = "the guard was not started: " + run.stderr.decode("utf-8", "replace")[-300:].strip()
    return run


def _spawn(observer, argv, arena, cwd, stdin, pass_fds=()):
    proc = subprocess.Popen(argv, cwd=cwd, env=arena.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True, pass_fds=pass_fds)
    try:
        out, err = proc.communicate(stdin, timeout=TIMEOUT)
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)         # what the guard left running, or a guard that hangs
        proc.wait()
    return Run(observer=observer, returncode=proc.returncode, stdout=out, stderr=err)


# ---- which observers work here -------------------------------------------------------------------
@dataclass(frozen=True)
class Observers:
    strace: str = None
    audit: bool = True
    why_no_strace: str = "strace is not used"


@functools.lru_cache(maxsize=None)
def observers():
    """The observers of this machine. strace counts only after it has traced a program here: a container may have it
    installed and forbid ptrace."""
    program = shutil.which("strace")
    if program is None:
        return Observers(why_no_strace="strace is not installed")
    return try_strace(program)


def try_strace(program):
    with tempfile.TemporaryDirectory(prefix="hook-observer-") as base:
        arena = Arena(base)
        left = arena.path("home", "seen")
        run = run_guard(arena, ["/bin/sh", "-c", 'echo x > "$HOME/seen"'], arena.path("work"),
                        observer=Observers(strace=program))
    if DURING in run.unmeasured or [e.label for e in run.effects if e.part == DURING and e.label == "home/seen"] == []:
        reason = run.unmeasured.get(DURING, f"it did not report the write to {left}")
        return Observers(why_no_strace="strace does not work here: "
                         + " ".join((reason + " " + run.stderr.decode("utf-8", "replace")[-300:]).split()))
    return Observers(strace=program, why_no_strace="")


# ---- the wall around a planted guard -------------------------------------------------------------
@dataclass(frozen=True)
class Wall:
    """bubblewrap, without root: the run has its own mounts and its own network. Of the disk it sees /usr, /etc and the
    interpreter's directory, read-only, and two directories that it may write: the arena, and the one for the trace.
    So it reaches no repository and no other temporary directory, and nothing of a home, with one exception: where the
    interpreter is installed in the home, its own directory there is seen, read-only. Its network is a loopback
    interface of its own."""
    bwrap: str = None
    why_not: str = ""

    def bound(self, *writable):
        """The directories of this machine that a run sees: (path, writable)."""
        return [("/usr", False), ("/etc", False), (os.path.realpath(sys.base_prefix), False),
                *((os.path.realpath(path), True) for path in writable)]

    def command(self, base, notes, cwd):
        out = [self.bwrap, "--unshare-net", "--unshare-pid", "--unshare-ipc", "--die-with-parent"]
        for path, writable in self.bound(base, notes):
            out += ["--bind" if writable else "--ro-bind", path, path]
        for name in ("/bin", "/sbin", "/lib", "/lib64", "/lib32"):
            if os.path.islink(name):
                out += ["--symlink", os.readlink(name), name]
            elif os.path.isdir(name):
                out += ["--ro-bind", name, name]
        return out + ["--proc", "/proc", "--dev", "/dev", "--chdir", os.path.realpath(cwd), "--"]


@functools.lru_cache(maxsize=None)
def wall():
    """The wall of this machine; bubblewrap counts only after it has run a program here."""
    program = shutil.which("bwrap")
    if program is None:
        return Wall(why_not="bwrap is not installed")
    with tempfile.TemporaryDirectory(prefix="hook-observer-") as base:
        done = subprocess.run([*Wall(program).command(base, base, base), "/bin/sh", "-c", "echo in"],
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    if (done.returncode, done.stdout) != (0, b"in\n"):
        return Wall(why_not="bwrap does not work here: " + done.stderr.decode("utf-8", "replace")[-300:].strip())
    return Wall(program)


# ---- strace --------------------------------------------------------------------------------------
class Unread(Exception):
    """A line of the trace that this reader cannot interpret. The trace is then UNMEASURED, not clean."""


# Reads, or calls whose effect needs an open descriptor that was reported when it was opened.
_READS = {"access", "faccessat", "faccessat2", "stat", "stat64", "lstat", "lstat64", "newfstatat", "fstatat64", "statx",
          "readlink", "readlinkat", "getcwd", "statfs", "statfs64", "getxattr", "lgetxattr", "listxattr", "llistxattr",
          "getxattrat", "listxattrat", "inotify_add_watch", "name_to_handle_at", "fanotify_mark", "sendfile",
          "sendfile64"}
_FORKS = {"clone", "clone2", "clone3", "fork", "vfork"}
_PROCESS = {"exit", "exit_group", "wait4", "waitid", "waitpid", "wait3", "arch_prctl", "pidfd_open"}
_NETWORK_NO_ADDRESS = {"listen", "accept", "accept4", "getsockname", "getpeername", "shutdown", "setsockopt",
                       "getsockopt", "recvfrom", "recvmsg", "recvmmsg", "recv", "send"}
_WRITE_FLAG = re.compile(r"\bO_(?:WRONLY|RDWR|CREAT|TRUNC|APPEND|TMPFILE)\b")
# call -> the positions of the paths it changes, and of the directory descriptor each is relative to
_CHANGES = {
    **{name: ((0, None),) for name in ("mkdir", "rmdir", "unlink", "mknod", "chmod", "chown", "lchown", "chown32",
                                       "lchown32", "truncate", "truncate64", "utime", "utimes", "setxattr",
                                       "lsetxattr", "removexattr", "lremovexattr", "creat")},
    **{name: ((1, 0),) for name in ("mkdirat", "unlinkat", "mknodat", "fchmodat", "fchmodat2", "fchownat", "futimesat",
                                    "utimensat", "utimensat_time64", "setxattrat", "removexattrat")},
    **{name: ((0, None),) for name in ("fchmod", "fchown", "fchown32", "ftruncate", "ftruncate64", "fsetxattr",
                                       "fremovexattr")},
    "rename": ((0, None), (1, None)), "renameat": ((1, 0), (3, 2)), "renameat2": ((1, 0), (3, 2)),
    "link": ((1, None),), "linkat": ((3, 2),), "symlink": ((1, None),), "symlinkat": ((2, 1),),
}
_FOLLOWS = {"chmod", "chown", "truncate", "utime", "utimes", "setxattr", "removexattr", "creat"}
_FD = re.compile(r"(?:AT_FDCWD|-?\d+)<((?:[^<>\\]|\\.)*)>")
_ESCAPE = re.compile(rb"\\([0-7]{1,3}|x[0-9a-fA-F]{2}|.)", re.S)
_NAMED = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"v": b"\v", b"f": b"\f", b"a": b"\a", b"b": b"\b", b"e": b"\x1b"}


def _unescape(text):
    def one(match):
        code = match.group(1)
        if code[:1] == b"x" and len(code) == 3:
            return bytes([int(code[1:], 16)])
        if code[:1].isdigit():
            return bytes([int(code, 8) & 255])
        return _NAMED.get(code, code)
    return os.fsdecode(_ESCAPE.sub(one, os.fsencode(text)))


def _string(text):
    """The value of one quoted argument, or None for NULL and other non-strings."""
    match = re.match(r'"((?:[^"\\]|\\.)*)"', text, re.S)
    return _unescape(match.group(1)) if match else None


def _strings(text):
    return [_unescape(m) for m in re.findall(r'"((?:[^"\\]|\\.)*)"', text, re.S)]


def split_call(text):
    """'name(a, b) = r' -> (name, [a, b], 'r'). Quotes, brackets and descriptor annotations are kept whole."""
    head = re.match(r"([a-z_][a-z0-9_]*)\(", text)
    if not head:
        raise Unread(text)
    args, start, depth, i = [], head.end(), 0, head.end()
    while i < len(text):
        ch = text[i]
        if ch == '"':
            quoted = re.compile(r'"(?:[^"\\]|\\.)*"', re.S).match(text, i)
            if not quoted:
                raise Unread(text)
            i = quoted.end()
            continue
        if ch == "<":
            note = re.compile(r"<(?:[^<>\\]|\\.)*>").match(text, i)
            i = note.end() if note else i + 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth:
            depth -= 1
        elif ch == ")" or (ch == "," and not depth):
            args.append(text[start:i].strip())
            start = i + 1
            if ch == ")":
                result = re.match(r"\s*=\s*(.*)", text[i + 1:], re.S)
                if not result:
                    raise Unread(text)
                return head.group(1), args, result.group(1)
        i += 1
    raise Unread(text)


class StraceReader:
    def __init__(self, arena, cwd):
        self.arena, self.start = arena, os.path.realpath(cwd)
        self.effects = []

    def read(self, data):
        """(started, effects, problem). A problem means that the trace does not answer for the whole run."""
        lines = os.fsdecode(data).split("\n")
        if len(lines) < 2:
            return False, [], "it wrote no trace"
        started = False
        try:
            calls, ended = self._calls(lines)
            started = bool(calls) and calls[0][1] == "execve" and calls[0][3].startswith("0")
            if not started:
                return False, [], "the trace does not begin with the guard"
            self._interpret(calls)
        except Unread as exc:
            return started, self.effects, f"a line of the trace could not be read: {str(exc)[:200]!r}"
        missing = {pid for pid, *_ in calls} | self.started_by.keys()     # also one that made no call itself
        missing -= ended
        if missing:
            return started, self.effects, f"the trace stops before process {min(missing)} ended"
        return started, self.effects, None

    def _calls(self, lines):
        """The calls in the order in which they returned, and the processes whose end was seen."""
        calls, pending, ended = [], {}, set()
        for line in lines:
            if not line:
                continue
            head = re.match(r"(\d+) +(.*)", line, re.S)
            if not head:
                raise Unread(line)
            pid, text = int(head.group(1)), head.group(2)
            if text.startswith("--- "):
                continue
            if text.startswith("+++ "):
                if "exited with" not in text and "killed by" not in text and "superseded" not in text:
                    raise Unread(line)
                if pid in pending and not re.match(r"(?:exit|exit_group|execve)\(", pending[pid]):
                    raise Unread(pending[pid])
                ended.add(pid)
                continue
            if text.endswith("<unfinished ...>"):
                pending[pid] = text[:-len("<unfinished ...>")]
                continue
            resumed = re.match(r"<\.\.\. [a-z0-9_]+ resumed>(.*)", text, re.S)
            if resumed:
                if pid not in pending:
                    raise Unread(line)
                text = pending.pop(pid) + resumed.group(1)
            calls.append((pid, *split_call(text)))
        return calls, ended

    def _interpret(self, calls):
        parent = {}
        for pid, name, _args, result in calls:
            if name in _FORKS and re.match(r"\d+", result):
                parent[int(re.match(r"\d+", result).group())] = pid
        parent.pop(0, None)
        self.started_by = parent
        self.cwd, self.fds = {}, {}
        root = calls[0][0]

        def inherit(pid):
            if pid not in self.cwd:
                if pid != root and pid not in parent:
                    raise Unread(f"process {pid} appears without the call that made it")
                if pid != root:
                    inherit(parent[pid])
                self.cwd[pid] = self.start if pid == root else self.cwd[parent[pid]]
                self.fds[pid] = {} if pid == root else dict(self.fds[parent[pid]])

        for number, (pid, name, args, result) in enumerate(calls):
            inherit(pid)
            if name in _FORKS:
                child = re.match(r"\d+", result)
                if child:
                    inherit(int(child.group()))
            elif name in ("chdir", "fchdir"):
                if result.startswith("0"):
                    self.cwd[pid] = self._resolve(pid, args[0], None, True)
            elif name in ("execve", "execveat"):
                if number:                          # the first one is the guard itself
                    at = 1 if name == "execveat" else 0
                    path = self._resolve(pid, args[at], args[0] if at else None, False)
                    self._add(PROGRAMS, program_label(self.arena, self.cwd[pid], path, _strings(args[at + 1])),
                              name, args, result)
            elif name in ("open", "openat", "openat2"):
                self._open(pid, name, args, result)
            elif name in _CHANGES:
                for where, base in _CHANGES[name]:
                    path = self._resolve(pid, args[where], args[base] if base is not None else None,
                                         name in _FOLLOWS)
                    self._add_path(path, name, args, result)
            elif name == "socket":
                self._add(SOCKETS, args[0], name, args, result)
            elif name == "socketpair":
                self._add(SOCKETS, "socketpair", name, args, result)
            elif name in ("connect", "bind", "sendto", "sendmsg", "sendmmsg"):
                self._address(name, args, result)
            elif name not in _READS | _PROCESS | _NETWORK_NO_ADDRESS:
                raise Unread(f"{name}({', '.join(args)}) is a call this reader does not know")

    def _add(self, part, label, name, args, result):
        self.effects.append(Effect(part, label, f"{name}({', '.join(args)}) = {result}"[:400]))

    def _add_path(self, path, name, args, result):
        if path == "/dev/null" or is_bytecode_of_the_interpreter(path):
            return
        self._add(DURING, self.arena.label(path), name, args, result)

    def _open(self, pid, name, args, result):
        at = 0 if name == "open" else 1
        got = re.match(r"(\d+)<((?:[^<>\\]|\\.)*)>", result)
        if got:
            path = _unescape(re.sub(r" ?\(deleted\)$", "", got.group(2)))
            self.fds[pid][got.group(1)] = path
        else:
            path = None
        if _WRITE_FLAG.search(args[at + 1]):
            if path is None:
                path = self._resolve(pid, args[at], args[0] if at else None,
                                     not re.search(r"\bO_(?:NOFOLLOW|EXCL)\b", args[at + 1]))
            self._add_path(path, name, args, result)

    def _address(self, name, args, result):
        text = ", ".join(args[1:])
        family = re.search(r"sa_family=(AF_[A-Z0-9_]+)", text)
        if not family:                              # already connected: the address was reported by connect
            return
        unix = re.search(r'sun_path=(@?)"((?:[^"\\]|\\.)*)"', text)
        port = re.search(r"sin6?_port=htons\((\d+)\)", text)
        host = re.search(r'inet_(?:addr|pton)\((?:AF_INET6, )?"([^"]*)"', text)
        where = unix.group(1) + _unescape(unix.group(2)) if unix else (host.group(1) if host else "?")
        self._add(SOCKETS, f"{family.group(1)} {where}" + (f" port {port.group(1)}" if port else ""),
                  name, args, result)

    def _resolve(self, pid, argument, base, follow):
        note = _FD.match(argument)
        if note:                                    # the call names a descriptor
            return _unescape(re.sub(r" ?\(deleted\)$", "", note.group(1)))
        path = _string(argument)
        based = _FD.match(base) if base is not None else None
        if path is None and based and argument == "NULL":
            return _unescape(based.group(1))        # utimensat(fd, NULL, ...)
        if path is None:
            raise Unread(f"no path in {argument!r}")
        through = re.fullmatch(r"/proc/(?:self|%d)/fd/(\d+)" % pid, path)
        if through:
            if through.group(1) not in self.fds[pid]:
                raise Unread(f"{path} names a descriptor whose opening was not seen")
            return self.fds[pid][through.group(1)]
        if base is None or base.startswith("AT_FDCWD"):
            start = self.cwd[pid]
        elif based:
            start = _unescape(based.group(1))
        elif os.path.isabs(path):
            start = "/"
        else:
            raise Unread(f"{base} is a descriptor without a path")
        return real(os.path.join(start, path), follow)


def real(path, follow):
    """Links on the way are followed as they are after the run, so a link made and removed during it is not."""
    path = path.rstrip("/") or "/"
    if follow or os.path.basename(path) in ("..", "."):
        return os.path.realpath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def is_bytecode_of_the_interpreter(path):
    """Python stores compiled standard-library modules beside them if it may; that is not the guard's doing."""
    if not re.search(r"/__pycache__/[^/]+\.pyc(\.\d+)?\Z", path):      # with a number while Python writes it
        return False
    return any(path.startswith(root + os.sep) for root in _interpreter_directories())


@functools.lru_cache(maxsize=None)
def _interpreter_directories():
    own = [sysconfig.get_path(name) for name in ("stdlib", "platstdlib", "purelib")]
    system = glob.glob("/usr/lib/python3*") + glob.glob("/usr/local/lib/python3*")      # the `python3` of a shell hook
    return {os.path.realpath(path) for path in own + system if path}


def program_label(arena, cwd, path, argv):
    """The program's name; for git, python and `sh -c` also what it was asked to run, because the name alone says
    nothing there. A program or a Python script inside the arena has its path as its name: anyone can call a file
    there `tar`."""
    def named(what):
        full = real(os.path.join(cwd, what), False)
        return arena.label(full) if arena.holds(full) else os.path.basename(what)

    if "/" in path and arena.holds(real(os.path.join(cwd, path), False)):
        return named(path)
    name = os.path.basename(path)
    rest = list(argv[1:])
    if re.fullmatch(r"python(\d(\.\d+)?)?", name):
        name = "python"
        if rest and rest[0] == "-c":
            return "python -c"
        rest = [w for w in rest if w == "-" or not w.startswith("-")]
        return "python " + (named(rest[0]) if rest and rest[0] != "-" else "".join(rest[:1]))
    if name in ("sh", "bash", "dash") and rest[:1] == ["-c"] and len(rest) > 1:
        return "sh -c " + (rest[1].split() or [""])[0]
    if name == "git":
        while rest and rest[0].startswith("-"):
            rest = rest[2 if rest[0] in ("-c", "-C") else 1:]
        return "git " + (rest[0] if rest else "")
    return name


# ---- the audit hook, for a Python guard where strace is missing ----------------------------------
# The child writes one line for each event of interest to an inherited descriptor, then runs the guard as __main__.
_AUDIT_BOOT = r'''
import os, runpy, sys
log = int(sys.argv[1]); sys.argv = sys.argv[2:]; sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
plain = (str, bytes, int, float, type(None))
names = {"open", "os.mkdir", "os.rmdir", "os.remove", "os.rename", "os.link", "os.symlink", "os.chmod", "os.chown",
         "os.truncate", "os.utime", "os.setxattr", "os.removexattr", "os.system", "os.exec", "os.posix_spawn",
         "os.spawn", "subprocess.Popen", "pty.spawn"}
changes = {"os.chmod", "os.chown", "os.truncate", "os.utime", "os.setxattr", "os.removexattr"}
def show(value):
    if isinstance(value, plain): return value
    if isinstance(value, (tuple, list)): return [show(v) for v in value]
    try: return os.fspath(value)
    except TypeError: return type(value).__name__
def note(kind, args):
    line = os.fsencode(ascii((kind, args)) + "\n")
    while line: line = line[os.write(log, line):]
def hook(event, args):
    if event in names or event.startswith(("socket.", "ctypes.")):
        try: here = os.getcwd()
        except OSError: here = None
        values = [show(a) for a in args]
        if event in changes and type(args[0]) is int:   # a descriptor: ask now which file it is
            try: values[0] = os.readlink("/proc/self/fd/%d" % args[0]).removesuffix(" (deleted)")
            except OSError: return note("unresolved", [event, args[0]])
        note(event, [here] + values)
note("begin", [])
sys.addaudithook(hook)
try: runpy.run_path(sys.argv[0], run_name="__main__")
finally: note("end", [])
'''


class AuditReader:
    def __init__(self, arena):
        self.arena, self.effects = arena, []

    def read(self, data):
        try:
            events = [ast.literal_eval(line) for line in data.decode("ascii").splitlines()]
        except (ValueError, SyntaxError, UnicodeDecodeError) as exc:
            return True, [], f"the audit log could not be read: {exc}"
        if not events or events[0][0] != "begin":
            return False, [], "the audit hook was not installed"
        blind = None
        for event, args in events:
            if event.startswith("ctypes."):
                blind = "the guard used ctypes, which an audit hook does not see through"
            elif event == "unresolved":
                blind = f"{args[0]} on descriptor {args[1]}, and which file that is could not be found out"
            elif event not in ("begin", "end"):
                self._event(event, args[0], args[1:])
        if ("end", []) not in events:
            blind = "the audit log stops before the guard ended"
        return True, self.effects, blind

    def _event(self, event, cwd, args):
        detail = f"{event}{tuple(args)!r}"[:400]
        if event.startswith("socket."):
            what = event.split(".")[1]
            if what == "__new__":
                with contextlib.suppress(ValueError):
                    args[1] = socket.AddressFamily(args[1]).name
                self.effects.append(Effect(SOCKETS, str(args[1]), detail))
            elif what in ("connect", "bind", "sendto", "sendmsg"):
                address = args[1]
                label = (f"AF_INET {address[0]} port {address[1]}" if isinstance(address, list) and len(address) == 2
                         else f"AF_INET6 {address[0]} port {address[1]}" if isinstance(address, list)
                         else f"AF_UNIX {address}")
                self.effects.append(Effect(SOCKETS, label, detail))
            else:
                self.effects.append(Effect(SOCKETS, event, detail))
        elif event in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system", "pty.spawn"):
            if event == "os.system":
                label = program_label(self.arena, cwd or "/", "sh", ["sh", "-c", os.fsdecode(args[0])])
            else:
                path, argv = (args[1], args[2]) if event == "os.spawn" else (args[0], args[1])
                argv = [os.fsdecode(a) for a in argv] if isinstance(argv, list) else [str(argv)]
                if event == "subprocess.Popen" and args[2] is not None:
                    cwd = os.path.join(cwd or "/", os.fsdecode(args[2]))
                path = os.fsdecode(path or argv[0])
                if event == "os.exec" and "/" not in path:      # not looked up in PATH: a file of the directory
                    path = "./" + path
                label = program_label(self.arena, cwd or "/", path, argv)
            self.effects.append(Effect(PROGRAMS, label, detail))
        else:
            if event == "open":
                writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
                paths = [args[0]] if isinstance(args[2], int) and args[2] & writes else []
            else:
                paths = {"os.rename": args[:2], "os.link": args[1:2], "os.symlink": args[1:2]}.get(event, args[:1])
            for path in paths:
                if isinstance(path, int):           # open() of a descriptor: its opening was reported
                    continue
                follow = event == "open" and not args[2] & (os.O_NOFOLLOW | os.O_EXCL)
                path = real(os.path.join(cwd or "/", os.fsdecode(path)), follow)
                if path != os.devnull and not is_bytecode_of_the_interpreter(path):
                    self.effects.append(Effect(DURING, self.arena.label(path), detail))
