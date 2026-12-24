"""A step without --verdict: what guard/run_guards.sh does with the two output streams of a guard.

stderr is searched for a crash and stdout is not, so the runner reads them apart and puts them together
again. No line of one may be broken by the other, no byte may be lost, and a guard that waits in the
middle of a line holds nothing else back. Every case goes through the real run_guard_step.
"""
import contextlib
import os
import re
import select
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "run_guards.sh"


@pytest.fixture(autouse=True)
def _temporary_files(monkeypatch, tmp_path):
    (tmp_path / "t").mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "t"))


def script(tmp_path, body, prefix=""):
    """A shell program: the runner up to its first step, one step with `body` as the guard, its counters."""
    guard = tmp_path / "guard.py"
    guard.write_text("import os, sys, threading, time\nout, err = sys.stdout.buffer, sys.stderr.buffer\n" + body)
    lines = RUNNER.read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith('cd "$(dirname')) + 1
    end = next(i for i, ln in enumerate(lines) if ln.startswith('note "1.'))
    return "\n".join(["set -uo pipefail", *lines[start:end], prefix,
                      "run_guard_step probe %s %s" % (shlex.quote(sys.executable), shlex.quote(str(guard))),
                      'echo "worst=$worst ok=$n_ok violations=$n_violation unmeasured=$n_unmeasured"'])


@contextlib.contextmanager
def started(program, **kwargs):
    """`program` in a group of its own. Whatever happens, nothing of the group is left: a step that hangs
    keeps the output open in processes that the death of the shell does not end. A child that made a session
    of its own has left the group. It is not stopped, but when it keeps the output open, the wait is short."""
    p = subprocess.Popen(["bash", "-c", program], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
                         start_new_session=True, **kwargs)
    try:
        yield p
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        try:
            p.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            for stream in filter(None, (p.stdin, p.stdout)):
                stream.close()
            p.wait()


def next_line(p, limit=20):
    """The next line of output, or a failure when it does not come in time."""
    line, end = b"", time.monotonic() + limit
    while not line.endswith(b"\n"):
        left = end - time.monotonic()                                    # when it is up, bytes that are ready do not count
        assert left > 0 and select.select([p.stdout], [], [], left)[0], \
            "no whole line within %s seconds, only %r" % (limit, line)
        byte = p.stdout.read(1)
        if not byte:
            break
        line += byte
    return line


def screen_of(program, limit=60):
    with started(program, stdin=subprocess.DEVNULL) as p:
        try:
            return p.communicate(timeout=limit)[0]
        except subprocess.TimeoutExpired:
            pytest.fail("the step did not end within %s seconds" % limit)


def run(tmp_path, body, prefix=""):
    """(what the capture holds, what the screen showed between the locator and the counters, the counters)"""
    first, _, rest = screen_of(script(tmp_path, body, prefix)).partition(b"\n")
    screen, _, counters = rest.rpartition(b"worst=")
    capture = Path(os.fsdecode(first).rpartition("path=")[2])
    assert os.listdir(os.environ["TMPDIR"]) == [capture.name]            # nothing else is left behind
    return capture.read_bytes(), screen, "worst=" + counters.decode().strip()


CLEAN = "worst=0 ok=1 violations=0 unmeasured=0"
VIOLATION = "worst=1 ok=0 violations=1 unmeasured=0"
UNMEASURED = "worst=2 ok=0 violations=0 unmeasured=1"


def test_no_line_of_one_stream_is_broken_by_the_other(tmp_path):
    body = "for i in range(200):\n    print('stdout line', i, 'end')\n    print('stderr line', i, 'end', file=sys.stderr)\n"
    capture, screen, counters = run(tmp_path, body)
    assert capture == screen and counters == CLEAN
    lines = capture.decode().split("\n")
    for name in ("stdout", "stderr"):                                    # whole, and in the order written
        assert [ln for ln in lines if ln.startswith(name)] == ["%s line %d end" % (name, i) for i in range(200)]
    assert len(lines) == 401 and lines[-1] == ""


@pytest.mark.parametrize("tee", ["", 'tee() { sleep 1; command tee "$@"; }'], ids=["", "a slow tee"])
def test_long_lines_of_any_bytes_that_are_written_at_once_arrive_whole(tmp_path, tee):
    """Each line is longer than a pipe holds, and both streams write theirs at the same time in pieces."""
    body = ("def write(stream, mark):\n    for i in range(5):\n        for piece in range(40):\n"
            "            stream.write(mark + b'\\x00\\xff\\r' * 3000); stream.flush()\n        stream.write(b'\\n'); stream.flush()\n"
            "t = threading.Thread(target=write, args=(err, b'E')); t.start(); write(out, b'O'); t.join()\n")
    capture, screen, counters = run(tmp_path, body, tee)
    assert capture == screen and counters == CLEAN
    want = {mark: (mark + b"\x00\xff\r" * 3000) * 40 for mark in (b"O", b"E")}
    lines = capture.split(b"\n")
    assert [lines.count(want[b"O"]), lines.count(want[b"E"]), len(lines), lines[-1]] == [5, 5, 11, b""]


def test_a_pause_within_a_line_holds_back_no_line_of_the_other_stream(tmp_path):
    body = ("out.write(b'first half, '); out.flush()\ntime.sleep(0.3)\nerr.write(b'whole line\\n'); err.flush()\n"
            "sys.stdin.readline()\nout.write(b'second half\\n')\n")
    with started(script(tmp_path, body), stdin=subprocess.PIPE) as p:
        assert next_line(p).startswith(b"capture: ")
        assert next_line(p) == b"whole line\n"                           # the guard still waits for its input
        assert p.poll() is None
        rest, _ = p.communicate(b"go on\n", timeout=60)
        assert rest.decode().splitlines() == ["first half, second half", CLEAN]


@pytest.mark.parametrize("status,message,counters", [
    (0, b"", CLEAN), (1, b"", VIOLATION),
    (3, "   UNMEASURED — probe exited 3; not a verdict (0 clean · 1 violation · 2 unmeasured)\n".encode(), UNMEASURED)])
def test_unfinished_last_lines_come_last_and_the_runner_starts_a_new_line(tmp_path, status, message, counters):
    body = ("out.write(b'one\\nlast of stdout'); out.flush()\ntime.sleep(0.3)\nerr.write(b'two\\nlast of stderr'); err.flush()\n"
            "os._exit(%d)\n" % status)
    capture, screen, counted = run(tmp_path, body)
    assert capture == b"one\ntwo\nlast of stdoutlast of stderr"
    assert screen == capture + b"\n" + message and counted == counters


@pytest.mark.parametrize("reader", ["return 0", "return 127", "cat >/dev/null; return 1"])
def test_a_reader_that_does_not_read_is_unmeasured_and_the_guard_does_not_wait_for_it(tmp_path, reader):
    capture, screen, counters = run(tmp_path, "print('ok')\n", "python3() { %s; }" % reader)
    assert counters == UNMEASURED and capture == b""
    assert "   UNMEASURED — probe capture inspection failed (2, child " in screen.decode()


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="needs a file that cannot be written")
def test_a_full_disk_under_the_copy_of_stderr_costs_the_verdict_and_nothing_else(tmp_path):
    prefix = 'mkdir() { command mkdir "$@" && ln -s /dev/full "${!#}/text"; }'
    body = "for i in range(50):\n    print('o', i)\n    print('e', i, file=sys.stderr)\n"
    capture, screen, counters = run(tmp_path, body, prefix)
    assert sorted(capture.split()) == sorted(b" ".join(b"o %d e %d" % (i, i) for i in range(50)).split())
    assert counters == UNMEASURED
    assert screen.startswith(capture)
    assert screen.endswith("\n   UNMEASURED — probe capture inspection failed (2, child 0)\n".encode())


def not_run(tmp_path, prefix):
    body = "open(%r, 'w')\n" % str(tmp_path / "ran")
    lines = screen_of(script(tmp_path, body, prefix), 10).decode().splitlines()
    summary = "   UNMEASURED — probe capture creation failed; child not run"
    if prefix in (UNOPENABLE % 200, UNOPENABLE % 400):
        assert re.fullmatch(re.escape(summary) + r": .*/pipe: Permission denied", lines[0]), lines
        assert lines[1:] == [UNMEASURED]
    else:
        assert lines == [summary, UNMEASURED], lines
    assert not (tmp_path / "ran").exists()


UNOPENABLE = 'mkfifo() { command mkfifo -m %s "${!#}"; }'
as_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can open a pipe of any mode")


@pytest.mark.parametrize("prefix", [
    "mkfifo() { return 1; }", 'mkfifo() { : >"${!#}"; }',
    pytest.param(UNOPENABLE % 200, marks=as_root), pytest.param(UNOPENABLE % 400, marks=as_root),
], ids=["no pipe", "a file", "no reading", "no writing"])
def test_a_pipe_that_cannot_be_made_or_opened_runs_nothing_and_leaves_no_directory(tmp_path, prefix):
    not_run(tmp_path, prefix)
    assert not [name for name in os.listdir(os.environ["TMPDIR"]) if "stderr" in name]


def test_a_clean_up_that_fails_too_does_not_turn_a_step_that_cannot_run_into_a_clean_one(tmp_path):
    not_run(tmp_path, "mkfifo() { return 1; }; rmdir() { return 1; }")


@as_root
@pytest.mark.parametrize("umask", ["0222", "0444", "0666"])
def test_a_umask_that_takes_the_users_own_rights_ends_in_unmeasured_and_not_in_a_wait(tmp_path, umask):
    out = screen_of(script(tmp_path, "print('ok')\n", "umask " + umask), 10).decode()
    assert out.endswith(UNMEASURED + "\n"), out


@pytest.mark.parametrize("umask", ["077", "0177", "0"])
def test_the_pipe_has_its_own_mode_whatever_the_umask_is(tmp_path, umask):
    body = "print('%o' % (os.fstat(2).st_mode & 0o777))\n"
    assert run(tmp_path, body, "umask " + umask) == (b"600\n", b"600\n", CLEAN)


def test_a_reader_that_failed_is_unmeasured_also_when_its_copy_cannot_be_removed(tmp_path):
    prefix = ('python3() { echo plain >"${!#}"; cat; cat <&3 >/dev/null; return 1; }\n'
              'rm() { case "$*" in */text) return 1 ;; esac; command rm "$@"; }')
    capture, screen, counters = run(tmp_path, "print('ok')\n", prefix)
    assert capture == b"ok\n" and counters == UNMEASURED
    assert screen.decode() == "ok\n   UNMEASURED — probe capture inspection failed (2, child 0)\n"


@pytest.mark.parametrize("last", [b"\0", b"\n\0", b"\xff", b"n", b"\x01"])
def test_the_runner_starts_a_new_line_after_any_last_byte_but_a_line_end(tmp_path, last):
    capture, screen, counters = run(tmp_path, "out.write(%r)\n" % (b"text" + last))
    assert capture == b"text" + last and counters == CLEAN
    assert screen == capture + b"\n"                                     # and no message from the shell


@pytest.mark.parametrize("text", [b"", b"text\n", b"\0\n"])
def test_control_nothing_is_added_after_a_line_end_or_no_output(tmp_path, text):
    assert run(tmp_path, "out.write(%r)\n" % text) == (text, text, CLEAN)


@pytest.mark.parametrize("text,added", [(b"half", b"\n"), (b"half\0", b"\n"), (b"whole\n", b""), (b"", b"")])
def test_a_step_with_verdict_starts_a_new_line_too(tmp_path, text, added):
    """The last two are controls. The guard writes no verdict file, so the runner prints a line of its own."""
    program = script(tmp_path, "out.write(%r)\n" % text).replace("run_guard_step probe", "run_guard_step --verdict probe")
    screen = screen_of(program).partition(b"\n")[2]
    said = "   UNMEASURED — probe exited 0; no verdict file\n%s\n" % UNMEASURED
    assert screen == text + added + said.encode()


@pytest.mark.parametrize("keeps", ["stdout", "stderr", "both"])
def test_control_a_child_that_keeps_a_stream_open_is_waited_for_and_heard(tmp_path, keeps):
    silent = {"stdout": ", stderr=subprocess.DEVNULL", "stderr": ", stdout=subprocess.DEVNULL", "both": ""}[keeps]
    child = "import sys, time; time.sleep(1); print('late'); print('late', file=sys.stderr)"
    body = "import subprocess\nsubprocess.Popen([sys.executable, '-c', %r]%s)\nprint('early')\nsys.exit(1)\n" % (child, silent)
    began = time.monotonic()
    capture, screen, counters = run(tmp_path, body)
    assert time.monotonic() - began > 1
    assert capture == screen and counters == VIOLATION
    assert sorted(capture.split()) == [b"early"] + [b"late"] * (2 if keeps == "both" else 1)


def test_control_a_line_appears_before_the_guard_goes_on(tmp_path):
    body = "for stream in (out, err):\n    stream.write(b'line\\n'); stream.flush(); sys.stdin.readline()\n"
    with started(script(tmp_path, body), stdin=subprocess.PIPE) as p:
        next_line(p)
        for _ in range(2):
            assert next_line(p) == b"line\n" and p.poll() is None
            p.stdin.write(b"go on\n")
        assert re.fullmatch(CLEAN + "\n", p.communicate(timeout=60)[0].decode())


def test_control_a_child_with_a_session_of_its_own_that_keeps_the_output_open_is_not_waited_for():
    child = "import os, time; os.setsid(); print(os.getpid(), flush=True); time.sleep(30)"
    with started("%s -c %s & wait" % (shlex.quote(sys.executable), shlex.quote(child))) as p:
        pid = int(next_line(p))
        began = time.monotonic()
    took = time.monotonic() - began
    os.kill(pid, signal.SIGKILL)                                         # it was still there: the case is real
    assert p.returncode == -signal.SIGKILL and took < 15, took


def test_control_a_time_that_has_passed_gives_no_line_although_one_is_ready():
    with started("echo ready") as p:
        assert select.select([p.stdout], [], [], 20)[0]
        with pytest.raises(AssertionError, match="no whole line within -1 seconds, only b''"):
            next_line(p, -1)
        assert next_line(p) == b"ready\n"


def test_control_a_line_that_does_not_come_fails_in_time_and_the_group_is_stopped():
    """The program keeps the output open, so its end shows that the whole group is gone: see started()."""
    began = time.monotonic()
    with pytest.raises(AssertionError, match="no whole line within 1 seconds, only b'half'"):
        with started("printf half; sleep 300 | sleep 300") as p:
            next_line(p, 1)
    assert p.returncode == -signal.SIGKILL and time.monotonic() - began < 20
