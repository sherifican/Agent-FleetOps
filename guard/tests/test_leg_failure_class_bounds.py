"""Gate for guard/leg_failure_class.py: its bounds, the words it prints, and what it says when it breaks.

The older gate tests each rule well inside its range, and reads the first word of the printed line for
TERMINAL only. Here each bound is tested at the bound, one step to either side, and at the next number a
float can hold. An exception inside the classifier used to print a traceback and no word on the standard
output, while its exit status 1 read as RETRYABLE.

Runs two ways: under pytest and standalone, `python3 guard/tests/test_leg_failure_class_bounds.py`, which
prints the all-pass marker the mutation harness anchors on (LF1 to LF6).

Tests named test_control_* describe behaviour that was already right and must stay.
"""
import contextlib
import io
import math
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import leg_failure_class as lfc  # noqa: E402
from guard.leg_failure_class import OK, RETRYABLE, TERMINAL, classify, main  # noqa: E402

MARKER = "LEG FAILURE CLASS HAS TEETH - ALL CHECKS PASSED"
MODULE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "leg_failure_class.py")


def _args(rc=0, stdout=0, stderr=0, artifact=0, elapsed=100.0, timeout=1500.0):
    return ["--rc", str(rc), "--stdout-bytes", str(stdout), "--stderr-bytes", str(stderr),
            "--artifact-bytes", str(artifact), "--elapsed", repr(elapsed), "--timeout", repr(timeout)]


def _cli(argv):
    """(exit status, what main() printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        rc = main(argv)
    return rc, out.getvalue()


def _check(cases):
    """Each case is (CLI values, outcome, signature, exit status); classify() and the CLI must agree."""
    for values, outcome, signature, status in cases:
        rc, out = _cli(_args(**values))
        assert out.startswith("%s %s " % (outcome, signature)) and out.count("\n") == 1, (values, out)
        assert rc == status, (values, rc, out)
        verdict = classify(rc=values.get("rc", 0), stdout_bytes=values.get("stdout", 0),
                           stderr_bytes=values.get("stderr", 0), artifact_bytes=values.get("artifact", 0),
                           elapsed_s=values.get("elapsed", 100.0), timeout_s=values.get("timeout", 1500.0))
        assert (verdict.outcome, verdict.signature) == (outcome, signature), (values, verdict)


def test_control_each_outcome_is_the_first_word_printed():
    _check([(dict(artifact=30000), OK, "ok", 0),
            (dict(artifact=1200), RETRYABLE, "short-artifact", 1),
            (dict(stdout=5), RETRYABLE, "empty-with-output", 1),
            (dict(stderr=5), RETRYABLE, "empty-with-output", 1),
            (dict(rc=3), RETRYABLE, "unclassified", 1),
            (dict(rc=1, elapsed=4.0), TERMINAL, "quota-cap", 2),
            (dict(rc=1, elapsed=1500.0), TERMINAL, "timeout", 2),
            (dict(rc=127, stderr=5), TERMINAL, "no-such-command", 2)])


def test_control_the_minimum_artifact_is_6000_bytes_and_belongs_to_ok():
    _check([(dict(artifact=0), RETRYABLE, "unclassified", 1),
            (dict(artifact=1), RETRYABLE, "short-artifact", 1),
            (dict(artifact=5999), RETRYABLE, "short-artifact", 1),
            (dict(artifact=6000), OK, "ok", 0),
            (dict(artifact=6001), OK, "ok", 0)])


def test_control_only_status_127_means_no_such_command():
    _check([(dict(rc=126, stderr=5), RETRYABLE, "empty-with-output", 1),
            (dict(rc=127, stderr=5), TERMINAL, "no-such-command", 2),
            (dict(rc=128, stderr=5), RETRYABLE, "empty-with-output", 1)])


def test_control_a_given_minimum_replaces_6000_with_the_same_bound():
    for artifact, word, status in ((99, RETRYABLE, 1), (100, OK, 0), (101, OK, 0)):
        rc, out = _cli(_args(artifact=artifact) + ["--min-artifact-bytes", "100"])
        assert rc == status and out.startswith(word + " "), (artifact, rc, out)


def test_control_the_quota_cap_window_ends_before_60_seconds():
    _check([(dict(rc=1, elapsed=59.0), TERMINAL, "quota-cap", 2),
            (dict(rc=1, elapsed=math.nextafter(60.0, 0.0)), TERMINAL, "quota-cap", 2),
            (dict(rc=1, elapsed=60.0), RETRYABLE, "unclassified", 1),
            (dict(rc=1, elapsed=math.nextafter(60.0, 61.0)), RETRYABLE, "unclassified", 1),
            (dict(rc=1, elapsed=61.0), RETRYABLE, "unclassified", 1),
            (dict(rc=0, elapsed=59.0), RETRYABLE, "unclassified", 1),
            (dict(rc=1, elapsed=59.0, stdout=1), RETRYABLE, "empty-with-output", 1),
            (dict(rc=1, elapsed=59.0, stderr=1), RETRYABLE, "empty-with-output", 1)])


def test_control_a_timeout_begins_at_95_percent_of_the_window():
    assert 1500.0 * 0.95 == 1425.0, "the bound under test is exact in a float"
    _check([(dict(rc=1, elapsed=1424.0), RETRYABLE, "unclassified", 1),
            (dict(rc=1, elapsed=math.nextafter(1425.0, 0.0)), RETRYABLE, "unclassified", 1),
            (dict(rc=1, elapsed=1425.0), TERMINAL, "timeout", 2),
            (dict(rc=1, elapsed=math.nextafter(1425.0, 1500.0)), TERMINAL, "timeout", 2),
            (dict(rc=1, elapsed=1426.0), TERMINAL, "timeout", 2),
            (dict(rc=1, elapsed=1499.0), TERMINAL, "timeout", 2),
            (dict(rc=1, elapsed=1500.0), TERMINAL, "timeout", 2),
            (dict(rc=1, elapsed=1501.0), TERMINAL, "timeout", 2)])


def test_control_the_timeout_bound_moves_with_the_window():
    for timeout, bound in ((600.0, 570.0), (100.0, 95.0)):
        assert timeout * 0.95 == bound, "the bound under test is exact in a float"
        _check([(dict(rc=1, timeout=timeout, elapsed=bound - 1), RETRYABLE, "unclassified", 1),
                (dict(rc=1, timeout=timeout, elapsed=math.nextafter(bound, 0.0)), RETRYABLE, "unclassified", 1),
                (dict(rc=1, timeout=timeout, elapsed=bound), TERMINAL, "timeout", 2),
                (dict(rc=1, timeout=timeout, elapsed=math.nextafter(bound, timeout)), TERMINAL, "timeout", 2),
                (dict(rc=1, timeout=timeout, elapsed=bound + 1), TERMINAL, "timeout", 2)])
    # A quick silent failure stays the quota-cap signature, whatever the window: rule 2 comes first.
    _check([(dict(rc=1, timeout=20.0, elapsed=19.5), TERMINAL, "quota-cap", 2),
            (dict(rc=0, timeout=20.0, elapsed=19.5), TERMINAL, "timeout", 2)])


def _with_a_broken_classifier(exc):
    def broken(**_values):
        raise exc
    real, lfc.classify = lfc.classify, broken
    try:
        return _cli(_args(artifact=30000))
    finally:
        lfc.classify = real


def test_an_exception_prints_its_own_word_on_one_line_and_exits_1():
    for exc, shown in ((TypeError("bad\nTERMINAL quota-cap"), "TypeError 'bad\\nTERMINAL quota-cap'"),
                       (RuntimeError("tür"), "RuntimeError 't\\xfcr'"), (KeyError("x"), "KeyError")):
        try:
            rc, out = _with_a_broken_classifier(exc)
        except Exception as escaped:
            raise AssertionError("%r left main(), so the standard output has no word for it" % escaped)
        assert out.startswith("CRASHED " + shown), out
        assert out.count("\n") == 1 and out.isascii(), out
        assert rc == 1, "the documented status of a broken classifier"
    assert "CRASHED" not in (OK, RETRYABLE, TERMINAL)


def test_an_output_that_cannot_encode_the_reason_still_gets_the_verdict():
    """The quota-cap reason holds an em dash. With an ASCII output the CLI ended with exit status 1, first by a
    traceback and then by its CRASHED line. 1 reads as RETRYABLE, and this failure is TERMINAL."""
    p = subprocess.run([sys.executable, MODULE] + _args(rc=1, elapsed=4.0), capture_output=True, text=True,
                       env=dict(os.environ, PYTHONIOENCODING="ascii"), timeout=60)
    assert p.stdout.startswith("TERMINAL quota-cap ") and "\\u2014" in p.stdout, (p.stdout, p.stderr[-300:])
    assert p.returncode == 2 and not p.stderr, (p.returncode, p.stderr)


def test_control_unusable_arguments_are_no_crash():
    rc, out = _cli(["--rc", "not-a-number"])
    assert (rc, out) == (1, "Error: invalid arguments\n")


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except AssertionError as exc:
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, exc))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(MARKER)
