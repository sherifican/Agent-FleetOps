"""guard/pytest_receipt.py, and the workflow steps that call it.

The runner's own use of the script is in test_run_guards_accounting.py.
"""
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from test_skill_frontmatter import _require_yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "guard" / "pytest_receipt.py"
WORKFLOW = REPO / ".github" / "workflows" / "tui-tests.yml"


def _load():
    spec = importlib.util.spec_from_file_location("pytest_receipt_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _receipt(*args, **env):
    p = subprocess.run([sys.executable, str(SCRIPT), *map(os.fspath, args)], env={**os.environ, **env},
                       capture_output=True, text=True, timeout=60)
    assert "Traceback" not in p.stderr, p.stderr
    return p.returncode, p.stdout, p.stderr


CASE = '<testcase classname="t" name="n" time="0.1"%s'
PASSED, SKIPPED, FAILED, ERROR = (CASE % end for end in ("/>", "><skipped/></testcase>", "><failure/></testcase>",
                                                         "><error/></testcase>"))


def _suite(tests="3", failures="0", errors="0", skipped="0", cases=PASSED):
    return ('<testsuites><testsuite tests="%s" failures="%s" errors="%s" skipped="%s">%s</testsuite></testsuites>'
            % (tests, failures, errors, skipped, cases))


def _real_report(tmp_path, body):
    (tmp_path / "test_x.py").write_text(body)
    env = dict(os.environ, PYTEST_ADDOPTS="", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml=r.xml",
                           "test_x.py"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)


def test_a_real_report_is_read(tmp_path):
    """The format is pytest's, so one arm lets the installed pytest write it."""
    p = _real_report(
        tmp_path, "import pytest\ndef test_a(): pass\ndef test_b(): pass\ndef test_c(): assert False\n"
        "@pytest.mark.skip\ndef test_d(): pass\n@pytest.mark.xfail\ndef test_e(): assert False\n"
        "@pytest.fixture\ndef broken(): raise OSError\ndef test_f(broken): pass\n")
    assert p.returncode == 1, p.stdout + p.stderr
    code, out, _ = _receipt(tmp_path / "r.xml")
    # Its counts are right, and a report with failed tests does not go with exit 0.
    assert (code, out) == (2, "pytest receipt: UNMEASURED, pytest exited 0 but its report holds failed "
                              "tests: passed=2 tests=6 failures=1 errors=1 skipped=2\n")


def test_control_a_real_report_whose_counts_and_records_differ_in_number_is_accepted(tmp_path):
    """pytest 9 counts every passed subtest in `tests`; before that only the test itself."""
    p = _real_report(tmp_path, "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                               "        for i in range(3):\n            with self.subTest(i=i): pass\n")
    assert p.returncode == 0, p.stdout + p.stderr
    code, out, err = _receipt(tmp_path / "r.xml")
    assert code == 0 and err == "" and out.startswith("pytest receipt: passed="), (out, err)


def test_control_one_passed_record_among_skipped_ones_is_enough(tmp_path):
    p = _real_report(tmp_path, "import pytest\n@pytest.mark.skip\ndef test_a(): pass\ndef test_b(): pass\n")
    assert p.returncode == 0, p.stdout + p.stderr
    code, out, err = _receipt(tmp_path / "r.xml")
    assert (code, out, err) == (0, "pytest receipt: passed=1 tests=2 failures=0 errors=0 skipped=1\n", "")


@pytest.mark.parametrize("cases", [FAILED, PASSED + FAILED, PASSED + ERROR])
def test_a_record_of_a_failure_counts_whatever_the_totals_say(tmp_path, cases):
    path = tmp_path / "r.xml"
    path.write_text(_suite("3", cases=cases))
    code, out, _ = _receipt(path)
    assert code == 2 and "holds failed tests" in out, out


@pytest.mark.parametrize("failures,errors,want", [("0", "0", 0), ("1", "0", 2), ("0", "1", 2)])
def test_a_failure_or_an_error_beside_passed_tests_is_unmeasured(tmp_path, failures, errors, want):
    path = tmp_path / "r.xml"
    path.write_text(_suite("9", failures, errors))
    code, out, err = _receipt(path)
    assert code == want and err == "" and ("holds failed tests" in out) == (want == 2), (code, out, err)


@pytest.mark.parametrize("content", [
    b"", b"not xml", b"\x00\xff\xfe", b"<testsuites><testsuite tests='3'",
    b"<?xml version='1.0' encoding='no-such-encoding'?><testsuites/>",
    b"<?xml version='1.0' encoding='utf-7'?><testsuites/>",
    b"<testsuites/>", b"<report tests='3' failures='0' errors='0' skipped='0'/>",
    b"<testsuites><testsuite tests='3' failures='0' errors='0'/></testsuites>",
    *(_suite(**{name: value}).encode() for name in ("tests", "failures", "errors", "skipped")
      for value in ("", "-1", "1.0", "1e1", "+1", " 1", "1_0", "\u0663", "nan", "9" * 5000)),
    _suite("3", skipped="3").encode(), _suite("3", "1", "1", "1").encode(), _suite("0").encode(),
    _suite("1", skipped="2").encode(),
    _suite("3", cases="").encode(), _suite("3", cases=SKIPPED * 3).encode(),
    _suite("5").replace("</testsuites>", _suite("1", skipped="3").replace("<testsuites>", "")).encode(),
], ids=lambda content: repr(content)[2:90])
def test_a_file_that_shows_no_passed_test_is_unmeasured_in_one_line(tmp_path, content):
    path = tmp_path / "r.xml"
    path.write_bytes(content)
    code, out, err = _receipt(path)
    assert code == 2 and err == "", (code, out, err)
    assert out.startswith("pytest receipt: UNMEASURED, ") and out.count("\n") == 1, out


def test_a_path_that_cannot_be_read_is_unmeasured_in_one_line(tmp_path):
    for path in (tmp_path / "absent.xml", tmp_path, tmp_path / "n\n\u00e9.xml"):
        code, out, err = _receipt(path, PYTHONIOENCODING="ascii")
        assert code == 2 and err == "" and out.count("\n") == 1, (code, out, err)
        assert out.startswith("pytest receipt: UNMEASURED, no usable report: "), out


def test_the_script_without_a_file_checked_nothing():
    for args in ((), ("a.xml", "b.xml")):
        code, out, err = _receipt(*args)
        assert code == 2 and out == "" and err.startswith("usage: "), (code, out, err)


def test_the_selftest_passes():
    code, out, _ = _receipt("--selftest")
    assert code == 0 and "FAIL" not in out, out


# --- an expected number of tests ------------------------------------------------------------------

THREE = "import pytest\ndef test_a(): pass\n@pytest.mark.skip\ndef test_b(): pass\ndef test_c(): assert False\n"


def _deselected(tmp_path):
    """pytest's own report of a run in which the failing test was left out."""
    (tmp_path / "test_x.py").write_text(THREE)
    env = dict(os.environ, PYTEST_ADDOPTS="", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml=r.xml",
                        "--deselect", "test_x.py::test_c", "test_x.py"], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and "1 deselected" in p.stdout, p.stdout + p.stderr
    return tmp_path / "r.xml"


def test_a_test_that_was_left_out_shows_only_against_an_expected_number(tmp_path):
    report = _deselected(tmp_path)
    line = "passed=1 tests=2 failures=0 errors=0 skipped=1\n"
    # The named limit: without a number the report of the shorter run is accepted.
    assert _receipt(report) == (0, "pytest receipt: " + line, "")
    assert _receipt(report, "--tests", "3") == (
        2, "pytest receipt: UNMEASURED, the report holds 2 of at least 3 expected tests: " + line, "")
    # A skipped test is in the report, so two are there.
    assert _receipt(report, "--tests", "2") == (0, "pytest receipt: " + line, "")


@pytest.mark.parametrize("wanted,want", [("1", 0), ("2", 0), ("3", 0), ("4", 2), ("10", 2), ("9" * 18, 2)])
def test_the_expected_number_is_a_lower_bound_on_the_records(tmp_path, wanted, want):
    """The records are counted, not `tests`: pytest adds every passed subtest to that."""
    path = tmp_path / "r.xml"
    path.write_text(_suite("50", cases=PASSED + SKIPPED).replace("</testsuites>", _suite("50").replace("<testsuites>", "")))
    code, out, err = _receipt(path, "--tests", wanted)
    assert code == want and err == "" and out.count("\n") == 1, (code, out, err)
    assert ("holds 3 of at least %s expected tests: " % wanted in out) == (want == 2), out


@pytest.mark.parametrize("inside", ["<properties>%s</properties>", "<testsuite>%s</testsuite>"])
def test_only_a_record_directly_in_a_suite_counts_as_one_of_the_expected_tests(tmp_path, inside):
    """pytest writes its records there and nowhere else."""
    path = tmp_path / "r.xml"
    path.write_text(_suite("2", cases=PASSED + inside % PASSED))
    line = "passed=2 tests=2 failures=0 errors=0 skipped=0\n"
    assert _receipt(path, "--tests", "2") == (
        2, "pytest receipt: UNMEASURED, the report holds 1 of at least 2 expected tests: " + line, "")
    assert _receipt(path, "--tests", "1") == (0, "pytest receipt: " + line, "")
    # Without a number the report is read as before.
    assert _receipt(path) == (0, "pytest receipt: " + line, "")


def test_a_failure_is_named_before_a_missing_test(tmp_path):
    path = tmp_path / "r.xml"
    path.write_text(_suite("3", cases=PASSED + FAILED))
    code, out, _ = _receipt(path, "--tests", "9")
    assert code == 2 and "holds failed tests" in out and "expected" not in out, out


@pytest.mark.parametrize("skipped,cases", [("1", SKIPPED), ("0", SKIPPED), ("1", PASSED)],
                         ids=["by-both", "only-by-the-records", "only-by-the-totals"])
def test_no_passed_test_is_named_before_a_missing_test(tmp_path, skipped, cases):
    path = tmp_path / "r.xml"
    path.write_text(_suite("1", skipped=skipped, cases=cases))
    code, out, _ = _receipt(path, "--tests", "9")
    assert code == 2 and "no test passed" in out and "expected" not in out, out


@pytest.mark.parametrize("args", [
    *(("--tests", n) for n in ("", "0", "00", "-1", "+1", "1.0", "1e1", " 1", "1\n", "1_0", "\u0663", "x", "9" * 19)),
    ("--tests",), ("--tests=1",), ("--test", "1"), ("--tests", "1", "x"), ("--tests", "1", "--tests", "2")])
def test_a_number_that_is_not_a_count_checks_nothing(tmp_path, args):
    """0 would accept any report, as if no number had been given."""
    path = tmp_path / "r.xml"
    path.write_text(_suite())
    code, out, err = _receipt(path, *args)
    assert code == 2 and out == "" and err.startswith("usage: ") and "--tests" in err, (code, out, err)


@pytest.mark.parametrize("args", [("--tests",), ("--tests", "--tests", "1"), ("--selftest", "--tests", "1")])
def test_an_option_is_not_taken_for_the_report(tmp_path, monkeypatch, args):
    monkeypatch.chdir(tmp_path)
    for name in ("--tests", "--selftest"):
        (tmp_path / name).write_text(_suite())
    code, out, err = _receipt(*args)
    assert code == 2 and out == "" and err.startswith("usage: "), (code, out, err)
    # Control: a file of that name can still be given as a path.
    assert _receipt("./" + args[0], "--tests", "1")[0] == 0


def test_the_limit_is_written_down_where_the_script_is_described():
    said = " ".join(SCRIPT.read_text(encoding="utf-8").split('"""')[1].split())
    guide = " ".join((REPO / "guard" / "README.md").read_text(encoding="utf-8").split())
    for text in (said, guide):
        assert "`--deselect`" in text and "`--tests <number>`" in text, text[:80]
    assert "without it, nobody has said how many there are." in said
    assert "but neither the runner nor the workflow gives a number." in guide
    # And that is so: a caller that gives one makes the sentence wrong.
    for text in ((REPO / "guard" / "run_guards.sh").read_text(encoding="utf-8"), _workflow_commands(WORKFLOW.read_text(encoding="utf-8"))):
        calls = [ln for ln in _calls(text) if not ln.lstrip().startswith("#")]
        assert calls and not any("--tests" in ln for ln in calls), calls


@pytest.mark.parametrize("wanted", ["01", "0" * 16 + "1", "0" * 17 + "1"])
def test_control_a_padded_number_of_up_to_18_digits_is_a_count(tmp_path, wanted):
    """The 19th digit makes it a usage error, whatever the value: see "9" * 19 above and the case below."""
    path = tmp_path / "r.xml"
    path.write_text(_suite("1"))
    line = "passed=1 tests=1 failures=0 errors=0 skipped=0\n"
    assert _receipt(path, "--tests", wanted) == (0, "pytest receipt: " + line, "")
    code, out, err = _receipt(path, "--tests", "0" * 18 + "1")
    assert code == 2 and out == "" and err.startswith("usage: "), (code, out, err)


@pytest.mark.parametrize("args", [(), ("r.xml", "--tests", "0"), ("r.xml", "--tests", "0" * 18 + "1"),
                                  ("r.xml", "--tests"), ("--tests",), ("--selftest", "--tests", "1")])
def test_a_usage_error_reads_no_report(monkeypatch, capsys, tmp_path, args):
    module, opened, real = _load(), [], open
    (tmp_path / "r.xml").write_text(_suite("1"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.open", lambda file, *a, **k: opened.append(str(file)) or real(file, *a, **k))
    assert module.main(list(args)) == 2 and not opened, opened
    assert module.main(["r.xml", "--tests", "1"]) == 0 and opened == ["r.xml"]   # control: a read is seen here
    capsys.readouterr()


@pytest.mark.parametrize("inside", ["<properties>%s</properties>", "<testsuite>%s</testsuite>"])
@pytest.mark.parametrize("wanted", ["1", "2"])
def test_only_a_record_directly_in_a_suite_shows_that_an_expected_test_passed(tmp_path, inside, wanted):
    path = tmp_path / "r.xml"
    path.write_text(_suite("2", skipped="1", cases=SKIPPED + inside % PASSED))
    code, out, _ = _receipt(path, "--tests", wanted)
    assert code == 2 and "no test passed" in out, out
    # Without a number the report is read as before.
    assert _receipt(path)[0] == 0
    # A failure counts wherever it stands.
    path.write_text(_suite("2", cases=PASSED + inside % FAILED))
    code, out, _ = _receipt(path, "--tests", wanted)
    assert code == 2 and "holds failed tests" in out, out


def _calls(text):
    """The commands that name the receipt script, each with its continued lines."""
    return [ln for ln in re.sub(r"\\\n\s*", " ", text).splitlines() if "pytest_receipt" in ln]


def _workflow_commands(text):
    """What the steps really run: YAML joins the lines of a folded block before the shell sees them."""
    return "\n".join(step["run"] for job in yaml.safe_load(text)["jobs"].values() for step in job["steps"] if "run" in step)


def test_control_a_number_on_the_next_line_of_a_folded_command_is_seen():
    text = "jobs:\n  a:\n    steps:\n      - run: >\n          python3 guard/pytest_receipt.py r.xml\n          --tests 3\n"
    assert _calls(_workflow_commands(text)) == ["python3 guard/pytest_receipt.py r.xml --tests 3"]


def test_control_a_number_on_a_continued_line_is_seen():
    assert _calls("a\npython3 guard/pytest_receipt.py r.xml \\\n    --tests 3\nb\n") == [
        "python3 guard/pytest_receipt.py r.xml  --tests 3"]


# --- the workflow --------------------------------------------------------------------------------

STAND_IN = """#!/usr/bin/env bash
# Answers for python and python3: pytest exits $PYTEST_RC and leaves the planted report, the receipt
# script is the real one, and every other command succeeds.
case "$*" in
  "-m pytest "*)
    printf '%s\n' "$@" > "$ASKED"
    for arg in "$@"; do
      case "$arg" in --junitxml=*) [ -z "$REPORT" ] || printf '%s' "$REPORT" > "${arg#--junitxml=}" ;; esac
    done
    exit "$PYTEST_RC" ;;
  *pytest_receipt.py*) exec "$REAL_PY" "$@" ;;
esac
"""


GUARD_STEP = "Guard tests, one of three parts"


def _pytest_steps(text=None):
    """Every step with a line that runs tests, as a list: two steps may have one name."""
    jobs = _require_yaml().safe_load(text or WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    return [(step["name"], step) for job in jobs.values() for step in job["steps"]
            if any("-m pytest" in line and "--collect-only" not in line
                   for line in step.get("run", "").splitlines())]


def _run_step(tmp_path, step, report, pytest_rc=0, uid=1001, part="0", cwd=None):
    for name in ("python", "python3"):
        fake = tmp_path / "bin" / name
        fake.parent.mkdir(exist_ok=True)
        fake.write_text(STAND_IN)
        fake.chmod(0o755)
    # The guard step asks for the user id, and this suite may itself run as root.
    (tmp_path / "bin/id").write_text("#!/bin/sh\necho %s\n" % uid)
    (tmp_path / "bin/id").chmod(0o755)
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    env = dict(os.environ, PATH=str(tmp_path / "bin") + os.pathsep + os.environ["PATH"], REAL_PY=sys.executable,
               REPORT=report, PYTEST_RC=str(pytest_rc), TMPDIR=str(scratch), RUNNER_TEMP=str(scratch), PART=part,
               ASKED=str(tmp_path / "asked"))
    # GitHub runs a step without a `shell:` key as `bash -e <file>`.
    assert "shell" not in step
    return subprocess.run(["bash", "-e", "-c", step["run"]], cwd=cwd or REPO / step.get("working-directory", "."),
                          env=env, capture_output=True, text=True, timeout=60)


def test_the_workflow_runs_pytest_in_three_steps_so_none_escapes_the_arms_below():
    assert sorted(name for name, _ in _pytest_steps()) == [
        GUARD_STEP, "Run the TUI suite at the declared Python floor, except the home isolation file", "Run the hermetic suite"]


def test_the_floor_job_runs_the_monitor_suite_on_the_lowest_supported_python():
    """It only collected the tests, so a fault that shows when a test runs on that Python went unseen."""
    text = WORKFLOW.read_text(encoding="utf-8")
    steps = _require_yaml().safe_load(text)["jobs"]["python-floor"]["steps"]
    floor = re.search(r'^requires-python = ">=([\d.]+)"$', (REPO / "tui" / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    assert [step["with"]["python-version"] for step in steps if "python-version" in step.get("with", {})] == [floor[1]]
    runs = [line.split() for step in steps if step.get("working-directory") == "tui"
            for line in step["run"].splitlines() if line.startswith("python -m pytest")]
    # All of it is collected, and all of it runs but for one named file, which the test job runs.
    assert runs == [["python", "-m", "pytest", "--collect-only", "-q"],
                    ["python", "-m", "pytest", "-q", "--ignore=tests/test_home_isolation.py", '--junitxml="$report"']]
    assert (REPO / "tui" / "tests" / "test_home_isolation.py").is_file()
    others = _require_yaml().safe_load(text)["jobs"]["test"]["steps"]
    assert [step["with"]["python-version"] for step in others if "python-version" in step.get("with", {})] == ["3.12"]
    whole = [line for step in others if step.get("name") == "Run the hermetic suite" for line in step["run"].splitlines()]
    assert [line.strip() for line in whole if "-m pytest" in line] == ['python -m pytest -q --junitxml="$report"']


def test_control_the_selection_keeps_steps_of_one_name_and_a_step_that_also_collects():
    collect, run = "python -m pytest --collect-only -q", "python -m pytest -q"
    bodies = [run, run + " a", collect + "\n" + run, collect]
    text = "jobs:\n  j:\n    steps:\n" + "".join(
        "      - name: one\n        run: |\n" + "".join("          %s\n" % line for line in body.split("\n"))
        for body in bodies)
    assert [step["run"].rstrip("\n") for _, step in _pytest_steps(text)] == bodies[:3]


@pytest.mark.parametrize("report", ["", _suite("3", skipped="3")], ids=["no-report", "all-skipped"])
def test_a_workflow_step_fails_when_pytest_exits_0_and_no_test_passed(tmp_path, report):
    for name, step in _pytest_steps():
        p = _run_step(tmp_path, step, report)
        assert p.returncode == 2, "%s ended %d:\n%s" % (name, p.returncode, p.stdout + p.stderr)
        assert "pytest receipt: UNMEASURED" in p.stdout, name


@pytest.mark.parametrize("uid", [0, ""], ids=["root", "unknown"])
def test_the_guard_step_fails_as_root_because_checks_would_be_skipped(tmp_path, uid):
    step = dict(_pytest_steps())[GUARD_STEP]
    p = _run_step(tmp_path, step, _suite("3", skipped="1"), uid=uid)
    assert p.returncode == 2 and "root" in p.stderr, p.stdout + p.stderr
    assert "pytest receipt" not in p.stdout
    assert _run_step(tmp_path, step, _suite("3", skipped="1")).returncode == 0


def test_control_a_workflow_step_passes_with_a_passed_test_and_keeps_a_pytest_failure(tmp_path):
    for name, step in _pytest_steps():
        p = _run_step(tmp_path, step, _suite("3"))
        assert p.returncode == 0, name + ":\n" + p.stdout + p.stderr
        assert _run_step(tmp_path, step, _suite("3", "1"), pytest_rc=1).returncode == 1, name


# --- the guard tests in parts --------------------------------------------------------------------

def _guards_job():
    return _require_yaml().safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["guards"]


def _asked(tmp_path, part, cwd=None):
    """The test files that the guard step hands to pytest in this part."""
    p = _run_step(tmp_path, dict(_pytest_steps())[GUARD_STEP], _suite("3"), part=str(part), cwd=cwd)
    assert p.returncode == 0, p.stdout + p.stderr
    asked = (tmp_path / "asked").read_text().splitlines()
    options, files = asked[:4], asked[4:]
    assert options[:3] == ["-m", "pytest", "-q"] and options[3].startswith("--junitxml=") and not any(f.startswith("-") for f in files)
    return files


def test_the_parts_of_the_guard_job_run_every_test_file_once(tmp_path):
    job = _guards_job()
    # The whole strategy, so that no part can be left out or made optional beside the list of parts.
    assert job["strategy"] == {"fail-fast": False, "matrix": {"part": [0, 1, 2]}}
    parts = job["strategy"]["matrix"]["part"]
    step, = [s for s in job["steps"] if s.get("name") == GUARD_STEP]
    assert step["env"] == {"PART": "${{ matrix.part }}"} and "if" not in step and "if" not in job
    assert not any("continue-on-error" in s for s in (job, *job["steps"]))
    asked = [_asked(tmp_path, part) for part in parts]
    tracked = subprocess.run(["git", "ls-files", "-z", "--", "guard/tests"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\0")
    # What pytest takes from a folder by itself: both name patterns, at every depth.
    wanted = [p for p in tracked if re.search(r"/(test_[^/]*|[^/]*_test)\.py$", p)]
    assert sorted(f for files in asked for f in files) == sorted(wanted) and len(wanted) > 100
    assert max(map(len, asked)) - min(map(len, asked)) <= 1


def test_a_guard_part_takes_the_names_that_pytest_takes(tmp_path):
    repo = tmp_path / "repo"
    names = ["guard/tests/test_a.py", "guard/tests/b_test.py", "guard/tests/deep/er/test_c.py", "guard/tests/test_d/e_test.py"]
    others = ["guard/tests/conftest.py", "guard/tests/testing.py", "guard/tests/test_f.txt", "guard/tests/test_d/helper.py", "tui/tests/test_g.py"]
    for name in names + others:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("")
    (repo / "guard/pytest_receipt.py").write_text((REPO / "guard/pytest_receipt.py").read_text(encoding="utf-8"), encoding="utf-8")
    subprocess.run("git init -q . && git add .", shell=True, cwd=repo, check=True)
    asked = [_asked(tmp_path, part, cwd=repo) for part in (0, 1, 2)]
    assert sorted(f for files in asked for f in files) == sorted(names) and [len(files) for files in asked] == [2, 1, 1]


def test_a_guard_part_without_files_or_outside_a_repository_is_unmeasured(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    subprocess.run(["git", "init", "-q", str(empty)], check=True)
    step = dict(_pytest_steps())[GUARD_STEP]
    for part, cwd in (("0", empty), ("3", None), ("", None)):
        p = _run_step(tmp_path, step, _suite("3"), part=part, cwd=cwd)
        assert p.returncode == 2 and "UNMEASURED: no test file in part" in p.stderr, (part, p.stdout + p.stderr)
    assert _run_step(tmp_path, step, _suite("3"), cwd=tmp_path / "bin").returncode == 128       # git: not a repository
    assert not (tmp_path / "asked").exists()


@pytest.mark.parametrize("program,body", [("git", "echo guard/tests/test_pytest_receipt.py; exit 128"),
                                          ("awk", "echo guard/tests/test_pytest_receipt.py; exit 42")])
def test_a_list_of_files_that_breaks_off_ends_the_guard_part(tmp_path, program, body):
    fake = tmp_path / "bin" / program
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\n%s\n" % body)
    fake.chmod(0o755)
    p = _run_step(tmp_path, dict(_pytest_steps())[GUARD_STEP], _suite("3"))
    assert p.returncode == int(body.split()[-1]) and not (tmp_path / "asked").exists(), p.stdout + p.stderr


def test_the_other_guard_programs_and_the_count_check_still_run_in_the_test_job():
    jobs = _require_yaml().safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    lines = [line.strip() for step in jobs["test"]["steps"] for line in step.get("run", "").splitlines()]
    for command in ("python3 guard/teeth_prover.py", "python3 guard/mutation_harness.py --verify-anchors",
                    "python3 guard/contract_agreement.py", "python3 guard/doc_count_drift.py"):
        assert lines.count(command) == 1, command


def test_the_jobs_with_guard_work_have_the_whole_history_and_python_3_12():
    jobs = _require_yaml().safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    for name in ("test", "guards"):
        given = {step["uses"].split("@")[0]: step["with"] for step in jobs[name]["steps"] if "uses" in step}
        assert given == {"actions/checkout": {"fetch-depth": 0, "persist-credentials": False},
                         "actions/setup-python": {"python-version": "3.12"}}, name
        assert any("pip install -r tui/requirements.txt" in step.get("run", "") for step in jobs[name]["steps"]), name
