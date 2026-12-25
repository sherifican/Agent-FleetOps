"""Panels with more lines than fit: every line can be reached with the wheel and with the keys, a click takes the row on the
screen, and a refresh leaves the place as it is."""
import asyncio
import time

import pytest

from fleet_tui.models import HealthSnapshot, Job
from fleet_tui.sources import inflight

app_module = pytest.importorskip("fleet_tui.app")
from textual.events import MouseScrollDown, MouseScrollUp

SIZES = [(80, 24), (80, 50), (120, 50), (200, 60), (42, 24)]
LONG = "nightly digest " * 14   # wrapped at every width of SIZES but the last word of it is on the screen with a second line


def _jobs(count, long=()):
    return [Job(id=str(n), name=f"job{n:02} {LONG if n in long else ''}".strip(), kind="cron", schedule="", next_run="", last_status="ok",
                last_run="") for n in range(count)]


def _app(monkeypatch, jobs, **more):
    app = app_module.FleetTUI()
    monkeypatch.setattr(app, "refresh_panels", lambda: None)
    data = {**app_module.gather_data(), "path_notices": {}, "jobs": jobs, "health": HealthSnapshot(), "alerts": [], "inbox": [], **more}
    return app, data


async def _draw(app, pilot, data):
    app._fx = False
    app._apply(data)
    await pilot.pause()
    await pilot.pause()


async def _until(pilot, ready, seconds=10):
    """Wait until ready() is true. A slow machine needs longer than any fixed pause; an error of ready() counts as "not yet"."""
    end = time.monotonic() + seconds
    while True:
        await pilot.pause()
        try:
            if ready():
                return
        except Exception:
            pass
        if time.monotonic() >= end:
            return
        await asyncio.sleep(.02)


def _screen(app):
    return ["".join(segment.text for segment in strip) for strip in app.screen._compositor.render_strips()]


def _inside(app, pid):
    """The lines of the panel as they stand on the screen, without the border."""
    region = app.query_one("#" + pid).region
    return [line[region.x + 1:region.right - 1].rstrip() for line in _screen(app)[region.y + 1:region.bottom - 1]]


async def _wheel(pilot, pid, event=MouseScrollDown):
    await pilot._post_mouse_events([event], "#" + pid, offset=(5, 1))
    await pilot.pause()


@pytest.mark.parametrize("width", [42, 80, 200])
async def test_control_the_bar_takes_no_place_from_the_text(monkeypatch, width):
    """A line that just fits stands on one line, with a bar and without, as before; one more character makes it two."""
    for count in (2, 60):
        app, data = _app(monkeypatch, _jobs(count))
        async with app.run_test(size=(width, 50)) as pilot:
            await pilot.pause()
            place = app.query_one("#jobs").region.width - 4   # the border and one column on each side
            for more in (False, True):
                data["jobs"][0].name = "x" * (place - 3 + more)
                await _draw(app, pilot, data)
                assert (_inside(app, "jobs")[1].split()[1:] == ["job01"]) is not more, (count, more)


@pytest.mark.parametrize("way", ["wheel", "keys", "page keys"])
@pytest.mark.parametrize("size", SIZES)
async def test_every_line_of_a_long_panel_can_be_reached(monkeypatch, size, way):
    app, data = _app(monkeypatch, _jobs(20))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        if way != "wheel":
            for _ in range(4):   # the tabs have it first; then the panels from the top
                await pilot.press("tab")
            assert app.focused is app.query_one("#jobs")
        app.animation_level = "none"
        seen = set()
        for _ in range(25):
            seen |= {line.split()[1] for line in _inside(app, "jobs")}
            if way == "wheel":
                await _wheel(pilot, "jobs")
            else:
                await pilot.press("down" if way == "keys" else "pagedown")
                await pilot.pause()
        assert seen == {f"job{n:02}" for n in range(20)}
        seen = set()
        for _ in range(25):   # and back
            seen |= {line.split()[1] for line in _inside(app, "jobs")}
            if way == "wheel":
                await _wheel(pilot, "jobs", MouseScrollUp)
            else:
                await pilot.press("up" if way == "keys" else "pageup")
                await pilot.pause()
        assert seen == {f"job{n:02}" for n in range(20)} and "job00" in _inside(app, "jobs")[0]
        if way == "keys":
            await pilot.press("end")
            await pilot.pause()
            assert "job19" in _inside(app, "jobs")[-1]
            await pilot.press("home")
            await pilot.pause()
            assert "job00" in _inside(app, "jobs")[0]


@pytest.mark.parametrize("size", SIZES)
async def test_a_panel_says_how_much_is_out_of_sight(monkeypatch, size):
    app, data = _app(monkeypatch, _jobs(20))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        fits = len(_inside(app, "jobs"))
        assert jobs.show_vertical_scrollbar and fits < 20
        assert f"more lines: {20 - fits} below" in _screen(app)[jobs.region.bottom - 1]
        await _wheel(pilot, "jobs")
        step = min(2, fits)   # not more than there is on the screen, or a line would be jumped over
        assert f"more lines: {step} above · {20 - fits - step} below" in _screen(app)[jobs.region.bottom - 1]
        jobs.scroll_end(animate=False)
        await pilot.pause()
        assert f"more lines: {20 - fits} above " in _screen(app)[jobs.region.bottom - 1]


def _border(app, jobs):
    return _screen(app)[jobs.region.bottom - 1][jobs.region.x:jobs.region.right]


@pytest.mark.parametrize("width", [15, 16, 20, 24, 26, 27, 28, 30, 34, 36, 37, 38])
async def test_a_narrow_panel_still_says_above_and_below(monkeypatch, width):
    """Textual cuts a text that is too long for the border: under 37 columns `more lines: 50 above · 77 below` lost its end, and
    with it the lines below."""
    app, data = _app(monkeypatch, _jobs(130))
    async with app.run_test(size=(width, 30)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        assert jobs.region.width == width - 2
        for above in (0, 50, jobs.max_scroll_y):
            jobs.scroll_to(y=above, animate=False, immediate=True)
            await pilot.pause()
            below, border = jobs.max_scroll_y - above, _border(app, jobs)
            words = " · ".join(f"{count} {where}" for count, where in ((above, "above"), (below, "below")) if count)
            arrows = " ".join(f"{arrow}{count}" for arrow, count in (("↑", above), ("↓", below)) if count)
            room = width - 8
            said = "more lines: " + words if room >= len(words) + 12 else words if room >= len(words) else arrows
            assert f" {said} " in border and "…" not in border, (above, border)


@pytest.mark.parametrize("width", [39, 40, 42, 80])
async def test_control_a_panel_with_room_says_it_in_full(monkeypatch, width):
    app, data = _app(monkeypatch, _jobs(130))
    async with app.run_test(size=(width, 30)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        jobs.scroll_to(y=50, animate=False, immediate=True)
        await pilot.pause()
        assert f" more lines: 50 above · {jobs.max_scroll_y - 50} below " in _border(app, jobs)


@pytest.mark.parametrize("width", [39, 80])
async def test_the_form_follows_the_width(monkeypatch, width):
    app, data = _app(monkeypatch, _jobs(130))
    async with app.run_test(size=(width, 30)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        jobs.scroll_to(y=50, animate=False, immediate=True)
        await pilot.pause()
        await pilot.resize_terminal(22, 30)
        await pilot.pause()
        await pilot.pause()
        assert f" ↑{jobs.scroll_offset.y} ↓{jobs.max_scroll_y - jobs.scroll_offset.y} " in _border(app, jobs)
        await pilot.resize_terminal(width, 30)
        await pilot.pause()
        await pilot.pause()
        assert f" more lines: {jobs.scroll_offset.y} above · {jobs.max_scroll_y - jobs.scroll_offset.y} below " in _border(app, jobs)


@pytest.mark.parametrize("size", SIZES)
async def test_control_a_panel_that_fits_looks_as_before(monkeypatch, size):
    app, data = _app(monkeypatch, _jobs(1))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        width = jobs.region.width
        rows = [line[jobs.region.x:jobs.region.right] for line in _screen(app)[jobs.region.y:jobs.region.bottom]]
        assert not jobs.show_vertical_scrollbar
        assert rows[0].startswith("╭─ ▼ JOBS (1) ")
        assert rows[1] == "│ OK job00".ljust(width - 1) + "│"
        assert rows[2:-1] == ["│".ljust(width - 1) + "│"] * (len(rows) - 3)
        assert rows[-1] == "╰" + "─" * (width - 2) + "╯"
        await _wheel(pilot, "jobs")
        assert "job00" in _inside(app, "jobs")[0]


@pytest.mark.parametrize("size", SIZES)
async def test_a_click_takes_the_row_on_the_screen(monkeypatch, size):
    """Rows 2, 5 and 9 are wrapped, so a row has no fixed line."""
    app, data = _app(monkeypatch, _jobs(12, long=(2, 5, 9)))
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        took = []
        monkeypatch.setattr(app, "push_screen", lambda screen: took.append(screen._job.name.split()[0]))
        monkeypatch.setattr(app, "action_show_jobs", lambda: took.append("the output of all"))
        jobs, top = app.query_one("#jobs"), None
        for _ in range(60):
            row = top   # what the first line belongs to, if it is not the first one of its row
            for y, line in enumerate(_inside(app, "jobs"), 1):
                row = line.split()[1] if " job" in line else row   # the second line of a wrapped row belongs to it
                took.clear()
                await pilot.click("#jobs", offset=(6, y))
                assert took == [row], (y, line)
                top = row if y == 1 else top
            if not jobs.max_scroll_y - jobs.scroll_offset.y:
                break
            jobs.scroll_to(y=jobs.scroll_offset.y + 1, animate=False, immediate=True)
            await pilot.pause()
        assert row == "job11" and jobs.scroll_offset.y > 0
        jobs.scroll_to(y=1, animate=False, immediate=True)   # there is a hidden line under the bottom border, and it is no row to click
        await pilot.pause()
        took.clear()
        await pilot.click("#jobs", offset=(6, jobs.region.height - 1))
        assert took == ["the output of all"]
        await pilot.click("#jobs", offset=(6, 0))
        assert app._is_collapsed("jobs") and took == ["the output of all"]


async def test_a_refresh_leaves_the_place_as_it_is(monkeypatch):
    app, data = _app(monkeypatch, _jobs(30))
    async with app.run_test(size=(80, 50)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        for _ in range(5):
            await _wheel(pilot, "jobs")
        before = _inside(app, "jobs")
        assert "job10" in before[0]
        await _draw(app, pilot, {**data, "jobs": _jobs(30)})
        app._paint()   # the animation timer
        await pilot.pause()
        assert _inside(app, "jobs") == before
        await _draw(app, pilot, {**data, "jobs": _jobs(12)})   # shorter: the last lines, not an empty panel
        assert [line.split()[1] for line in _inside(app, "jobs")] == [f"job{n:02}" for n in range(12 - len(before), 12)]
        assert f"more lines: {12 - len(before)} above " in _screen(app)[jobs.region.bottom - 1]
        await _draw(app, pilot, {**data, "jobs": _jobs(2)})
        assert [line.split()[1:] for line in _inside(app, "jobs")][:3] == [["job00"], ["job01"], []]
        assert not jobs.show_vertical_scrollbar and "more lines" not in _screen(app)[jobs.region.bottom - 1]


async def test_a_collapsed_panel_has_nothing_to_scroll(monkeypatch):
    app, data = _app(monkeypatch, _jobs(30))
    async with app.run_test(size=(80, 50)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        jobs = app.query_one("#jobs")
        await _wheel(pilot, "jobs")
        await pilot.click("#jobs", offset=(6, 0))
        await pilot.pause()
        assert _inside(app, "jobs") == [""] and "more lines" not in _screen(app)[jobs.region.bottom - 1]
        await pilot.click("#jobs", offset=(6, 1))
        await pilot.pause()
        assert "job00" in _inside(app, "jobs")[0] and "more lines" in _screen(app)[jobs.region.bottom - 1]


async def test_the_keys_go_to_the_panel_with_the_focus_and_the_others_keep_their_meaning(monkeypatch):
    app, data = _app(monkeypatch, _jobs(30))
    async with app.run_test(size=(80, 50)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        app.animation_level = "none"
        start, jobs, models = app.focused, app.query_one("#jobs"), app.query_one("#models")
        assert start is not None and not isinstance(start, app_module.Panel)   # as before, so left and right still go to the tabs
        order = []
        for _ in range(6):
            await pilot.press("tab")
            order.append(app.focused.id)
        assert order == ["research_playlists", "health", "models", "jobs", "posture", "inbox"]
        await pilot.press("shift+tab", "shift+tab", "down", "down")
        await pilot.pause()
        assert (app.focused, jobs.scroll_offset.y, models.scroll_offset.y) == (jobs, 2, 0)
        assert "┏━ ▼ JOBS" in _screen(app)[jobs.region.y] and "╭─ ▼ MODELS" in _screen(app)[models.region.y]
        for key, modal in (("x", "FailuresModal"), ("i", "DetailModal"), ("m", "ModelsListModal"), ("question_mark", "HelpModal"), ("q", "QuitConfirmModal")):
            await pilot.press(key)
            await pilot.pause()
            assert type(app.screen).__name__ == modal
            await pilot.press("escape")
            await pilot.pause()
        assert (app.focused, jobs.scroll_offset.y) == (jobs, 2)


async def test_a_click_does_not_take_the_keys(monkeypatch):
    """With the embedded terminal open, what is typed after a click on a panel must still go to the shell."""
    app, data = _app(monkeypatch, _jobs(30))
    monkeypatch.setattr(inflight, "build_inflight", lambda *a, **k: [])
    async with app.run_test(size=(80, 50)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        app.action_toggle_terminal()
        await pilot.pause()
        terminal = app.query_one("#terminal")
        assert app.focused is terminal
        await pilot.click("#models", offset=(6, 1))
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        await _wheel(pilot, "jobs")
        assert app.focused is terminal and app.query_one("#jobs").scroll_offset.y == 2


@pytest.mark.parametrize("terminal", [False, True])
async def test_in_a_low_terminal_every_panel_can_still_be_reached(monkeypatch, terminal):
    app, data = _app(monkeypatch, _jobs(30))
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        await _draw(app, pilot, data)
        app.animation_level = "none"
        if terminal:
            app.action_toggle_terminal()
            await _until(pilot, lambda: 0 < app.query_one("#terminal").region.bottom <= 19)
            assert 0 < app.query_one("#terminal").region.bottom <= 19   # drawn, and over the footer
            app.action_toggle_terminal()
            await pilot.pause()
        app.set_focus(app.query_one("Tabs"))
        for pid in app.PANEL_TITLES:
            await pilot.press("tab")
            await _until(pilot, lambda: app.focused.id == pid and app.query_one("#" + pid).region.bottom <= 19 and _inside(app, pid)[0].strip())
            assert app.focused.id == pid
            line = _inside(app, pid)[0]
            assert line.strip(), pid
            assert app.query_one("#" + pid).region.bottom <= 19
