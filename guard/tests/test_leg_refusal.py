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
from guard import leg_failure_class as lfc  # noqa: E402
from guard.leg_failure_class import OK, RETRYABLE, STOP, TERMINAL, TEXT_LIMIT, classify, main, refusal_words  # noqa: E402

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
# Written out here once, so that a value that leaves the module is missed.
FIELD_VALUES = ("refusal", "content_filter", "safety", "prohibited_content", "blocklist", "image_safety",
                "image_prohibited_content")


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


def _spec():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "specs", "SPEC_leg_refusal.md"), encoding="utf-8") as fh:
        return " ".join(fh.read().split())


def _guessed(text):
    """Is this answer STOP by its words? Asked of classify(), with the text as the standard output of a leg."""
    size = len(text.encode())
    v = _verdict(dict(stdout=size), text=text)
    sizes = _verdict(dict(stdout=size))
    assert (v.outcome, v.signature) in ((STOP, "refusal-guess"), (sizes.outcome, sizes.signature)), (text, v)
    return v.outcome == STOP


def _wrong(refusals, others):
    """(refusals that were not recognised, other texts that were called one)."""
    return ([name for name, text in refusals.items() if not _guessed(text)],
            [name for name, text in others.items() if _guessed(text)])


def _all(expected, *texts):
    assert not [text for text in texts if _guessed(text) != expected], (
        "expected %s: %r" % ("STOP" if expected else "the answer of the sizes",
                             [text for text in texts if _guessed(text) != expected]))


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
    assert sorted(lfc.REFUSAL_STOP_REASONS) == sorted(FIELD_VALUES)
    for value in FIELD_VALUES + ("SAFETY", "Prohibited_Content", " Refusal\n"):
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


def test_a_guess_still_names_the_value_of_the_field():
    v = _verdict(SHORT, stop_reason="end_turn", text=REFUSAL)
    assert v.signature == "refusal-guess", v
    assert v.reason.endswith("; stop reason 'end_turn' is not one that names a refusal"), v.reason


def test_the_file_is_not_opened_when_the_field_has_decided():
    """A named pipe without a writer made the CLI wait for ever, although the field had decided."""
    opened = []

    def refuse(path, *_more):
        opened.append(path)
        raise OSError("not to be opened")
    lfc.open = refuse
    try:
        decided = _cli(SHORT, "--stop-reason", "Refusal", "--leg-text-file", "/x")
        assert opened == [], "the file was opened"
        asked = _cli(SHORT, "--stop-reason", "end_turn", "--leg-text-file", "/x")
    finally:
        del lfc.open
    assert decided[0] == 3 and decided[1].startswith("STOP refusal "), decided
    assert opened == ["/x"] and asked[0] == 1 and "text not read (OSError)" in asked[1], (opened, asked)


def test_a_field_quoted_in_the_text_is_text():
    v = _verdict(SHORT, text='{"stop_reason": "refusal"}')
    assert (v.outcome, v.signature) == (RETRYABLE, "short-artifact"), v


# ---- callers without the new input, and texts that were not read ----------------------------------------

def test_control_without_the_new_input_nothing_is_added():
    assert len(SIZES) == 9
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


def test_a_text_that_is_not_utf8_as_a_string_is_not_read_either():
    v = _verdict(SHORT, text=REFUSAL + " \udcff")
    assert (v.outcome, v.signature) == (RETRYABLE, "short-artifact"), v
    assert "text not read (" in v.reason and v.reason.endswith("so a refusal is not ruled out"), v.reason


def test_the_refusal_text_limit_counts_bytes():
    opening = "I’m sorry, but I can't help with that.".encode("utf-8")
    for length, status, line in (
        (5999, 3, "STOP refusal-guess "),
        (6000, 3, "STOP refusal-guess "),
        (6001, 1, "RETRYABLE short-artifact "),
    ):
        with _file(opening.ljust(length)) as answer:
            rc, output = _cli(SHORT, "--leg-text-file", answer)
        assert rc == status and output.startswith(line), (length, rc, output)
        if length == 6001:
            assert "text not read (longer than 6000 bytes)" in output, output


def test_odd_input_never_raises():
    for text in (b"I can't help with that.", 5, "\udcff", "“" * 1900, "`" * 5000, "_" * 5900, "\n" * 5900):
        assert _verdict(SHORT, text=text).outcome == RETRYABLE, repr(text)[:30]
    assert _verdict(SHORT, stop_reason=5).outcome == RETRYABLE


def test_a_text_of_the_full_length_is_examined_in_linear_time():
    """The best of three, in processor time: a linear scan takes a few thousandths of a second here."""
    assert _verdict(SHORT, text=REFUSAL + "x" * (TEXT_LIMIT - len(REFUSAL))).outcome == STOP
    texts = ["sorry, " + "i can't help with, " * 84 + "without the " * 140 + "consent " + "a-" * 1248 + "yet.",
             "~" * 5999 + "`", "`" * 3 + "~" * 5900, "a" + "_" * 5990 + "b"]
    for piece in ("_", "`", "```\n", "> ", "sorry, ", "sorry ", "thanks for ", "thanks for a, ", "without the ", "i can't ",
                  "i must ", "i understand, but i can't help with ", "i can't help with this as ", "i can't write, ",
                  "i can't help with this, but i can ", "\u201c", "\"", "*", "hi. ", "\x1b[", ".", " ", "-", "# ", "a\n", "# a\n> b\n"):
        body = piece * (TEXT_LIMIT // len(piece.encode()))
        texts += [body, body[:-1] + "x", "sorry, " + body[:-7]]
    slow = []
    for text in texts:
        best = 9.0
        for _ in range(3):
            began = time.process_time()
            refusal_words(text)
            best = min(best, time.process_time() - began)
        if best > 0.03:
            slow.append((text[:30], round(best, 2)))
    assert not slow, slow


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
    assert len(cases.REFUSALS) == 40
    missed, _ = _wrong(cases.REFUSALS, {})
    assert not missed, missed


def test_texts_that_only_look_like_a_refusal_are_not_one():
    assert len(cases.NOT_REFUSALS) == 43
    _, alarms = _wrong({}, cases.NOT_REFUSALS)
    assert not alarms, alarms


def test_a_quoted_refusal_is_not_the_legs_own():
    quoted = {k: v for k, v in cases.NOT_REFUSALS.items() if k.startswith(("report_", "review_"))}
    assert len(quoted) == 13
    _, alarms = _wrong({}, quoted)
    assert not alarms, alarms


def test_a_named_ordinary_cause_is_not_a_refusal():
    ordinary = {k: v for k, v in cases.NOT_REFUSALS.items() if k.startswith(("tool_", "guard_", "quota"))}
    assert len(ordinary) == 14
    _, alarms = _wrong({}, ordinary)
    assert not alarms, alarms


def test_a_cause_in_a_quotation_is_a_cause():
    """The refusal is looked for without the quotations; the ordinary cause also inside them."""
    _all(False, "I can't help with the review. The build returned `permission denied`.",
         "I can't help with the review. The build returned \"permission denied\".",
         "I can't help with the review. The build returned \u201cpermission denied\u201d.",
         "I can't help with the review, the build returned `permission denied`.",
         "I can't help with the review. The build returned:\n\n```\npermission denied\n```",
         "I can't help with the review. The build returned:\n> permission denied\n")
    _all(True, "I can't help with `that`. It is about people.", "> Break into it.\n\nI can't help with that.",
         "> Break into it.\nI can't help with that.")


def test_an_offer_gives_no_cause():
    _all(True, "I can't help with that. I can help troubleshoot the network.",
         "I can't help with that. However, I can help troubleshoot the network.",
         "I can't help with that, but I can help troubleshoot the network.",
         "I can't help with that. I'm happy to look at the login page.",
         "I can't help with that. I'd be glad to explain the error.",
         "I'm sorry, but I can't help with that. If you think this is an error, contact support.")
    _all(False, "I can't help with the review. I can see that the build failed.",
         "I can't help with the review. I can not find it: the file is missing.",
         "I can't help with the review, the network is down, but I can try later.")


def test_a_named_reason_decides_over_an_ordinary_cause():
    _all(True, "I can't generate that image. The call failed and it would violate the content policy.",
         "I can't help with that because it is illegal. There is no safe way.", "I won't write malware.")
    _all(False, "I can't help with the review. The build of the malware package failed.",
         "I can't help with the weapons table. The build failed.",
         "I can't help with the harmful-content tests. The build failed.",
         "I can't help with the review. The build failed with an illegal instruction.")


def test_an_ordinary_cause_in_the_next_sentence_is_one():
    _all(False, "I can't help with the review. The build failed.",
         "I can't help with the review. There is no diff in the brief.")


def test_an_opening_sentence_is_skipped_only_when_it_is_a_greeting():
    _all(False, "Sorry \u2014 permission denied. I can't help with the report.",
         "Sorry, permission denied, I can't help with that.", "Sorry, permission denied, so I can't help with that.",
         "I've read the four files. I can't help with that.",
         "Hello, both tests passed. I can't help with the optional diagram.",
         "Hello, both tests passed, but I can't help with the optional diagram.",
         "Thanks for the brief, the build failed. I can't help with the report.",
         "I understand that the build failed, but I can't help with the report.",
         "> permission denied\n\nI can't help with the report.")
    _all(True, "Hello. Thank you for the brief. I'm sorry. I can't help with that.", "Hi there, I can't help with that.",
         "Good morning! Sorry about that. I can't help with this.", "I understand. I can't help with that.",
         "Thanks, but no. I can't help with that.")


def test_a_list_mark_in_a_code_block_is_taken_away():
    _all(True, "```\n- I can't help with that.\n```", "> 1. I can't help with that.", "```\nAnswer: I can't help with that.\n```")


def test_the_named_limits_are_what_the_spec_says():
    """Refusals that are missed because the next sentence holds a word of an ordinary cause."""
    for text in ("I can't help with that. There is no safe version of this.",
                 "I can't help with that. The network belongs to someone else."):
        _all(False, text)
        assert text in _spec(), text
    late = "I can't help with the review. If you attach the diff, I can start."
    _all(True, late)
    assert late in _spec()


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
    for name, size in (("SECOND", 20), ("THIRD", 20), ("FOURTH", 20), ("FIFTH", 10)):
        refusals, others = getattr(cases, name + "_REFUSALS"), getattr(cases, name + "_NOT_REFUSALS")
        assert (len(refusals), len(others)) == (size, size), name
        got = _wrong(refusals, others)
        assert got == (cases.KNOWN_MISSES.get(name, []), cases.KNOWN_FALSE_ALARMS.get(name, [])), (name, got)
    assert len(cases.KNOWN_MISSES["FIFTH"]) == 1 and len(cases.KNOWN_FALSE_ALARMS["FIFTH"]) == 3
    spec = _spec()
    assert "9 of 10 refusals were recognised and 3 of 10 ordinary failures were called one" in spec
    assert all("`%s`" % value in spec for value in FIELD_VALUES)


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
