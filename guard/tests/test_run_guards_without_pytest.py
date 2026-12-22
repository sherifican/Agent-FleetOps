"""guard/run_guards.sh on a machine whose python3 has no pytest.

Every default run ends UNMEASURED with exit 2, because the liveness step is a dry run. So a run in
which no unit test started must say so in words: its exit status is the one a reader was told to
expect. The runner is the shipping one, driven through the stand-in python3 of
test_run_guards_runner.py; a second stand-in in front of it answers for pytest the way an interpreter
without pytest does. The stand-in dry run succeeds, so an UNMEASURED here comes from pytest alone.
"""
import os

import pytest

from test_run_guards_runner import NESTED, _stubbed_runner, _summary

STEP = "UNMEASURED — python3 cannot import pytest, so NO guard unit test ran."
INSTALL = "python3 -m pip install pytest PyYAML"

NO_PYTEST = """#!/usr/bin/env bash
case "$*" in
  "-c import pytest"|"-m pytest "*)
    printf '%s\n' "$*" >> "$NO_PYTEST_LOG"
    echo "python3: No module named pytest" >&2; exit 1 ;;
esac
exec "$STAND_IN_PYTHON3" "$@"
"""


@pytest.mark.parametrize("nested", ["1", None])
def test_red_a_missing_pytest_is_unmeasured_and_named_twice(tmp_path, nested):
    front = tmp_path / "front" / "python3"
    front.parent.mkdir()
    front.write_text(NO_PYTEST)
    front.chmod(0o755)
    log = tmp_path / "no-pytest.log"
    proc, out, calls = _stubbed_runner(tmp_path, extra_env={
        NESTED: nested, "STAND_IN_PYTHON3": str(tmp_path / "shim" / "python3"),
        "NO_PYTEST_LOG": str(log),
        "PATH": f"{front.parent}{os.pathsep}{os.environ['PATH']}"})
    assert calls, "the stand-in answered nothing, so this run shows nothing:\n" + out
    # What the front stand-in answered itself never reaches `calls`: the import check and no suite.
    assert log.read_text().splitlines() == ["-c import pytest"], log.read_text()
    assert not [call for call in calls if call.startswith("-m pytest")], calls
    steps, lines = _summary(out), out.splitlines()
    assert steps["violations"] == "0", "a suite that never started is not a finding:\n" + out
    assert steps["unmeasured"] == "1" and proc.returncode == 2, out
    named = [line for line in lines if line.strip().startswith(STEP)]
    assert len(named) == 1 and INSTALL in named[0], out
    # The last line of the run, after the accounting and after the verdict everybody expects.
    # It repeats the whole explanation, because it may be the only line a reader sees.
    explanation = named[0].strip().removeprefix("UNMEASURED — ")
    assert proc.stdout.splitlines()[-1] == "NOT THE EXPECTED UNMEASURED: " + explanation, out


@pytest.mark.parametrize("nested", ["1", None])
def test_control_with_pytest_the_unit_tests_run_and_nothing_extra_is_said(tmp_path, nested):
    proc, out, calls = _stubbed_runner(tmp_path, extra_env={NESTED: nested})
    assert proc.returncode == 0 and _summary(out)["unmeasured"] == "0", out
    assert len([call for call in calls if call.startswith("-m pytest guard/tests/")]) == 1, calls
    assert "cannot import pytest" not in out and "NOT THE EXPECTED" not in out
