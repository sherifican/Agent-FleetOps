"""Live integration test — runs the real Textual app via the pilot, against REAL fleet state.

Formalizes the Phase-D live smoke. Uses Textual's run_test() (asyncio_mode=auto in pyproject).
The focus lock is pointed at a tmp path so pressing 'f' never touches the real watchers.lock.
"""
import os
import re
import stat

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


@pytest.mark.parametrize("odd", [["odd"], "odd", 7, True, None], ids=repr)
def test_a_part_of_posture_that_is_no_object_is_no_alert_and_hides_none(odd):
    """The tick of the animation asks this outside every try, and an exception there ends the app."""
    from fleet_tui.app import _posture_attention
    alerts = {"backup": {"alert_pending": True}, "supply": {"alert_pending": None}, "upstream": {"critical": ["x"]}}
    assert _posture_attention(odd) is False
    assert _posture_attention(dict.fromkeys(alerts, odd)) is False
    for part in alerts:   # the only alert stands before, between and behind odd sections
        assert _posture_attention({**dict.fromkeys(alerts, odd), part: alerts[part]}) is True


async def test_an_operations_row_without_an_id_ends_nothing():
    """The timer of the animation called this, and an exception in a timer ends the app."""
    from types import SimpleNamespace
    import fleet_tui.app as app_module
    from fleet_tui.models import InboxItem, OpsItem
    filled = _filled(app_module)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._data = {**filled, "ops": [OpsItem("first", "loop", "x", "ok"), OpsItem("second", "loop", "y", "ok")]}
        app._ops_selected = "gone"
        app._paint()
        assert app._ops_selected == "first"   # control
        app._ops_selected = "second"
        shown = []
        for name, paint in (("by-paint", app._paint), ("by-tick", app._cosmetic_tick)):
            app._data = {**filled, "ops": [SimpleNamespace(title="no id")], "inbox": [InboxItem("dep", name)]}
            assert app._anything_active()   # or the tick would paint nothing
            paint()
            shown.append(_panels(app)["inbox"])
        assert app._ops_selected == "second"
        app._data = filled
    assert shown == ["[•] by-paint - ", "[•] by-tick - "]   # the last panel before the row is looked at


@pytest.mark.parametrize("found,alerts,colour", [
    ({}, [], "palegreen"), ({"critical_caps": [{"cap": "c", "ok": True}]}, [], "palegreen"),
    ({"critical_caps": [{"cap": "c", "ok": False}]}, [], "palegreen"),   # as before: the line in the panel is red
    ({"caps_unread": True}, [], "yellow"), ({"critical_caps": [{"cap": "b", "ok": True}, {"cap": "c", "ok": None}]}, [], "yellow"),
    ({"no_doctor": True}, [], "gray"), ({"no_doctor": True}, ["down"], "red"), ({"caps_unread": True}, ["down"], "red"), ({"critical_caps": [{"cap": "c", "ok": None}]}, ["down"], "red"), ({}, ["down"], "red")])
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


# ---- what must stay as it was ----

def _ordinary(app_module):
    """One ordinary snapshot, nothing in it odd, late or unread. No value in it depends on the time of the run."""
    from fleet_tui.models import FleetBox, HealthSnapshot, InboxItem, Job, LoadedModel, ModelState, Playlist, ThroughputRow
    from fleet_tui.sources import ops
    jobs = [Job("1", "nightly", schedule="daily", last_status="ok"), Job("2", "watch", schedule="every 3hrs", last_status="unknown"),
            Job("3", "hourly", schedule="hourly", last_status="fail"), Job("4", "now", schedule="daily", last_status="ok", running=True),
            Job("", "backup.sh", "systemcron", "0 4 * * *", command="backup.sh")]
    dispatches = [{"base": "a", "leg": "codex", "when": "10:00", "brief": "a brief", "running": False, "ok": True}]
    model = ModelState("small:7b", loaded=True, gb=4.5)
    return {**app_module.gather_data(), "research_playlists": [Playlist("talks")], "jobs": jobs, "dispatches": dispatches,
            "ops": ops.build_ops(jobs, dispatches), "models": [model, ModelState("big:30b", gb=18.6)],
            "boxes": [FleetBox("local")], "models_by_box": {"local": [model]},
            "throughput": {"local": {"small:7b": ThroughputRow("small:7b", 41.5)}},
            "health": HealthSnapshot(
                services={"one": True, "two": False}, loaded=[LoadedModel("small:7b", 4.5)], vram_note="a note",
                critical_caps=[{"cap": "ollama", "ok": True, "detail": ""}, {"cap": "harness", "ok": False, "detail": ""}],
                gpu=[{"used": 4000, "total": 16000, "temp": 41, "util": 7}], cpu_temp=50, cpu_util=12, uptime="3d 4h",
                disk_free_gb=500.0, disk_total_gb=2000.0, ram_used_gb=20.0, ram_total_gb=64.0, ram_pct=31),
            "posture": {"backup": {"last": {"ts": "2026-01-02 03:04", "ok": True}, "last_repos_ok": "2026-01-02",
                                   "last_mirror_ok": "2026-01-02"},
                        "supply": {"ts": "2026-01-02", "alerts": 0, "install_hooks": 1, "new_since_last": 0},
                        "upstream": {"checked": "2026-01-02", "behind": 0, "critical": []}},
            "inbox": [InboxItem("dep", "an update", priority="crit", detail="1.0 to 1.1"), InboxItem("hf", "a digest", priority="fyi")]}


async def _painted(monkeypatch, app_module):
    """The markup and the title of every panel and the views of the operations, for the ordinary snapshot, without animation."""
    from fleet_tui.widgets import format as fmt
    app, painted = app_module.FleetTUI(), {}
    async with app.run_test() as pilot:
        await pilot.pause()
        data = _ordinary(app_module)
        app._fx, app._alerts, app._data = False, set(), data
        update = Static.update
        with monkeypatch.context() as patch:
            patch.setattr(Static, "update", lambda self, text="", **more: (painted.update({self.id or getattr(self.parent, "id", None): text}), update(self, text, **more))[1])   # a panel's text is in a Static inside it
            app._paint()
        found = {pid: (painted[pid], app.query_one("#" + pid).border_title) for pid in SHOWN}
    items = data["ops"]
    found["ops"] = (fmt.format_ops_list(items, items[0].id), fmt.format_ops_summary(items), *map(fmt.format_ops_detail, items))
    return found


# What _painted() gives on a978cb1, the published version before these changes: written by a run of it on that source, and
# not by the code under test.
ORDINARY = {'research_playlists': ('[cyan]▶ check[/]  [b]talks[/]   [dim]never checked[/]\n'
                        '[dim]click a playlist → the orchestrator checks it for new videos + stages them for the '
                        'research team[/]',
                        '▼ RESEARCH PLAYLISTS (1)'),
 'health': ('one [green]up[/]\n'
            'two [red]DOWN[/]\n'
            'gpu0: [palegreen]3.9[/]/15.6GB [palegreen]41°C[/] [palegreen]7%[/]\n'
            'cpu [palegreen]50°C[/] [palegreen]12%[/]\n'
            'disk: [palegreen]500[/]/2000GB free\n'
            'ram: [palegreen]20.0[/]/64.0GB (31%)\n'
            'loaded: [magenta]small:7b[/] 4.5GB\n'
            'vram: a note\n'
            'critical: ollama [green]ok[/], harness [red]FAIL[/]\n'
            'up 3d 4h  ·  Xid: none',
            '▼ HEALTH  (body / x = failures)'),
 'models': ('[b]▶ IN-FLIGHT (0)[/b]               [b]◍ LOADED (1)[/b]                  [b]○ IDLE '
            '(1)[/b]                    \n'
            '—                             ◍ [gold]small:7b[/] 4.5GB              ○ 1 on disk\n'
            '[b]local MODELS[/b]\n'
            '◍ [gold]small:7b[/] [dim]idle[/] [dim]41.5 tok/s[/]\n'
            '[dim]☁ cloud: none active[/]\n'
            '[b]local RECEIPTS[/b]\n'
            '[dim]n/a[/]\n'
            '[b]LANES[/b]\n'
            '[dim]n/a[/]\n'
            '[dim]downloads: n/a[/]',
            '▼ MODELS'),
 'jobs': ('[green]OK[/] nightly  [cyan]daily[/]\n'
          '   watch  [cyan]every 3hrs[/]\n'
          '[red]!![/] hourly  [cyan]hourly[/]\n'
          '[yellow]▶ [/] now  [cyan]daily[/]\n'
          '   backup.sh  [gray]0 4 * * *[/]',
          '▼ JOBS (5) · body / o = output'),
 'posture': ('backup [green]✓[/] last 2026-01-02 03:04\n'
             '  repos ✓ 2026-01-02   mirror ✓ 2026-01-02\n'
             'supply 2026-01-02 · [green]alerts:0[/] · hooks:1 · new:0\n'
             '[green]upstream: all current[/]',
             '▼ POSTURE · body = alerts'),
 'inbox': ('[!] an update - 1.0 to 1.1\n[.] a digest - ', '▼ INBOX (2) · body / i = detail'),
 'ops': ('▸ ↻ [yellow]▶[/]   [b yellow]now[/]                                  running…\n'
         '  ↻ [green]OK[/]  nightly                              daily\n'
         '  ↻     watch                                every 3hrs\n'
         '  ↻ [red]!![/]  hourly                               hourly\n'
         '  ↻ [cyan]~[/]   backup.sh                            0 4 * * *\n'
         '  →     codex',
         '[b]6[/b] ops   [yellow]▶ 1 running[/]   [cyan]~ 1 scheduled[/]   [green]1 ok[/]   [red]1 fail[/]   [dim]5 '
         'loops · 1 dispatch[/]',
         'kind: loop\n'
         'title: now\n'
         'status: [yellow]running[/]\n'
         'last run: never\n'
         'schedule: daily\n'
         'last exit: ok\n'
         'daily\n'
         'source: 4 · cron',
         'kind: loop\n'
         'title: nightly\n'
         'status: [green]ok[/]\n'
         'last run: never\n'
         'schedule: daily\n'
         'last exit: ok\n'
         'daily\n'
         'source: 1 · cron',
         'kind: loop\ntitle: watch\nstatus: idle\nlast run: never\nschedule: every 3hrs\nevery 3hrs\nsource: 2 · cron',
         'kind: loop\n'
         'title: hourly\n'
         'status: [red]fail[/]\n'
         'last run: never\n'
         'schedule: hourly\n'
         'last exit: fail\n'
         'hourly\n'
         'source: 3 · cron',
         'kind: loop\n'
         'title: backup.sh\n'
         'status: [cyan]scheduled[/]\n'
         'last run: never\n'
         'schedule: 0 4 * * *\n'
         'command: backup.sh\n'
         '0 4 * * *\n'
         'source: systemcron',
         'kind: dispatch\ntitle: codex\nstatus: idle\nlast run: never\nbrief: a brief\na brief\nsource: codex · a')}


async def test_control_ordinary_values_look_as_before_to_the_byte(monkeypatch):
    import fleet_tui.app as app_module
    assert await _painted(monkeypatch, app_module) == ORDINARY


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


# ---- what stands in the place of the theme file ----

def _place(path, how):
    if path.is_symlink() or path.exists():
        path.unlink()
    other = path.parent / "other"
    if how == "pipe":
        os.mkfifo(path)
    elif how == "link-to-a-pipe":
        os.mkfifo(other)
    elif how == "folder":
        path.mkdir()
    elif how == "link":
        other.write_text("nord")
    else:
        path.write_text("nord")
    if how.startswith("link"):
        path.symlink_to(other)


async def _with_theme_file(tmp_path, monkeypatch, how, when, placed=lambda path: None):
    """The theme after the start and the one in the header after a refresh, with `how` in the place of the theme file; and
    whether the monitor waited for it. A thread then opens the pipe from its other side, so that the test itself ends.
    `placed` is called with the path as soon as `how` stands there."""
    import threading
    import fleet_tui.app as app_module
    path, done, held = tmp_path / "theme", threading.Event(), []
    path.write_text("nord")
    monkeypatch.setattr(app_module, "THEME_FILE", str(path))

    def free():
        while not done.wait(0.05 if held else 10):
            held.append(how)
            os.close(os.open(path, os.O_RDWR | os.O_NONBLOCK))
    data = app_module.gather_data()
    if when == "start":
        _place(path, how)
        placed(path)
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    waiter = threading.Thread(target=free, daemon=True)
    waiter.start()
    try:
        async with app.run_test() as pilot:
            await pilot.pause()
            first = app.theme
            if when == "running":
                _place(path, how)
                placed(path)
            app._apply(data)
            app.theme = "gruvbox"
            await pilot.pause()
            return first, app.sub_title.rsplit(" ", 1)[1], bool(held)
    finally:
        done.set()
        waiter.join(5)


@pytest.mark.parametrize("when", ["start", "running"])
@pytest.mark.parametrize("how", ["pipe", "link-to-a-pipe", "folder"])
async def test_a_theme_file_that_is_no_file_holds_neither_the_start_nor_a_refresh(tmp_path, monkeypatch, how, when):
    """A pipe held both until somebody opened its other side. The folder is a control."""
    first, header, held = await _with_theme_file(tmp_path, monkeypatch, how, when)
    assert (first == "nord") is (when == "running") and header == "gruvbox" and not held
    kind = os.lstat(tmp_path / "theme").st_mode
    assert {"pipe": stat.S_ISFIFO, "folder": stat.S_ISDIR}.get(how, stat.S_ISLNK)(kind)   # it is left as it is


@pytest.mark.parametrize("when", ["start", "running"])
@pytest.mark.parametrize("how", ["pipe", "link-to-a-pipe"])
async def test_the_theme_is_not_written_into_a_pipe_that_another_program_reads(tmp_path, monkeypatch, how, when):
    """Without a reader a pipe refuses an open for writing that does not wait. With one it takes it, and what is written arrives."""
    path, readers, before = tmp_path / "theme", [], []

    def which():
        return [(found.st_dev, found.st_ino, found.st_mode) for found in (os.lstat(path), os.stat(path))]   # the link, and the pipe

    def listen(placed):
        readers.append(os.open(placed, os.O_RDONLY | os.O_NONBLOCK))
        before.append(which())
    try:
        first, header, held = await _with_theme_file(tmp_path, monkeypatch, how, when, listen)
        reader, = readers
        assert os.read(reader, 100) == b""
        assert [which()] == before and (first == "nord") is (when == "running") and header == "gruvbox" and not held
        writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)   # control: this reader does get what is written
        os.write(writer, b"x")
        os.close(writer)
        assert os.read(reader, 100) == b"x"
    finally:
        for reader in readers:
            os.close(reader)


@pytest.mark.parametrize("how", ["file", "link"])
async def test_control_a_theme_file_and_a_link_to_one_are_read_and_written(tmp_path, monkeypatch, how):
    assert await _with_theme_file(tmp_path, monkeypatch, how, "start") == ("nord", "gruvbox", False)
    assert (tmp_path / "theme").read_text() == "gruvbox" and (tmp_path / "theme").is_symlink() is (how == "link")


# ---- the theme file is written when the theme changes ----

async def _theme_file_after(monkeypatch, app_module, path, width, *steps):
    """The theme at the start, and after each step how often the file was opened for writing and what it holds then (None: no
    file). A step is a theme to change to, "refresh", or a function."""
    opened, real, found = [], open, []

    def counted(name, mode="r", *args, **options):
        if str(name) == str(path) and "w" in mode:
            opened.append(mode)
        return real(name, mode, *args, **options)
    monkeypatch.setattr(app_module, "THEME_FILE", str(path))
    monkeypatch.setattr(app_module, "open", counted, raising=False)
    data = app_module.gather_data()
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        first = app.theme
        for step in ("start", *steps):
            if callable(step):
                step()
            elif step == "refresh":
                app._apply(data)
            elif step != "start":
                app.theme = step
            await pilot.pause()
            found.append((len(opened), path.read_text() if path.is_file() else None))
            assert app.sub_title.endswith(" · " + app.theme)
            opened.clear()
    return first, found


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("before", ["nord", "", "no-such-theme", None], ids=["a-theme", "empty", "unknown", "missing"])
async def test_the_theme_file_is_written_when_the_theme_changes_and_not_with_a_refresh(tmp_path, monkeypatch, before, width):
    """It was written at the start and with every refresh, once a second."""
    import fleet_tui.app as app_module
    path = tmp_path / "config" / "theme"
    if before is not None:
        path.parent.mkdir()
        path.write_text(before)
    first, found = await _theme_file_after(monkeypatch, app_module, path, width, "refresh", "refresh", "gruvbox", "refresh", "dracula", "refresh",
                                           "gruvbox")
    assert (first == "nord") is (before == "nord")
    assert found == [(0, before)] * 3 + [(1, "gruvbox"), (0, "gruvbox"), (1, "dracula"), (0, "dracula"), (1, "gruvbox")]


async def test_a_theme_that_another_monitor_saved_stays(tmp_path, monkeypatch):
    import fleet_tui.app as app_module
    path = tmp_path / "theme"
    path.write_text("nord")
    _, found = await _theme_file_after(monkeypatch, app_module, path, 120, lambda: path.write_text("dracula"), "refresh")
    assert found == [(0, "nord"), (0, "dracula"), (0, "dracula")]


@pytest.mark.parametrize("back", ["gruvbox", "nord"], ids=["kept", "changed-back"])
async def test_a_theme_that_could_not_be_saved_is_saved_with_a_later_refresh(tmp_path, monkeypatch, back):
    """Also if it was changed back meanwhile: what a failed write left in the file is not known."""
    import fleet_tui.app as app_module
    path = tmp_path / "theme"
    path.write_text("nord")

    def folder():
        path.unlink()
        path.mkdir()
    _, found = await _theme_file_after(monkeypatch, app_module, path, 120, folder, "gruvbox", "refresh", back, path.rmdir, "refresh", "refresh")
    assert [content for _, content in found] == ["nord", None, None, None, None, None, back, back]
    assert [bool(count) for count, _ in found] == [False, False, True, True, back == "nord", False, True, False]


# ---- a note above rows that can be clicked ----

ROWS = ["first", "[/b] second", "third"]


async def _clicked(monkeypatch, app_module, pid, note, width, rows=ROWS, lines=8):
    """For the first `lines` lines of the panel: the text on the screen, and what a click on it opens, "" for nothing."""
    from fleet_tui.models import Job, Playlist
    data = {**app_module.gather_data(), "path_notices": {pid: note, "health": "[dim]not configured: disk_path[/]"},
            "jobs": [Job(str(number), name) for number, name in enumerate(rows)], "research_playlists": [Playlist(name) for name in rows]}
    app, taken = app_module.FleetTUI(), []
    app.refresh_panels = lambda: None
    app.action_show_jobs = lambda: taken.append("the output of all jobs")
    app.request_playlist_check = lambda playlist: taken.append(playlist.name)
    monkeypatch.setattr(app, "push_screen", lambda screen: taken.append(screen._job.name) if isinstance(screen, app_module.JobDetailModal) else None)
    found = []
    async with app.run_test(size=(width, 40)) as pilot:
        await pilot.pause()
        app._apply(data)
        panel = app.query_one("#" + pid)
        for other in app_module.FleetTUI.PANEL_TITLES:
            if other != pid:
                app._toggle_section(other)
        await pilot.pause()
        for y in range(1, lines + 1):
            line = app.screen._compositor.render_strips()[panel.region.y + y].crop(panel.region.x, panel.region.right)   # as it stands on the screen
            taken.clear()
            await pilot.click("#" + pid, offset=(6, y))
            await pilot.pause()
            found.append((line.text.strip(" │"), *(taken or [""])))
    return found


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("notes", [0, 1, 2])
@pytest.mark.parametrize("pid", ["jobs", "research_playlists"])
async def test_a_click_takes_the_row_it_is_on_under_a_note(monkeypatch, pid, notes, width):
    """A click on the first row took the second, and one on the note the first. Without a note it is a control."""
    import fleet_tui.app as app_module
    from fleet_tui import paths
    keys = ["hermes_cron_dir", "curation_dir"][:notes]
    found = await _clicked(monkeypatch, app_module, pid, paths.notice(keys), width)
    assert [text for text, _ in found[:notes]] == [f"not configured: {key}" for key in keys]
    assert [(name in text, taken) for name, (text, taken) in zip(ROWS, found[notes:])] == [(True, name) for name in ROWS]
    beside = {"jobs": "the output of all jobs", "research_playlists": ""}[pid]   # as before for a click under the rows
    assert {taken for _, taken in found[:notes] + found[notes + len(ROWS):]} == {beside}


# Each row in letters of its own, so that every line of the screen says whose it is.
WRAPPED = {"one-word": ["a" * 250, "b" * 3, "c" * 250, "d" * 3], "words": ["b", "aaaa " * 60, "d", "cc " * 90], "two-cells": ["漢" * 130, "b", "é" * 250, "d"]}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("notes", [0, 1])
@pytest.mark.parametrize("rows", WRAPPED.values(), ids=WRAPPED)
@pytest.mark.parametrize("pid", ["jobs", "research_playlists"])
async def test_a_click_takes_the_row_it_is_on_under_a_row_that_is_wrapped(monkeypatch, pid, rows, notes, width):
    """A click on the second line of a row took the next row, and every row below was off by as many lines."""
    import fleet_tui.app as app_module
    from fleet_tui import paths
    found = await _clicked(monkeypatch, app_module, pid, paths.notice(["curation_dir"][:notes]), width, rows, 16)
    lines, rest = found[notes:], {"jobs": "the output of all jobs", "research_playlists": ""}[pid]
    # What stands beside the name: the mark, and the last check. A line with none of the name belongs to the row above it, and one
    # with the mark alone to the row below.
    texts = [re.sub(r"^▶ check|\b(never|checked)\b", "", text).strip() for text, _ in lines]
    named = {at: row for at, text in enumerate(texts) for row in rows if text and set(text) <= set(row)}
    end = next((at for at, (text, _) in enumerate(lines) if text.startswith("click a playlist")), max(named) + 1)   # the first line below the rows
    whose = [named.get(at) or named.get(at + 1 if lines[at][0].strip() == "▶ check" else at - 1) for at in range(end)]
    assert list(dict.fromkeys(whose)) == rows and len(whose) > len(rows)
    assert [taken for _, taken in lines] == whose + [rest] * (len(lines) - end) and len(lines) > end
    assert {taken for _, taken in found[:notes]} <= {rest}


@pytest.mark.parametrize("width", [80, 120, 200])
async def test_a_click_on_a_line_with_only_the_last_check_takes_the_row_above_it(monkeypatch, width):
    import fleet_tui.app as app_module
    rows = [name * (width - 4 - len("▶ check  ")) for name in "ad"]   # the name fills the first line
    rows.insert(1, "b")
    found = await _clicked(monkeypatch, app_module, "research_playlists", "", width, rows, 6)
    first = [f"▶ check  {row}" for row in rows]
    assert [(text.strip(), taken) for text, taken in found[:5]] == [
        (first[0], rows[0]), ("never checked", rows[0]), (first[1] + "   never checked", "b"), (first[2], rows[2]), ("never checked", rows[2])]
    assert found[5][0].startswith("click a playlist") and found[5][1] == ""   # the first line below the last row
