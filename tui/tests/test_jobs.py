"""Tests for the jobs source."""

import os
import json
import sys
import pytest
from fleet_tui.sources.jobs import (
    read_hermes_jobs,
    parse_crontab,
    build_jobs,
    _hermes_schedule,
    _cron_name
)
from fleet_tui.models import Job

FIXTURES_PATH = os.path.join(os.path.dirname(__file__), "fixtures")

def test_build_hermes_jobs():
    jobs_path = os.path.join(FIXTURES_PATH, "jobs.json")
    with open(jobs_path, "r") as f:
        data = json.load(f)
    
    result = build_jobs(data["jobs"], "")
    
    assert len(result) == len(data["jobs"])
    for job in result:
        assert job.kind == "cron"
        assert job.name != ""
        
def test_hermes_schedule_populated():
    jobs_path = os.path.join(FIXTURES_PATH, "jobs.json")
    with open(jobs_path, "r") as f:
        data = json.load(f)
    
    result = build_jobs(data["jobs"], "")
    
    # At least one job should have a non-empty schedule
    assert any(job.schedule != "" for job in result)

def test_build_system_crons():
    crontab_path = os.path.join(FIXTURES_PATH, "crontab.txt")
    with open(crontab_path, "r") as f:
        text = f.read()
    
    result = build_jobs([], text)
    
    # Should have one job per non-comment, non-blank line
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert len(result) == len(lines)
    
    for job in result:
        assert job.kind == "systemcron"
        assert job.schedule != ""
        assert job.name != ""

def test_parse_crontab_skips_comments():
    text = "# comment\n\n0 0 * * * /bin/x\n"
    result = parse_crontab(text)
    assert len(result) == 1
    assert result[0]["schedule"] == "0 0 * * *"
    assert result[0]["command"] == "/bin/x"

def test_build_jobs_empty():
    result = build_jobs([], "")
    assert result == []

def test_malformed_hermes_job():
    result = build_jobs([{"name":"x"}], "")
    assert len(result) == 1
    job = result[0]
    assert job.name == "x"
    assert job.kind == "cron"
    assert job.schedule == ""

def test_read_hermes_jobs_bad_path():
    result = read_hermes_jobs("/nonexistent/path.json")
    assert result == []


def test_cron_name_real_patterns():
    """The screenshot bug: interpreter/PATH= prefixes must not become the job name."""
    assert _cron_name("/usr/bin/python3 ~/fleet_monitor.py 1 > /dev/null") == "fleet_monitor.py"
    assert _cron_name("/usr/bin/python3 ~/ollama_watchdog.py") == "ollama_watchdog.py"
    assert _cron_name("PATH=~/.local/bin:/usr/bin ~/.local/bin/o2b brain dream >> /x.log") == "o2b"
    assert _cron_name("PATH=~/.local/bin:/bin ~/fleet_optests/hf_watch_pass.sh >> /x.log") == "hf_watch_pass.sh"
    assert _cron_name(os.path.expanduser("~/.local/bin/localllm-monthly-sweep.sh")) == "localllm-monthly-sweep.sh"
    assert _cron_name("/usr/bin/env python3 ~/x.py") == "x.py"
    assert _cron_name("") == "cron"


def test_hermes_running_state():
    """A Hermes job with fire_claim set OR state=running → Job.running True (drives the ▶ indicator)."""
    running = build_jobs([{"id": "1", "name": "x", "fire_claim": "abc"}], "")
    assert running[0].running is True
    running2 = build_jobs([{"id": "2", "name": "y", "state": "running"}], "")
    assert running2[0].running is True
    idle = build_jobs([{"id": "3", "name": "z", "state": "scheduled"}], "")
    assert idle[0].running is False


def test_human_interval():
    from fleet_tui.sources.jobs import _human_interval
    assert _human_interval(20) == "every 20m"        # <60m stays minutes
    assert _human_interval(60) == "every 1hr"        # singular
    assert _human_interval(180) == "every 3hrs"
    assert _human_interval(1440) == "every 24hrs (1 Day)"   # owner's example
    assert _human_interval(10080) == "every 168hrs (7 Days)"


@pytest.fixture
def digit_limit():
    """Python's own limit. With PYTHONINTMAXSTRDIGITS=0 a plain json.load() would read 5000 digits too."""
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    yield
    sys.set_int_max_str_digits(before)


FIELDS = ["id", "name", "state", "fire_claim", "schedule", "next_run_at", "last_run_at", "last_status", "something_else"]


@pytest.mark.parametrize("field", FIELDS + ["minutes"])
def test_a_number_too_long_for_python_costs_no_other_job(tmp_path, digit_limit, field):
    """One such number emptied the whole panel."""
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs
    odd = {"id": "1", "name": "odd", "last_status": "ok", field: "LONG"}
    if field == "minutes":
        odd["schedule"] = {"kind": "interval", "minutes": odd.pop("minutes")}
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"updated": "LONG", "jobs": [{"id": "a", "name": "before"}, odd, {"id": "b", "name": "after"}]})
                    .replace('"LONG"', "9" * 5000))
    found = build_jobs(read_hermes_jobs(str(path)), "")
    assert [job.name for job in found] == ["before", "odd" if field != "name" else float("inf"), "after"]
    assert found[1].last_status == ("ok" if field != "last_status" else float("inf"))
    text = format_jobs(found)
    assert "before" in text and "after" in text
    assert {"before", "after"} <= {item.title for item in ops.build_ops(found)}


@pytest.mark.parametrize("entry", ["7", '"a name"', "null", "[]", '["name"]', "9" * 5000],
                         ids=["number", "text", "null", "empty-list", "list", "long-number"])
def test_an_entry_that_is_no_job_costs_no_other_job(tmp_path, digit_limit, entry):
    path = tmp_path / "jobs.json"
    path.write_text('{"jobs": [{"name": "before"}, %s, {"name": "after"}]}' % entry)
    assert [job.name for job in build_jobs(read_hermes_jobs(str(path)), "")] == ["before", "after"]


@pytest.mark.parametrize("content", ['{"jobs": null}', '{"jobs": {"a": 1}}', '{"jobs": 5}', "[]", "5", "9" * 5000],
                         ids=["null", "object", "number", "list", "only-a-number", "long-number"])
def test_a_jobs_file_without_a_list_of_jobs_has_no_jobs(tmp_path, digit_limit, content):
    path = tmp_path / "jobs.json"
    path.write_text(content)
    assert build_jobs(read_hermes_jobs(str(path)), "") == []


# status as recorded -> outcome, status in the ops list, start of the JOBS line
OUTCOMES = {
    "ok": ("ok", "ok", "[green]OK[/] "), "OK": ("ok", "ok", "[green]OK[/] "),
    "fail": ("fail", "fail", "[red]!![/] "), " Fail ": ("fail", "fail", "[red]!![/] "),
    "failed": ("fail", "fail", "[red]!![/] "), "error": ("fail", "fail", "[red]!![/] "),
    "delivery_failed": ("fail", "fail", "[red]!![/] "), "blocked_config": ("fail", "fail", "[red]!![/] "),
    "delivery_queued": ("queued", "queued", "[cyan]»[/]  "), "queued": ("queued", "queued", "[cyan]»[/]  "),
    "cancelled": ("cancelled", "cancelled", "[gray]×[/]  "),
    "errors": ("unrecognised", "unrecognised", "[yellow]??[/] "), "not ok": ("unrecognised", "unrecognised", "[yellow]??[/] "),
    True: ("unrecognised", "unrecognised", "[yellow]??[/] "),
    None: ("none", "idle", "   "), "": ("none", "idle", "   "), "unknown": ("none", "idle", "   "),
}


@pytest.mark.parametrize("recorded,expected", OUTCOMES.items(), ids=[repr(key) for key in OUTCOMES])
def test_every_view_reads_a_job_status_the_same_way(monkeypatch, recorded, expected):
    """Four places compared it with four lists: a job that ended in "error" was a failure in none of them."""
    app = pytest.importorskip("fleet_tui.app")
    from fleet_tui.fleet_cli import digest
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs
    outcome, status, line = expected
    found = build_jobs([{"id": "1", "name": "nightly", "last_status": recorded}], "")
    monkeypatch.setattr(digest.jobs, "list_jobs", lambda: found)
    monkeypatch.setattr(digest.health, "snapshot", HealthSnapshot)
    assert app._compute_alerts(found, HealthSnapshot()) == (["⚠ job failed: nightly"] if outcome == "fail" else [])
    raw = digest.build_digest()["raw"].splitlines()
    assert raw[1] == (f"jobs: ok={int(outcome == 'ok')} fail={int(outcome == 'fail')} running=0"
                      + (f" {outcome}=1" if outcome in ("queued", "cancelled", "unrecognised") else ""))
    assert ("failed jobs: nightly" in raw) is (outcome == "fail")
    assert [item.status for item in ops.build_ops(found)] == [status]
    shown = format_jobs(found)
    assert shown.startswith(line + "nightly")
    assert ("status: " in shown) is (outcome == "unrecognised")


def test_the_one_reading_of_a_status():
    from fleet_tui.sources.ops import job_outcome
    assert {recorded: job_outcome(recorded) for recorded in OUTCOMES} == {key: row[0] for key, row in OUTCOMES.items()}


def test_a_job_that_never_ran_is_not_one_with_an_unrecognised_status():
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs, format_ops_detail, format_ops_list, format_ops_summary
    found = build_jobs([{"id": "1", "name": "new", "next_run_at": "2999-01-01T00:00:00+00:00"},
                        {"id": "2", "name": "odd", "next_run_at": "2999-01-01T00:00:00+00:00", "last_status": "[weird]"}], "")
    new, odd = found
    assert format_jobs([new]) == "   new  [cyan][/]"
    assert format_jobs([odd]) == "[yellow]??[/] odd  [cyan][/]  [yellow]status: \\[weird][/]"
    items = {item.title: item for item in ops.build_ops(found)}
    assert (items["new"].status, items["odd"].status) == ("scheduled", "unrecognised")
    assert "[yellow]??[/]" in format_ops_list([items["odd"]]) and "??" not in format_ops_list([items["new"]])
    assert "last exit: \\[weird]" in format_ops_detail(items["odd"]) and "last exit" not in format_ops_detail(items["new"])
    assert "1 unrecognised" in format_ops_summary(list(items.values()))


def _due(seconds):
    """A next run this many seconds from now, as the scheduler writes it."""
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _shown_jobs(**entry):
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs
    found = build_jobs([{"id": "1", "name": "nightly", **entry}], "")
    item, = ops.build_ops(found)
    return item.status, item.detail, format_jobs(found)


@pytest.mark.parametrize("next_run", ["2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00Z", "2020-01-01T00:00:00", -960],
                         ids=["zone", "z", "no-zone", "16-minutes"])
@pytest.mark.parametrize("last", ["ok", None])
def test_a_job_whose_next_run_is_long_past_is_overdue(next_run, last):
    """It stayed "ok", or scheduled if it never ran."""
    status, detail, line = _shown_jobs(last_status=last, next_run_at=next_run if isinstance(next_run, str) else _due(next_run))
    assert status == "overdue" and detail.startswith("⚠ OVERDUE")
    assert line == "[yellow]![/]  nightly  [cyan][/]  [yellow]overdue[/]"


def test_a_failed_job_that_is_overdue_shows_both():
    status, detail, line = _shown_jobs(last_status="fail", next_run_at=_due(-9999))
    assert status == "fail" and detail == "⚠ OVERDUE · fail"
    assert line == "[red]!![/] nightly  [cyan][/]  [yellow]overdue[/]"


@pytest.mark.parametrize("entry", [
    {"due": 3600}, {"due": -600}, {"next_run_at": None}, {}, {"next_run_at": "soon"}, {"next_run_at": 5},
    {"due": -9999, "enabled": False, "state": "paused"}],
    ids=["to-come", "within-the-grace", "null", "no-next-run", "no-time", "number", "paused"])
def test_control_a_job_that_is_not_due_stays_as_it_was(entry):
    if "due" in entry:   # taken here: a long run of the suite passes between collection and test
        entry = {**entry, "next_run_at": _due(entry["due"])}
    status, detail, line = _shown_jobs(last_status="ok", **entry)
    assert (status, detail, line) == ("ok", "ok", "[green]OK[/] nightly  [cyan][/]")


def test_control_a_running_job_and_a_crontab_line_are_not_overdue():
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs
    assert _shown_jobs(last_status="ok", next_run_at=_due(-9999), state="running")[:2] == ("running", "ok")
    line, = build_jobs([], "0 0 1 1 * /x/yearly.sh")
    assert ops.build_ops([line])[0].status == "scheduled" and "overdue" not in format_jobs([line])


def test_the_grace_is_fifteen_minutes():
    from fleet_tui.sources import ops
    assert ops.OVERDUE_SECONDS == 900
    assert [ops.is_overdue(Job("1", "n", next_run=_due(seconds))) for seconds in (-890, -910)] == [False, True]


@pytest.mark.parametrize("recorded,word", [(False, "False"), (0, "0"), (True, "True"), (0.0, "0.0"), ([], "[]"), ({}, "{}")],
                         ids=["false", "0", "true", "0.0", "list", "object"])
def test_a_status_that_is_no_text_is_not_recognised(recorded, word):
    """false and 0 looked like no status at all, true did not."""
    status, detail, line = _shown_jobs(last_status=recorded)
    assert (status, detail) == ("unrecognised", word)
    assert line.startswith("[yellow]??[/] nightly") and f"status: {word}".replace("[", "\\[") in line


def test_control_an_empty_status_is_none_at_all():
    assert [build_jobs([{"id": "1", **entry}], "")[0].last_status for entry in ({"last_status": ""}, {"last_status": None}, {})] == ["unknown"] * 3
