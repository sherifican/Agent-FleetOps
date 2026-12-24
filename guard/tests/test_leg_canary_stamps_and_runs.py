"""Gate for two records of guard/leg_canary.py: when a leg was last alive, and that a run took place.

A last-alive stamp in the future gave a negative age, so a dead leg was never called stale. And the state
file is written only when a leg is alive, so a canary that had run for weeks without a live leg said
"first run" every time.

Tests named test_control_* describe behaviour that was already right and must stay.
"""
import json
import os
import re
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import leg_canary  # noqa: E402
from guard.leg_canary import CANARY_TOKEN, Leg, load_state, main, stale  # noqa: E402

NOW = 500_000
LEG = Leg("testleg", ["echo"])


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(state=..., answer=..., args=..., hour=NOW) -> (exit status, output, state path)."""
    path = tmp_path / "canary" / "state.json"
    path.parent.mkdir()
    monkeypatch.setattr(leg_canary, "LEGS", [LEG])

    def go(state=None, answer="nope", args=(), hour=NOW):
        monkeypatch.setattr(time, "time", lambda: hour * 3600 + 1800)

        def runner(argv, prompt, timeout):
            if isinstance(answer, Exception):
                raise answer
            return 0, answer
        monkeypatch.setattr(leg_canary, "_default_runner", runner)
        if state is not None:
            path.write_text(json.dumps(state), encoding="utf-8")
        rc = main(["--state", str(path), *args])
        return rc, capsys.readouterr().out, path
    return go


def _files(path):
    return sorted(p.name for p in path.parent.iterdir())


# --- a stamp later than now ---------------------------------------------------------------------

@pytest.mark.parametrize("ahead", [2, 27, 5000])
@pytest.mark.parametrize("answer", ["nope", CANARY_TOKEN], ids=["dead", "alive"])
def test_a_stamp_after_now_is_not_measured_whatever_the_leg_answers(run, ahead, answer):
    rc, out, _path = run({"testleg": {"last_alive_seq": NOW + ahead}}, answer)
    assert f"UNMEASURED: the last-alive stamp of testleg lies {ahead}h after now" in out, out
    assert "STALE" not in out and rc == 2, (rc, out)
    assert not re.search(r"-[\d.]+h", out), "no negative age: " + out


def test_a_dead_leg_keeps_the_bad_stamp_and_an_alive_one_replaces_it(run):
    state = {"testleg": {"last_alive_seq": NOW + 5000}}
    assert run(state)[0] == 2
    rc, out, path = run()
    assert rc == 2 and "5000h after now" in out and load_state(path) == state, out
    rc, out, path = run(answer=CANARY_TOKEN)
    assert rc == 2 and "5000h after now" in out, "reported once more, by the run that replaces it"
    assert load_state(path) == {"testleg": {"last_alive_seq": NOW}}
    assert run(answer=CANARY_TOKEN)[0] == 0


def test_stale_leaves_out_a_stamp_after_now_and_unmeasured_stamps_names_it():
    state = {"testleg": {"last_alive_seq": 102}}
    assert stale(state, [LEG], now=100, max_age_hours=-10) == []
    assert leg_canary.unmeasured_stamps(state, [LEG], now=100) == [("testleg", "lies 2h after now")]


@pytest.mark.parametrize("entry", [{"last_alive_seq": "490000"}, {"last_alive_seq": NOW + 5000.5},
                                   {"last_alive_seq": [1]}, {"last_alive_seq": True}, {"last_alive_seq": False}, 5, None, "x"], ids=repr)
def test_a_stamp_that_is_no_whole_number_is_not_measured_and_does_not_crash(run, entry):
    """One of these printed an age of -5000.5h, and four ended in a traceback."""
    rc, out, _path = run({"testleg": entry})
    assert rc == 2 and "UNMEASURED: the last-alive stamp of testleg is not a whole number of hours" in out, out
    assert "STALE" not in out, out


@pytest.mark.parametrize("stamp", [True, False])
def test_a_truth_value_is_no_hour_near_the_hour_it_would_equal(stamp):
    """`true` is 1 to Python: at hour 5 such a leg counted as alive four hours ago, and later as stale with an age."""
    state = {"testleg": {"last_alive_seq": stamp}}
    for now in (5, NOW):
        assert leg_canary.unmeasured_stamps(state, [LEG], now=now) == [("testleg", "is not a whole number of hours")]
        assert stale(state, [LEG], now=now) == []


def test_a_stamp_within_the_tolerance_never_shows_a_negative_age(run):
    rc, out, _path = run({"testleg": {"last_alive_seq": NOW + 1}}, args=["--max-age-hours", "-5"])
    assert rc == 1 and "STALE: testleg (last alive 0h ago)" in out, out


def test_a_disabled_leg_is_not_judged_by_its_stamp(run, monkeypatch):
    monkeypatch.setattr(leg_canary, "LEGS", [Leg("parked", ["echo"], disabled="parked"), LEG])
    rc, out, _path = run({"parked": {"last_alive_seq": NOW + 5000}}, CANARY_TOKEN)
    assert rc == 0 and "UNMEASURED" not in out, out


@pytest.mark.parametrize("age, want", [(-1, []), (0, []), (26, []), (27, ["testleg"])])
def test_control_the_tolerance_and_the_age_limit(run, age, want):
    state = {"testleg": {"last_alive_seq": NOW - age}}
    assert stale(state, [LEG], now=NOW) == want
    rc, out, _path = run(state)
    assert rc == 1 and ("STALE: testleg (last alive 27h ago)" in out) == bool(want), out
    assert "UNMEASURED" not in out, out


@pytest.mark.parametrize("state", [{"other": {"last_alive_seq": NOW}}, {"testleg": {}},
                                   {"testleg": {"last_alive_seq": None}}], ids=repr)
def test_control_a_leg_without_a_stamp_is_stale(run, state):
    rc, out, _path = run(state)
    assert rc == 1 and "STALE: testleg (last alive never)" in out, out


# --- that a run took place ----------------------------------------------------------------------

@pytest.mark.parametrize("answer, want", [("nope", 1), (OSError("gone"), 2)], ids=["dead", "unmeasured"])
def test_a_run_without_a_live_leg_is_told_from_no_run_at_all(run, answer, want):
    rc, out, path = run(answer=answer)
    assert rc == want and f"BOOTSTRAP: no state file at {path} — first run" in out, out
    assert _files(path) == ["state.json.last-run"], "the state file is still written by a live leg only"
    assert json.loads((path.parent / "state.json.last-run").read_text()) == {"last_run_seq": NOW}
    rc, out, path = run(answer=answer)
    assert rc == want and "BOOTSTRAP" not in out, out
    assert f"NOT THE FIRST RUN: no state file at {path}, but {path}.last-run records an earlier run" in out, out


def _record(path):
    return json.loads((path.parent / "state.json.last-run").read_text(encoding="utf-8"))


@pytest.mark.parametrize("answer", ["nope", CANARY_TOKEN], ids=["dead", "alive"])
def test_each_real_run_replaces_the_record_of_the_one_before(run, answer):
    for hour in (NOW, NOW + 24, NOW + 48):
        _rc, _out, path = run(answer=answer, hour=hour)
        assert _record(path) == {"last_run_seq": hour}
    run(args=["--dry-run"], hour=NOW + 72)
    assert _record(path) == {"last_run_seq": NOW + 48}


@pytest.mark.parametrize("link", [os.link, os.symlink], ids=["hard", "symbolic"])
def test_a_record_that_is_a_link_to_the_state_file_does_not_change_that_file(run, tmp_path, link):
    folder, state = tmp_path / "canary", {"testleg": {"last_alive_seq": NOW - 1}}
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    link(folder / "state.json", folder / "state.json.last-run")
    rc, _out, path = run()
    assert rc == 1 and load_state(path) == state and _record(path) == {"last_run_seq": NOW}


def test_a_run_that_dies_while_it_writes_leaves_the_old_record_whole(run, monkeypatch):
    _rc, _out, path = run()

    class Died(BaseException):
        pass

    seen = []

    def dies(*_args, **_kwargs):
        seen.append(_record(path))               # the old record is in its place until the rename
        raise Died
    monkeypatch.setattr(os, "replace", dies)
    with pytest.raises(Died):
        run(hour=NOW + 24)
    assert seen == [{"last_run_seq": NOW}]
    assert _record(path) == {"last_run_seq": NOW} and _files(path) == ["state.json.last-run"]


def test_a_file_that_already_has_the_name_of_the_new_record_is_not_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(leg_canary.time, "time_ns", lambda: 456)
    other = tmp_path / f"state.json.last-run.new-{os.getpid()}-456"
    other.write_text("another writer's", encoding="utf-8")
    with pytest.raises(FileExistsError):
        leg_canary.record_run(tmp_path / "state.json.last-run", NOW)
    assert other.read_text(encoding="utf-8") == "another writer's"


@pytest.mark.parametrize("state", [{"testleg": {"last_alive_seq": NOW - 1}}, "{not json"], ids=["ok", "corrupt"])
@pytest.mark.parametrize("answer", ["nope", CANARY_TOKEN], ids=["dead", "alive"])
def test_every_real_run_is_recorded_whatever_the_state_file_holds(run, tmp_path, state, answer):
    path = tmp_path / "canary" / "state.json"
    path.write_text(state if isinstance(state, str) else json.dumps(state), encoding="utf-8")
    before = path.read_bytes()
    run(answer=answer)
    assert json.loads((path.parent / "state.json.last-run").read_text()) == {"last_run_seq": NOW}
    assert (path.read_bytes() == before) == (answer == "nope"), "a dead run leaves the state file as it is"


def test_a_run_in_which_every_leg_is_disabled_is_recorded_too(run, monkeypatch):
    monkeypatch.setattr(leg_canary, "LEGS", [Leg("parked", ["echo"], disabled="parked")])
    rc, _out, path = run()
    assert rc == 2 and _files(path) == ["state.json.last-run"]


@pytest.mark.parametrize("args", [["--dry-run"], ["--legs", "nosuchleg"], ["--legs", ","]], ids=" ".join)
def test_control_a_run_that_probes_nothing_records_nothing(run, args):
    rc, _out, path = run(args=args)
    assert rc == 2 and _files(path) == []


def test_a_dry_run_leaves_an_earlier_record_alone(run, tmp_path):
    record = tmp_path / "canary" / "state.json.last-run"
    record.write_text('{"last_run_seq": 7}', encoding="utf-8")
    rc, out, path = run(args=["--dry-run"])
    assert rc == 2 and record.read_text() == '{"last_run_seq": 7}' and _files(path) == [record.name]
    assert "NOT THE FIRST RUN" in out, out


@pytest.mark.parametrize("content", ["{not json", "[]", "{}", '{"last_run_seq": true}', '{"last_run_seq": "x"}'])
def test_a_run_record_that_cannot_be_read_is_not_a_first_run(run, tmp_path, content):
    record = tmp_path / "canary" / "state.json.last-run"
    record.write_text(content, encoding="utf-8")
    rc, out, path = run(answer=CANARY_TOKEN)
    assert rc == 2 and f"the run record at {path}.last-run could not be read" in out, out
    assert "BOOTSTRAP" not in out, out
    assert _record(path) == {"last_run_seq": NOW}, "this same run repaired the record"


def test_a_run_that_cannot_be_recorded_is_not_measured_and_still_reports(run, tmp_path):
    (tmp_path / "canary" / "state.json.last-run").mkdir()
    rc, out, path = run({"testleg": {"last_alive_seq": NOW}})
    assert rc == 2 and f"UNMEASURED: this run could not be recorded at {path}.last-run" in out, out
    assert "DEAD       testleg" in out, out
    assert _files(path) == ["state.json", "state.json.last-run"], "and leaves no half-made file behind"


def test_control_a_state_file_written_before_runs_were_recorded_is_still_read(run):
    rc, out, path = run({"testleg": {"last_alive_seq": NOW - 30}})
    assert rc == 1 and "STALE: testleg (last alive 30h ago)" in out, out
    assert "FIRST RUN" not in out.upper(), out
    assert load_state(path) == {"testleg": {"last_alive_seq": NOW - 30}}
