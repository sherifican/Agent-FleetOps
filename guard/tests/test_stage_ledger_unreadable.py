"""A ledger record that cannot be read is named with its line number and is never clean.

The checker used to drop such records in three places without printing anything, so a run with an
unreadable record could exit 0. Tests marked CONTROL also passed before that was fixed.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from guard.stage_ledger import Ledger, check_file, main  # noqa: E402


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
