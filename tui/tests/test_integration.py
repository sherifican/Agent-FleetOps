"""Live integration test — runs the real Textual app via the pilot, against REAL fleet state.

Formalizes the Phase-D live smoke. Uses Textual's run_test() (asyncio_mode=auto in pyproject).
The focus lock is pointed at a tmp path so pressing 'f' never touches the real watchers.lock.
"""
import pytest
from textual.widgets import Static


async def test_app_mounts_and_toggles_focus(tmp_path, monkeypatch):
    # never touch the configured curation directory’s live watchers.lock
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))
    from fleet_tui.app import FleetTUI
    from fleet_tui.sources import focus

    app = FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        # all four panels are mounted
        for pid in ("research_playlists", "health", "jobs", "inbox"):
            assert app.query_one(f"#{pid}", Static) is not None

        # 'f' toggles focus (writes/removes the tmp lock) and flips back
        before = focus.is_on()
        await pilot.press("f")
        await pilot.pause()
        assert focus.is_on() is (not before)
        await pilot.press("f")
        await pilot.pause()
        assert focus.is_on() is before


async def test_panels_populate_from_live_sources(tmp_path, monkeypatch):
    """Let the thread-worker refresh run and assert the panels render non-empty content."""
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))
    import asyncio
    from fleet_tui.app import FleetTUI

    app = FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        await asyncio.sleep(2.5)  # thread worker gathers (health shells out)
        await pilot.pause()
        # research-playlists panel renders (its hint line always contains "playlist") — proves the refresh reached the widget
        assert "playlist" in str(app.query_one("#research_playlists", Static).render()).lower()


async def test_inbox_click_opens_detail_modal(tmp_path, monkeypatch):
    """Clicking the inbox panel opens the pending-items detail modal (owner ask)."""
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))
    from fleet_tui.app import FleetTUI, DetailModal
    app = FleetTUI()
    # large enough that all 4 panels (incl. the tall JOBS list) fit + INBOX is on-screen to click
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        # click the BODY (offset y>0) — clicking the title row (y==0) now toggles collapse instead
        await pilot.click("#inbox", offset=(5, 3))
        await pilot.pause()
        assert isinstance(app.screen_stack[-1], DetailModal)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen_stack[-1], DetailModal)


async def test_section_collapse_toggle(tmp_path, monkeypatch):
    """Clicking a panel's TITLE ROW (y==0) collapses it (and re-clicking restores) — the fill/share layout."""
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))
    from fleet_tui.app import FleetTUI
    app = FleetTUI()
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        assert not app._is_collapsed("jobs")
        await pilot.click("#jobs", offset=(2, 0))          # title row → collapse
        await pilot.pause()
        assert app._is_collapsed("jobs") and app.query_one("#jobs").has_class("collapsed")
        await pilot.click("#jobs", offset=(2, 0))          # title row again → restore
        await pilot.pause()
        assert not app._is_collapsed("jobs") and not app.query_one("#jobs").has_class("collapsed")


async def test_focus_help_and_palette(tmp_path, monkeypatch):
    """The focus-help modal opens, and the command palette exposes the focus commands with help."""
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))
    from fleet_tui.app import FleetTUI, FocusHelpModal, FleetCommands
    app = FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_focus_help()
        await pilot.pause()
        assert isinstance(app.screen_stack[-1], FocusHelpModal)
        # palette provider yields the focus commands (broadened to the full fleet-action set in v3.16)
        prov = FleetCommands(app.screen)
        hits = [h async for h in prov.search("focus")]
        assert len(hits) == 2
        assert all(h.help for h in hits)  # each has a description
        # the broadened palette also surfaces dispatch/passback/models actions, each with help
        disc = [h async for h in prov.discover()]
        names = " | ".join(str(h.display) if hasattr(h, "display") else "" for h in disc)
        assert len(disc) >= 12
        for kw in ("Dispatch", "Passback", "Inbox", "Models"):
            assert kw in names
        assert all(h.help for h in disc)


async def test_theme_persists_across_reopen(tmp_path, monkeypatch):
    """Changing the theme saves it; a fresh app instance restores it (Textual doesn't persist by default)."""
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))
    import fleet_tui.app as A
    monkeypatch.setattr(A, "THEME_FILE", str(tmp_path / "theme"))
    app1 = A.FleetTUI()
    async with app1.run_test() as pilot:
        await pilot.pause()
        target = next(t for t in app1.available_themes if t != app1.theme)
        app1.theme = target
        await pilot.pause()
    app2 = A.FleetTUI()
    async with app2.run_test() as pilot:
        await pilot.pause()
        assert app2.theme == target


# ---- one refresh at a time, and one panel at a time ----

def _filled(app_module):
    """The empty snapshot of conftest.py with one name in every panel."""
    from fleet_tui.models import HealthSnapshot, InboxItem, Job, LoadedModel, ModelState, Playlist
    return {**app_module.gather_data(), "research_playlists": [Playlist("a-playlist")], "jobs": [Job("1", "a-job")],
            "health": HealthSnapshot(loaded=[LoadedModel("a-loaded")]), "models": [ModelState("a-model", loaded=True)],
            "posture": {"backup": {"last": {"ts": "a-backup", "ok": True}}}, "inbox": [InboxItem("dep", "an-item")]}


SHOWN = {"research_playlists": "a-playlist", "health": "a-loaded", "models": "a-model", "jobs": "a-job",
         "posture": "a-backup", "inbox": "an-item"}


def _panels(app):
    return {pid: str(app.query_one("#" + pid, Static).render()) for pid in SHOWN}


async def _until(pilot, true, seconds=5.0):
    import asyncio
    import time
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        await asyncio.sleep(0.02)
        await pilot.pause()
    return true()


async def test_a_slow_refresh_has_no_second_one_beside_it(monkeypatch):
    """The timer started one every second; the slow one then put its old data over the newer data."""
    import threading
    import fleet_tui.app as app_module
    from fleet_tui.models import Job
    empty, release, running, most, calls = app_module.gather_data(), threading.Event(), [], [], []

    def slow_first():
        number = len(calls) + 1
        calls.append(number)
        running.append(number)
        most.append(len(running))
        if number == 1:
            release.wait(10)
        running.remove(number)
        return {**empty, "jobs": [Job("1", f"read-{number}")]}

    monkeypatch.setattr(app_module, "gather_data", slow_first)
    seen = []
    apply = app_module.FleetTUI._apply
    monkeypatch.setattr(app_module.FleetTUI, "_apply", lambda self, data: (seen.append(data["jobs"][0].name), apply(self, data)))
    app = app_module.FleetTUI()
    try:
        async with app.run_test() as pilot:
            assert await _until(pilot, lambda: calls)
            for _ in range(3):
                app.refresh_panels()
                await pilot.pause()
            await _until(pilot, lambda: len(calls) > 1, 0.5)
            beside = list(calls)
            release.set()
            assert await _until(pilot, lambda: "read-1" in seen)
            app.refresh_panels()   # control: the next one runs
            assert await _until(pilot, lambda: len(seen) > 1)
    finally:
        release.set()
    assert beside == [1] and max(most) == 1
    assert seen == [f"read-{number + 1}" for number in range(len(seen))]


@pytest.mark.parametrize("broken,formatter", [
    ("research_playlists", "format_research_playlists"), ("health", "format_health"), ("models", "format_downloads"),
    ("jobs", "format_jobs"), ("posture", "format_posture"), ("inbox", "format_inbox")])
async def test_a_panel_that_cannot_be_drawn_says_so_and_the_others_are_drawn(monkeypatch, broken, formatter):
    """Everything after the panel that raised kept its old text, and nothing said why."""
    import fleet_tui.app as app_module
    filled = _filled(app_module)

    def fails(*args, **kwargs):
        raise ValueError("odd [/x] value")

    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply(filled)
        whole = _panels(app)   # control: nothing raises
        app._apply({**filled, **{key: [] for key in ("jobs", "inbox", "models", "research_playlists")}})
        monkeypatch.setattr(app_module.fmt, formatter, fails)
        app._apply(filled)
        text, title = _panels(app), str(app.query_one("#" + broken, Static).border_title)
        app._toggle_section(broken)
        hidden, hidden_title = _panels(app)[broken], str(app.query_one("#" + broken, Static).border_title)
    assert all(SHOWN[pid] in whole[pid] for pid in SHOWN)
    assert text.pop(broken) == "could not be drawn (ValueError: odd [/x] value)"
    assert all(SHOWN[pid] in text[pid] for pid in text), text
    name = broken.replace("_", " ").upper()
    assert title == f"▼ {name} · could not be drawn"
    assert hidden == "" and hidden_title == f"▶ {name} · could not be drawn"


async def test_a_title_that_cannot_be_drawn_costs_only_its_panel():
    """It ended the refresh, and with it the monitor."""
    import fleet_tui.app as app_module
    filled = _filled(app_module)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply({**filled, "jobs": iter(filled["jobs"])})   # has rows and no length
        text = _panels(app)
        app._data = filled   # the animation timer draws what is here
    assert text["jobs"].startswith("could not be drawn (TypeError: ")
    assert SHOWN["posture"] in text["posture"] and SHOWN["inbox"] in text["inbox"]


def test_an_alert_is_enough_whatever_the_rest_of_posture_holds():
    """The tick of the animation asks this outside every try."""
    from fleet_tui.app import _posture_attention
    assert _posture_attention({"backup": {"alert_pending": True}, "supply": ["odd"], "upstream": 7}) is True


async def test_an_operations_row_without_an_id_ends_nothing():
    """The timer of the animation called this, and an exception in a timer ends the app."""
    from types import SimpleNamespace
    import fleet_tui.app as app_module
    from fleet_tui.models import OpsItem
    filled = _filled(app_module)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._data = {**filled, "ops": [OpsItem("first", "loop", "x", "ok"), OpsItem("second", "loop", "y", "ok")]}
        app._ops_selected = "gone"
        app._paint()
        assert app._ops_selected == "first"   # control
        app._ops_selected = "second"
        app._data = {**filled, "ops": [SimpleNamespace(title="no id")]}
        assert app._anything_active()   # or the tick would paint nothing
        app._paint()
        app._cosmetic_tick()
        text = _panels(app)
        assert app._ops_selected == "second"
        app._data = filled
    assert all(SHOWN[pid] in text[pid] for pid in SHOWN)


@pytest.mark.parametrize("found,alerts,colour", [
    ({}, [], "palegreen"), ({"critical_caps": [{"cap": "c", "ok": True}]}, [], "palegreen"),
    ({"critical_caps": [{"cap": "c", "ok": False}]}, [], "palegreen"),   # as before: the line in the panel is red
    ({"caps_unread": True}, [], "yellow"), ({"critical_caps": [{"cap": "b", "ok": True}, {"cap": "c", "ok": None}]}, [], "yellow"),
    ({"caps_unread": True}, ["down"], "red"), ({"critical_caps": [{"cap": "c", "ok": None}]}, ["down"], "red"), ({}, ["down"], "red")])
async def test_the_dot_of_health_is_yellow_while_something_is_not_known(found, alerts, colour):
    """It was green while fleet-doctor could not be read."""
    import re
    import fleet_tui.app as app_module
    from fleet_tui.models import HealthSnapshot
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._data = {**_filled(app_module), "health": HealthSnapshot(**found)}
        app._alerts = set(alerts)
        app._paint()
        title = app.query_one("#health", Static).border_title
    assert re.findall(r"\[(?:b |dim )?(\w+)\]●", title) == [colour]


async def test_a_tick_while_the_app_closes_ends_quietly():
    """The panels go before the timers do."""
    import fleet_tui.app as app_module
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply(_filled(app_module))
        await app.query("TabbedContent").remove()
        app._paint()
        getattr(app, "_show_last_read", app._paint)()
        assert not app.query("#jobs")


# ---- how old the panels are ----

def _lines_with(app, *words):
    texts = [str(widget.render()) for widget in app.query(Static)]
    return [text for text in texts if any(word in text for word in words)]


@pytest.mark.parametrize("how", ["the read hangs", "the timer is gone", "the read raises"])
async def test_panels_that_get_no_new_data_say_so(monkeypatch, how):
    """They kept the last values without a word; a read that raised ended the monitor."""
    import threading
    import fleet_tui.app as app_module
    filled, release, calls = _filled(app_module), threading.Event(), []

    def once():
        calls.append(1)
        if len(calls) > 1:
            if how == "the read raises":
                raise OSError("disk [/x] gone")
            release.wait(10)
        return filled

    monkeypatch.setattr(app_module, "gather_data", once)
    monkeypatch.setattr(app_module, "STALE_SECONDS", 1.5, raising=False)
    if how == "the timer is gone":
        refresh = app_module.FleetTUI.refresh_panels
        monkeypatch.setattr(app_module.FleetTUI, "refresh_panels", lambda self: None if calls else refresh(self))
    app = app_module.FleetTUI()
    try:
        async with app.run_test() as pilot:
            assert await _until(pilot, lambda: SHOWN["jobs"] in _panels(app)["jobs"])
            fresh = _lines_with(app, "STALE")
            await _until(pilot, lambda: _lines_with(app, "STALE"), 4)
            stale, kept = _lines_with(app, "STALE"), _panels(app)
    finally:
        release.set()
    assert fresh == [] and SHOWN["jobs"] in kept["jobs"]
    assert len(stale) == 1 and stale[0].startswith("STALE last good read ") and "s ago)" in stale[0]
    assert ("refresh failed (OSError: disk [/x] gone)" in stale[0]) is (how == "the read raises")


async def test_control_panels_that_are_read_are_not_stale():
    import asyncio
    import fleet_tui.app as app_module
    app = app_module.FleetTUI()
    async with app.run_test(size=(120, 50)) as pilot:
        assert await _until(pilot, lambda: _lines_with(app, "last good read"))
        first = _lines_with(app, "last good read")
        await asyncio.sleep(2.2)
        await pilot.pause()
        later, stale = _lines_with(app, "last good read"), _lines_with(app, "STALE", "failed")
        line, below = app.query_one("#last_read"), app.query_one("#research_playlists")
        assert line.region.height == 1 and line.region.y < below.region.y
    assert stale == [] and first != later


@pytest.mark.parametrize("fails_in", [None, "gather_data", "_apply"])
async def test_the_time_of_the_last_read_is_when_it_had_reached_the_panels(monkeypatch, fails_in):
    """It was when the read began: a read of twelve seconds was old when it came."""
    import time
    from types import SimpleNamespace
    import fleet_tui.app as app_module
    filled, now, bad, reads = _filled(app_module), [100.0], [], []
    monkeypatch.setattr(app_module, "time", SimpleNamespace(
        monotonic=lambda: now[0], strftime=lambda form, *of: f"<{now[0]:.0f}>", time=time.time, localtime=time.localtime))
    monkeypatch.setattr(app_module.FleetTUI, "refresh_panels", lambda self: None)   # only the reads below
    apply = app_module.FleetTUI._apply

    def read():
        now[0] += 12
        if bad and fails_in == "gather_data":
            raise OSError("gone")
        return filled

    def show(self, data):
        now[0] += 5
        if bad and fails_in == "_apply":
            raise OSError("gone")
        apply(self, data)

    monkeypatch.setattr(app_module, "gather_data", read)
    monkeypatch.setattr(app_module.FleetTUI, "_apply", show)
    app = app_module.FleetTUI()

    async def one_read():
        app._read_and_apply()
        await app.workers.wait_for_complete()
        app._show_last_read()
        reads.append((app._last_read, str(app.query_one("#last_read").render())))

    async with app.run_test():
        await one_read()
        bad.append(fails_in)
        await one_read()
    assert reads[0] == ((117.0, "<117>"), "last good read <117>")
    if fails_in is None:
        assert reads[1] == ((134.0, "<134>"), "last good read <134>")
    else:   # not moved
        assert reads[1][0] == reads[0][0] and reads[1][1].startswith("STALE last good read <117> (")
        assert reads[1][1].endswith(" · refresh failed (OSError: gone)")


async def test_before_the_first_read_the_line_says_that_there_was_none(monkeypatch):
    import threading
    import fleet_tui.app as app_module
    release, empty = threading.Event(), app_module.gather_data()
    monkeypatch.setattr(app_module, "gather_data", lambda: release.wait(10) and empty)
    monkeypatch.setattr(app_module, "STALE_SECONDS", 0.5, raising=False)
    app = app_module.FleetTUI()
    try:
        async with app.run_test() as pilot:
            await _until(pilot, lambda: _lines_with(app, "STALE"), 3)
            lines = _lines_with(app, "no read has finished yet")
    finally:
        release.set()
    assert len(lines) == 1 and lines[0].startswith("STALE no read has finished yet (") and "since the start" in lines[0]


async def test_a_refresh_that_works_again_takes_the_reason_away(monkeypatch):
    import fleet_tui.app as app_module
    empty, fails = app_module.gather_data(), [True]

    def read():
        if fails:
            raise OSError("gone")
        return empty

    monkeypatch.setattr(app_module, "gather_data", read)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        assert await _until(pilot, lambda: _lines_with(app, "refresh failed (OSError: gone)"))
        fails.clear()
        assert await _until(pilot, lambda: _lines_with(app, "last good read"))
        assert not _lines_with(app, "refresh failed", "no read")


def test_the_limit_is_ten_refreshes():
    import fleet_tui.app as app_module
    from fleet_tui.widgets.format import format_last_read
    assert (app_module.REFRESH_SECONDS, app_module.STALE_SECONDS) == (1.0, 10.0)
    assert format_last_read(9.9, "10:00:00 AM", 10.0) == "[dim]last good read 10:00:00 AM[/]"
    assert [format_last_read(age, "10:00:00 AM", 10.0) for age in (10, 59.9, 60, 7300, 200_000)] == [
        f"[b red]STALE[/] last good read 10:00:00 AM ({text} ago)" for text in ("10s", "59s", "1m", "2h", "2d")]


@pytest.mark.parametrize("part", ["backup", "supply"])
@pytest.mark.parametrize("state,attention", [({"alert_pending": True}, True), ({"alert_pending": None}, True),
                                             ({"alert_pending": False}, False), ({}, False)],
                         ids=["pending", "unreadable", "none", "no-key"])
async def test_the_posture_title_marks_an_alert_that_could_not_be_read(part, state, attention):
    """None, a flag file that is there and could not be read, looked as quiet as no alert, also in a collapsed panel."""
    import fleet_tui.app as app_module
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._cos = {"cats": {"health": False, "posture": True}}   # the HEALTH dot alone would count as activity
        app._apply({**app_module.gather_data(), "posture": {part: state}})
        title, active = str(app.query_one("#posture", Static).border_title), app._anything_active()
        app._toggle_section("posture")
        collapsed = str(app.query_one("#posture", Static).border_title)
    assert (("attn" in title), ("attn" in collapsed), active) == (attention,) * 3
