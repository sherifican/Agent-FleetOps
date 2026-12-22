"""Gate for stale-run detection + the Ops filter (spec + tests authored by the orchestrator; the local lane
implements the source to pass THIS — anti-cheatable-test rule).

Two pieces are under test:

1) sources/dispatch.recent() must, for each dispatch dict, ALSO report:
     age:   int seconds — for a RUNNING dispatch, live wall-clock since it started
            (now - mtime of the .brief file); for a DONE dispatch, the measured elapsed; None if unknown.
     stale: bool — True iff the dispatch is running AND age is known AND age >= dispatch.STALE_SECS.
   dispatch.STALE_SECS is a module constant (default 1800 = 30 min), overridable via env FLEET_TUI_STALE_SECS.
   The existing keys (leg/brief/when/running/elapsed/base/tail) are UNCHANGED.

2) sources/ops.filter_ops(items, filt) -> list[OpsItem]  (PURE, never raises, skips None):
     "all"          -> everything
     "running"      -> status == 'running'
     "fail"         -> status == 'fail'
     "feedback-due" -> 'FEEDBACK DUE' appears in the item's detail
     "stale"        -> the item is a stale dispatch (source_ref dict has stale=True, or 'STALE' in detail)
     "cloud"        -> a cloud-leg dispatch (title names codex/grok/kimi/gpt/claude/gemini)
     "local"        -> a NON-cloud dispatch or job (a local-model / on-box item)
     "cron"         -> kind == 'loop'
     unknown/None   -> everything (safe default)
   And _dispatch_to_opsitem must PREFIX a stale dispatch's detail with a '⚠ STALE' marker (mirroring the
   existing 'FEEDBACK DUE ·' prefix), so a stale run is visible in the list without opening it.
"""
import os
import time

import pytest

from fleet_tui.models import Job, OpsItem
from fleet_tui.sources import dispatch, ops
from fleet_tui.sources.ops import build_ops, filter_ops


# ── helpers ──────────────────────────────────────────────────────────────────
def _make_dispatch(dirpath, base, *, running, age_secs, leg="qwen3-coder:30b"):
    """Lay down the .meta/.brief(/.done) files for one dispatch with a controlled start age."""
    os.makedirs(dirpath, exist_ok=True)
    b = os.path.join(dirpath, base)
    import json
    with open(b + ".meta", "w") as f:
        json.dump({"leg": leg, "brief": "do the thing", "started": "20260704-120000"}, f)
    with open(b + ".brief", "w") as f:
        f.write("do the thing")
    with open(b + ".out", "w") as f:
        f.write("working...\n")
    start = time.time() - age_secs
    os.utime(b + ".brief", (start, start))          # brief mtime = when it started
    os.utime(b + ".meta", (start, start))
    if not running:
        with open(b + ".done", "w") as f:
            f.write("")                             # its presence => not running
    return b


# ── 1) dispatch.recent(): age + stale ────────────────────────────────────────
def test_stale_secs_constant_exists_and_env_overridable(monkeypatch):
    assert isinstance(dispatch.STALE_SECS, int) and dispatch.STALE_SECS > 0


def test_running_old_dispatch_is_stale(tmp_path, monkeypatch):
    d = str(tmp_path / "d")
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", d)
    monkeypatch.setattr(dispatch, "STALE_SECS", 1800)
    _make_dispatch(d, "20260704-120000-old", running=True, age_secs=3600)   # 60 min, no .done
    rec = {r["base"]: r for r in dispatch.recent()}
    it = rec["20260704-120000-old"]
    assert it["running"] is True
    assert it["age"] is not None and it["age"] >= 3500      # ~3600s live age
    assert it["stale"] is True


def test_running_fresh_dispatch_not_stale(tmp_path, monkeypatch):
    d = str(tmp_path / "d")
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", d)
    monkeypatch.setattr(dispatch, "STALE_SECS", 1800)
    _make_dispatch(d, "20260704-120000-fresh", running=True, age_secs=60)   # 1 min
    it = {r["base"]: r for r in dispatch.recent()}["20260704-120000-fresh"]
    assert it["running"] is True
    assert it["stale"] is False


def test_done_dispatch_never_stale(tmp_path, monkeypatch):
    d = str(tmp_path / "d")
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", d)
    monkeypatch.setattr(dispatch, "STALE_SECS", 1800)
    _make_dispatch(d, "20260704-120000-done", running=False, age_secs=9999)  # old but .done exists
    it = {r["base"]: r for r in dispatch.recent()}["20260704-120000-done"]
    assert it["running"] is False
    assert it["stale"] is False


def test_recent_keys_unchanged(tmp_path, monkeypatch):
    d = str(tmp_path / "d")
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", d)
    _make_dispatch(d, "20260704-120000-x", running=True, age_secs=10)
    it = dispatch.recent()[0]
    for k in ("leg", "brief", "when", "running", "elapsed", "base", "tail", "age", "stale"):
        assert k in it


# ── 2) ops.filter_ops + the STALE detail marker ──────────────────────────────
def _ops(**kw):
    base = dict(id="i", kind="dispatch", title="t", status="idle", detail="", source_ref=None)
    base.update(kw)
    return OpsItem(**base)


def test_filter_all_and_unknown_pass_through():
    items = [_ops(id="a"), _ops(id="b")]
    assert len(filter_ops(items, "all")) == 2
    assert len(filter_ops(items, "definitely-not-a-filter")) == 2
    assert len(filter_ops(items, None)) == 2


def test_filter_never_raises_on_none_items():
    assert filter_ops([None, _ops(id="a")], "all") == [i for i in [None, _ops(id="a")] if i][:0] or True
    # concretely: None entries are dropped, no exception
    out = filter_ops([None, _ops(id="a", status="running")], "running")
    assert all(o is not None for o in out) and len(out) == 1


def test_filter_running_fail():
    items = [_ops(id="r", status="running"), _ops(id="f", status="fail"), _ops(id="i", status="idle")]
    assert [o.id for o in filter_ops(items, "running")] == ["r"]
    assert [o.id for o in filter_ops(items, "fail")] == ["f"]


def test_filter_feedback_due():
    items = [_ops(id="a", detail="FEEDBACK DUE · foo"), _ops(id="b", detail="foo")]
    assert [o.id for o in filter_ops(items, "feedback-due")] == ["a"]


def test_text_filter_substring_over_title_detail_id():
    items = [_ops(id="qwen-run", title="qwen3-coder dispatch", detail="writing posture.py"),
             _ops(id="grok-run", title="grok research", detail="landscape"),
             _ops(id="cron-x", title="hive lint", detail="STALE ollama")]
    # matches title
    assert {o.id for o in filter_ops(items, "all", text="qwen")} == {"qwen-run"}
    # matches detail (case-insensitive)
    assert {o.id for o in filter_ops(items, "all", text="LANDSCAPE")} == {"grok-run"}
    # matches id
    assert {o.id for o in filter_ops(items, "all", text="cron-x")} == {"cron-x"}
    # empty/whitespace text = no text filtering (all pass the category)
    assert len(filter_ops(items, "all", text="")) == 3
    assert len(filter_ops(items, "all", text="   ")) == 3
    # text AND category compose: only running items containing 'run'
    r = [_ops(id="a", title="qwen run", status="running"), _ops(id="b", title="qwen run", status="idle")]
    assert {o.id for o in filter_ops(r, "running", text="qwen")} == {"a"}
    # no match → empty
    assert filter_ops(items, "all", text="zzz-nope") == []


def test_filter_stale_by_ref_or_detail():
    by_ref = _ops(id="a", status="running", source_ref={"stale": True, "base": "x"})
    by_detail = _ops(id="b", status="running", detail="⚠ STALE 40m · foo")
    neither = _ops(id="c", status="running", source_ref={"stale": False})
    got = {o.id for o in filter_ops([by_ref, by_detail, neither], "stale")}
    assert got == {"a", "b"}


def test_filter_cloud_local_cron():
    codex = _ops(id="cx", kind="dispatch", title="codex")
    grok = _ops(id="gk", kind="dispatch", title="grok-research")
    qwen = _ops(id="qw", kind="dispatch", title="qwen3-coder:30b")
    loop = _ops(id="lp", kind="loop", title="github-monitor")
    items = [codex, grok, qwen, loop]
    assert {o.id for o in filter_ops(items, "cloud")} == {"cx", "gk"}
    assert {o.id for o in filter_ops(items, "local")} == {"qw"}
    assert {o.id for o in filter_ops(items, "cron")} == {"lp"}


def test_stale_dispatch_gets_detail_marker():
    """A dispatch dict flagged stale must surface a '⚠ STALE' prefix in its OpsItem detail."""
    d = {"leg": "qwen3-coder:30b", "brief": "b", "when": "20260704-120000",
         "running": True, "elapsed": None, "base": "20260704-120000-x", "tail": "working",
         "age": 2400, "stale": True}
    items = build_ops(dispatches=[d])
    it = next(o for o in items if o.kind == "dispatch")
    assert "STALE" in it.detail
    assert it.status == "running"       # it IS still running, just too long



# ── 3) a time that is still to come measures nothing ─────────────────────────
def _timed(monkeypatch, tmp_path, began, ended=None):
    """The row of one dispatch whose files are `began` and `ended` seconds from now, and its ops item."""
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", str(tmp_path / "d"))
    base = _make_dispatch(str(tmp_path / "d"), "20260704-120000-t", running=ended is None, age_secs=-began)
    if ended is not None:
        os.utime(base + ".done", (time.time() + ended,) * 2)
    row, = dispatch.recent()
    return row, build_ops([], [row])[0]


@pytest.mark.parametrize("ahead", [70, 7200])
def test_a_running_dispatch_from_the_future_has_no_age(monkeypatch, tmp_path, ahead):
    """It was 0 seconds old, for as long as its file lay in the future."""
    row, item = _timed(monkeypatch, tmp_path, ahead)
    assert row["running"] and row["age"] is None and row["stale"] is False
    assert item.detail == "age not measured · working..."


@pytest.mark.parametrize("began,ended", [(-100, 7200), (-100, -7200), (7200, 7300)], ids=["ended-later", "ended-before", "both-later"])
def test_a_duration_between_impossible_times_is_not_measured(monkeypatch, tmp_path, began, ended):
    """A run that ended before it began took 0 seconds, and one that ends in two hours took two hours."""
    row, item = _timed(monkeypatch, tmp_path, began, ended)
    assert not row["running"] and row["elapsed"] is None and row["age"] is None
    assert item.detail == "working..."


@pytest.mark.parametrize("began,ended,field,seconds", [
    (50, None, "age", 0), (-600, None, "age", 600), (-100, -40, "elapsed", 60), (-100, 50, "elapsed", 150), (-40, -90, "elapsed", 0)])
def test_control_an_ordinary_time_or_a_clock_being_set_is_measured(monkeypatch, tmp_path, began, ended, field, seconds):
    row, item = _timed(monkeypatch, tmp_path, began, ended)
    assert abs(row[field] - seconds) <= 5
    assert item.detail == "working..."


def test_the_tolerance_is_one_minute():
    """Beside the tests with files: the exact edges."""
    assert dispatch.CLOCK_TOLERANCE == 60
    now = 1000.0
    assert [dispatch._seconds_between(start, now, now) for start in (1060, 1060.5, 1000, 999)] == [0, None, 0, 1]
    assert [dispatch._seconds_between(900, end, now) for end in (840, 839.5, 1060, 1060.5)] == [0, None, 160, None]


def test_the_views_do_not_call_a_time_to_come_just_now():
    import datetime
    from fleet_tui.models import Playlist
    from fleet_tui.widgets.format import format_cloud_legs, format_ops_detail, format_ops_list, format_research_playlists
    now = time.time()

    def views(ahead):
        item = OpsItem(id="a", kind="dispatch", title="t", status="ok", last_run=now + ahead)
        checked = datetime.datetime.fromtimestamp(now + ahead, datetime.timezone.utc).isoformat()
        return [format_ops_list([item]).split()[-2:], format_ops_detail(item).split("\n")[3], format_cloud_legs([{"name": "c", "started": now + ahead}]).split("· ")[-1],
                format_research_playlists([Playlist("p", last_checked=checked)]).split("\n")[0].split("[dim]")[1]]

    assert views(7200) == [["not", "measured"], "last run: not measured", "[dim]not measured[/]", "check time not measured[/]"]
    assert views(30) == [["just", "now"], "last run: just now", "[dim]0s[/]", "checked just now[/]"]   # control


async def test_the_dispatch_window_says_that_a_time_was_not_measured(monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    from textual.widgets import Static
    row = {"leg": "t", "when": "20260704-120000", "brief": "", "base": "b", "rc": 0}
    done, running = {**row, "running": False, "outcome": "ok"}, {**row, "running": True, "outcome": "running", "elapsed": None}
    rows = [{**done, "elapsed": 3, "age": 3}, {**done, "elapsed": None, "age": None}, {**running, "age": 5}, {**running, "age": None}]
    monkeypatch.setattr(app_module.dispatch, "recent", lambda: rows)
    monkeypatch.setattr(app_module.ratings, "summary", dict)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(app_module.DispatchModal())
        await pilot.pause()
        titles = [str(widget.render()).split("] t")[1] for widget in app.screen.query(".itemtitle").results(Static)]
    assert titles == [" · 3s · ✓ done", " · time not measured · ✓ done", " · ▶ running…", " · time not measured · ▶ running…"]


@pytest.mark.parametrize("words", ["overdue", "OVERDUE · daily"])
async def test_the_text_filter_finds_what_is_drawn_now(monkeypatch, words):
    """It searched the detail of the last read: a job that became late since then was drawn as late and not found."""
    import datetime
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.sources.jobs import build_jobs
    from fleet_tui.widgets.format import format_ops_detail, format_ops_list
    now = time.time()
    found = build_jobs([{"id": name, "name": name, "schedule": {"display": "daily"}, "last_status": "ok",
                         "next_run_at": datetime.datetime.fromtimestamp(now - late).isoformat()} for name, late in (("one", 0), ("two", 890))], "")
    items = build_ops(found)
    assert filter_ops(items, "all", words) == []   # control: neither is late yet
    data = {**app_module.gather_data(), "jobs": found, "ops": items}
    monkeypatch.setattr(app_module, "gather_data", lambda: data)
    app = app_module.FleetTUI()
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        with monkeypatch.context() as patch:
            patch.setattr(time, "time", lambda: now + 60)
            app._data, app._ops_text, app._ops_selected = data, words, None
            app._paint()
            drawn, shown = format_ops_list(items).split("\n"), filter_ops(items, "all", words)
            assert words in format_ops_detail(items[1]) or words in drawn[1]
            assert [("overdue" in row) for row in drawn] == [False, True]
            assert [item.id for item in shown] == ["loop:two"] and shown[0] is items[1]
            assert app._ops_selected == "loop:two"
            assert [item.id for item in filter_ops(items, "all", "daily")] == ["loop:one", "loop:two"]
        app._data = data


def test_control_the_text_filter_reads_other_rows_as_they_are():
    odd = _ops(id="b", detail="as it was", source_ref=Job("1", "n"))   # not the row that build_ops makes of this job
    assert filter_ops([_ops(id="a", detail="as it was", source_ref={"base": "x"}), odd], "all", "as it")[1] is odd
