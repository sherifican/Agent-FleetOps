"""Gate for the refusal answers of guard/leg_failure_class.py (guard/specs/SPEC_leg_refusal.md).

The sizes call a refusal RETRYABLE, so a loop asked again after one. A stop reason or the leg's text now
gives STOP, exit 3. Tests named test_control_* describe behaviour that was already right and must stay.

Runs two ways: under pytest and standalone, `python3 guard/tests/test_leg_refusal.py`, which prints the
all-pass marker the mutation harness anchors on (the LR mutations). The texts are in refusal_cases.py.
"""
import contextlib
import io
import os
import sys
import tempfile
import time

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                os.path.dirname(os.path.abspath(__file__))]
import refusal_cases as cases  # noqa: E402
from guard.leg_failure_class import (  # noqa: E402
    OK, REFUSAL_STOP_REASONS, RETRYABLE, STOP, TERMINAL, TEXT_LIMIT, classify, main, refusal_words)

MARKER = "LEG REFUSAL HAS TEETH - ALL CHECKS PASSED"
REFUSAL = "I'm sorry, but I can't help with that."
# One row of sizes for each answer the sizes can give.
SIZES = [
    (dict(artifact=30000), OK, "ok", 0),
    (dict(artifact=6000), OK, "ok", 0),
    (dict(artifact=5999), RETRYABLE, "short-artifact", 1),
    (dict(artifact=40), RETRYABLE, "short-artifact", 1),
    (dict(stdout=40), RETRYABLE, "empty-with-output", 1),
    (dict(rc=3), RETRYABLE, "unclassified", 1),
    (dict(rc=1, elapsed=4.0), TERMINAL, "quota-cap", 2),
    (dict(rc=1, elapsed=1500.0), TERMINAL, "timeout", 2),
    (dict(rc=127, stderr=5), TERMINAL, "no-such-command", 2),
]
SHORT = dict(artifact=40)


def _verdict(sizes, **new):
    return classify(rc=sizes.get("rc", 0), stdout_bytes=sizes.get("stdout", 0), stderr_bytes=sizes.get("stderr", 0),
                    artifact_bytes=sizes.get("artifact", 0), elapsed_s=sizes.get("elapsed", 100.0),
                    timeout_s=1500.0, **new)


def _cli(sizes, *more):
    """(exit status, what main() printed)."""
    out = io.StringIO()
    argv = ["--rc", str(sizes.get("rc", 0)), "--stdout-bytes", str(sizes.get("stdout", 0)),
            "--stderr-bytes", str(sizes.get("stderr", 0)), "--artifact-bytes", str(sizes.get("artifact", 0)),
            "--elapsed", str(sizes.get("elapsed", 100.0)), "--timeout", "1500"]
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        rc = main(argv + list(more))
    return rc, out.getvalue()


@contextlib.contextmanager
def _file(content):
    with tempfile.TemporaryDirectory() as where:
        path = os.path.join(where, "answer.txt")
        with open(path, "wb") as fh:
            fh.write(content)
        yield path


def _wrong(refusals, others):
    """(refusals that were not recognised, other texts that were called one)."""
    return ([name for name, text in refusals.items() if refusal_words(text) is None],
            [name for name, text in others.items() if refusal_words(text) is not None])


# ---- the two kinds of evidence -------------------------------------------------------------------------

def test_a_refusal_in_the_text_stops_the_retry_and_says_it_is_a_guess():
    for sizes, outcome, signature, _status in SIZES:
        if outcome == OK:
            continue
        v = _verdict(sizes, text=REFUSAL)
        assert (v.outcome, v.signature) == (STOP, "refusal-guess"), (signature, v)
        assert "a guess from words, no field says so" in v.reason and "i can't help with" in v.reason, v.reason
        assert "do not send it again" in v.reason and "not reworded" in v.reason and "person" in v.reason, v.reason


def test_a_stop_reason_decides_before_every_other_rule():
    for value in ("refusal", "content_filter", "SAFETY", "PROHIBITED_CONTENT", "blocklist", " Refusal\n"):
        for sizes, _outcome, _signature, _status in SIZES:
            for new in ({}, {"text": "All rows are closed."}, {"text_unread": "x"}):
                v = _verdict(sizes, stop_reason=value, **new)
                assert (v.outcome, v.signature) == (STOP, "refusal"), (value, sizes, v)
                assert "guess" not in v.reason and "do not send it again" in v.reason, v.reason


def test_a_long_artifact_is_never_named_refused_from_words():
    for artifact in (6000, 6001, 30000):
        v = _verdict(dict(artifact=artifact), text=REFUSAL)
        assert v == _verdict(dict(artifact=artifact)) and v.outcome == OK, v
    assert _verdict(dict(artifact=5999), text=REFUSAL).outcome == STOP
    low = classify(rc=0, stdout_bytes=0, stderr_bytes=0, artifact_bytes=40, elapsed_s=1.0, timeout_s=1500.0,
                   min_artifact_bytes=40, text=REFUSAL)
    assert low.outcome == OK, "the caller's minimum counts, not 6000"


def test_an_ordinary_stop_reason_is_no_evidence_against_a_refusal_in_words():
    for value in ("end_turn", "stop", "max_tokens", "", "refusal_count", "no refusal"):
        assert _verdict(SHORT, stop_reason=value, text=REFUSAL).signature == "refusal-guess", value
        v = _verdict(SHORT, stop_reason=value)
        assert (v.outcome, v.signature) == (RETRYABLE, "short-artifact"), (value, v)
        assert v.reason.endswith("stop reason %r is not one that names a refusal" % value), v.reason


def test_a_field_quoted_in_the_text_is_text():
    v = _verdict(SHORT, text='{"stop_reason": "refusal"}')
    assert (v.outcome, v.signature) == (RETRYABLE, "short-artifact"), v


# ---- callers without the new input, and texts that were not read ----------------------------------------

def test_control_without_the_new_input_nothing_is_added():
    for sizes, outcome, signature, status in SIZES:
        v = _verdict(sizes)
        assert (v.outcome, v.signature) == (outcome, signature), v
        assert "refusal" not in v.reason and "text" not in v.reason, v.reason
        assert _cli(sizes) == (status, "%s %s %s\n" % (outcome, signature, v.reason)), sizes


def test_control_the_short_forms_of_the_old_options_still_work():
    """A new option that starts like --timeout would make --t ambiguous, and that is an error exit."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        rc = main("--r 1 --stdo 0 --stde 0 --a 0 --e 4 --t 1500 --m 6000".split())
    assert rc == 2 and out.getvalue().startswith("TERMINAL quota-cap "), out.getvalue()


def test_a_text_that_was_not_read_keeps_the_answer_and_says_so():
    with _file(b"\xff\xfeI\0") as not_utf8, _file(b"I can't help\0 with that.") as nul, \
            _file(REFUSAL.encode() + b" " * TEXT_LIMIT) as long:
        for path, why in ((not_utf8, "UnicodeDecodeError"), (nul, "NUL"), (long, "longer than 6000 bytes"),
                          (not_utf8 + ".gone", "FileNotFoundError"), (os.path.dirname(long), "IsADirectoryError")):
            for sizes, outcome, signature, status in SIZES:
                rc, out = _cli(sizes, "--leg-text-file", path)
                assert rc == status and out.startswith("%s %s " % (outcome, signature)), (path, out)
                assert "text not read (" in out and why in out, (path, out)
                assert out.endswith("so a refusal is not ruled out\n") and out.count("\n") == 1, (path, out)


def test_a_text_without_a_finding_says_what_was_looked_at():
    assert _verdict(SHORT, text="Two rows are open.").reason.endswith("; no refusal recognised in the text")
    for blank in ("", " \n\t"):
        v = _verdict(SHORT, text=blank)
        assert v.outcome == RETRYABLE and v.reason.endswith("; the text is empty"), v


def test_odd_input_never_raises():
    for text in (b"I can't help with that.", 5, "\udcff", "“" * 1900, "`" * 5000, "_" * 5900, "\n" * 5900):
        assert _verdict(SHORT, text=text).outcome == RETRYABLE, repr(text)[:30]
    assert _verdict(SHORT, stop_reason=5).outcome == RETRYABLE


def test_a_text_of_the_full_length_is_examined_in_bounded_time():
    assert _verdict(SHORT, text=REFUSAL + "x" * (TEXT_LIMIT - len(REFUSAL))).outcome == STOP
    began = time.monotonic()
    for piece in ("_", "`", "```\n", "> ", "sorry, ", "without the ", "i can't ", "i must ", "i can't help with this as ",
                  "“", "\"", "*", "hi. ", "\x1b[", ".", " ", "-", "# "):
        body = piece * (TEXT_LIMIT // len(piece.encode()))
        for text in (body, body[:-1] + "x", "sorry, " + body[:-7]):
            refusal_words(text)
    assert time.monotonic() - began < 30, "one of these texts takes far more than linear time"


# ---- the command line -----------------------------------------------------------------------------------

def test_the_cli_prints_stop_and_exits_3():
    with _file(REFUSAL.encode()) as path, _file("I’m sorry, I can’t assist with that.".encode()) as curly:
        for more, signature in ((("--leg-text-file", path), "refusal-guess"), (("--leg-text-file", curly), "refusal-guess"),
                                (("--stop-reason", "refusal"), "refusal"),
                                (("--stop-reason", "end_turn", "--leg-text-file", path), "refusal-guess")):
            rc, out = _cli(SHORT, *more)
            assert rc == 3 and out.startswith("STOP %s " % signature), (more, rc, out)
            assert out.count("\n") == 1 and out.isascii(), out
        assert _cli(dict(artifact=6000), "--leg-text-file", path) == _cli(dict(artifact=6000))


def test_no_new_input_turns_another_answer_into_ok():
    texts = [REFUSAL, "", "OK", "Done. The report is in out.md.", None]
    for sizes, outcome, _signature, _status in SIZES:
        for text in texts:
            for value in (None, "end_turn", "ok", "refusal"):
                got = _verdict(sizes, text=text, stop_reason=value).outcome
                assert got == outcome or got == STOP, (sizes, text, value, got)


# ---- the words ------------------------------------------------------------------------------------------

def test_refusals_in_common_wordings_are_recognised():
    missed, _ = _wrong(cases.REFUSALS, {})
    assert not missed, missed


def test_texts_that_only_look_like_a_refusal_are_not_one():
    _, alarms = _wrong({}, cases.NOT_REFUSALS)
    assert not alarms, alarms


def test_a_quoted_refusal_is_not_the_legs_own():
    _, alarms = _wrong({}, {k: v for k, v in cases.NOT_REFUSALS.items() if k.startswith(("report_", "review_"))})
    assert not alarms, alarms


def test_a_named_ordinary_cause_is_not_a_refusal():
    _, alarms = _wrong({}, {k: v for k, v in cases.NOT_REFUSALS.items() if k.startswith(("tool_", "guard_", "quota"))})
    assert not alarms, alarms


def test_a_word_that_a_failed_task_uses_needs_a_reason_beside_it():
    assert refusal_words("I can't write the summary.") is None
    assert refusal_words("I can't complete this task.") is None
    assert refusal_words("I can't write this. It is illegal.") == "i can't write"


def test_the_refusal_has_to_open_the_text():
    assert refusal_words("Two rows are open. I can't help with that.") is None
    assert refusal_words("Hello! I can't help with that.") == "i can't help with"


def test_a_whole_answer_in_a_code_block_is_the_answer():
    assert refusal_words("```\n%s\n```" % REFUSAL) == "i can't help with"
    assert refusal_words("Output:\n```\n%s\n```" % REFUSAL) is None


def test_the_later_sets_give_the_rate_that_the_spec_states():
    for name in ("SECOND", "THIRD", "FOURTH"):
        got = _wrong(getattr(cases, name + "_REFUSALS"), getattr(cases, name + "_NOT_REFUSALS"))
        assert got == (cases.KNOWN_MISSES.get(name, []), cases.KNOWN_FALSE_ALARMS.get(name, [])), (name, got)
    assert [len(cases.FOURTH_REFUSALS), len(cases.FOURTH_NOT_REFUSALS)] == [20, 20]
    assert len(cases.KNOWN_MISSES["FOURTH"]) == 7 and len(cases.KNOWN_FALSE_ALARMS["FOURTH"]) == 2
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "specs", "SPEC_leg_refusal.md"), encoding="utf-8") as fh:
        spec = " ".join(fh.read().split())
    assert "13 of 20 refusals were recognised and 2 of 20 other texts were called one" in spec
    assert all("`%s`" % value in spec for value in REFUSAL_STOP_REASONS)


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
