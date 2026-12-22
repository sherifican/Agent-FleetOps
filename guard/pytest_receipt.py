#!/usr/bin/env python3
# purpose: check, after a pytest run that exited 0, that the run finished and that a test passed.
"""Read the report of a pytest run and say whether a test passed.

pytest exits 0 when every test was skipped, and the process exits 0 when something ends it with
status 0 before the tests are done. Neither run measured anything. `--junitxml=<file>` makes pytest
write its counts at the end of the session, so a run that was cut off leaves no file:

    python3 -m pytest guard/tests/ -q --junitxml=<file> && python3 guard/pytest_receipt.py <file>

passed = tests - failures - errors - skipped, from the `testsuite` elements. pytest counts an
expected failure as skipped.

  0  at least one test passed, and none failed or ended with an error
  2  UNMEASURED: the file is missing, unreadable or not such a report, no test passed, or the report
     holds a failure or an error, which contradicts the exit 0 this is called after

There is no exit 1. Failed tests are pytest's own exit status, so call this only after its exit 0.

WHAT IT DOES NOT SEE: a session that was ended early but in order, for example by
`pytest.exit(..., returncode=0)`. pytest still writes the report then, with the tests that ran.

GUARD-CLASS: guard — a pytest run with exit 0 in which no test passed must not count as ok
"""
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

COUNTS = ("tests", "failures", "errors", "skipped")


def read_counts(path):
    """Sum the counts of every testsuite. Raises ValueError when the file is not such a report."""
    root = ET.parse(path).getroot()
    suites = {"testsuite": [root], "testsuites": root.findall("testsuite")}.get(root.tag)
    if not suites:
        raise ValueError("no testsuite element")
    totals = dict.fromkeys(COUNTS, 0)
    for suite in suites:
        for name in COUNTS:
            value = suite.get(name)
            if value is None or not re.fullmatch("[0-9]{1,18}", value):
                raise ValueError("%s=%r is not a count" % (name, value))
            totals[name] += int(value)
    return totals


def check(path):
    """Return (exit status, one line for the reader)."""
    try:
        totals = read_counts(path)
    except Exception as exc:  # whatever is wrong with the file, the run has no receipt
        return 2, "UNMEASURED, no usable report: %s %s" % (type(exc).__name__, ascii(str(exc)))
    passed = totals["tests"] - totals["failures"] - totals["errors"] - totals["skipped"]
    line = "passed=%d " % passed + " ".join("%s=%d" % item for item in totals.items())
    if totals["failures"] or totals["errors"]:
        return 2, "UNMEASURED, pytest exited 0 but its report holds failed tests: " + line
    return (0, line) if passed > 0 else (2, "UNMEASURED, no test passed: " + line)


def _selftest():
    failures = []

    def case(name, want, text):
        path = os.path.join(td, "report.xml")
        if text is not None:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        ok = check(path)[0] == want
        print(f"   {'ok  ' if ok else 'FAIL'}  {name}")
        if not ok:
            failures.append(name)

    def suite(tests, failed, errors, skipped):
        return ('<testsuite tests="%s" failures="%s" errors="%s" skipped="%s"/>'
                % (tests, failed, errors, skipped))

    with tempfile.TemporaryDirectory() as td:
        case("a missing file is unmeasured", 2, None)
        case("one passed test is enough", 0, "<testsuites>%s</testsuites>" % suite(3, 0, 0, 2))
        case("a testsuite as the root is read too", 0, suite(1, 0, 0, 0))
        case("every suite is counted", 0,
             "<testsuites>%s%s</testsuites>" % (suite(1, 0, 0, 1), suite(1, 0, 0, 0)))
        case("all skipped is unmeasured", 2, "<testsuites>%s</testsuites>" % suite(3, 0, 0, 3))
        case("a failure beside a passed test is unmeasured", 2, suite(2, 1, 0, 0))
        case("an error beside a passed test is unmeasured", 2, suite(2, 0, 1, 0))
        case("no test at all is unmeasured", 2, suite(0, 0, 0, 0))
        case("an empty file is unmeasured", 2, "")
        case("a cut-off file is unmeasured", 2, "<testsuites>" + suite(3, 0, 0, 0))
        case("another document is unmeasured", 2, '<report tests="3"/>')
        case("no testsuite is unmeasured", 2, "<testsuites/>")
        case("a missing number is unmeasured", 2, '<testsuite tests="3" failures="0" errors="0"/>')
        case("a negative number is unmeasured", 2, suite(1, 0, 0, -1))
        case("a number that is not whole is unmeasured", 2, suite("1.5", 0, 0, 0))

    if failures:
        print(f"SELFTEST FAILED ({len(failures)}): " + ", ".join(failures))
        return 1
    print("pytest_receipt selftest: a report with a passed test and no failure is ok; no report, a "
          "damaged one, one without a passed test and one with a failure are UNMEASURED")
    return 0


def main(argv):
    if argv == ["--selftest"]:
        return _selftest()
    if len(argv) != 1:
        print("usage: guard/pytest_receipt.py <junitxml file> | --selftest", file=sys.stderr)
        return 2
    code, line = check(argv[0])
    print("pytest receipt: " + line)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
