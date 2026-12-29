"""fleet digest: what a model writes may leave an alert out, so the program itself says how many there are."""
import pytest

from fleet_tui.fleet_cli import digest

RAW = "=== Fleet fleet state (24h) ===\nalerts (2):\n  * [backup] overdue\n  * [docs] build failed"
QUIET = {"jobs_ok": 4, "jobs_fail": 0, "dispatches_recent": 3, "open_feedback_debts": 0, "pending_alerts": 0, "services_down": 0}


def _run(monkeypatch, condensed, **counts):
    sent = []
    monkeypatch.setattr(digest, "build_digest", lambda: {"raw": RAW, "counts": {**QUIET, **counts}})
    monkeypatch.setattr(digest, "condense", lambda raw: condensed)
    monkeypatch.setattr(digest, "send_telegram", lambda text: sent.append(text) or True)
    result = digest.run_digest(send=True)
    assert result["ok"] and sent == [result["text"]]
    return result["text"]


def test_the_counts_stand_under_what_the_model_wrote(monkeypatch):
    """It named one of two alerts, and nothing in the message showed that there was another."""
    text = _run(monkeypatch, "docs build failed", pending_alerts=2, services_down=1, jobs_fail=3, open_feedback_debts=4)
    assert text == "docs build failed\ncounted by the program: 2 alerts pending, 1 services down, 3 jobs failed, 4 feedback due"


@pytest.mark.parametrize("name, line", [("pending_alerts", "1 alerts pending"), ("services_down", "1 services down"),
                                        ("jobs_fail", "1 jobs failed"), ("open_feedback_debts", "1 feedback due")])
def test_only_what_there_is_is_counted(monkeypatch, name, line):
    assert _run(monkeypatch, "short", **{name: 1}) == "short\ncounted by the program: " + line


def test_control_a_quiet_day_has_no_such_line(monkeypatch):
    assert _run(monkeypatch, "all is well") == "all is well"


def test_control_the_facts_themselves_need_no_such_line(monkeypatch):
    assert _run(monkeypatch, RAW, pending_alerts=2) == RAW


def test_the_real_digest_gives_the_counts_that_the_line_reads(monkeypatch):
    """The tests above make their own counts: another name in build_digest would silently end the line."""
    from fleet_tui.sources import health
    monkeypatch.setattr(digest.jobs, "list_jobs", lambda: [])   # the real list starts `crontab -l`
    monkeypatch.setattr(health, "snapshot", lambda: health.HealthSnapshot(services={"synthetic-worker": False}))
    counts = digest.build_digest()["counts"]
    assert set(QUIET) <= set(counts) and "1 services down" in digest.counted(counts)
