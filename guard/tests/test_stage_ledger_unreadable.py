"""A ledger record that cannot be read is named with its line number and is never clean.

The checker used to drop such records in three places without printing anything, so a run with an
unreadable record could exit 0. Tests marked CONTROL also passed before that was fixed.

The same for a stage nobody declared, a repeated key, a ledger that cannot be opened, and a ledger that
changes while it is checked: none of them may end in a clean answer about counts nobody checked.
"""
import builtins
import io
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from guard.stage_ledger import Ledger, _show, check_file, main  # noqa: E402


@pytest.fixture(autouse=True)
def known_digit_limit():
    """The integer digit limit can be changed from outside, and several tests below depend on it."""
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    yield
    sys.set_int_max_str_digits(before)


def rec(stage, i=5, o=5, **over):
    row = {"stage": stage, "items_in": i, "items_out": o, "dropped": {}, "run_id": "r1", "seq": 0}
    row.update(over)
    return row


def without(row, key):
    return {k: v for k, v in row.items() if k != key}


def write(tmp_path, *rows):
    """Write rows as JSON lines; a bytes row is written exactly as given."""
    p = tmp_path / "ledger.jsonl"
    p.write_bytes(b"".join((r if isinstance(r, bytes) else json.dumps(r).encode()) + b"\n" for r in rows))
    return str(p)


def run(path, stages, capsys):
    rc = main([path, "--run-id", "r1", "--stages", stages])
    return rc, capsys.readouterr().out


# --- a record of this run that cannot be read ----------------------------------------------------------

def test_dropped_as_a_list_leaves_a_declared_stage_unmeasured(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", dropped=[])), "a", capsys)
    assert rc == 2
    assert "ledger line 1" in out and "'dropped'" in out
    assert "UNMEASURED: a" in out and "never recorded" not in out, "it was recorded; it could not be read"


def test_a_bad_record_does_not_hide_the_stage_that_never_ran(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", dropped=[])), "a,b", capsys)
    assert rc == 2
    assert "UNMEASURED: b — declared but never recorded" in out


@pytest.mark.parametrize("dropped", [[], None, "x", 0])
def test_dropped_that_is_not_an_object_is_not_clean_for_an_undeclared_stage(tmp_path, capsys, dropped):
    rc, out = run(write(tmp_path, rec("a"), rec("extra", dropped=dropped)), "a", capsys)
    assert rc == 1
    assert "ledger line 2" in out and "'dropped'" in out


def test_a_missing_field_is_named_with_its_line_beside_good_records(tmp_path, capsys):
    path = write(tmp_path, rec("a"), without(rec("b"), "items_out"), rec("c"))
    rc, out = run(path, "a,b,c", capsys)
    assert rc == 2
    assert "ledger line 2" in out and "'items_out'" in out
    assert "UNMEASURED: b" in out


@pytest.mark.parametrize("field", ["stage", "items_in", "items_out", "dropped", "run_id"])
def test_every_missing_field_is_reported_when_all_declared_stages_are_good(tmp_path, capsys, field):
    rc, out = run(write(tmp_path, rec("a"), without(rec("extra"), field)), "a", capsys)
    assert rc == 1
    assert "ledger line 2" in out and f"'{field}'" in out


@pytest.mark.parametrize("over", [{"stage": ["b"]}, {"stage": None}, {"run_id": None}, {"run_id": ["r1"]}])
def test_a_stage_or_run_id_that_is_not_a_string_is_reported(tmp_path, capsys, over):
    rc, out = run(write(tmp_path, rec("a"), {**rec("extra"), **over}), "a", capsys)
    assert rc == 1
    assert "ledger line 2" in out and f"'{next(iter(over))}'" in out


def test_unreadable_lines_are_reported_when_no_record_of_the_run_is_readable(tmp_path, capsys):
    rc, out = run(write(tmp_path, b"{not json"), "a", capsys)
    assert rc == 2
    assert "ledger line 1" in out and "UNMEASURED: a" in out


@pytest.mark.parametrize("line", [b'{"stage": "\xff"}', b'{"x": ' + b"9" * 5000 + b"}", b"[" * 200000],
                         ids=["not-utf8", "huge-integer", "too-deep"])
def test_a_line_the_decoder_refuses_does_not_stop_the_check(tmp_path, line):
    path = write(tmp_path, rec("a"), line, rec("b", 5, 1))
    violations, unmeasured = check_file(path, "r1", ["a", "b"])
    assert any("ledger line 2" in v for v in violations)
    assert any("4 items unexplained" in v for v in violations), "must keep going past the bad line"
    assert unmeasured == []


def test_a_complete_record_with_an_undecodable_byte_is_not_read(tmp_path, capsys):
    """CONTROL."""
    line = json.dumps(rec("a", dropped={"late?": 0})).encode().replace(b"?", b"\xff")
    rc, out = run(write(tmp_path, line), "a", capsys)
    assert rc == 2 and "ledger line 1: unparseable JSON" in out


def test_read_returns_the_readable_records_and_names_the_rest(tmp_path):
    path = write(tmp_path, rec("a"), without(rec("b"), "items_out"), b"{not json", b"[]", rec("c"))
    records, errors, unread_stages = Ledger(path, "r1", ["a", "b", "c"]).read()
    assert [r.stage for r in records] == ["a", "c"]
    assert [e.split(":")[0] for e in errors] == ["ledger line 2", "ledger line 3", "ledger line 4"]
    assert unread_stages == {"b"}


# --- a readable record whose count is not an integer ---------------------------------------------------

@pytest.mark.parametrize("over", [{"items_in": "5"}, {"items_out": None}, {"dropped": {"late": "1"}}])
def test_a_count_of_the_wrong_type_is_a_violation_not_a_crash(tmp_path, over):
    path = write(tmp_path, rec("a", **over), rec("b", 5, 1))
    violations, unmeasured = check_file(path, "r1", ["a", "b"])
    assert any(v.startswith("Invalid") and v.endswith("in stage a") for v in violations)
    assert any("4 items unexplained" in v for v in violations), "the next stage must still be checked"
    assert unmeasured == []


def test_true_is_not_a_count(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", True, 1)), "a", capsys)
    assert rc == 1 and "Invalid items_in count: True" in out


# --- line ends and blank lines -------------------------------------------------------------------------

@pytest.mark.parametrize("end", [b"\r", b"\r\n"])
def test_every_line_end_python_reads_as_one_separates_records(tmp_path, capsys, end):
    p = tmp_path / "ledger.jsonl"
    p.write_bytes(end.join([json.dumps(rec("a")).encode(), b"{not json", json.dumps(rec("b", 5, 1)).encode(), b""]))
    rc, out = run(str(p), "a,b", capsys)
    assert rc == 1
    assert "ledger line 2" in out and "4 items unexplained" in out


@pytest.mark.parametrize("blank", ["\u00a0", "\u2003 \t", "\x1f"])
def test_a_line_of_unicode_spaces_is_blank(tmp_path, capsys, blank):
    assert run(write(tmp_path, rec("a"), blank.encode()), "a", capsys) == (0, "a: 5 in, 5 out\n")


# --- every finding at once -----------------------------------------------------------------------------

def test_an_unreadable_line_an_unmeasured_stage_and_a_closure_failure_are_all_printed(tmp_path, capsys):
    rc, out = run(write(tmp_path, without(rec("a"), "items_out"), rec("b", 5, 1)), "a,b,c", capsys)
    assert rc == 2
    assert "ledger line 1: unreadable record - missing 'items_out'" in out
    assert "UNMEASURED: a — declared, but its record could not be read" in out
    assert "UNMEASURED: c — declared but never recorded" in out
    assert "b: 5 in, 1 out + 0 dropped = 1 accounted — 4 items unexplained" in out


def test_a_line_of_another_run_that_does_not_parse_is_reported(tmp_path, capsys):
    """The run a line belongs to is known only once the line has been parsed."""
    other = json.dumps(rec("b", run_id="r0", seq=0)).replace('"seq": 0', '"seq": ' + "9" * 5000).encode()
    rc, out = run(write(tmp_path, rec("a"), other), "a", capsys)
    assert rc == 1 and "ledger line 2: unparseable JSON" in out


# --- values shown in a message -------------------------------------------------------------------------

def nested(depth):
    value = 0
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize("value, start", [
    ("5", "'5'"), (5, "5"), (True, "True"), (None, "None"), (1.0, "1.0"), ({"a": [1]}, "{'a': [1]}"),
    ("\ud800\n\u00fc", "'\\ud800\\n\\xfc'"), ("x" * 100000, "'xxx"), ([0] * 100000, "[0, 0"),
    (10 ** 5000, "<int"), (nested(200000), "<list"),
], ids=["str", "int", "bool", "null", "float", "dict", "escapes", "long-str", "long-list", "huge-int", "deep"])
def test_a_shown_value_is_typed_bounded_ascii(value, start):
    shown = _show(value)
    assert shown.startswith(start)
    assert len(shown) <= 200 and shown.isascii() and shown.isprintable()


def test_a_count_that_cannot_be_formatted_keeps_the_other_findings(tmp_path, monkeypatch):
    path = write(tmp_path, rec("a", 5, 1), rec("extra", dropped={"late": 0}), without(rec("b"), "items_out"))
    real = json.loads

    def loads(text, *args, **kwargs):
        data = real(text, *args, **kwargs)
        if data["stage"] == "extra":
            data["dropped"]["late"] = nested(200000)  # parses at some depths that cannot be formatted
        return data

    monkeypatch.setattr(json, "loads", loads)
    violations, unmeasured = check_file(path, "r1", ["a", "b"])
    joined = "\n".join(violations)
    assert "4 items unexplained" in joined and "ledger line 3" in joined
    assert "Invalid dropped count for 'late'" in joined
    assert len(unmeasured) == 1


def test_a_sum_too_long_to_print_is_still_a_closure_failure(tmp_path):
    path = write(tmp_path, rec("a", 1, int("9" * 4300), dropped={"late": 1}), rec("b", 5, 1))
    violations, _ = check_file(path, "r1", ["a", "b"])
    shown = f"= <int of {(10 ** 4300).bit_length()} bits, cannot be shown> accounted — "
    assert any(v.startswith("a: 1 in") and shown in v and v.endswith("items unexplained") for v in violations)
    assert any("4 items unexplained" in v for v in violations)


def test_numbers_that_cannot_be_added_do_not_stop_the_check(tmp_path):
    path = write(tmp_path, rec("a", 5, 1.5, dropped={"late": 10 ** 400}), rec("b", 5, 1))
    violations, _ = check_file(path, "r1", ["a", "b"])
    assert any("Invalid items_out count: 1.5" in v for v in violations)
    assert any("4 items unexplained" in v for v in violations)


def test_a_difference_that_cannot_be_computed_is_still_a_closure_failure(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", 10 ** 400, 1.0)), "a", capsys)
    assert rc == 1
    assert " in, 1.0 out + 0 dropped = 1.0 accounted — (too large to compute) items unexplained" in out
    assert "Invalid items_out count: 1.0 in stage a" in out


@pytest.mark.parametrize("encoding", ["ascii:strict", "utf-8:strict"])
@pytest.mark.parametrize("over, finding", [
    ({"dropped": {"\ud800": False}}, b"Invalid dropped count for '\\ud800': False in stage a"),
    ({"stage": "\ud800", "items_out": -1}, b"Invalid items_out count: -1 in stage \\ud800"),
    ({"stage": "\u00fc", "items_out": 1}, b"\\xfc: 5 in, 1 out + 0 dropped = 1 accounted"),
], ids=["reason", "undeclared-stage", "declared-stage"])
def test_every_finding_reaches_a_strict_stdout(tmp_path, encoding, over, finding):
    path = write(tmp_path, {**rec("a"), **over}, without(rec("b"), "items_out"))
    import guard.stage_ledger as sl
    p = subprocess.run([sys.executable, sl.__file__, path, "--run-id", "r1", "--stages", "a,b,\u00fc"],
                       capture_output=True, env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": encoding})
    assert p.returncode == 2 and p.stderr == b""
    assert b"UNMEASURED: b" in p.stdout and b"ledger line 2" in p.stdout
    assert finding in p.stdout


def test_an_escape_cut_by_the_length_bound_does_not_stop_printing(tmp_path):
    """This encoding would read an escape in the message back as a character, and fail on half of one."""
    name = "a" * 97 + "\u0100" + "b" * 100
    path = write(tmp_path, rec(name, 5, 1), rec("b", 5, 3))
    import guard.stage_ledger as sl
    p = subprocess.run([sys.executable, sl.__file__, path, "--run-id", "r1", "--stages", name + ",b"], capture_output=True,
                       env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "raw_unicode_escape:strict"})
    assert (p.returncode, p.stderr) == (1, b"")
    assert b"4 items unexplained" in p.stdout and b"2 items unexplained" in p.stdout and b"Chain break: aaa" in p.stdout


def test_a_clean_run_with_a_surrogate_in_a_stage_name_prints_it_escaped(tmp_path):
    path = write(tmp_path, rec("a"), rec("\ud800"))
    import guard.stage_ledger as sl
    p = subprocess.run([sys.executable, sl.__file__, path, "--run-id", "r1", "--stages", "a"],
                       capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8:strict"})
    assert (p.returncode, p.stderr) == (0, b"")
    assert p.stdout.splitlines() == [b"a: 5 in, 5 out", b"\\ud800: 5 in, 5 out"]


# --- closure and chain arithmetic on counts that are not integers --------------------------------------

def test_a_float_count_keeps_the_closure_message(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", 5, 1.0)), "a", capsys)
    assert rc == 1
    assert "4.0 items unexplained" in out and "Invalid items_out count: 1.0" in out


def test_a_string_count_is_shown_as_a_string_and_not_as_a_chain_break(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", 5, "5"), rec("b")), "a,b", capsys)
    assert rc == 1
    assert "Invalid items_out count: '5' in stage a" in out
    assert "Chain break" not in out


def test_a_boolean_takes_no_part_in_closure_or_chain(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", 5, True), rec("b")), "a,b", capsys)
    assert (rc, out) == (1, "Invalid items_out count: True in stage a\n")


def test_a_float_still_takes_part_in_the_chain(tmp_path, capsys):
    """CONTROL."""
    _, out = run(write(tmp_path, rec("a", 5, 5.0), rec("b", 4, 4)), "a,b", capsys)
    assert "Chain break: a output (5.0) does not match b input (4)" in out


# --- the empty-run line --------------------------------------------------------------------------------

@pytest.mark.parametrize("zero", [False, 0.0])
def test_only_integers_make_an_empty_run(tmp_path, capsys, zero):
    rc, out = run(write(tmp_path, rec("a", zero, zero)), "a", capsys)
    assert rc == 1
    assert f"Invalid items_in count: {zero}" in out
    assert "EMPTY RUN" not in out and "0 in / 0 out" not in out


def test_an_empty_run_is_not_claimed_when_closure_failed(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("a", 0, 0, dropped={"x": 5})), "a", capsys)
    assert rc == 1
    assert out.count("-5 items unexplained") == 1 and "EMPTY RUN" not in out


NO_EVIDENCE = "{}: 0 in / 0 out — this stage contributed no evidence."


def test_a_run_of_zeros_is_never_clean(tmp_path, capsys):
    """The undeclared record does not close, so this is not an empty run, but nothing was processed."""
    path = write(tmp_path, rec("a", 0, 0, dropped={"x": 0}), rec("extra", 0, 0, dropped={"x": 5}))
    rc, out = run(path, "a", capsys)
    assert rc == 1
    assert NO_EVIDENCE.format("a") in out and "EMPTY RUN" not in out
    assert "extra: 0 in, 0 out + 5 dropped = 5 accounted — -5 items unexplained" in out


def test_a_run_of_zeros_is_not_clean_when_no_stage_is_declared(tmp_path):
    path = write(tmp_path, rec("extra", 0, 0, dropped={"x": 5}))
    expected = "extra: 0 in, 0 out + 5 dropped = 5 accounted — -5 items unexplained"
    assert check_file(path, "r1", []) == ([expected], [])


@pytest.mark.parametrize("dropped, invalid", [
    ({"p": 5, "n": -5}, "Invalid dropped count for 'n': -5 in stage a"),
    ({"p": 0.0}, "Invalid dropped count for 'p': 0.0 in stage a"),
])
def test_an_empty_run_is_not_claimed_when_a_dropped_count_is_not_zero(tmp_path, capsys, dropped, invalid):
    rc, out = run(write(tmp_path, rec("a", 0, 0, dropped=dropped), rec("b", 0, 0)), "a,b", capsys)
    assert rc == 1
    assert invalid in out and "EMPTY RUN" not in out
    assert NO_EVIDENCE.format("a") in out and NO_EVIDENCE.format("b") in out


def test_control_drop_reasons_that_are_all_zero_are_an_empty_run(tmp_path, capsys):
    """CONTROL."""
    rc, out = run(write(tmp_path, rec("a", 0, 0, dropped={"x": 0})), "a", capsys)
    assert rc == 1 and "EMPTY RUN: all 1 recorded stage(s)" in out


def test_control_a_zero_stage_with_a_drop_reason_is_not_named_in_a_mixed_run(tmp_path, capsys):
    """CONTROL: the spec names a zero stage on its own only when its drop map is empty."""
    path = write(tmp_path, rec("a", 5, 0, dropped={"late": 5}), rec("b", 0, 0, dropped={"late": 0}))
    assert run(path, "a,b", capsys) == (0, "a: 5 in, 0 out\nb: 0 in, 0 out\n")


def test_control_an_empty_run_is_reported(tmp_path, capsys):
    """CONTROL: integers 0 in, 0 out, nothing dropped."""
    rc, out = run(write(tmp_path, rec("a", 0, 0), rec("b", 0, 0)), "a,b", capsys)
    assert rc == 1 and "EMPTY RUN: all 2 recorded stage(s)" in out


# --- a stage that is not declared ----------------------------------------------------------------------

LOST_12 = "zz: 25 in, 13 out + 0 dropped = 13 accounted — 12 items unexplained"


def test_an_undeclared_stage_that_lost_items_is_a_violation(tmp_path, capsys):
    assert run(write(tmp_path, rec("a"), rec("zz", 25, 13)), "a", capsys) == (1, LOST_12 + "\n")


def test_an_undeclared_loss_is_reported_when_no_stage_is_declared(tmp_path):
    assert check_file(write(tmp_path, rec("a"), rec("zz", 25, 13)), "r1", []) == ([LOST_12], [])


def test_an_undeclared_loss_is_printed_beside_an_unmeasured_stage(tmp_path, capsys):
    rc, out = run(write(tmp_path, rec("zz", 25, 13)), "a", capsys)
    assert (rc, out) == (2, "UNMEASURED: a — declared but never recorded\n" + LOST_12 + "\n")


def test_an_undeclared_loss_is_reported_when_a_later_undeclared_stage_closes(tmp_path, capsys):
    path = write(tmp_path, rec("a"), rec("zz", 25, 13), rec("yy"))
    assert run(path, "a", capsys) == (1, LOST_12 + "\n")


def test_control_a_declared_loss_is_reported_once(tmp_path, capsys):
    """CONTROL."""
    assert run(write(tmp_path, rec("a"), rec("zz", 25, 13)), "zz", capsys) == (1, LOST_12 + "\n")


def test_control_an_undeclared_stage_that_closes_is_no_finding(tmp_path, capsys):
    """CONTROL: being undeclared is not a finding, and an undeclared stage has no place in the chain."""
    path = write(tmp_path, rec("a"), rec("zz", 25, 13, dropped={"late": 12}))
    assert run(path, "a", capsys) == (0, "a: 5 in, 5 out\nzz: 25 in, 13 out\n")


# --- several records for one stage ---------------------------------------------------------------------

@pytest.mark.parametrize("stages", ["a", "b", "a,a"], ids=["declared", "undeclared", "declared-twice"])
@pytest.mark.parametrize("outs", [(3, 10), (10, 3), (3, 3), (10, 3, 10), (10, 10, 3), (3, 4, 5)], ids=str)
def test_every_record_that_does_not_close_is_reported_once(tmp_path, stages, outs):
    violations, _ = check_file(write(tmp_path, *[rec("a", 10, o) for o in outs]), "r1", stages.split(","))
    lost = [v for v in violations if v.endswith("items unexplained")]
    assert sorted(lost) == sorted(f"a: 10 in, {o} out + 0 dropped = {o} accounted — {10 - o} items unexplained"
                                  for o in outs if o != 10)
    assert [v for v in violations if v.startswith("Duplicate")] == [
        "Duplicate record for (run_id, stage) = (r1, a): "
        f"first: 10 in, {outs[0]} out; second: 10 in, {outs[1]} out"]


# --- a repeated key ------------------------------------------------------------------------------------

def repeat(row, old, new):
    """The row as JSON with one piece of its text replaced, because a dict cannot hold a key twice."""
    text = json.dumps(row)
    assert text.count(old) == 1
    return text.replace(old, new).encode()


@pytest.mark.parametrize("old, new, key", [
    ('"items_out": 5', '"items_out": 3, "items_out": 5', "'items_out'"),
    ('"items_out": 5', '"items_out": 5, "items_out": 5', "'items_out'"),
    ('"items_out": 5', '"items\\u005fout": 3, "items_out": 5', "'items_out'"),
    ('"late": 0', '"late": 2, "late": 0', "'late'"),
    ('"seq": 0', '"seq": 0, "x": [{"y": {"z": 1, "z": 2}}]', "'z'"),
    ('"stage": "a"', '"stage": "a", "stage": "other"', "'stage'"),
    ('"run_id": "r1"', '"run_id": "r1", "run_id": "r0"', "'run_id'"),
    ('"late": 0', '"late": 2, "late": 0, "late": 0, "\\u00fc": 0, "\\u00fc": 0', "'late', '\\xfc'"),
], ids=["count", "same-value", "escaped", "dropped", "deeper", "stage", "run-id", "two-keys"])
def test_a_repeated_key_makes_the_record_unreadable(tmp_path, capsys, old, new, key):
    path = write(tmp_path, rec("b"), repeat(rec("a", dropped={"late": 0}), old, new))
    assert run(path, "b,a", capsys) == (2, (
        "UNMEASURED: a — declared, but its record could not be read\n"
        f"ledger line 2: unreadable record - repeated key {key}\n"))


def test_a_repeated_key_and_a_missing_field_are_both_named(tmp_path, capsys):
    line = repeat(without(rec("extra"), "dropped"), '"items_out": 5', '"items_out": 3, "items_out": 5')
    rc, out = run(write(tmp_path, rec("a"), line), "a", capsys)
    assert (rc, out) == (1, "ledger line 2: unreadable record - repeated key 'items_out'; missing 'dropped'\n")


def test_control_a_record_of_another_run_with_a_repeated_key_is_ignored(tmp_path, capsys):
    """CONTROL: every run_id in the line names another run, the repeated one too."""
    path = write(tmp_path, rec("a"), repeat(rec("b", run_id="r0"), '"items_out": 5', '"items_out": 3, "items_out": 5'),
                 repeat(rec("b", run_id="r0"), '"run_id": "r0"', '"run_id": "r2", "run_id": "r0"'))
    assert run(path, "a", capsys) == (0, "a: 5 in, 5 out\n")


def test_control_the_same_key_in_different_objects_is_not_repeated(tmp_path, capsys):
    """CONTROL."""
    path = write(tmp_path, rec("a", 5, 4, dropped={"stage": 1}, x=[{"run_id": "r0"}, {"run_id": "r0"}]), rec("a2"))
    assert run(path, "a", capsys) == (0, "a: 5 in, 4 out\na2: 5 in, 5 out\n")


# --- a ledger that cannot be read ----------------------------------------------------------------------

@pytest.mark.parametrize("name, reason", [
    (".", "Is a directory"), ("ledgr.jsonl", "No such file"), ("no/ledger.jsonl", "No such file"),
    ("ledger.jsonl/x", "Not a directory"), ("locked.jsonl", "Permission denied"), ("nul\0", "null byte"),
])
def test_a_ledger_that_cannot_be_opened_is_unmeasured(tmp_path, capsys, name, reason):
    path = write(tmp_path, rec("a"))
    if name == "locked.jsonl":
        if os.geteuid() == 0:
            pytest.skip("root can read a file without permissions")
        os.rename(path, tmp_path / name)
        os.chmod(tmp_path / name, 0)
    before = sorted(os.listdir(tmp_path))
    rc, out = run(f"{tmp_path}/{name}", "a", capsys)
    assert rc == 2
    assert out.startswith("UNMEASURED: the ledger cannot be read - ") and reason in out and out.count("\n") == 1
    assert sorted(os.listdir(tmp_path)) == before, "checking must not create a file"


def test_a_missing_ledger_is_not_clean_when_no_stage_is_declared(tmp_path):
    violations, unmeasured = check_file(str(tmp_path / "none"), "r1", [])
    assert violations == [] and len(unmeasured) == 1 and "cannot be read" in unmeasured[0]


def test_checking_through_a_dangling_link_does_not_create_its_target(tmp_path, capsys):
    os.symlink(tmp_path / "target", tmp_path / "link")
    assert run(str(tmp_path / "link"), "a", capsys)[0] == 2
    assert not (tmp_path / "target").exists()


def test_control_a_ledger_without_records_yet_can_be_read_and_then_written(tmp_path):
    """CONTROL: only record() creates the file."""
    path = tmp_path / "new.jsonl"
    ledger = Ledger(str(path), "r1", ["a"])
    assert not path.exists()
    assert ledger.records() == [] and not path.exists()
    assert ledger.read() == ([], [], set()) and not path.exists()
    assert ledger.check()[1] and not path.exists()
    ledger.record("a", 5, 5)
    assert path.exists()
    assert ledger.check() == ([], []) and [r.stage for r in ledger.records()] == ["a"]


class FailsAfter:
    """An open file whose reading fails after some lines."""

    def __init__(self, f, lines, error):
        self.f, self.lines, self.error = f, lines, error

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()

    def __iter__(self):
        for _ in range(self.lines):
            yield next(self.f)
        raise self.error


@pytest.mark.parametrize("error", [FileNotFoundError(2, "gone"), OSError(5, "I/O error")], ids=["gone", "io"])
@pytest.mark.parametrize("rows, violations", [
    ([b"{not json", rec("a", 5, 1), rec("zz", 25, 13)],
     ["ledger line 1: unparseable JSON", "a: 5 in, 1 out + 0 dropped = 1 accounted — 4 items unexplained", LOST_12]),
    ([without(rec("b"), "items_out")], ["ledger line 1: unreadable record - missing 'items_out'"]),
    ([rec("a", 0, 0)], ["a: 0 in / 0 out — this stage contributed no evidence."]),
    ([rec("a")], []),
    ([], []),
], ids=["losses", "unreadable", "zero", "clean", "nothing"])
def test_a_read_that_fails_keeps_the_findings_of_the_lines_before(tmp_path, capsys, monkeypatch, rows, violations, error):
    """b is in the part that was not read, so nothing is said about it, and the run is not called empty."""
    import guard.stage_ledger as sl
    path = write(tmp_path, *rows, rec("b"))
    monkeypatch.setattr(sl, "open", lambda *a, **k: FailsAfter(open(*a, **k), len(rows), error), raising=False)
    rc, out = run(path, "a,b", capsys)
    lines = out.splitlines()
    assert rc == 2 and lines[0] == f"UNMEASURED: the ledger cannot be read - {error}"
    assert len(lines) == 1 + len(violations)
    assert all(line.startswith(v) for line, v in zip(lines[1:], violations)), lines
    for read in (Ledger(path, "r1", ["a"]).read, Ledger(path, "r1", ["a"]).records):
        with pytest.raises(type(error)):
            read()


def test_control_an_empty_ledger_leaves_its_stages_never_recorded(tmp_path, capsys):
    """CONTROL: an empty file was read; it holds no record."""
    assert run(write(tmp_path), "a", capsys) == (2, "UNMEASURED: a — declared but never recorded\n")


# --- a ledger that changes while it is checked ---------------------------------------------------------

def test_the_clean_summary_shows_the_records_that_were_checked(tmp_path, capsys, monkeypatch):
    """The file is replaced as soon as it has been opened once; that reader still sees the old one."""
    import guard.stage_ledger as sl
    path, later = write(tmp_path, rec("a")), tmp_path / "later"
    later.write_text(json.dumps(rec("a", 25, 13)) + "\n")

    def open_then_replace(*args, **kwargs):
        f = open(*args, **kwargs)
        if later.exists():
            os.replace(later, path)
        return f

    monkeypatch.setattr(sl, "open", open_then_replace, raising=False)
    assert run(path, "a", capsys) == (0, "a: 5 in, 5 out\n")
    assert not later.exists(), "the file must have changed after the first read"


@pytest.mark.parametrize("row, code", [(rec("a"), 0), (rec("a", 5, 1), 1), (rec("b"), 2)])
def test_the_ledger_is_opened_exactly_once(tmp_path, capsys, monkeypatch, row, code):
    path, opened, real = write(tmp_path, row), [], open

    def counting(file, *args, **kwargs):
        if str(file) == path:
            opened.append(file)
        return real(file, *args, **kwargs)

    for module in (builtins, io):  # pathlib uses the second name
        monkeypatch.setattr(module, "open", counting)
    assert run(path, "a", capsys)[0] == code
    assert len(opened) == 1


@pytest.mark.parametrize("when", ["opening", "reading"])
def test_a_ledger_that_cannot_be_read_is_not_opened_again(tmp_path, capsys, monkeypatch, when):
    path, opened, real = write(tmp_path, rec("a")), [], open

    def failing(file, *args, **kwargs):
        if str(file) != path:
            return real(file, *args, **kwargs)
        opened.append(file)
        if when == "opening":
            raise PermissionError(13, "denied")
        return FailsAfter(real(file, *args, **kwargs), 1, OSError(5, "I/O error"))

    for module in (builtins, io):  # pathlib uses the second name
        monkeypatch.setattr(module, "open", failing)
    rc, out = run(path, "a", capsys)
    assert rc == 2 and "cannot be read" in out
    assert len(opened) == 1


def test_no_chain_break_is_reported_from_part_of_a_ledger(tmp_path, capsys, monkeypatch):
    """The record that closes the chain may be in the part that was not read."""
    path, real = write(tmp_path, rec("a", 10, 10), rec("b", 1, 1), rec("b", 10, 10)), open
    rc, whole = run(path, "a,b", capsys)
    assert rc == 1 and "Chain break" not in whole and "Duplicate record" in whole

    def failing(file, *args, **kwargs):
        f = real(file, *args, **kwargs)
        return FailsAfter(f, 2, OSError(5, "I/O error")) if str(file) == path else f

    for module in (builtins, io):  # pathlib uses the second name
        monkeypatch.setattr(module, "open", failing)
    rc, part = run(path, "a,b", capsys)
    assert rc == 2 and "cannot be read" in part
    assert "Chain break" not in part


def test_control_a_chain_break_in_a_whole_ledger_is_reported(tmp_path, capsys):
    """CONTROL: the same two records without the third."""
    rc, out = run(write(tmp_path, rec("a", 10, 10), rec("b", 1, 1)), "a,b", capsys)
    assert rc == 1 and "Chain break" in out


# --- controls ------------------------------------------------------------------------------------------

def test_control_two_records_for_one_stage_are_a_violation_even_when_the_last_closes(tmp_path, capsys):
    """CONTROL: the later record does replace the earlier one in the stage map, but not silently."""
    rc, out = run(write(tmp_path, rec("a", 5, 3), rec("a", 5, 5)), "a", capsys)
    assert rc == 1
    assert "Duplicate record" in out and "5 in, 3 out" in out and "5 in, 5 out" in out


def test_control_an_unreadable_record_of_another_run_is_ignored(tmp_path, capsys):
    """CONTROL: a line that names another run cannot spoil this one."""
    path = write(tmp_path, without(rec("b", run_id="r0"), "items_out"), rec("a"))
    assert run(path, "a", capsys) == (0, "a: 5 in, 5 out\n")


def test_control_blank_lines_are_not_errors(tmp_path, capsys):
    """CONTROL: an empty line holds no record to lose."""
    assert run(write(tmp_path, rec("a"), b"", b"  "), "a", capsys) == (0, "a: 5 in, 5 out\n")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
