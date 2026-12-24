"""`true` and `false` in the place of a number: Python takes them for 1 and 0, and they are neither a time, a number of minutes nor a
speed."""
import json

import pytest

from fleet_tui.sources import downloads, jobs, ratings
from fleet_tui.widgets.format import format_downloads, format_jobs


def _downloads(tmp_path, *times):
    path = tmp_path / "downloads.jsonl"
    path.write_text("".join(json.dumps({"file": f"file{n}", **({} if ts == "absent" else {"ts": ts})}) + "\n" for n, ts in enumerate(times)))
    found = downloads.read_downloads(path, limit=50)
    return {row.file: row.ts for row in found}, found.unusable


@pytest.mark.parametrize("flag", [True, False])
def test_a_download_whose_time_is_a_boolean_is_left_out_and_counted(tmp_path, flag):
    found, unusable = _downloads(tmp_path, 1700000000, flag)
    assert (found, unusable) == ({"file0": 1700000000}, 1)   # before: file1 with the time 1 (true) or 0 (false)
    path = tmp_path / "downloads.jsonl"
    assert "1 download row could not be used" in format_downloads(downloads.read_downloads(path))


def test_control_other_download_times_are_read_as_before(tmp_path):
    found, unusable = _downloads(tmp_path, 1700000000, "1700000001", 1, 0, 1.9, None, "absent", "x", [1])
    assert found == {"file0": 1700000000, "file1": 1700000001, "file2": 1, "file3": 0, "file4": 1, "file5": 0, "file6": 0}
    assert unusable == 2


@pytest.mark.parametrize("flag,was", [(True, "every 1m"), (False, "every 0m")])
def test_a_job_whose_minutes_are_a_boolean_has_no_interval_of_one_minute(flag, was):
    found = jobs.build_jobs([{"id": "a", "name": "nightly", "schedule": {"kind": "interval", "minutes": flag}}], "")
    assert found[0].schedule == f"every {flag}m" != was
    assert f"every {flag}m" in format_jobs(found)


def test_control_other_minutes_are_read_as_before():
    shown = {repr(minutes): jobs._human_interval(minutes) for minutes in (1, 0, 20, 180, "180", 1.5, None, "soon", 1440)}
    assert shown == {"1": "every 1m", "0": "every 0m", "20": "every 20m", "180": "every 3hrs", "'180'": "every 3hrs", "1.5": "every 1m",
                     "None": "every Nonem", "'soon'": "every soonm", "1440": "every 24hrs (1 Day)"}


def _summary(tmp_path, *rows):
    path = tmp_path / "ratings.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return ratings.summary(str(path))


@pytest.mark.parametrize("flag", [True, False])
def test_a_rating_whose_speed_is_a_boolean_keeps_its_vote_and_gives_no_speed(tmp_path, flag):
    found = _summary(tmp_path, {"target": "leg", "up": True, "speed_s": 99}, {"target": "leg", "up": True, "speed_s": flag},
                     {"target": "other", "up": False, "speed_s": flag})
    assert (found["leg"]["up"], found["leg"]["n"], found["leg"]["avg_speed_s"]) == (2, 2, 99)   # before: 50 with true
    assert (found["other"]["down"], found["other"]["avg_speed_s"]) == (1, None)   # before: 1 or 0


def test_control_other_speeds_are_read_as_before(tmp_path):
    found = _summary(tmp_path, {"target": "leg", "up": True, "speed_s": 1}, {"target": "leg", "up": False, "speed_s": 2.5},
                     {"target": "leg", "up": True, "speed_s": "7"}, {"target": "leg", "up": True, "speed_s": None}, {"target": "leg", "up": True},
                     {"target": "zero", "up": True, "speed_s": 0})
    assert (found["leg"]["up"], found["leg"]["down"], found["leg"]["avg_speed_s"]) == (4, 1, 2)   # round(3.5 / 2)
    assert found["zero"]["avg_speed_s"] == 0
