"""A guard that runs another program under a time limit leaves nothing of it running.

subprocess.run(timeout=...) stops the program it started and nothing else. A child of that program
went on and could write into the sandbox while the next mutation was judged; and a child that kept
the output open turned a program that had answered in time into a timeout.
"""
import importlib
import inspect
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUARD))
import mutation_harness as harness  # noqa: E402

MODULES = ["mutation_harness", "population_arm", "passback_send_check"]

# Writes one byte after another to `beat` until something stops it, with its pid in `pid`.
CHILD = ("import os, time\n"
         "open('pid', 'w').write(str(os.getpid()))\n"
         "while True:\n"
         "    open('beat', 'a').write('x')\n"
         "    time.sleep(0.02)\n")
START = ("import os, subprocess, sys, time\n"
         "subprocess.Popen([sys.executable, '-c', %r]%%s)\n"
         "while not os.path.exists('beat'):\n"
         "    time.sleep(0.01)\n" % CHILD)
SILENT = ", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL"
NO_LIMIT = 60       # longer than any program here needs


@pytest.fixture
def box(tmp_path):
    """A working directory for one program. Whatever is left of its child is stopped at the end."""
    path = tmp_path / "box"
    path.mkdir()
    yield path
    if (path / "pid").exists():
        try:
            os.kill(int((path / "pid").read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass


def writes_on(box):
    before = (box / "beat").stat().st_size
    time.sleep(0.5)
    return (box / "beat").stat().st_size != before


def write_program(box, body):
    path = box / "program.py"
    path.write_text(body)
    return [sys.executable, str(path)]


@pytest.fixture(params=MODULES)
def module(request):
    return importlib.import_module(request.param)


@pytest.mark.parametrize("output", ["", SILENT], ids=["child-keeps-output", "child-silent"])
def test_at_the_limit_the_children_are_stopped_too(module, box, output):
    cmd = write_program(box, START % output + "print('partial', flush=True)\ntime.sleep(600)\n")
    p, trouble = module.run_group(cmd, 3, cwd=box)
    assert (p.returncode, trouble) == (None, "")
    assert not writes_on(box)


@pytest.mark.parametrize("output", ["", SILENT], ids=["child-keeps-output", "child-silent"])
@pytest.mark.parametrize("status", [0, 1])
def test_a_program_that_ended_in_time_keeps_its_status_and_its_children_are_stopped(
        module, box, output, status):
    cmd = write_program(box, START % output + "print('answer')\nsys.exit(%d)\n" % status)
    p, trouble = module.run_group(cmd, NO_LIMIT, cwd=box)
    assert (p.returncode, p.stdout, trouble) == (status, b"answer\n", "")
    assert not writes_on(box)


BAD_BYTE = "import sys, time\nsys.stdout.buffer.write(b'\\xff')\nsys.stdout.flush()\n"


def test_the_time_limit_wins_over_output_that_is_not_text(module, box):
    p, trouble = module.run_group(write_program(box, BAD_BYTE + "time.sleep(600)\n"), 2, text=True, cwd=box)
    assert (p.returncode, p.stdout, p.stderr, trouble) == (None, None, None, "")


def test_control_output_that_is_not_text_is_no_answer_of_a_program_that_ended_in_time(module, box):
    """As with subprocess.run(text=True): it raises, so the harness ends without a verdict on the mutation."""
    with pytest.raises(UnicodeDecodeError):
        module.run_group(write_program(box, BAD_BYTE + "sys.exit(1)\n"), NO_LIMIT, text=True, cwd=box)


def test_a_clean_up_that_fails_is_told_apart_from_the_status(module, box, monkeypatch):
    def refused(_pgid, _signal):
        raise PermissionError("planted")
    monkeypatch.setattr(module, "CLEANUP_S", 0.2)
    monkeypatch.setattr(module.os, "killpg", refused)
    p, trouble = module.run_group(write_program(box, START % "" + "sys.exit(1)\n"), NO_LIMIT, cwd=box)
    assert p.returncode == 1
    assert "still ran" in trouble and writes_on(box)


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="needs /proc to see that a process is dead")
def test_a_dead_process_that_nobody_reaped_is_not_waited_for(module):
    proc = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE, start_new_session=True)
    try:
        assert module._group_can_run(proc.pid)
        proc.stdin.close()
        deadline = time.monotonic() + 30
        while module._group_can_run(proc.pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not module._group_can_run(proc.pid)
        os.killpg(proc.pid, 0)                   # the system still knows the group
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("number,status", [(signal.SIGTERM, 143), (signal.SIGHUP, 129)])
def test_a_signal_that_ends_the_guard_stops_its_program(module, box, number, status):
    """The program is in another session, so a signal to the guard's own group does not reach it."""
    cmd = write_program(box, START % "" + "time.sleep(600)\n")
    driver = ("import sys\nsys.path.insert(0, %r)\nimport %s as module\nmodule.end_through_cleanup()\n"
              "module.run_group(%r, 600)\n" % (str(GUARD), module.__name__, cmd))
    proc = subprocess.Popen([sys.executable, "-c", driver], cwd=box, start_new_session=True)
    wait_for(box / "beat", proc)
    os.killpg(proc.pid, number)
    assert proc.wait(60) == status
    assert not writes_on(box)


def wait_for(path, proc):
    deadline = time.monotonic() + 60
    while not path.exists():
        assert proc.poll() is None and time.monotonic() < deadline, "the program did not start"
        time.sleep(0.01)


def test_an_ignored_signal_stays_ignored(module):
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    term = signal.getsignal(signal.SIGTERM)
    try:
        module.end_through_cleanup()
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, before)
        signal.signal(signal.SIGTERM, term)


@pytest.mark.parametrize("body,status,out,err", [
    ("import sys\nsys.stdout.buffer.write(b'a\\xff\\r\\n')\nsys.stderr.write('e')\n", 0, b"a\xff\r\n", b"e"),
    ("import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n", -9, b"", b""),
    ("import os\nprint(os.getcwd(), os.environ['PLANTED'])\nraise SystemExit(7)\n", 7, b"%(box)s here\n", b""),
], ids=["bytes", "signal", "cwd-and-env"])
def test_control_a_program_without_children_gives_what_subprocess_run_gives(module, box, body, status, out, err):
    cmd, env = write_program(box, body), dict(os.environ, PLANTED="here")
    old = subprocess.run(cmd, capture_output=True, cwd=box, env=env)
    p, trouble = module.run_group(cmd, NO_LIMIT, cwd=box, env=env)
    assert (p.returncode, p.stdout, p.stderr) == (old.returncode, old.stdout, old.stderr)
    assert (p.returncode, p.stdout, p.stderr, trouble) == (
        status, out.replace(b"%(box)s", os.fsencode(os.path.realpath(box))), err, "")


def test_control_text_is_decoded_as_subprocess_run_does(module, box):
    cmd = write_program(box, "import sys\nsys.stdout.buffer.write('é\\r\\nb\\rc'.encode())\n")
    p, _trouble = module.run_group(cmd, NO_LIMIT, text=True, cwd=box)
    assert p.stdout == subprocess.run(cmd, capture_output=True, text=True).stdout == "é\nb\nc"


def test_control_a_program_that_cannot_start_raises_as_before(module, box):
    with pytest.raises(FileNotFoundError):
        module.run_group([str(box / "absent")], NO_LIMIT)


# --- the mutation harness ------------------------------------------------------------------------

def tiny(monkeypatch, root, body, marker="TINY OK"):
    (root / "guard").mkdir(parents=True, exist_ok=True)
    (root / "guard/tiny.py").write_text(body)
    monkeypatch.setattr(harness, "GUARDS", {"tiny": ("guard/tiny.py", marker)})
    monkeypatch.setattr(harness, "FILES", ["guard/tiny.py"])
    monkeypatch.setattr(harness, "REPO", str(root))


def test_run_guard_stops_what_a_guard_started_before_the_limit(monkeypatch, box):
    tiny(monkeypatch, box, START % "" + "time.sleep(600)\n")
    assert harness.run_guard(str(box), "tiny", timeout=3) == (-1, "<TIMEOUT>")
    assert not writes_on(box)


def test_run_guard_reports_the_limit_when_the_output_is_not_text(monkeypatch, box):
    tiny(monkeypatch, box, BAD_BYTE + "time.sleep(600)\n")
    assert harness.run_guard(str(box), "tiny", timeout=2) == (-1, "<TIMEOUT>")


def test_run_guard_judges_a_guard_by_its_own_status_when_a_child_keeps_the_output(monkeypatch, box):
    tiny(monkeypatch, box, START % "" + "print('FAIL')\nsys.exit(1)\n")
    rc, out = harness.run_guard(str(box), "tiny", timeout=10)
    assert harness.classify("tiny", rc, out) == ("KILLED", "assert"), (rc, out)
    assert not writes_on(box)


GUARD_BODY = "import sys\nvalue = 1\nif value == 1:\n    print('TINY OK')\nelse:\n    print('FAIL')\n    sys.exit(1)\n"


@pytest.fixture
def main_run(monkeypatch, tmp_path, capsys):
    """The real main() with one guard, two mutations and a clean-up that fails in the n-th guard run."""
    tiny(monkeypatch, tmp_path / "source", GUARD_BODY)
    monkeypatch.setattr(sys, "argv", ["mutation_harness.py"])
    monkeypatch.setattr(harness, "sh", lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    real, runs = harness._stop_group, []

    def execute(fails_in, new="value = 2"):
        monkeypatch.setattr(harness, "MUTATIONS", [
            dict(id=name, guard="tiny", file="guard/tiny.py", old="value = 1\n", new=new + "\n", desc="d",
                 claims="c") for name in ("T1", "T2")])

        def stop(proc):
            runs.append(real(proc))
            return "planted clean-up failure" if len(runs) == fails_in else runs[-1]
        monkeypatch.setattr(harness, "_stop_group", stop)
        return harness.main(), capsys.readouterr().out, len(runs)
    return execute


@pytest.mark.parametrize("fails_in,judged", [(1, 0), (2, 0), (3, 0), (4, 1), (5, 1), (6, 2)])
def test_a_failed_clean_up_ends_the_run_and_is_no_verdict(main_run, fails_in, judged):
    """Runs: 1 baseline, 2 mutant T1, 3 its control, 4 mutant T2, 5 its control, 6 the final sweep."""
    rc, out, runs = main_run(fails_in)
    assert rc == 2 and runs == fails_in, out
    assert "SCOREBOARD  %d mutations · %d KILLED · 0 SURVIVED\n" % (judged, judged) in out
    line = [ln for ln in out.split("INTEGRITY ERRORS:\n")[1].splitlines() if ln][0]
    assert "clean-up after guard tiny (rc=%d) failed: planted clean-up failure" % (fails_in in (2, 4)) in line
    assert "%d of 2 mutations were judged" % judged in line


def test_a_failed_clean_up_is_told_when_the_working_tree_changed_too(main_run, monkeypatch):
    looks = iter(["", "?? new\n"])
    monkeypatch.setattr(harness, "sh", lambda *a, **k: subprocess.CompletedProcess([], 0, next(looks), ""))
    rc, out, _runs = main_run(2)
    assert rc == 3 and "WORKING TREE CHANGED" in out and "SCOREBOARD" not in out, out
    assert "clean-up after guard tiny (rc=1) failed: planted clean-up failure" in out


def test_a_survivor_whose_cross_sweep_was_cut_short_is_not_called_caught_by_no_guard(main_run, monkeypatch):
    monkeypatch.setitem(harness.GUARDS, "other", ("guard/tiny.py", "TINY OK"))
    # Two baseline runs and two for each of T1 and T2, so the seventh is the first of the cross-sweep.
    rc, out, _runs = main_run(7, new="value = 1  # still passes")
    assert rc == 2, out
    assert "caught elsewhere: not measured" in out and "NO guard" not in out


def test_control_a_run_whose_clean_ups_all_work_is_judged_as_before(main_run):
    rc, out, runs = main_run(None)
    assert (rc, runs) == (0, 6), out
    assert "SCOREBOARD  2 mutations · 2 KILLED · 0 SURVIVED\n" in out and "INTEGRITY" not in out


def test_the_harness_itself_ends_through_its_clean_up(tmp_path, box):
    """The real entry block, stopped by a signal to its group while its first guard runs."""
    tree, temp = tmp_path / "tree", tmp_path / "temp"
    for rel in harness.FILES:
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text("")
    for name in ("mutation_harness.py", "verdict_file.py"):
        shutil.copy(GUARD / name, tree / "guard" / name)
    first = next(iter(harness.GUARDS.values()))[0]
    (tree / first).write_text("import os\nos.chdir(%r)\n" % str(box) + START % "" + "time.sleep(600)\n")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    temp.mkdir()
    proc = subprocess.Popen([sys.executable, "-B", str(tree / "guard/mutation_harness.py")],
                            env=dict(os.environ, TMPDIR=str(temp)), stdout=subprocess.DEVNULL, start_new_session=True)
    wait_for(box / "beat", proc)
    os.killpg(proc.pid, signal.SIGTERM)
    assert proc.wait(60) == 143
    assert not writes_on(box)
    assert list(temp.iterdir()) == []            # the sandbox is gone too


# --- the two other guards that start a program ---------------------------------------------------

def test_the_three_guards_carry_the_same_lines():
    """One shared file would be a new dependency for the two guards that are copied out alone."""
    for name in MODULES[1:]:
        other = importlib.import_module(name)
        assert other.CLEANUP_S == harness.CLEANUP_S
        for function in ("_group_can_run", "_stop_group", "run_group", "end_through_cleanup"):
            assert inspect.getsource(getattr(other, function)) == inspect.getsource(getattr(harness, function))


def test_the_population_arm_stops_a_checker_with_its_children_at_the_limit(monkeypatch, box):
    import population_arm as arm
    cmd = write_program(box, START % "" + "time.sleep(600)\n")
    monkeypatch.chdir(box)
    monkeypatch.setattr(arm, "TIMEOUT_S", 3)
    assert arm.run_checker(" ".join(cmd) + " {}", "x") == ("error", None, "timed out after 3s")
    assert not writes_on(box)


@pytest.mark.parametrize("status,outcome", [(0, "clean"), (1, "flagged"), (3, "error")])
def test_the_population_arm_takes_the_answer_of_a_checker_whose_child_keeps_the_output(
        monkeypatch, box, status, outcome):
    import population_arm as arm
    cmd = write_program(box, START % "" + "sys.stderr.write('e')\nsys.exit(%d)\n" % status)
    monkeypatch.chdir(box)
    monkeypatch.setattr(arm, "TIMEOUT_S", 10)
    assert arm.run_checker(" ".join(cmd) + " {}", "x") == (outcome, status, "e")
    assert not writes_on(box)


@pytest.mark.parametrize("body,shown", [
    ("raise SystemExit(0)", "-> exit 0  clean-up failed: planted"),
    ("raise SystemExit(1)", "-> exit 1  clean-up failed: planted"),
    ("import time; time.sleep(600)", "-> exit None  timed out after 1s; clean-up failed: planted"),
], ids=["clean", "flagged", "timeout"])
def test_the_population_arm_cannot_check_after_a_failed_clean_up(monkeypatch, box, body, shown):
    import population_arm as arm
    real = arm._stop_group
    monkeypatch.setattr(arm, "_stop_group", lambda proc: real(proc) or "planted")
    monkeypatch.setattr(arm, "TIMEOUT_S", 60 if "exit" in body.lower() else 1)
    rc, lines = arm.review([str(box)], " ".join(write_program(box, body)) + " {}", 1.0, [])
    assert rc == 2 and lines[0].startswith("CANNOT CHECK"), lines
    assert lines[1].endswith(shown), lines


def recipient(monkeypatch, box, body):
    import passback_send_check as check
    shell = box / "recipient-shell"
    shell.write_text("#!/bin/sh\n'%s' '%s'\nexit $?\n" % tuple(write_program(box, body)))
    shell.chmod(0o755)
    monkeypatch.chdir(box)
    monkeypatch.setattr(check, "PCSH", str(shell))
    return check


def test_the_passback_check_stops_what_the_recipient_shell_started(monkeypatch, box):
    """The shell is often a script around ssh; stopping only the script left ssh running."""
    check = recipient(monkeypatch, box, CHILD)
    monkeypatch.setattr(check, "TIMEOUT_S", 3)
    assert check.remote_files() is None
    assert not writes_on(box)


def test_the_passback_check_reports_no_answer_at_the_limit_when_the_output_is_not_text(monkeypatch, box):
    check = recipient(monkeypatch, box, BAD_BYTE + "time.sleep(600)\n")
    monkeypatch.setattr(check, "TIMEOUT_S", 2)
    assert check.remote_files() is None


def test_a_failed_clean_up_does_not_change_what_the_recipient_answered(monkeypatch, box, capsys):
    check = recipient(monkeypatch, box, "print('a.md\\tAB')\n")
    real = check._stop_group
    monkeypatch.setattr(check, "_stop_group", lambda proc: real(proc) or "planted")
    assert check.remote_files() == {"a.md": "ab"}
    assert "clean-up after the recipient's command failed: planted" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["population_arm.py", "passback_send_check.py"])
def test_the_entry_block_ends_through_the_clean_up(name, box):
    program = write_program(box, START % "" + "time.sleep(600)\n")
    env, args = dict(os.environ), []
    if name == "population_arm.py":
        (box / "corpus").write_text(str(box / "program.py") + "\n")
        args = ["--corpus", "corpus", "--checker", " ".join(program) + " {}"]
    else:
        (box / "outbox").mkdir()
        (box / "outbox/a.md").write_text("a")
        (box / "shell").write_text("#!/bin/sh\n'%s' '%s'\n" % tuple(program))
        (box / "shell").chmod(0o755)
        env.update(PASSBACK_OUTBOX=str(box / "outbox"), PASSBACK_RECIPIENT_SHELL=str(box / "shell"))
    proc = subprocess.Popen([sys.executable, "-B", str(GUARD / name), *args], cwd=box, env=env,
                            stdout=subprocess.DEVNULL, start_new_session=True)
    wait_for(box / "beat", proc)
    os.killpg(proc.pid, signal.SIGTERM)
    assert proc.wait(60) == 143
    assert not writes_on(box)
