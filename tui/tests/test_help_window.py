"""The help window against the running monitor: every key it names does what it says, it names every key that has a binding, and
nothing that is not there."""
import re
from pathlib import Path

import pytest

from fleet_tui.models import HealthSnapshot, Job, Playlist
from fleet_tui.sources import inflight

app_module = pytest.importorskip("fleet_tui.app")
from textual.widgets import Tab

HELP = app_module.HelpModal.HELP
# key as Textual names it: what the help window calls it, and the window it opens ("" for none)
KEYS = {"q": ("q  quit (asks to confirm)", "QuitConfirmModal"), "ctrl+q": ("Ctrl+Q  quit (asks to confirm)", "QuitConfirmModal"),
        "f": ("f  focus mode toggle", ""), "r": ("r  refresh now", ""), "i": ("i  inbox detail", "DetailModal"),
        "o": ("o  job output", "JobOutputModal"), "x": ("x  tool failures", "FailuresModal"), "d": ("d  dispatch box", "DispatchModal"),
        "s": ("s  screenshot", ""), "c": ("c  cosmetics menu", "CosmeticsModal"), "a": ("a  alerts history", "AlertsModal"),
        "u": ("u  unload idle models", ""), "w": ("w  warm a model", "WarmModal"), "m": ("m  installed-models inventory", "ModelsListModal"),
        "p": ("p  peer orchestrator passback inbox", "PassbackModal"), "C": ("C  curation log", "CurationModal"),
        "question_mark": ("?  this help", "HelpModal"), "ctrl+grave_accent": ("Ctrl+`  embedded terminal", "")}


def _jobs(count):
    return [Job(id=str(n), name=f"job{n:02}", kind="cron", schedule="", next_run="", last_status="ok", last_run="") for n in range(count)]


def _app(monkeypatch, said, **more):
    app = app_module.FleetTUI()
    monkeypatch.setattr(app_module, "REFRESH_SECONDS", 3600.0)   # no refresh by the timer during a test, so one that is seen was asked for
    monkeypatch.setattr(app, "refresh_panels", lambda: said.append("refresh"))
    monkeypatch.setattr(app, "notify", lambda text, **how: said.append(text))
    monkeypatch.setattr(app_module.jobs, "list_jobs", lambda: [])
    monkeypatch.setattr(app_module.modelstate, "list_models", lambda: [])
    monkeypatch.setattr("fleet_tui.sources.modelstate.list_models", lambda: [])
    data = {**app_module.gather_data(), "path_notices": {}, "jobs": _jobs(30), "health": HealthSnapshot(), "alerts": [], "inbox": [], **more}
    return app, data


async def _draw(app, pilot, data, said):
    await pilot.pause()
    app._fx = False
    app._apply(data)
    await pilot.pause()
    await pilot.pause()
    said.clear()   # the start asked for a refresh


def _state(app):
    return (type(app.screen).__name__, getattr(app.focused, "id", None), app.query_one("#jobs").scroll_offset.y,
            app.query_one("#terminal").display, tuple(sorted(app._collapsed)))


def test_the_help_window_names_every_key_that_has_a_binding_and_no_other():
    assert {binding.key for binding in app_module.FleetTUI.BINDINGS} == set(KEYS)
    for words, _ in KEYS.values():
        assert words in HELP, words
    # a single letter with two spaces behind it stands for a key
    named = set(re.findall(r"(?:^|  )(\S)  (?=\S)", HELP.split("[b]MOUSE[/b]")[0], re.M))
    assert named == {"?" if key == "question_mark" else key for key in KEYS if len(key) == 1 or key == "question_mark"}


@pytest.mark.parametrize("gone", ["Ops", "OPS", "Coding", "Trends", "j/k", "Enter", "TABS", "fleet-LAN-ip"])
def test_the_help_window_names_nothing_that_is_not_there(gone):
    assert gone not in HELP


async def test_the_monitor_has_one_tab_and_the_keys_of_the_old_ops_tab_do_nothing(monkeypatch):
    said = []
    app, data = _app(monkeypatch, said)
    async with app.run_test(size=(100, 50)) as pilot:
        await _draw(app, pilot, data, said)
        assert [str(tab.label) for tab in app.query(Tab)] == ["Fleet"]
        for focus in (False, True):
            if focus:
                await pilot.press("tab", "tab", "tab", "tab")
                assert app.focused is app.query_one("#jobs")
            for key in ("F", "slash", "j", "k", "enter"):
                before = _state(app)
                await pilot.press(key)
                await pilot.pause()
                assert (_state(app), said) == (before, []), (key, focus)
        app.animation_level = "none"
        await pilot.press("down", "down")   # what the help window says of the arrows: they scroll the panel that Tab gave the focus
        await pilot.pause()
        assert _state(app)[2] == 2


@pytest.mark.parametrize("key", sorted(KEYS))
async def test_every_key_does_what_the_help_window_says(monkeypatch, key):
    """With nothing set up and no model loaded. So `f`, `s` and `u` are seen only to answer and to open no window: that the lock file
    and the screenshot are written and a model is unloaded is checked by the tests of those actions, not here."""
    said = []
    app, data = _app(monkeypatch, said)
    async with app.run_test(size=(100, 50)) as pilot:
        await _draw(app, pilot, data, said)
        before = _state(app)
        await pilot.press(key)
        await pilot.pause()
        window = KEYS[key][1]
        assert type(app.screen).__name__ == (window or "Screen")
        if key == "r":
            assert said == ["refresh"]
        elif key == "f":
            assert said == ["not configured: curation_dir"]   # nothing is set up here; with it the lock file is written
        elif key == "s":
            assert said == ["not configured: screenshots_dir"]
        elif key == "u":
            assert said == ["No idle models to unload."]
        elif key == "ctrl+grave_accent":
            assert app.query_one("#terminal").display and not before[3]
            await pilot.press(key)
            await pilot.pause()
            assert not app.query_one("#terminal").display   # "again to minimize"
        elif key == "question_mark":
            await pilot.press(key)   # "?" closes it too
            await pilot.pause()
            assert type(app.screen).__name__ == "Screen"
        else:
            assert said == []


async def test_every_click_does_what_the_help_window_says(monkeypatch):
    said, asked = [], []
    app, data = _app(monkeypatch, said, research_playlists=[Playlist(name="one"), Playlist(name="two")])
    monkeypatch.setattr(app, "request_playlist_check", lambda playlist: asked.append(playlist.name))
    monkeypatch.setattr(inflight, "build_inflight", lambda *a, **k: [])
    async with app.run_test(size=(100, 60)) as pilot:
        await _draw(app, pilot, data, said)
        for panel, words, window in (("inbox", "INBOX / POSTURE body      → pending items", "DetailModal"),
                                     ("posture", "INBOX / POSTURE body      → pending items", "DetailModal"),
                                     ("health", "HEALTH body → tool failures", "FailuresModal"),
                                     ("jobs", "click a JOB row                 → that job's detail", "JobDetailModal"),
                                     ("models", "nothing in-flight → installed-models inventory", "ModelsListModal")):
            assert words in HELP
            await pilot.click("#" + panel, offset=(6, 1))
            await pilot.pause()
            assert type(app.screen).__name__ == window, panel
            await pilot.press("escape")
            await pilot.pause()
        assert "click a RESEARCH PLAYLISTS row  → asks the orchestrator to check that playlist" in HELP
        await pilot.click("#research_playlists", offset=(6, 2))
        await pilot.pause()
        assert asked == ["two"]
        assert "click a panel's TITLE row" in HELP
        await pilot.click("#inbox", offset=(6, 0))
        await pilot.pause()
        assert app._is_collapsed("inbox")
        await pilot.click("#inbox", offset=(6, 0))
        await pilot.pause()
        assert not app._is_collapsed("inbox")


async def test_a_click_under_the_last_job_opens_the_output_of_all(monkeypatch):
    said = []
    app, data = _app(monkeypatch, said)
    data["jobs"] = _jobs(1)
    async with app.run_test(size=(100, 60)) as pilot:
        await _draw(app, pilot, data, said)
        assert "under the last row → job output" in HELP
        await pilot.click("#jobs", offset=(6, 3))
        await pilot.pause()
        assert type(app.screen).__name__ == "JobOutputModal"


def test_the_help_window_gives_the_address_that_serve_listens_on():
    source = (Path(app_module.__file__).parent / "serve.py").read_text(encoding="utf-8")
    host, = re.findall(r'environ\.get\("FLEET_TUI_SERVE_HOST", "([^"]+)"\)', source)
    port, = re.findall(r'environ\.get\("FLEET_TUI_SERVE_PORT", "([^"]+)"\)', source)
    assert f"http://{host}:{port}" in HELP and "FLEET_TUI_SERVE_HOST" in HELP
    assert "another port with FLEET_TUI_SERVE_PORT" in HELP   # the firewall is said of the address only
    assert "FLEET_TUI_SERVE_HOST, behind a firewall" in HELP


async def test_shift_tab_goes_back_as_the_help_window_says(monkeypatch):
    said = []
    app, data = _app(monkeypatch, said)
    assert "Tab / Shift+Tab  next / previous panel (thick border)" in HELP
    async with app.run_test(size=(100, 50)) as pilot:
        await _draw(app, pilot, data, said)
        await pilot.press("tab", "tab", "tab", "tab")
        assert app.focused is app.query_one("#jobs")
        await pilot.press("shift+tab")
        assert app.focused is app.query_one("#models")


def test_the_help_window_says_that_the_question_mark_closes_it():
    assert "?  this help (again: close)" in HELP   # the press itself: test_every_key_does_what_the_help_window_says[question_mark]
