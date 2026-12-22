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


async def test_a_tick_while_the_app_closes_ends_quietly():
    """The panels go before the timers do."""
    import fleet_tui.app as app_module
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply(_filled(app_module))
        await app.query("TabbedContent").remove()
        app._paint()
        assert not app.query("#jobs")
