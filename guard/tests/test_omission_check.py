"""Gate for guard/omission_check.py — what a model left out of its output without saying so is found.

Each case writes the approved input and the output to a temporary directory and runs the real command on them. The planted
faults are the ones that were seen in practice: an item that is gone, a field that was emptied, and a declared list that does
not fit what happened. The clean controls are the same items in another order, and a difference that was declared with a reason.
A file that cannot be read is "not measured" (2), never clean.

Runnable two ways: `pytest guard/tests/test_omission_check.py`, and standalone
`python3 guard/tests/test_omission_check.py` — printing the all-pass marker the mutation harness keys on.
"""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, "guard", "omission_check.py")
ALL_PASS = "OMISSION CHECK HAS TEETH - ALL CHECKS PASSED"
SUMMARY = "omission check — %d approved · %d in the output · %d difference(s) · %d declared"

A = {"id": "a", "seq": "MKV", "keep": True}
B = {"id": "b", "seq": "GGT", "keep": False}
C = {"id": "c", "seq": "TTA", "keep": True}


def jl(*items):
    return "".join(json.dumps(x) + "\n" for x in items)


def check(before, after, declared=None, args=("--key", "id")):
    """Write the texts to files and run the command on them; (status, lines, stderr)."""
    with tempfile.TemporaryDirectory() as d:
        paths = []
        for name, text in (("before", before), ("after", after), ("declared", declared)):
            if text is not None:
                paths.append(os.path.join(d, name))
                with open(paths[-1], "wb") as fh:
                    fh.write(text if isinstance(text, bytes) else text.encode())
        p = subprocess.run([sys.executable, SCRIPT, *paths[:2], *args, *(["--declared", paths[2]] if declared is not None else [])],
                           capture_output=True, text=True, timeout=120, env=dict(os.environ, PYTHONINTMAXSTRDIGITS="4300"))
        assert "Traceback" not in p.stderr, p.stderr[-600:]
        return p.returncode, p.stdout.splitlines(), p.stderr


def test_control_the_same_items_in_another_order_are_clean():
    for before, after in ((jl(A, B), jl(B, A)), (json.dumps([A, B], indent=1), jl(A, B)), (jl(A, B), "\n" + json.dumps([B, A]) + "\n"),
                          ("\ufeff" + jl(A), "\n" + jl(dict(reversed(A.items()))) + "\n\n")):
        rc, lines, err = check(before, after)
        count = 1 if before.startswith("\ufeff") else 2
        assert (rc, lines, err) == (0, [SUMMARY % (count, count, 0, 0)], ""), (rc, lines, err)


def test_an_item_that_is_gone_is_found():
    rc, lines, _ = check(jl(A, B, C), jl(A, C))
    assert (rc, lines) == (1, ['MISSING  "b"', SUMMARY % (3, 2, 1, 0)]), lines
    rc, lines, _ = check(jl(A, B), "")
    assert (rc, lines) == (1, ['MISSING  "a"', 'MISSING  "b"', SUMMARY % (2, 0, 2, 0)]), lines


def test_a_field_that_differs_is_found_and_no_value_is_printed():
    for after, line in ((dict(B, seq=""), 'CHANGED  "b": "seq\"'), ({"id": "b", "keep": False}, 'FIELD GONE  "b": "seq\"'),
                        (dict(B, note="new"), 'FIELD NEW  "b": "note\"'), (dict(B, seq=None), 'CHANGED  "b": "seq\"')):
        rc, lines, _ = check(jl(A, B), jl(A, after))
        assert (rc, lines) == (1, [line, SUMMARY % (2, 2, 1, 0)]), (after, lines)
        assert "GGT" not in "".join(lines), lines


def test_an_item_that_nobody_approved_is_found():
    rc, lines, _ = check(jl(A), jl(A, C))
    assert (rc, lines) == (1, ['EXTRA  "c"', SUMMARY % (1, 2, 1, 0)]), lines


def test_an_item_that_stands_twice_hides_no_change():
    rc, lines, _ = check(jl(A, B), jl(A, A, B))
    assert (rc, lines) == (1, ['TWICE  "a"', SUMMARY % (2, 3, 1, 0)]), lines
    for copies in ((A, dict(A, seq="")), (dict(A, seq=""), A)):
        rc, lines, _ = check(jl(A), jl(*copies))
        assert (rc, lines) == (1, ['TWICE  "a"', 'CHANGED  "a": "seq\"', SUMMARY % (1, 2, 2, 0)]), lines
    rc, lines, _ = check(jl(A), jl(A, C, C))
    assert (rc, lines) == (1, ['EXTRA  "c"', 'TWICE  "c"', SUMMARY % (1, 3, 2, 0)]), lines


def test_values_that_only_look_alike_are_a_change():
    for x, y in (("true", "1"), ("0", "false"), ("1", '"1"'), ("1", "1.0"), ("[1]", "[1.0]"), ("null", '""'), ("[1, 2]", "[2, 1]"), ("[true]", "[1]"), ('{"p": 1}', '{"p": true}'),
                 ('{"p": 1}', '{"p": 1, "q": null}'), ("0.1", "0.1000000000000000055"), ("9007199254740993", "9007199254740992"), ("[]", "{}")):
        for one, other in ((x, y), (y, x)):
            rc, lines, _ = check('{"id": 1, "v": %s}\n' % one, '{"id": 1, "v": %s}\n' % other)
            assert (rc, lines) == (1, ['CHANGED  1: "v"', SUMMARY % (1, 1, 1, 0)]), (one, other, lines)
    for x, y in (('{"p": 1, "q": 2}', '{"q": 2, "p": 1}'), ("1.50", "1.5"), ('"\\u00e9"', '"é"')):
        rc, lines, _ = check('{"id": 1, "v": %s}\n' % x, '{"id": 1, "v": %s}\n' % y)
        assert (rc, lines) == (0, [SUMMARY % (1, 1, 0, 0)]), (x, y, lines)


def test_the_number_1_and_the_text_1_are_two_items():
    rc, lines, _ = check(jl({"id": 1}, {"id": "1"}), jl({"id": 1}))
    assert (rc, lines) == (1, ['MISSING  "1"', SUMMARY % (2, 1, 1, 0)]), lines


def test_a_declared_difference_with_a_reason_is_shown_and_is_no_finding():
    said = jl({"key": "b", "reason": "asked for"}, {"key": "a", "field": "seq", "reason": "cut to 2 letters"}, {"key": "c", "reason": "added by hand"})
    rc, lines, _ = check(jl(A, B), jl(dict(A, seq="MK"), C), said)
    assert rc == 0 and lines == ['DECLARED  CHANGED  "a": "seq\" — cut to 2 letters', 'DECLARED  MISSING  "b" — asked for',
                                 'DECLARED  EXTRA  "c" — added by hand', SUMMARY % (2, 2, 0, 3)], lines
    rc, lines, _ = check(jl(A, B), jl(dict(A, keep=None)), jl({"key": "b", "reason": "asked for"}))
    assert (rc, lines) == (1, ['CHANGED  "a": "keep\"', 'DECLARED  MISSING  "b" — asked for', SUMMARY % (2, 1, 1, 1)]), lines


def test_a_declaration_covers_only_what_it_names():
    for said, line in (({"key": "b", "reason": "x"}, 'CHANGED  "b": "seq\"'), ({"key": "b", "field": "keep", "reason": "x"}, 'CHANGED  "b": "seq\"'),
                       ({"key": "a", "field": "seq", "reason": "x"}, 'CHANGED  "b": "seq\"')):
        rc, lines, _ = check(jl(A, B), jl(A, dict(B, seq="")), jl(said))
        assert rc == 1 and line in lines, (said, lines)
    rc, lines, _ = check(jl(A, B), jl(A), jl({"key": "b", "field": "seq", "reason": "x"}))      # a field was named, the item is gone
    assert rc == 1 and 'MISSING  "b"' in lines, lines
    rc, lines, _ = check(jl(A), jl(A, A), jl({"key": "a", "reason": "x"}))                       # twice is never declared away
    assert rc == 1 and 'TWICE  "a"' in lines, lines


def test_a_declared_difference_that_is_not_there_is_a_finding():
    rc, lines, _ = check(jl(A, B), jl(A, B), jl({"key": "b", "reason": "left out"}, {"key": "a", "field": "seq", "reason": "cut"}))
    assert (rc, lines) == (1, ['NOT SO  declared, but there is no such difference: "b"',
                               'NOT SO  declared, but there is no such difference: "a": "seq"', SUMMARY % (2, 2, 2, 0)]), lines


def test_a_declaration_that_cannot_be_used_is_not_measured():
    for said in ({"key": "b"}, {"key": "b", "reason": ""}, {"key": "b", "reason": " \n"}, {"key": "b", "reason": 1}, {"reason": "x"},
                 {"key": ["b"], "reason": "x"}, {"key": "b", "feild": "seq", "reason": "x"}, {"key": "b", "field": 1, "reason": "x"}, ["b"]):
        rc, lines, _ = check(jl(A, B), jl(A), jl(said))
        assert rc == 2 and len(lines) == 1 and lines[0].startswith("NOT MEASURED  "), (said, lines)
    rc, lines, _ = check(jl(A, B), jl(A), jl({"key": "b", "reason": "x"}, {"key": "b", "reason": "y"}))       # which of the two holds?
    assert rc == 2 and "twice" in lines[0], lines
    rc, lines, _ = check(jl(A, B), jl(A), "")                    # CONTROL: an empty list declares nothing
    assert rc == 1 and 'MISSING  "b"' in lines, lines


def test_a_file_that_cannot_be_read_is_not_measured():
    bad = {"text": "no json\n", "cut off": jl(A) + '{"id": "b", "se', "no object": '"a"\n', "a list of lists": "[[1]]", "no key": '{"seq": "x"}\n',
           "the key is a list": '{"id": ["a"]}\n', "the key is true": '{"id": true}\n', "the key is a fraction": '{"id": 1.5}\n',
           "the key is null": '{"id": null}\n', "a name twice in one object": '{"id": "a", "seq": "MKV", "seq": "", "keep": true}\n',
           "no JSON number": '{"id": "a", "v": NaN}\n', "too deep": '{"id": "a", "v": ' + "[" * 100000 + "]" * 100000 + "}\n",
           "too large a number": '{"id": "a", "v": 1E+99999999999999999999}\n',
           "too many digits": '{"id": "a", "v": ' + "9" * 5000 + "}\n", "not UTF-8": b'{"id": "a", "v": "\xff"}\n', "text after the list": "[]\nx",
           "a list that is cut off": '[{"id": "a"}'}
    for name, text in bad.items():
        for before, after in ((text, jl(A)), (jl(A), text)):
            rc, lines, _ = check(before, after)
            assert rc == 2 and len(lines) == 1 and lines[0].startswith("NOT MEASURED  ") and "0xff" not in lines[0], (name, rc, lines[:3])
    with tempfile.TemporaryDirectory() as d:
        there = os.path.join(d, "there")
        with open(there, "w", encoding="utf-8") as fh:
            fh.write(jl(A))
        for pair in ((there, os.path.join(d, "no")), (os.path.join(d, "no"), there), (d, there), (there, d)):
            p = subprocess.run([sys.executable, SCRIPT, *pair, "--key", "id"], capture_output=True, text=True, timeout=60)
            assert p.returncode == 2 and p.stdout.startswith("NOT MEASURED  ") and not p.stderr, p


def test_nothing_to_compare_with_is_not_measured():
    for before in ("", "\n", "[]"):
        rc, lines, _ = check(before, jl(A))
        assert rc == 2 and len(lines) == 1 and "no item" in lines[0], (before, lines)
    rc, lines, _ = check(jl(A, A), jl(A))                    # which of the two was approved?
    assert rc == 2 and len(lines) == 1 and "twice" in lines[0] and '"a"' in lines[0], lines


def test_a_file_compared_with_itself_proves_nothing():
    with tempfile.TemporaryDirectory() as d:
        one, other = os.path.join(d, "one"), os.path.join(d, "other")
        with open(one, "w", encoding="utf-8") as fh:
            fh.write(jl(A))
        os.symlink(one, other)
        for pair in ((one, one), (one, other)):
            p = subprocess.run([sys.executable, SCRIPT, *pair, "--key", "id"], capture_output=True, text=True, timeout=60)
            assert p.returncode == 2 and p.stdout.startswith("NOT MEASURED  ") and "same file" in p.stdout, p


def test_the_fields_of_the_answer_can_be_left_aside():
    """The task was to fill in one field: that one may differ, every other one may not."""
    rc, lines, _ = check(jl(A, B), jl(dict(A, label="x"), dict(B, label="y")), args=("--key", "id", "--new", "label"))
    assert (rc, lines) == (0, [SUMMARY % (2, 2, 0, 0)]), lines
    rc, lines, _ = check(jl(A, B), jl(dict(A, label="x"), dict(B, seq="")), args=("--key", "id", "--new", "label"))
    assert (rc, lines) == (1, ['NOT FILLED  "b": "label\"', 'CHANGED  "b": "seq\"', SUMMARY % (2, 2, 2, 0)]), lines
    rc, lines, _ = check(jl(dict(A, label="old")), jl(dict(A, label="new")), args=("--key", "id", "--new", "label"))
    assert (rc, lines) == (0, [SUMMARY % (1, 1, 0, 0)]), lines


def test_a_field_to_be_filled_in_that_came_back_empty_is_found():
    for value in (None, "", "  \n", [], {}):
        rc, lines, _ = check(jl(A), jl(dict(A, label=value)), args=("--key", "id", "--new", "label"))
        assert (rc, lines) == (1, ['NOT FILLED  "a": "label\"', SUMMARY % (1, 1, 1, 0)]), (value, lines)
        rc, lines, _ = check(jl(A), jl(dict(A, label=value)), jl({"key": "a", "field": "label", "reason": "no label fits"}),
                             args=("--key", "id", "--new", "label"))
        assert rc == 0 and lines[0] == 'DECLARED  NOT FILLED  "a": "label\" — no label fits', (value, lines)
    for value in (0, False, "0", [None], 0.0):                    # an answer
        rc, lines, _ = check(jl(A), jl(dict(A, label=value)), args=("--key", "id", "--new", "label"))
        assert (rc, lines) == (0, [SUMMARY % (1, 1, 0, 0)]), (value, lines)


def test_a_handover_that_changes_a_status_or_loses_a_source_is_found():
    """The use at a handover, as the spec shows it: the text may be worded anew, the status and the source may not change."""
    ask = {"id": "q3", "text": "Does the copy run at night?", "status": "open question", "source": "log of May 4"}
    fact = {"id": "f1", "text": "The disk is full.", "status": "measured", "source": "df, May 4"}
    how = ("--key", "id", "--new", "text")
    rc, lines, _ = check(jl(ask, fact), jl(dict(ask, text="Open: night copy?"), fact), args=how)             # CONTROL
    assert (rc, lines) == (0, [SUMMARY % (2, 2, 0, 0)]), lines
    decided = dict(ask, text="The copy runs at night.", status="decision")
    rc, lines, _ = check(jl(ask, fact), jl(decided, fact), args=how)
    assert (rc, lines) == (1, ['CHANGED  "q3": "status"', SUMMARY % (2, 2, 1, 0)]), lines
    rc, lines, _ = check(jl(ask, fact), jl(decided, fact), jl({"key": "q3", "field": "status", "reason": "the owner, May 5"}), how)
    assert (rc, lines) == (0, ['DECLARED  CHANGED  "q3": "status" — the owner, May 5', SUMMARY % (2, 2, 0, 1)]), lines
    unsourced = {name: ask[name] for name in ask if name != "source"}
    rc, lines, _ = check(jl(ask, fact), jl(unsourced), args=how)
    assert (rc, lines) == (1, ['FIELD GONE  "q3": "source"', 'MISSING  "f1"', SUMMARY % (2, 1, 2, 0)]), lines
    rc, lines, _ = check(jl(ask, fact), jl(unsourced, fact), args=how)                                       # only the source is gone
    assert (rc, lines) == (1, ['FIELD GONE  "q3": "source"', SUMMARY % (2, 2, 1, 0)]), lines
    rc, lines, _ = check(jl(ask, fact), jl(dict(unsourced, status="decision"), fact), args=how)              # both on one item
    assert (rc, sorted(lines)) == (1, ['CHANGED  "q3": "status"', 'FIELD GONE  "q3": "source"', SUMMARY % (2, 2, 2, 0)]), lines
    note = jl({"key": "q3", "field": "status", "reason": "the owner, May 5"})
    rc, lines, _ = check(jl(ask, fact), jl(dict(unsourced, status="decision"), fact), note, how)             # the status is declared, the source is not
    assert (rc, sorted(lines)) == (1, ['DECLARED  CHANGED  "q3": "status" — the owner, May 5', 'FIELD GONE  "q3": "source"',
                                       SUMMARY % (2, 2, 1, 1)]), lines
    rc, lines, _ = check(jl(ask, fact), jl(dict(ask, status="deferred"), fact), note, how)                   # named limit: any new status is covered
    assert (rc, lines) == (0, ['DECLARED  CHANGED  "q3": "status" — the owner, May 5', SUMMARY % (2, 2, 0, 1)]), lines
    rc, lines, _ = check(jl(ask, fact), jl(dict(ask, source=""), fact), args=how)                            # the source is emptied
    assert (rc, lines) == (1, ['CHANGED  "q3": "source"', SUMMARY % (2, 2, 1, 0)]), lines
    rc, lines, _ = check(jl(ask, fact), jl(dict(ask, source="df, May 4"), fact), args=how)                   # another source in its place
    assert (rc, lines) == (1, ['CHANGED  "q3": "source"', SUMMARY % (2, 2, 1, 0)]), lines
    # The named limits: a field that neither file has, a text that says more than its status, and one source behind two items.
    bare = {"id": "q3", "text": "Does the copy run at night?"}
    for empty in (bare, dict(bare, status="", source="")):
        rc, lines, _ = check(jl(empty), jl(dict(empty, text="The copy runs at night.")), args=how)
        assert (rc, lines) == (0, [SUMMARY % (1, 1, 0, 0)]), (empty, lines)
    rc, lines, _ = check(jl(ask, fact), jl(dict(ask, text="The copy runs at night."), fact), args=how)
    assert (rc, lines) == (0, [SUMMARY % (2, 2, 0, 0)]), lines
    twin = dict(fact, source=ask["source"])
    rc, lines, _ = check(jl(ask, twin), jl(ask, twin), args=how)
    assert (rc, lines) == (0, [SUMMARY % (2, 2, 0, 0)]), lines


def test_an_added_item_needs_the_field_to_be_filled_in_too():
    for last, line in ((C, 'NOT FILLED  "c": "label"'), (dict(C, label=" "), 'NOT FILLED  "c": "label"'), (dict(C, label="z"), None)):
        rc, lines, _ = check(jl(A), jl(dict(A, label="x"), last), jl({"key": "c", "reason": "added by hand"}), args=("--key", "id", "--new", "label"))
        assert (rc, lines) == (1 if line else 0, ['DECLARED  EXTRA  "c" — added by hand'] + ([line] if line else [])
                               + [SUMMARY % (1, 2, 1 if line else 0, 1)]), (last, lines)


def test_two_names_of_fields_never_look_the_same():
    names = ("##[x", "##\\x5bx", "a\nb", "a\\nb", "seq — cut", "seq", "")
    seen = {check(jl({"id": "k", name: 0}), jl({"id": "k", name: 1}))[1][0] for name in names}
    assert len(seen) == len(names), seen


def test_outside_text_starts_no_line_of_its_own():
    rc, lines, _ = check(jl({"id": "x\n::error::y ##[error]z"}, {"id": "k", "f\n::error::g": 1}), jl({"id": "k"}),
                         jl({"key": "k", "field": "f\n::error::g", "reason": "r\n::error::s ##[error]t"}))
    assert rc == 1 and len(lines) == 3 and "##[" not in "".join(lines) and not any(x.startswith("::") for x in lines), lines
    rc, lines, _ = check('{"id": "\\ud800"}\n', jl(A))                                                    # half a character
    assert rc == 1 and len(lines) == 3, lines


def test_wrong_use_is_status_2():
    for args in ((), ("a",), ("a", "b"), ("a", "b", "--key"), ("a", "b", "c", "--key", "id"), ("a", "b", "--key", "id", "--new", "id")):
        p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60)
        assert p.returncode == 2 and p.stdout == "" and "error: " in p.stderr, (args, p)


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except Exception as exc:                          # an error in one check is that check's failure
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, str(exc) or type(exc).__name__))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(ALL_PASS)
