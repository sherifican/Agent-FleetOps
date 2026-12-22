"""A step without --verdict: what guard/run_guards.sh does with the two output streams of a guard.

stderr is searched for a crash and stdout is not, so the runner reads them apart and puts them together
again. No line of one may be broken by the other, no byte may be lost, and a guard that waits in the
middle of a line holds nothing else back. Every case goes through the real run_guard_step.
"""
import os
import re
import shlex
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


def run(tmp_path, body, prefix=""):
    """(what the capture holds, what the screen showed between the locator and the counters, the counters)"""
    p = subprocess.run(["bash", "-c", script(tmp_path, body, prefix)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    first, _, rest = p.stdout.partition(b"\n")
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
    p = subprocess.Popen(["bash", "-c", script(tmp_path, body)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, bufsize=0)
    try:
        assert p.stdout.readline().startswith(b"capture: ")
        assert p.stdout.readline() == b"whole line\n"                    # the guard still waits for its input
        assert p.poll() is None
        rest, _ = p.communicate(b"go on\n", timeout=60)
        assert rest.decode().splitlines() == ["first half, second half", CLEAN]
    finally:
        p.kill()
        p.wait()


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


def test_a_pipe_that_cannot_be_made_runs_nothing_and_leaves_no_directory(tmp_path):
    p = subprocess.run(["bash", "-c", script(tmp_path, "open(%r, 'w')\n" % str(tmp_path / "ran"),
                                             "mkfifo() { return 1; }")], capture_output=True, text=True, timeout=60)
    assert p.stdout.splitlines() == ["   UNMEASURED — probe capture creation failed; child not run", UNMEASURED]
    assert not (tmp_path / "ran").exists()
    assert not [name for name in os.listdir(os.environ["TMPDIR"]) if "stderr" in name]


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
    p = subprocess.Popen(["bash", "-c", script(tmp_path, body)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, bufsize=0)
    try:
        p.stdout.readline()
        for _ in range(2):
            assert p.stdout.readline() == b"line\n" and p.poll() is None
            p.stdin.write(b"go on\n")
        assert re.fullmatch(CLEAN + "\n", p.communicate(timeout=60)[0].decode())
    finally:
        p.kill()
        p.wait()
