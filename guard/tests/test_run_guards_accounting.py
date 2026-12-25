"""guard/run_guards.sh accounts for every step, and believes pytest's exit 0 only with a receipt.

The runner is the shipping one, or a copy with one line changed, driven through the stand-in python3
of test_run_guards_runner.py. Where the subject is the pytest step, that stand-in starts the real
pytest on a file written here, and the real guard/pytest_receipt.py.
"""
import os
import re
import shutil
from pathlib import Path

import pytest

from test_run_guards_runner import NESTED, RUNNER, _stubbed_runner, _summary
from test_run_guards_without_pytest import NO_PYTEST

SOURCE = Path(RUNNER).read_text(encoding="utf-8")
STEP = "run_guard_step guard/reader_record.py python3 guard/reader_record.py --selftest\n"
SKIP = '  skip "the comms-filing check needs COMMS_ROOT (a comms directory on this box)"\n'


def _planned():
    numbers = re.findall(r"^planned_steps=(\d+)$", SOURCE, re.M)
    assert len(numbers) == 1, "the runner must state the number of planned steps once: %r" % numbers
    return int(numbers[0])


def _accounting_lines(out):
    return [ln for ln in out.splitlines() if "steps accounted for" in ln]


def _total(out):
    return sum(map(int, _summary(out).values()))


def _copy(tmp_path, text):
    target = tmp_path / "tree" / "guard" / "run_guards.sh"
    target.parent.mkdir(parents=True)
    target.write_text(text, encoding="utf-8")
    return target


# --- N1: the number of steps ---------------------------------------------------------------------

@pytest.mark.parametrize("old,new,difference", [
    (STEP, "", -1),
    (STEP, STEP + STEP, 1),
    (STEP, STEP + 'roll 0 guard/reader_record.py\n', 1),
    (SKIP, "  :\n", -1),
    (STEP, "( " + STEP.rstrip() + " )\n", -1),
], ids=["step-removed", "step-run-twice", "step-counted-twice", "branch-counts-nothing", "count-lost-in-subshell"])
def test_a_wrong_number_of_steps_is_unmeasured_and_states_both_numbers(tmp_path, old, new, difference):
    assert SOURCE.count(old) == 1
    proc, out, _ = _stubbed_runner(tmp_path, runner=_copy(tmp_path, SOURCE.replace(old, new)))
    assert proc.returncode == 2, "a run with %+d step(s) ended %d:\n%s" % (difference, proc.returncode, out)
    planned = _planned()
    assert _accounting_lines(out) == ["   UNMEASURED — %d steps accounted for, %d planned"
                                      % (planned + difference, planned)], out
    lines = out.splitlines()
    assert lines.index(_accounting_lines(out)[0]) < min(
        n for n, line in enumerate(lines) if line.lstrip().startswith("steps:")), out
    # The difference is counted once itself, after the comparison.
    assert _summary(out)["unmeasured"] == "1" and _total(out) == planned + difference + 1, out


def test_a_missing_step_wins_over_a_violation(tmp_path):
    copy = _copy(tmp_path, SOURCE.replace(STEP, ""))
    proc, out, _ = _stubbed_runner(tmp_path, runner=copy, abnormal=("guard/contract_agreement.py", 1))
    assert _summary(out)["violations"] == "1" and proc.returncode == 2, out


SKIP_LABELS = {
    "RUN_MUTATION_HARNESS": "the full mutation harness needs the measurement corpus this clone does not carry "
                            "(set RUN_MUTATION_HARNESS=1 on a maintainer box); --verify-anchors above ran without it",
    "detector": "the fetch-gate selftest needs the adopter-supplied detector (detect_poison.py at the repo root)",
    "PASSBACK_OUTBOX": "the passback teeth test needs PASSBACK_OUTBOX (an outbox directory on this box)",
    "COMMS_ROOT": "the comms-filing check needs COMMS_ROOT (a comms directory on this box)",
}
INTEGRATIONS = {
    "none": (),
    "harness": ("RUN_MUTATION_HARNESS",),
    "detector": ("detector",),
    "outbox": ("PASSBACK_OUTBOX", "teeth"),
    "outbox-without-target": ("PASSBACK_OUTBOX",),
    "comms": ("COMMS_ROOT",),
    "maintainer": ("SCRUB_PROFILE",),
    "all": ("RUN_MUTATION_HARNESS", "detector", "PASSBACK_OUTBOX", "teeth", "COMMS_ROOT", "SCRUB_PROFILE"),
}


@pytest.mark.parametrize("unit_tests", ["nested", "full", "missing"])
@pytest.mark.parametrize("integrations", INTEGRATIONS)
@pytest.mark.parametrize("args", [(), ("--with-canary",), ("--release",), ("--with-canary", "--release")],
                         ids=["default", "canary", "release", "canary-release"])
def test_control_every_combination_of_options_accounts_for_the_planned_steps(
        tmp_path, args, integrations, unit_tests):
    chosen = INTEGRATIONS[integrations]
    copy = _copy(tmp_path, SOURCE)
    env = {NESTED: None if unit_tests == "full" else "1", "TMPDIR": str(tmp_path)}
    if "RUN_MUTATION_HARNESS" in chosen:
        env["RUN_MUTATION_HARNESS"] = "1"
    if "SCRUB_PROFILE" in chosen:
        env["SCRUB_PROFILE"] = "maintainer"
    if "COMMS_ROOT" in chosen:
        env["COMMS_ROOT"] = str(tmp_path)
    if "PASSBACK_OUTBOX" in chosen:
        env["PASSBACK_OUTBOX"] = str(tmp_path / "outbox")
        (tmp_path / "outbox" / "replies").mkdir(parents=True)
    if "teeth" in chosen:
        (tmp_path / "outbox" / "replies" / "REPLY_example.md").write_text("sent\n")
    if "detector" in chosen:
        (copy.parent.parent / "detect_poison.py").write_text("")
    if unit_tests == "missing":
        front = tmp_path / "front" / "python3"
        front.parent.mkdir()
        front.write_text(NO_PYTEST)
        front.chmod(0o755)
        env.update(STAND_IN_PYTHON3=str(tmp_path / "shim" / "python3"),
                   PATH=f"{front.parent}{os.pathsep}{os.environ['PATH']}")
    proc, out, calls = _stubbed_runner(tmp_path, args=args, runner=copy, extra_env=env)
    assert calls, out
    unmeasured = (unit_tests == "missing") + (integrations == "outbox-without-target")
    expected = [label for key, label in SKIP_LABELS.items() if key not in chosen]
    prefix = "   NOT CONFIGURED (skipped, not UNMEASURED): "
    skipped = [line.removeprefix(prefix) for line in out.splitlines() if line.startswith(prefix)]
    assert sorted(skipped) == sorted(expected), out
    steps = _summary(out)
    assert (steps["violations"], steps["unmeasured"], steps["skipped"]) == (
        "0", str(unmeasured), str(len(expected))), out
    assert _accounting_lines(out) == [] and proc.returncode == (2 if unmeasured else 0), out
    assert _total(out) == _planned(), out


# --- N2: the receipt of the pytest step ----------------------------------------------------------

CUT_OFF = "import os\ndef test_passes(): pass\ndef test_ends_the_process(): os._exit(0)\n"
DAMAGED = """import os, sys
def test_leaves_a_damaged_report():
    path = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--junitxml=")), None)
    if path:
        with open(path, "wb") as fh:
            fh.write(b'<testsuites><testsuite tests="3" failures="0" errors="0" skipped="0"\\xff')
    os._exit(0)
"""
HIDDEN_FAILURE = """import pytest
def test_passes(): pass
def test_fails(): assert False
@pytest.fixture(scope="session", autouse=True)
def exit_status_0(request):
    yield
    request.session.testsfailed = 0
"""
NOTHING_PASSED = {
    "all-skipped": "import pytest\n@pytest.mark.skip\ndef test_a(): pass\n@pytest.mark.skip\ndef test_b(): pass\n",
    "expected-failures-only": "import pytest\n@pytest.mark.xfail\ndef test_a(): assert False\n",
    "process-ended-early": CUT_OFF,
    "damaged-report": DAMAGED,
}
PASSES = "import pytest\ndef test_a(): pass\n@pytest.mark.skip\ndef test_b(): pass\n"


def _pytest_run(tmp_path, body, nested="1", **env):
    fixture = tmp_path / "test_planted.py"
    fixture.write_text(body)
    return _stubbed_runner(tmp_path, extra_env={NESTED: nested, "RUNNER_PYTEST_CRASH_TEST": str(fixture), **env})


def _receipt_calls(calls):
    return [c for c in calls if c.startswith("guard/pytest_receipt.py ") and not c.endswith("--selftest")]


@pytest.mark.parametrize("nested", ["1", None], ids=["nested", "full"])
@pytest.mark.parametrize("case", NOTHING_PASSED)
def test_pytest_exit_0_without_a_passed_test_is_unmeasured(tmp_path, case, nested):
    proc, out, calls = _pytest_run(tmp_path, NOTHING_PASSED[case], nested)
    steps = _summary(out)
    assert "pytest guard/tests/ exited" not in out, "this case must reach exit 0:\n" + out
    assert proc.returncode == 2 and steps["unmeasured"] == "1" and steps["violations"] == "0", out
    assert len([ln for ln in out.splitlines() if ln.startswith("pytest receipt: UNMEASURED")]) == 1, out
    assert "Traceback" not in out, out


@pytest.mark.parametrize("nested", ["1", None], ids=["nested", "full"])
def test_pytest_exit_0_with_a_passed_test_is_ok_and_prints_its_counts(tmp_path, nested):
    proc, out, calls = _pytest_run(tmp_path, PASSES, nested)
    assert proc.returncode == 0 and _summary(out)["unmeasured"] == "0", out
    assert out.splitlines().count(
        "pytest receipt: passed=1 tests=2 failures=0 errors=0 skipped=1") == 1, out
    assert len(_receipt_calls(calls)) == 1, calls


def test_pytest_exit_0_with_a_failed_test_in_the_report_is_unmeasured(tmp_path):
    proc, out, _ = _pytest_run(tmp_path, HIDDEN_FAILURE)
    assert "pytest guard/tests/ exited" not in out, "this case must reach exit 0:\n" + out
    assert proc.returncode == 2 and _summary(out)["unmeasured"] == "1", out
    assert "its report holds failed tests: passed=1 tests=2 failures=1 errors=0 skipped=0" in out, out


def test_the_report_of_an_earlier_run_is_not_read_as_this_one(tmp_path):
    proc, out, first = _pytest_run(tmp_path, PASSES)
    assert proc.returncode == 0, out
    proc, out, second = _pytest_run(tmp_path, CUT_OFF)
    assert proc.returncode == 2 and _summary(out)["unmeasured"] == "1", out
    assert _receipt_calls(first) and _receipt_calls(second)
    assert _receipt_calls(first) != _receipt_calls(second)


@pytest.mark.parametrize("body,rc,bucket", [
    ("def test_a(): pass\ndef test_b(): assert False\n", 1, "violations"),
    ("", 2, "unmeasured"),
    ("import pytest\npytest.skip('not here', allow_module_level=True)\n", 2, "unmeasured"),
], ids=["a-failed-test", "nothing-collected", "module-skipped"])
def test_control_other_pytest_statuses_keep_their_meaning_and_need_no_receipt(tmp_path, body, rc, bucket):
    proc, out, calls = _pytest_run(tmp_path, body)
    assert proc.returncode == rc and _summary(out)[bucket] == "1", out
    assert ("pytest guard/tests/ exited 5; not a verdict" in out) == (rc == 2), out
    assert _receipt_calls(calls) == [], calls


@pytest.mark.parametrize("nested", ["1", None], ids=["nested", "full"])
def test_no_place_for_the_report_is_unmeasured_and_pytest_is_not_started(tmp_path, nested):
    """Only the directory cannot be made; the captures of the other steps still can."""
    fake = tmp_path / "front" / "mktemp"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\n[ "$1" = -d ] && exit 1\nexec %s "$@"\n' % shutil.which("mktemp"))
    fake.chmod(0o755)
    path = os.pathsep.join([str(tmp_path / "shim"), str(fake.parent), os.environ["PATH"]])
    proc, out, calls = _stubbed_runner(tmp_path, extra_env={NESTED: nested, "PATH": path})
    assert proc.returncode == 2 and _summary(out)["unmeasured"] == "1", out
    assert "UNMEASURED — pytest guard/tests/ report directory creation failed" in out, out
    assert not [c for c in calls if c.startswith("-m pytest")] and not _receipt_calls(calls), calls


@pytest.mark.parametrize("mode,selftest", [("traceback", "unmeasured"), ("plain", "violations")])
def test_a_receipt_script_that_exits_1_is_unmeasured_with_or_without_a_traceback(tmp_path, mode, selftest):
    proc, out, _ = _stubbed_runner(tmp_path, abnormal=("guard/pytest_receipt.py", 1),
                                   extra_env={"RUNNER_OUTPUT_MODE": mode})
    # Two steps start this script: the pytest step's receipt and the self-test, whose exit 1 is a verdict.
    expected = {"unmeasured": 1, "violations": 0}
    expected[selftest] += 1
    assert proc.returncode == 2 and {key: int(_summary(out)[key]) for key in expected} == expected, out
    assert out.count("UNMEASURED — guard/pytest_receipt.py exited 1; not a verdict on the tests") == 1, out


@pytest.mark.parametrize("rc", [4, 127])
def test_another_status_of_the_receipt_script_is_named(tmp_path, rc):
    proc, out, _ = _stubbed_runner(tmp_path, abnormal=("guard/pytest_receipt.py", rc))
    assert proc.returncode == 2 and _summary(out)["unmeasured"] == "2", out
    assert "UNMEASURED — guard/pytest_receipt.py exited %d; not a verdict on the tests" % rc in out, out
    assert "pytest guard/tests/ exited" not in out, out
