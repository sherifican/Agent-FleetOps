"""Gate for the opt-in verdict file: `run_guard_step --verdict <step> <command...>`.

An enrolled step tells the runner its result in a file, so text that the step quotes on its output
cannot change the result. A step that is not enrolled is judged by its exit status and by what is on
its stderr, and the last section pins that rule. Its results were measured before the option existed;
the ones for a quoted traceback changed when stderr was first told from stdout.

Every runner case goes through the real `run_guard_step`: the runner's own text up to its first
step, sourced under bash, with one small guard file as the child.
"""
import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "guard" / "run_guards.sh"
VAR = "GUARD_VERDICT_FILE"
TB = "Traceback (most recent call last)"
CLEAN = dict(worst=0, ok=1, violations=0, unmeasured=0)
VIOLATION = dict(worst=1, ok=0, violations=1, unmeasured=0)
UNMEASURED = dict(worst=2, ok=0, violations=0, unmeasured=1)
ENTRY = "import os, sys\nfrom verdict_file import claim, state\nverdict = claim()\n"
ENROLLED = ("guard/leg_canary.py", "guard/mutation_harness.py", "guard/scrub_arm.py",
            "guard/voice_check.py")


@pytest.fixture(autouse=True)
def _capture_dir(monkeypatch, tmp_path):
    captures = tmp_path / "captures"
    captures.mkdir()
    monkeypatch.setenv("TMPDIR", str(captures))
    monkeypatch.delenv(VAR, raising=False)
    path = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", str(REPO / "guard") + (os.pathsep + path if path else ""))


def step(argv, enrolled, prefix="", cwd=None, env=None, runner=RUNNER):
    """Run one step through the runner's real function. Returns (counters, output)."""
    lines = Path(runner).read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith('cd "$(dirname')) + 1
    end = next(i for i, ln in enumerate(lines) if ln.startswith('note "1.'))
    script = "\n".join([
        "set -uo pipefail", *lines[start:end], prefix,
        "run_guard_step " + ("--verdict " if enrolled else "") + "probe " + shlex.join(map(str, argv)),
        "printf '\\nWRAP worst=%s ok=%s violations=%s unmeasured=%s\\n' "
        '"$worst" "$n_ok" "$n_violation" "$n_unmeasured"'])
    p = subprocess.run(["bash", "-c", script], cwd=cwd, env=env, capture_output=True, text=True,
                       timeout=60)
    out = p.stdout + p.stderr
    m = re.search(r"WRAP worst=(\d+) ok=(\d+) violations=(\d+) unmeasured=(\d+)", out)
    assert m, out
    return dict(zip(("worst", "ok", "violations", "unmeasured"), map(int, m.groups()))), out


def guard_file(tmp_path, body, name="probe_guard.py"):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def diagnostics(out):
    return [ln for ln in out.splitlines() if ln.startswith("   UNMEASURED — ")]


def assert_unmeasured(result, status, found):
    counts, out = result
    assert counts == UNMEASURED, out
    lines = diagnostics(out)
    assert len(lines) == 1, out
    assert "probe exited %d;" % status in lines[0] and found in lines[0], lines


# --- enrolled: the file and the exit status agree ------------------------------------------------

@pytest.mark.parametrize("status,expected", [(0, CLEAN), (1, VIOLATION), (2, UNMEASURED)])
def test_enrolled_a_stated_status_is_the_result(tmp_path, status, expected):
    guard = guard_file(tmp_path, ENTRY + "sys.exit(state(verdict, %d))\n" % status)
    counts, out = step([sys.executable, guard], True)
    assert counts == expected, out
    assert diagnostics(out) == [], out


@pytest.mark.parametrize("status,expected", [(0, CLEAN), (1, VIOLATION)])
def test_enrolled_a_quoted_traceback_does_not_change_the_result(tmp_path, status, expected):
    guard = guard_file(tmp_path, ENTRY + "print('FAIL evidence: %s:')\nsys.exit(state(verdict, %d))\n"
                       % (TB, status))
    counts, out = step([sys.executable, guard], True)
    assert TB in out and counts == expected, out


def test_enrolled_a_crash_after_the_statement_keeps_it_when_the_status_agrees(tmp_path):
    guard = guard_file(tmp_path, ENTRY + "try:\n    state(verdict, 1)\nfinally:\n"
                                         "    raise RuntimeError('cleanup')\n")
    counts, out = step([sys.executable, guard], True)
    assert TB in out and counts == VIOLATION, out


def test_enrolled_a_shell_guard_can_state_its_status(tmp_path):
    guard = guard_file(tmp_path, 'f=$GUARD_VERDICT_FILE; unset GUARD_VERDICT_FILE\n'
                                 'printf "1\\n" >"$f"; exit 1\n', "probe_guard.sh")
    counts, out = step(["bash", guard], True)
    assert counts == VIOLATION, out


# --- enrolled: no usable statement ---------------------------------------------------------------

@pytest.mark.parametrize("body,status", [
    (ENTRY + "raise RuntimeError('before the statement')\n", 1),
    ("def broken(:\n", 1),
    (ENTRY + "os._exit(0)\n", 0),
    (ENTRY + "sys.exit(0)\n", 0),
    (ENTRY + "sys.exit(1)\n", 1),
    (ENTRY + "sys.exit(2)\n", 2),
    (ENTRY + "sys.exit(state(verdict, None))\n", 1),
], ids=["crash", "syntax-error", "os-exit-0", "exit-0", "exit-1", "exit-2", "state-none"])
def test_enrolled_no_file_is_unmeasured(tmp_path, body, status):
    assert_unmeasured(step([sys.executable, guard_file(tmp_path, body)], True), status,
                      "no verdict file")


@pytest.mark.parametrize("stated,status", [(0, 1), (1, 0), (2, 0), (0, 2)])
def test_enrolled_a_different_exit_status_is_unmeasured(tmp_path, stated, status):
    guard = guard_file(tmp_path, ENTRY + "state(verdict, %d)\nsys.exit(%d)\n" % (stated, status))
    assert_unmeasured(step([sys.executable, guard], True), status, "$'%d\\n'" % stated)


@pytest.mark.parametrize("content", [b"", b"1", b"01\n", b"1\n1\n", b"1\r\n", b" 1\n", b"1\n\n",
                                     b"1\n\0", b"\x001\n", b"\xff\n", b"1\n" + b"x" * 100000],
                         ids=["empty", "no-newline", "01", "two-lines", "crlf", "space",
                              "extra-newline", "nul-after", "nul-before", "not-utf8", "long"])
def test_enrolled_other_content_is_unmeasured(tmp_path, content):
    body = "import os, sys\nopen(os.environ[%r], 'wb').write(%r)\nsys.exit(1)\n" % (VAR, content)
    counts, out = step([sys.executable, guard_file(tmp_path, body)], True)
    assert_unmeasured((counts, out), 1, "verdict file")
    assert "no verdict file" not in out and len(diagnostics(out)[0]) < 300, out


def test_enrolled_something_that_is_not_a_regular_file_is_unmeasured(tmp_path):
    body = "import os, sys\nos.mkfifo(os.environ[%r])\nsys.exit(0)\n" % VAR
    assert_unmeasured(step([sys.executable, guard_file(tmp_path, body)], True), 0, "no verdict file")


def assert_unreadable(result, status):
    assert_unmeasured(result, status, "verdict file could not be read")
    out = result[1]
    assert "starts with" not in out and "Permission denied" not in out, out


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file of mode 000")
def test_enrolled_a_file_that_cannot_be_opened_is_named_as_unreadable(tmp_path):
    body = ENTRY + "state(verdict, 1)\nos.chmod(verdict, 0)\nsys.exit(1)\n"
    assert_unreadable(step([sys.executable, guard_file(tmp_path, body)], True), 1)


@pytest.mark.skipif(not os.path.isfile("/proc/self/mem"), reason="needs a file that opens and "
                    "then fails to read")
def test_enrolled_a_file_that_fails_while_it_is_read_is_named_as_unreadable(tmp_path):
    body = ENTRY + "os.symlink('/proc/self/mem', verdict)\nsys.exit(1)\n"
    assert_unreadable(step([sys.executable, guard_file(tmp_path, body)], True), 1)


def test_enrolled_a_comparison_that_fails_is_not_a_result(tmp_path):
    """The file is right and the exit status agrees; only the comparison reports trouble."""
    guard = guard_file(tmp_path, ENTRY + "sys.exit(state(verdict, 1))\n")
    assert_unreadable(step([sys.executable, guard], True, prefix="cmp() { return 2; }"), 1)


@pytest.mark.parametrize("status", [0, 1])
def test_enrolled_an_empty_file_does_not_equal_an_expected_status_that_was_not_written(
        tmp_path, status):
    """Nothing equals nothing: the runner's own printf of the expected status fails here."""
    body = ENTRY + "open(verdict, 'w').close()\nsys.exit(%d)\n" % status
    result = step([sys.executable, guard_file(tmp_path, body)], True,
                  prefix="printf() { [ \"$1\" != '%s\\n' ] || return 1; builtin printf \"$@\"; }")
    assert_unmeasured(result, status, "verdict file could not be compared (printf 1)")


def test_enrolled_a_read_that_stops_after_a_matching_prefix_is_not_a_result(tmp_path):
    """The preview may stop early for any reason, so it must never decide the result."""
    body = "import os, sys\nopen(os.environ[%r], 'w').write('1\\nmore')\nsys.exit(1)\n" % VAR
    counts, out = step([sys.executable, guard_file(tmp_path, body)], True,
                       prefix="read() { stated=$'1\\n'; return 1; }")
    assert_unmeasured((counts, out), 1, "verdict file starts with")


@pytest.mark.parametrize("status", [3, 4, 137])
def test_enrolled_a_status_that_is_not_a_verdict_keeps_todays_line(tmp_path, status):
    guard = guard_file(tmp_path, ENTRY + "state(verdict, 0)\nsys.exit(%d)\n" % status)
    counts, out = step([sys.executable, guard], True)
    assert counts == UNMEASURED, out
    assert diagnostics(out) == ["   UNMEASURED — probe exited %d; not a verdict "
                                "(0 clean · 1 violation · 2 unmeasured)" % status]


# --- enrolled: the variable and the directory ----------------------------------------------------

def test_enrolled_the_path_is_fresh_private_and_absolute(tmp_path):
    body = ENTRY + ("import stat\nparent = os.path.dirname(verdict)\n"
                    "print('SEEN', os.path.isabs(verdict), os.path.lexists(verdict),"
                    " os.listdir(parent), oct(stat.S_IMODE(os.stat(parent).st_mode)))\n"
                    "os.chdir('/')\nsys.exit(state(verdict, 0))\n")
    env = dict(os.environ, TMPDIR="captures")
    counts, out = step([sys.executable, guard_file(tmp_path, body)], True, cwd=tmp_path, env=env)
    assert "SEEN True False [] 0o700" in out.splitlines(), out
    assert counts == CLEAN, out


def test_enrolled_a_directory_that_cannot_be_made_is_unmeasured_and_runs_nothing(tmp_path):
    ran = tmp_path / "ran"
    guard = guard_file(tmp_path, "open(%r, 'w')\n" % str(ran))
    counts, out = step([sys.executable, guard], True, prefix="mkdir() { return 1; }")
    assert counts == UNMEASURED and len(diagnostics(out)) == 1, out
    assert "child not run" in diagnostics(out)[0] and not ran.exists(), out


def test_enrolled_a_failed_capture_is_still_unmeasured(tmp_path):
    guard = guard_file(tmp_path, ENTRY + "sys.exit(state(verdict, 0))\n")
    counts, out = step([sys.executable, guard], True, prefix="tee() { cat >/dev/null; return 1; }")
    assert counts == UNMEASURED, out
    assert diagnostics(out) == ["   UNMEASURED — probe capture failed (tee 1, child 0)"]


@pytest.mark.parametrize("parent,child", [(0, 1), (1, 0)])
def test_enrolled_a_child_guard_does_not_answer_for_its_parent(tmp_path, parent, child):
    inner = guard_file(tmp_path, "import os\nprint('INNER', os.environ.get(%r))\n" % VAR + ENTRY
                       + "sys.exit(state(verdict, %d))\n" % child, "inner_guard.py")
    outer = guard_file(tmp_path, ENTRY + "import subprocess\n"
                       "rc = subprocess.run([sys.executable, %r]).returncode\n"
                       "print('INNER-RC', rc)\nsys.exit(state(verdict, %d))\n" % (str(inner), parent))
    counts, out = step([sys.executable, outer], True)
    assert "INNER None" in out.splitlines() and "INNER-RC %d" % child in out.splitlines(), out
    assert counts == (VIOLATION if parent else CLEAN), out


def test_a_step_that_is_not_enrolled_never_sees_an_inherited_variable(tmp_path):
    stray = tmp_path / "stray"
    body = "import os\nprint('SEEN', os.environ.get(%r))\n" % VAR
    counts, out = step([sys.executable, guard_file(tmp_path, body)], False,
                       env={**os.environ, VAR: str(stray)})
    assert "SEEN None" in out.splitlines() and counts == CLEAN, out


# --- guard/verdict_file.py -----------------------------------------------------------------------

@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "guard"))
    import verdict_file
    return verdict_file


def test_claim_returns_the_path_once_and_removes_the_variable(module, monkeypatch):
    monkeypatch.setenv(VAR, "somewhere")
    assert module.claim() == "somewhere"
    assert VAR not in os.environ
    assert module.claim() is None


@pytest.mark.parametrize("value", [True, False, None, "1", 3, -1, 1.0])
def test_state_refuses_anything_but_a_plain_0_1_or_2(module, tmp_path, value):
    path = tmp_path / "verdict"
    with pytest.raises(ValueError):
        module.state(str(path), value)
    assert not path.exists()


@pytest.mark.parametrize("value", [0, 1, 2])
def test_state_writes_once_and_returns_the_status(module, tmp_path, value):
    path = tmp_path / "verdict"
    assert module.state(str(path), value) == value
    assert path.read_bytes() == b"%d\n" % value
    with pytest.raises(FileExistsError):
        module.state(str(path), 0)
    assert path.read_bytes() == b"%d\n" % value


@pytest.mark.parametrize("value", [0, 1, 2, 3, None])
def test_state_without_a_path_only_returns_the_status(module, value):
    assert module.state(None, value) is value


# --- the enrolled steps of this repository -------------------------------------------------------

def test_the_runner_enrolls_exactly_the_four_steps_that_quote_outside_text():
    text = RUNNER.read_text(encoding="utf-8")
    enrolled = re.findall(r"^\s*run_guard_step --verdict (\S+) (.+)$", text, re.M)
    assert sorted(enrolled) == [
        ("guard/leg_canary.py", "python3 guard/leg_canary.py"),
        ("guard/mutation_harness.py", "python3 guard/mutation_harness.py"),
        ("guard/scrub_arm.py", 'python3 guard/scrub_arm.py --profile "${SCRUB_PROFILE:-adopter}"'),
        ("guard/voice_check.py", "python3 guard/voice_check.py")]


SHIM = """#!/usr/bin/env bash
# python3 stand-in: logs its arguments and whether the variable is set, states 0, runs nothing.
# The runner's own reader of the two output streams is no guard: it runs, and it is not logged.
if [ "${1:-} ${2:-} ${3:-}" = "-I -S -c" ]; then exec "__REAL_PY__" "$@"; fi
printf '%s|%s\\n' "$*" "${GUARD_VERDICT_FILE+set}" >> "$VERDICT_SHIM_LOG"
if [ -n "${GUARD_VERDICT_FILE:-}" ]; then printf '0\\n' > "$GUARD_VERDICT_FILE"; fi
exit 0
"""
VOICE, SCRUB = "guard/voice_check.py", "guard/scrub_arm.py --profile "
ANCHORS, HARNESS = "guard/mutation_harness.py --verify-anchors", "guard/mutation_harness.py"
CANARY, DRY = "guard/leg_canary.py", "guard/leg_canary.py --dry-run"


@pytest.mark.skipif(os.environ.get("GUARD_RUNNER_NESTED") == "1", reason="inner run of the guard runner")
@pytest.mark.parametrize("args,settings,enrolled,others", [
    ((), {}, [VOICE, SCRUB + "adopter"], [ANCHORS, DRY]),
    (("--with-canary",), {}, [VOICE, SCRUB + "adopter", CANARY], [ANCHORS]),
    ((), {"SCRUB_PROFILE": "adopter"}, [VOICE, SCRUB + "adopter"], [ANCHORS, DRY]),
    ((), {"SCRUB_PROFILE": "maintainer"}, [VOICE, SCRUB + "maintainer"], [ANCHORS, DRY]),
    ((), {"RUN_MUTATION_HARNESS": "1"}, [HARNESS, VOICE, SCRUB + "adopter"], [ANCHORS, DRY]),
], ids=["default", "with-canary", "scrub-adopter", "scrub-maintainer", "full-harness"])
def test_the_runner_dispatches_each_optional_form_with_the_right_enrollment(
        tmp_path, args, settings, enrolled, others):
    """The whole runner, with a stand-in for every python3 child, so no leg can be called."""
    spec = importlib.util.spec_from_file_location(
        "_verdict_runner_tests", REPO / "guard/tests/test_run_guards_runner.py")
    runner_tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner_tests)
    shim, log = tmp_path / "bin" / "python3", tmp_path / "shim.log"
    shim.parent.mkdir()
    shim.write_text(SHIM.replace("__REAL_PY__", sys.executable))
    shim.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in runner_tests.OPTIONAL}
    env.update(settings, GUARD_RUNNER_NESTED="1", VERDICT_SHIM_LOG=str(log),
               PATH=str(shim.parent) + os.pathsep + env["PATH"])
    proc = runner_tests._bounded_runner(args, env, 120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = [line.rsplit("|", 1) for line in log.read_text().splitlines()]
    assert [call for call, seen in calls if seen] == enrolled, calls
    files = tuple(ENROLLED)
    assert [call for call, seen in calls if not seen and call.startswith(files)
            and not call.endswith("--selftest")] == others, calls


@pytest.fixture
def tree(tmp_path):
    """The real guard files alone in a directory that is not a git worktree."""
    root = tmp_path / "tree"
    (root / "guard").mkdir(parents=True)
    for rel in (*ENROLLED, "guard/verdict_file.py"):
        if (REPO / rel).exists():
            shutil.copy(REPO / rel, root / rel)
    return root


def test_the_voice_guard_can_quote_a_traceback_and_still_report_a_violation(tree):
    (tree / "README.md").write_text("For our step, any `%s` line counts.\n" % TB)
    counts, out = step([sys.executable, "guard/voice_check.py"], True, cwd=tree)
    assert TB in out and "PLURAL" in out and counts == VIOLATION, out


def test_the_scrub_arm_can_quote_a_traceback_and_still_report_a_violation(tree):
    address = ".".join(["10", "1", "2", "3"])       # assembled, so this file does not trip the arm
    (tree / "log.txt").write_text("%s: host %s\n" % (TB, address))
    counts, out = step([sys.executable, "guard/scrub_arm.py", "--profile", "adopter"], True, cwd=tree)
    assert TB in out and "FLAGGED" in out and counts == VIOLATION, out


def test_the_canary_can_quote_a_dead_leg_and_still_report_a_violation(tree, tmp_path):
    # The canary looks in the home directory first, so this stand-in is found before any installed
    # leg; PATH is cut to the system directories as well.
    home = tmp_path / "leg-home"
    leg = home / ".local" / "bin" / "kimi-cli"
    leg.parent.mkdir(parents=True)
    seen = tmp_path / "seen-by-the-leg"
    leg.write_text("#!/bin/sh\nprintf %%s \"${%s-unset}\" > '%s'\necho '%s:' >&2\nexit 1\n"
                   % (VAR, seen, TB))
    leg.chmod(0o755)
    env = dict(os.environ, HOME=str(home), PATH="/usr/bin:/bin")
    counts, out = step([sys.executable, "guard/leg_canary.py", "--legs", "kimi", "--state",
                        tmp_path / "state.json"], True, cwd=tree, env=env)
    assert TB in out and "DEAD" in out and counts == VIOLATION, out
    assert seen.read_text() == "unset", "the leg inherited the verdict path"


def _with_result(tree, rel, status):
    """Replace only what the guard's check returns; its entry block stays the shipped text.

    `status` is the value, or the source of an expression that gives it."""
    path = tree / rel
    text = path.read_text(encoding="utf-8")
    name, value = (("check", "%s, ['x']" % status) if rel == "guard/voice_check.py"
                   else ("main", status))
    head = re.search(r"^def %s\(.*\n" % name, text, re.M)
    text = text[:head.end()] + "    return %s\n" % value + text[head.end():]
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("status", [0, 1, 2])
@pytest.mark.parametrize("rel", ENROLLED)
def test_an_enrolled_entry_block_states_what_the_guard_decided(tree, rel, status):
    _with_result(tree, rel, status)
    counts, out = step([sys.executable, rel], True, cwd=tree)
    assert counts == (CLEAN, VIOLATION, UNMEASURED)[status], out
    assert diagnostics(out) == [], out


@pytest.mark.parametrize("rel", ENROLLED)
def test_an_enrolled_entry_block_removes_the_variable_before_the_check(tree, rel):
    """What the check cannot see, no child of the check can inherit."""
    _with_result(tree, rel, "int(%r in os.environ)" % VAR)
    counts, out = step([sys.executable, rel], True, cwd=tree)
    assert counts == CLEAN, out


def test_the_harness_keeps_its_own_status_3_through_the_runner(tree):
    """3 means the working tree changed. It is no verdict, and the runner must name it as 3."""
    _with_result(tree, "guard/mutation_harness.py", 3)
    counts, out = step([sys.executable, "guard/mutation_harness.py"], True, cwd=tree)
    assert counts == UNMEASURED, out
    assert "probe exited 3; not a verdict" in diagnostics(out)[0], out


@pytest.mark.parametrize("flags", [(), ("-I", "-B")], ids=["plain", "isolated"])
@pytest.mark.parametrize("status", [0, 1, 2])
@pytest.mark.parametrize("rel", ENROLLED)
def test_control_an_enrolled_guard_run_by_hand_exits_as_before(tree, rel, status, flags):
    _with_result(tree, rel, status)
    p = subprocess.run([sys.executable, *flags, rel], cwd=tree, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == status and p.stderr == "", (p.returncode, p.stdout, p.stderr)


def test_control_the_harness_run_by_hand_still_exits_3(tree):
    _with_result(tree, "guard/mutation_harness.py", 3)
    p = subprocess.run([sys.executable, "guard/mutation_harness.py"], cwd=tree, capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 3 and p.stderr == "", (p.returncode, p.stderr)


@pytest.mark.parametrize("rel", ENROLLED)
def test_control_importing_an_enrolled_guard_claims_nothing(tmp_path, rel):
    path = tmp_path / "verdict"
    name = Path(rel).stem
    code = ("import os, sys; before = list(sys.path); import %s; "
            "print(os.environ.get(%r), 'verdict_file' in sys.modules, sys.path == before)"
            % (name, VAR))
    p = subprocess.run([sys.executable, "-c", code], env={**os.environ, VAR: str(path)},
                       capture_output=True, text=True, timeout=60)
    assert p.stdout.split() == [str(path), "False", "True"], p.stdout + p.stderr
    assert not path.exists()


# --- not enrolled: the exit status and stderr ----------------------------------------------------
# Expected results are literals measured on the runner before --verdict existed, except the one for a
# quoted traceback at exit 1, which was UNMEASURED while the runner searched stdout as well. Some are
# known limits, named in guard/README.md; they are pinned so that the option cannot move them.

OWN = "import sys, traceback\ntry:\n    raise RuntimeError('own')\nexcept RuntimeError:\n    traceback.print_exc()\n"
NOT_ENROLLED = {
    "clean": ("print('ok')\n", CLEAN),
    "plain-violation": ("import sys\nprint('FAIL')\nsys.exit(1)\n", VIOLATION),
    "exit-2": ("import sys\nsys.exit(2)\n", UNMEASURED),
    "exit-4": ("import sys\nsys.exit(4)\n", UNMEASURED),
    "crash": ("raise RuntimeError('real')\n", UNMEASURED),
    "own-traceback-exit-0": (OWN + "sys.exit(0)\n", CLEAN),
    "own-traceback-exit-1": (OWN + "sys.exit(1)\n", UNMEASURED),
    "logged-exception-exit-0": ("import logging\ntry:\n    raise RuntimeError\nexcept RuntimeError:\n"
                                "    logging.exception('x')\n", CLEAN),
    "quoted-traceback-exit-0": ("print('%s')\n" % TB, CLEAN),
    "quoted-traceback-exit-1": ("import sys\nprint('%s')\nsys.exit(1)\n" % TB, VIOLATION),
    "syntax-error": ("def broken(:\n", VIOLATION),
    "string-exit": ("import sys\nsys.exit('usage: probe')\n", VIOLATION),
    "bool-true-exit": ("import sys\nsys.exit(True)\n", VIOLATION),
    "bool-false-exit": ("import sys\nsys.exit(False)\n", CLEAN),
    "thread-crash": ("import threading\ndef f():\n    raise RuntimeError\n"
                     "t = threading.Thread(target=f)\nt.start()\nt.join()\n", CLEAN),
    "custom-excepthook": ("import sys\nsys.excepthook = lambda *a: print('handled')\n"
                          "raise RuntimeError\n", VIOLATION),
    "unittest-failing": ("import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                         "        self.fail('x')\nunittest.main()\n", UNMEASURED),
}


# A guard that quotes a traceback, one that crashes, and one that does both. Each program is real.
FINDING = "import sys\nprint('FLAGGED log.txt:3: %s:'%%s)\n" % TB
RAISES = "raise RuntimeError('real')\n"
QUOTED_OR_CRASHED = {
    "quoted-in-a-finding": (FINDING % "" + "sys.exit(1)\n", VIOLATION),
    "quoted-as-a-block": ("import sys\nprint('evidence:\\n%s:\\n  File \"x.py\", line 1')\nsys.exit(1)\n" % TB,
                          VIOLATION),
    "quoted-within-a-stderr-line": (FINDING % ".replace(':', '` is quoted'), file=sys.stderr" + "sys.exit(1)\n",
                                    VIOLATION),
    "quoted-at-the-end-of-a-stderr-line": (FINDING % ", file=sys.stderr" + "sys.exit(1)\n", UNMEASURED),
    "quoted-then-crashed": (FINDING % "" + RAISES, UNMEASURED),
    "crashed-in-a-stdout-line": ("print('checking ', end='')\n" + RAISES, UNMEASURED),
    "crashed-in-a-stderr-line": ("import sys\nsys.stderr.write('checking ')\n" + RAISES, UNMEASURED),
    "crashed-with-a-group": ("raise ExceptionGroup('g', [ValueError('real')])\n", UNMEASURED),
    "crashed-while-handling": ("try:\n    1 / 0\nexcept ZeroDivisionError:\n    " + RAISES, UNMEASURED),
    "crashed-in-an-import": ("import no_such_module_at_all\n", UNMEASURED),
    "crashed-in-a-child": ("import subprocess, sys\n"
                           "sys.exit(subprocess.run([sys.executable, '-c', '1 / 0']).returncode)\n", UNMEASURED),
}


@pytest.mark.parametrize("flags", [(), ("-I", "-B")], ids=["plain", "isolated"])
@pytest.mark.parametrize("case", QUOTED_OR_CRASHED)
def test_not_enrolled_a_quoted_traceback_is_told_from_a_crash(tmp_path, case, flags):
    body, expected = QUOTED_OR_CRASHED[case]
    counts, out = step([sys.executable, *flags, guard_file(tmp_path, body)], False)
    assert counts == expected, out
    assert TB in out, out
    crashed = "   UNMEASURED — probe exited 1; traceback is not a verdict"
    assert diagnostics(out) == ([crashed] if expected is UNMEASURED else []), out


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="needs a file that cannot be written")
def test_not_enrolled_a_crash_whose_stderr_could_not_be_kept_is_unmeasured(tmp_path):
    prefix = 'mkdir() { command mkdir "$@" && ln -s /dev/full "${!#}/text"; }'
    counts, out = step([sys.executable, guard_file(tmp_path, RAISES)], False, prefix=prefix)
    assert counts == UNMEASURED, out
    assert "capture inspection failed" in diagnostics(out)[0], out


@pytest.mark.parametrize("case", NOT_ENROLLED)
def test_control_not_enrolled_keeps_todays_result(tmp_path, case):
    body, expected = NOT_ENROLLED[case]
    counts, out = step([sys.executable, guard_file(tmp_path, body)], False)
    assert counts == expected, out
    assert "verdict file" not in out, out


def test_control_not_enrolled_isolated_crash_keeps_todays_result(tmp_path):
    guard = guard_file(tmp_path, "raise RuntimeError('real')\n")
    counts, out = step([sys.executable, "-I", "-B", guard], False)
    assert counts == UNMEASURED, out
    assert diagnostics(out) == ["   UNMEASURED — probe exited 1; traceback is not a verdict"]


def test_control_not_enrolled_makes_only_the_capture_file(tmp_path):
    counts, out = step([sys.executable, guard_file(tmp_path, "print('ok')\n")], False)
    assert counts == CLEAN, out
    assert len(os.listdir(os.environ["TMPDIR"])) == 1
