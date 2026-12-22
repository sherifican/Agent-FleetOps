"""Tests for the tool-failures source (state.db classify + safety)."""
import sqlite3
import time

import pytest

from fleet_tui.sources.failures import _classify, recent_failures


def test_classify():
    assert _classify('{"success": false, "error": "boom"}') == "fail"
    assert _classify('{"error": "boom"}') == "fail"
    assert _classify('{"success": true}') == "ok"
    assert _classify('{"result": "hi"}') == "neutral"   # no success/error key
    assert _classify("not json") == "neutral"
    assert _classify('["a","b"]') == "neutral"           # not a dict


def test_recent_failures_safe_on_bad_db(monkeypatch):
    import fleet_tui.sources.failures as F
    monkeypatch.setattr(F, "DB", "/nonexistent/state.db")
    assert F.recent_failures() == []


NEITHER = ['"true"', '"false"', "null", "0", "1", '""', "[]"]   # a `success` that is no JSON boolean


@pytest.mark.parametrize("value", NEITHER)
def test_a_success_that_is_no_boolean_is_unknown(value):
    """The text "false" counted as a success, null as a failure."""
    assert _classify('{"success": %s}' % value) == "unknown"
    assert _classify('{"success": %s, "error": "boom"}' % value) == "unknown"


def _database(path, contents):
    """A state.db with one tool call per content, the first one the newest."""
    db = sqlite3.connect(path)
    db.execute("create table sessions (id text, model text)")
    db.execute("create table messages (session_id text, role text, tool_name text, content text, timestamp real)")
    db.executemany("insert into messages values ('s', 'tool', ?, ?, ?)",
                   [(f"t{i}", content, time.time() - i) for i, content in enumerate(contents)])
    db.commit()
    db.close()
    return str(path)


def test_an_unknown_outcome_is_listed_as_unknown(monkeypatch, tmp_path):
    from fleet_tui.sources import failures
    calls = ['{"success": true}', '{"success": "false"}', '{"success": false, "error": "boom"}', '{"result": 1}']
    monkeypatch.setattr(failures, "DB", _database(tmp_path / "state.db", calls))
    found = recent_failures()
    assert [(row["tool"], row.get("outcome"), row["error"]) for row in found] == [
        ("t1", "unknown", '{"success": "false"}'), ("t2", "fail", "boom")]


def test_newer_failures_push_no_unknown_outcome_out(monkeypatch, tmp_path):
    """The search ended with the last failure there was room for."""
    from fleet_tui.sources import failures
    calls = ['{"success": false}'] * 16 + ['{"success": true}', '{"success": "false"}', '{"success": false}']
    monkeypatch.setattr(failures, "DB", _database(tmp_path / "state.db", calls))
    found = recent_failures()
    assert [(row["tool"], row["outcome"]) for row in found] == [(f"t{i}", "fail") for i in range(15)] + [("t17", "unknown")]


def test_a_full_list_keeps_the_newest_of_each_in_order(monkeypatch, tmp_path):
    from fleet_tui.sources import failures
    calls = ['{"success": false}', '{"success": null}'] * 4
    monkeypatch.setattr(failures, "DB", _database(tmp_path / "state.db", calls))
    assert [row["tool"] for row in recent_failures(limit=2)] == ["t0", "t1", "t2", "t3"]


def test_unknown_outcomes_push_no_failure_out(monkeypatch, tmp_path):
    from fleet_tui.sources import failures
    calls = ['{"success": "false"}'] * 20 + ['{"success": false}'] * 5
    monkeypatch.setattr(failures, "DB", _database(tmp_path / "state.db", calls))
    outcomes = [row.get("outcome") for row in recent_failures(limit=4)]
    assert (outcomes.count("unknown"), outcomes.count("fail")) == (4, 4)


async def test_the_failures_window_says_which_outcome_is_unknown():
    app_module = pytest.importorskip("fleet_tui.app")
    from textual.widgets import Static
    row = {"when": "12-01 10:00", "model": "m", "error": "e", "task": ""}
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(app_module.FailuresModal([{**row, "tool": "one", "outcome": "unknown"}, {**row, "tool": "two", "outcome": "fail"}]))
        await pilot.pause()
        titles = [str(widget.render()) for widget in app.screen.query(Static) if widget.has_class("itemtitle")]
    assert titles == ["[12-01 10:00]  one  ·  m  ·  outcome unknown", "[12-01 10:00]  two  ·  m"]
