#!/usr/bin/env python3
# purpose: check, after a pytest run that exited 0, that the run finished and that a test passed.
"""Read the report of a pytest run and say whether a test passed.

pytest exits 0 when every test was skipped, and the process exits 0 when something ends it with
status 0 before the tests are done. Neither run measured anything. `--junitxml=<file>` makes pytest
write its counts at the end of the session, so a run that was cut off leaves no file:

    python3 -m pytest guard/tests/ -q --junitxml=<file> && python3 guard/pytest_receipt.py <file>

passed = tests - failures - errors - skipped, from the `testsuite` elements. pytest counts an
expected failure as skipped. The records of the single tests (`testcase`) must agree: one without a
failure, an error or a skip, and none with a failure or an error. Their number is not compared:
pytest adds every passed subtest to `tests` and writes no record for it.

  0  at least one test passed, and none failed or ended with an error
  2  UNMEASURED: the file is missing, unreadable or not such a report, no test passed, or the report
     holds a failure or an error, which contradicts the exit 0 this is called after

Failed tests are pytest's own exit status, so call this only after its exit 0. Any status but 0 and 2
means that this script could not do its work, for example could not print; read it as 2.
`--selftest` is separate: it exits 1 when one of its cases fails.

WHAT IT DOES NOT SEE: a session that was ended early but in order, for example by
`pytest.exit(..., returncode=0)`. pytest still writes the report then, with the tests that ran.
Tests that were left out of the run, for example with `--deselect`, `-k` or `-m`, leave no trace in the report either. With
`--tests <number>` the script asks for the records of at least that many tests; without it, nobody has said how many there are.

GUARD-CLASS: guard — a pytest run with exit 0 in which no test passed must not count as ok
"""
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

COUNTS = ("tests", "failures", "errors", "skipped")


def read_report(path):
    """The summed counts of every testsuite, the tags in each testcase, and the tags in each testcase
    that stands directly in a testsuite, where pytest writes them.

    Raises ValueError when the file is not such a report.
    """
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
        if int(suite.get("skipped")) > int(suite.get("tests")):
            raise ValueError("a testsuite with more skipped tests than tests")
    cases = [{child.tag for child in case} for suite in suites for case in suite.iter("testcase")]
    records = [{child.tag for child in case} for suite in suites for case in suite.findall("testcase")]
    return totals, cases, records


def check(path, wanted=0):
    """Return (exit status, one line for the reader)."""
    try:
        totals, cases, records = read_report(path)
    except Exception as exc:  # whatever is wrong with the file, the run has no receipt
        return 2, "UNMEASURED, no usable report: %s %s" % (type(exc).__name__, ascii(str(exc)))
    passed = totals["tests"] - totals["failures"] - totals["errors"] - totals["skipped"]
    line = "passed=%d " % passed + " ".join("%s=%d" % item for item in totals.items())
    if totals["failures"] or totals["errors"] or any(tags & {"failure", "error"} for tags in cases):
        return 2, "UNMEASURED, pytest exited 0 but its report holds failed tests: " + line
    if passed <= 0 or all("skipped" in tags for tags in (records if wanted else cases)):
        return 2, "UNMEASURED, no test passed: " + line
    if len(records) < wanted:
        return 2, "UNMEASURED, the report holds %d of at least %d expected tests: " % (len(records), wanted) + line
    return 0, line


def _selftest():
    failures = []

    def case(name, want, text, wanted=0):
        path = os.path.join(td, "report.xml")
        if text is not None:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        ok = check(path, wanted)[0] == want
        print(f"   {'ok  ' if ok else 'FAIL'}  {name}")
        if not ok:
            failures.append(name)

    def suite(tests, failed, errors, skipped, cases="<testcase/>"):
        return ('<testsuite tests="%s" failures="%s" errors="%s" skipped="%s">%s</testsuite>'
                % (tests, failed, errors, skipped, cases))

    with tempfile.TemporaryDirectory() as td:
        case("a missing file is unmeasured", 2, None)
        case("one passed test is enough", 0, "<testsuites>%s</testsuites>" % suite(3, 0, 0, 2))
        case("a testsuite as the root is read too", 0, suite(1, 0, 0, 0))
        case("every suite is counted", 0,
             "<testsuites>%s%s</testsuites>" % (suite(1, 0, 0, 1), suite(1, 0, 0, 0)))
        case("all skipped is unmeasured", 2, "<testsuites>%s</testsuites>" % suite(3, 0, 0, 3))
        case("a failure beside a passed test is unmeasured", 2, suite(2, 1, 0, 0))
        case("an error beside a passed test is unmeasured", 2, suite(2, 0, 1, 0))
        case("counts without a record of a test are unmeasured", 2, suite(3, 0, 0, 0, ""))
        case("a record of a failure is unmeasured whatever the counts", 2,
             suite(2, 0, 0, 0, "<testcase/><testcase><failure/></testcase>"))
        case("impossible counts are not made up for by another suite", 2,
             "<testsuites>%s%s</testsuites>" % (suite(5, 0, 0, 0), suite(1, 0, 0, 3)))
        case("no test at all is unmeasured", 2, suite(0, 0, 0, 0))
        case("an empty file is unmeasured", 2, "")
        case("a cut-off file is unmeasured", 2, "<testsuites>" + suite(3, 0, 0, 0))
        case("another document is unmeasured", 2, '<report tests="3"/>')
        case("no testsuite is unmeasured", 2, "<testsuites/>")
        case("a missing number is unmeasured", 2, '<testsuite tests="3" failures="0" errors="0"/>')
        case("a negative number is unmeasured", 2, suite(1, 0, 0, -1))
        case("a number that is not whole is unmeasured", 2, suite("1.5", 0, 0, 0))
        case("one record of two expected tests is unmeasured", 2, suite(1, 0, 0, 0), wanted=2)
        case("one record of one expected test is accepted", 0, suite(1, 0, 0, 0), wanted=1)

    if failures:
        print(f"SELFTEST FAILED ({len(failures)}): " + ", ".join(failures))
        return 1
    print("pytest_receipt selftest: a report with a passed test and no failure is ok; no report, a "
          "damaged one, one without a passed test and one with a failure are UNMEASURED")
    return 0


def main(argv):
    if argv == ["--selftest"]:
        return _selftest()
    counted = len(argv) == 3 and argv[1] == "--tests" and re.fullmatch("[0-9]{1,18}", argv[2]) and int(argv[2]) > 0
    if len(argv) != 1 and not counted or argv[0] in ("--tests", "--selftest"):
        print("usage: guard/pytest_receipt.py <junitxml file> [--tests <number>] | --selftest", file=sys.stderr)
        return 2
    code, line = check(argv[0], int(argv[2]) if counted else 0)
    print("pytest receipt: " + re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", line))      # an error text can quote the report
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
