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
    found = build_jobs([{"id": "1", "name": "nightly", "schedule": {"kind": "cron"}, **entry}], "")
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
    {"due": -9999, "schedule": None}, {"due": -9999, "schedule": {}}],
    ids=["to-come", "within-the-grace", "null", "no-next-run", "no-time", "number", "null-schedule", "empty-schedule"])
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
    import time
    from fleet_tui.sources import ops
    assert ops.OVERDUE_SECONDS == 900
    assert [ops.is_overdue(Job("1", "n", next_run=_due(seconds)), time.time()) for seconds in (-890, -910)] == [False, True]


@pytest.mark.parametrize("recorded,word", [(False, "False"), (0, "0"), (True, "True"), (0.0, "0.0"), ([], "[]"), ({}, "{}")],
                         ids=["false", "0", "true", "0.0", "list", "object"])
def test_a_status_that_is_no_text_is_not_recognised(recorded, word):
    """false and 0 looked like no status at all, true did not."""
    status, detail, line = _shown_jobs(last_status=recorded)
    assert (status, detail) == ("unrecognised", word)
    assert line.startswith("[yellow]??[/] nightly") and f"status: {word}".replace("[", "\\[") in line


def test_control_an_empty_status_is_none_at_all():
    assert [build_jobs([{"id": "1", **entry}], "")[0].last_status for entry in ({"last_status": ""}, {"last_status": None}, {})] == ["unknown"] * 3


@pytest.mark.parametrize("schedule", [{"kind": "cron", "expr": "0 * * * *"}, {"every": 5}, "every 3hrs", ["0 * * * *"], "", [], 0, False],
                         ids=["cron-without-display", "unknown-keys", "text", "list", "empty-text", "empty-list", "0", "false"])
def test_control_a_schedule_that_is_not_understood_hides_no_late_job(schedule):
    status, detail, line = _shown_jobs(last_status="ok", next_run_at=_due(-9999), schedule=schedule)
    assert status == "overdue" and line.endswith("  [yellow]overdue[/]")


@pytest.mark.parametrize("enabled", ["false", "true", "", 0, 1, None, [], {}], ids=repr)
@pytest.mark.parametrize("due", [-9999, 3600])
def test_an_enabled_that_is_no_boolean_is_named(enabled, due):
    """It counted as enabled: the job was ordinary, or overdue."""
    status, detail, line = _shown_jobs(last_status="ok", next_run_at=_due(due), enabled=enabled)
    assert (status, detail) == ("unread", "⚠ STATE COULD NOT BE READ · ok")
    assert line == "[yellow]??[/] nightly  [cyan][/]  [yellow]state could not be read[/]"
    status, detail, line = _shown_jobs(last_status="error", next_run_at=_due(due), enabled=enabled)   # a failure stays one
    assert status == "fail" and line == "[red]!![/] nightly  [cyan][/]  [yellow]state could not be read[/]"
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs, format_ops_summary
    found = build_jobs([{"id": "1", "name": "nightly", "last_status": "ok", "enabled": enabled}], "")
    assert "[yellow]1 unread[/]" in format_ops_summary(ops.build_ops(found))
    found[0].running = True
    assert format_jobs(found, 3).endswith("  [yellow]state could not be read[/]")   # animated
    running = _shown_jobs(last_status="ok", state="running", enabled=enabled)
    assert running[0] == "running" and running[2].endswith("  [yellow]state could not be read[/]")


@pytest.mark.parametrize("entry", [{}, {"enabled": True}], ids=["no-key", "true"])
def test_control_an_enabled_job_has_no_note(entry):
    assert _shown_jobs(last_status="ok", next_run_at=_due(3600), **entry) == ("ok", "ok", "[green]OK[/] nightly  [cyan][/]")
    assert _shown_jobs(last_status="ok", next_run_at=_due(-9999), **entry)[0] == "overdue"


LATE = [("delivery_queued", "queued", "[cyan]»[/]  nightly  [cyan][/]"), ("cancelled", "cancelled", "[gray]×[/]  nightly  [cyan][/]"),
        ("zzz", "unrecognised", "[yellow]??[/] nightly  [cyan][/]  [yellow]status: zzz[/]"), ("error", "fail", "[red]!![/] nightly  [cyan][/]")]


@pytest.mark.parametrize("last,status,line", LATE, ids=[row[1] for row in LATE])
def test_a_late_job_keeps_its_status_in_every_view(last, status, line):
    """Only a failure did; the others said just "overdue"."""
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_jobs, format_ops_detail, format_ops_list, format_ops_summary
    found = build_jobs([{"id": "1", "name": "nightly", "schedule": {"kind": "cron", "display": "daily"}, "last_status": last,
                         "next_run_at": _due(-9999)}], "")
    item, = ops.build_ops(found)
    assert item.status == status and item.detail == "⚠ OVERDUE · daily"
    assert format_jobs(found) == line.replace("[cyan][/]", "[cyan]daily[/]") + "  [yellow]overdue[/]"
    row = format_ops_list([item])
    assert row.startswith("  ↻ " + line.split("nightly")[0].rstrip()) and row.endswith("daily  [yellow]overdue[/]")
    assert "OVERDUE" in format_ops_detail(item) and f"last exit: {last}" in format_ops_detail(item)
    summary = format_ops_summary([item])
    assert f"1 {status}[/]" in summary and "1 overdue[/]" in summary


@pytest.mark.parametrize("last,status,mark", [("ok", "ok", "[green]OK[/]"), (None, "idle", "  "), ("error", "fail", "[red]!![/]")])
def test_a_paused_job_says_so(last, status, mark):
    """A paused job that never ran was scheduled before, and then had an empty row."""
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_ops_detail, format_ops_list
    due = _due(-9999)
    found = build_jobs([{"id": "1", "name": "nightly", "schedule": {"kind": "cron"}, "last_status": last, "next_run_at": due, "enabled": False}], "")
    item, = ops.build_ops(found)
    assert item.status == status and item.detail.startswith("PAUSED · ")
    assert _shown_jobs(last_status=last, next_run_at=due, enabled=False)[2] == f"{mark} nightly  [cyan][/]  [gray]paused[/]"
    assert format_ops_list([item]).endswith("  [gray]paused[/]")
    assert f"next run: none while paused (recorded: {due})" in format_ops_detail(item).splitlines()


@pytest.mark.parametrize("late,overdue", [(899, False), (900, False), (900.001, True), (901, True)])
def test_the_limit_of_900_seconds_is_exact(monkeypatch, late, overdue):
    """Tests only: the grace itself is still in it."""
    import time
    from datetime import datetime, timezone
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    due = datetime.fromtimestamp(1_800_000_000 - late, timezone.utc).isoformat()
    status, _, line = _shown_jobs(last_status="ok", next_run_at=due)
    assert (status, "overdue" in line) == (("overdue", True) if overdue else ("ok", False))


@pytest.mark.parametrize("entry,said,runs", [
    ({"enabled": False}, "ok  paused", "none while paused (recorded: 2020-01-01T00:00:00Z)"),
    ({"enabled": False, "next_run_at": ""}, "ok  paused", "—"),
    ({"enabled": "false"}, "ok  state could not be read", "2020-01-01T00:00:00Z"),
    ({}, "ok  overdue", "2020-01-01T00:00:00Z"), ({"next_run_at": ""}, "ok", "—")],
    ids=["paused", "paused-without-time", "unread", "late", "control"])
async def test_the_window_of_a_job_says_it_too(entry, said, runs):
    from textual.widgets import Static
    from fleet_tui.app import FleetTUI, JobDetailModal
    job, = build_jobs([{"id": "", "name": "nightly", "schedule": {"kind": "cron"}, "last_status": "ok", "next_run_at": "2020-01-01T00:00:00Z", **entry}], "")
    app = FleetTUI()
    async with app.run_test() as pilot:
        app.push_screen(JobDetailModal(job))
        await pilot.pause()
        text = str(app.screen.query(".itembody").first(Static).render())
    lines = text.splitlines()
    assert [line.split(None, 1)[1] for line in lines if line.startswith("status")] == [said]
    assert [line.split(None, 2)[2] for line in lines if line.startswith("next run")] == [runs]


NOON = 1_800_000_000.0


def _due_at_noon(**entry):
    from datetime import datetime, timezone
    return build_jobs([{"id": "1", "name": "nightly", "schedule": {"kind": "cron", "display": "daily"},
                        "next_run_at": datetime.fromtimestamp(NOON, timezone.utc).isoformat(), **entry}], "")


@pytest.mark.parametrize("last", ["ok", None, "error", "delivery_queued"])
@pytest.mark.parametrize("built,painted", [(900, 900), (900, 901), (901, 900)])
def test_a_row_is_painted_as_it_is_now_and_not_as_it_was_built(monkeypatch, last, built, painted):
    """The mark was from when the row was built, the note from when it was painted: "scheduled", and "overdue" behind it."""
    import time
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_ops_detail, format_ops_list, format_ops_summary
    found = _due_at_noon(last_status=last)
    monkeypatch.setattr(time, "time", lambda: NOON + built)
    cached = ops.build_ops(found)
    monkeypatch.setattr(time, "time", lambda: NOON + painted)
    fresh = ops.build_ops(found)
    selected = fresh[0].id
    assert format_ops_list(cached, selected) == format_ops_list(fresh, selected)
    assert format_ops_detail(cached[0]) == format_ops_detail(fresh[0])
    assert format_ops_summary(cached) == format_ops_summary(fresh)
    late = painted == 901
    assert ("overdue" in format_ops_list(cached), "OVERDUE" in format_ops_detail(cached[0]),
            "1 overdue" in format_ops_summary(cached)) == (late,) * 3
    if last is None:   # in the summary the job is one or the other
        assert ("~ 0 scheduled" in format_ops_summary(cached)) is late


def test_one_view_reads_the_clock_once(monkeypatch):
    """The 900 seconds passed between the mark of a row and its note."""
    import time
    from fleet_tui.sources import ops
    from fleet_tui.widgets import format as fmt
    found = _due_at_noon(last_status="ok", last_run_at="2020-01-01T00:00:00Z")
    monkeypatch.setattr(time, "time", lambda: NOON + 900)
    items = ops.build_ops(found)
    for view in (lambda: fmt.format_jobs(found), lambda: fmt.format_ops_list(items), lambda: fmt.format_ops_detail(items[0]),
                 lambda: fmt.format_ops_summary(items)):
        monkeypatch.setattr(time, "time", lambda: NOON + 900)
        before = view()
        readings = []
        monkeypatch.setattr(time, "time", lambda: readings.append(1) or NOON + 900 + len(readings) - 1)
        assert view() == before and len(readings) == 1


def test_a_job_that_could_not_be_read_is_counted_beside_its_status():
    """A failed one was only counted as failed."""
    from fleet_tui.sources import ops
    from fleet_tui.widgets.format import format_ops_summary
    def summary(*words):
        return format_ops_summary(ops.build_ops(build_jobs([{"id": word, "last_status": word, "enabled": "false"} for word in words], "")))
    assert "[red]1 fail[/]   [yellow]2 unread[/]" in summary("ok", "error")
    every = summary("ok", "error", "delivery_queued", "cancelled", "zzz")
    assert all(part in every for part in ("1 fail[/]", "5 unread[/]", "1 queued[/]", "1 cancelled[/]", "1 unrecognised[/]", "0 ok[/]"))


def test_control_the_recorded_word_unknown_is_no_status():
    assert _shown_jobs(last_status="unknown") == _shown_jobs(last_status=None) == ("idle", "unknown", "   nightly  [cyan][/]")


def _digest_of(tmp_path, monkeypatch, *entries):
    """The digest's line about jobs, and the alerts, for a jobs.json with these entries."""
    app = pytest.importorskip("fleet_tui.app")
    from fleet_tui.fleet_cli import digest
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.sources import jobs
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"jobs": [{"name": str(number), "schedule": {"display": "daily"}, "last_status": "ok", **entry}
                                         for number, entry in enumerate(entries)]}))
    monkeypatch.setattr(jobs.read_hermes_jobs, "__defaults__", (str(path),))
    monkeypatch.setattr(jobs, "read_crontab", lambda: "")
    monkeypatch.setattr(digest.health, "snapshot", HealthSnapshot)
    found = digest.build_digest()
    return found["raw"].splitlines()[1:3], found["counts"]["jobs_ok"], app._compute_alerts(jobs.list_jobs(), HealthSnapshot())


LATE, SOON = "2020-01-01T00:00:00Z", "2999-01-01T00:00:00Z"


@pytest.mark.parametrize("entries,line,ok", [
    ([{"next_run_at": LATE}], "ok=1 fail=0 running=0 overdue=1", 1),
    ([{"enabled": "false"}], "ok=1 fail=0 running=0 unread=1", 1),
    ([{"next_run_at": LATE, "last_status": "cancelled"}, {"next_run_at": LATE}, {"enabled": None}], "ok=2 fail=0 running=0 cancelled=1 overdue=2 unread=1", 2)],
    ids=["late", "unread", "both"])
def test_the_digest_counts_late_and_unread_jobs(tmp_path, monkeypatch, entries, line, ok):
    """It said only that their last run was good."""
    assert _digest_of(tmp_path, monkeypatch, *entries) == (["jobs: " + line, "dispatches: recent=0 running=0"], ok, [])


def test_control_the_digest_says_nothing_of_paused_and_ordinary_jobs(tmp_path, monkeypatch):
    entries = [{"enabled": False, "next_run_at": LATE}, {"next_run_at": SOON}, {"next_run_at": LATE, "state": "running"}, {}]
    assert _digest_of(tmp_path, monkeypatch, *entries) == (["jobs: ok=4 fail=0 running=1", "dispatches: recent=0 running=0"], 4, [])
