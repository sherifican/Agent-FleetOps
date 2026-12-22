"""A ledger record that cannot be read is named with its line number and is never clean.

The checker used to drop such records in three places without printing anything, so a run with an
unreadable record could exit 0. Tests marked CONTROL also passed before that was fixed.
"""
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
