"""Gate for dispatch presets as one-click TUI buttons (item 7b).

The DispatchModal must render a '⚡ Presets' button per fleet_cli preset, and clicking one must submit
its saved cmd with (prefix + typed brief), labeled by the preset name. dispatch.submit is monkeypatched
so no real subprocess launches.
"""
import json

import pytest
from textual.content import Content
from textual.widgets import Button, TextArea

from fleet_tui.app import FleetTUI, DispatchModal
from fleet_tui.fleet_cli import presets
from fleet_tui.sources import dispatch


class _FakeBtn:
    def __init__(self, bid):
        self.id = bid
        self.label = ""
        self.disabled = False


class _FakeEvent:
    def __init__(self, bid):
        self.button = _FakeBtn(bid)


def _preset_ids(modal):
    """What each preset button shows, and its id."""
    return {str(b.label): b.id for b in modal.query(Button) if (b.id or "").startswith("preset-")}


async def test_modal_renders_preset_buttons_and_submits(monkeypatch):
    calls = []

    def fake_submit(cmd, brief, label=None, allowed=None):
        calls.append({"cmd": cmd, "brief": brief, "label": label, "allowed": allowed})
        return "/tmp/x-20260704-120000-gen-audit"

    monkeypatch.setattr(dispatch, "submit", fake_submit)

    app = FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(DispatchModal())
        await pilot.pause()
        modal = app.screen

        # 1) a ⚡ Presets button exists for each default preset
        ids = _preset_ids(modal)
        assert "⚡ gen-audit" in ids
        assert "⚡ agentic-edit" in ids

        # 2) empty brief → no submit (guard)
        modal.query_one("#dispatch_input", TextArea).text = ""
        modal.on_button_pressed(_FakeEvent(ids["⚡ gen-audit"]))
        assert calls == []

        # 3) with a brief → submits the preset's cmd with (prefix + brief), labeled by name
        modal.query_one("#dispatch_input", TextArea).text = "refactor the parser"
        modal.on_button_pressed(_FakeEvent(ids["⚡ gen-audit"]))

    assert len(calls) == 1
    c = calls[0]
    assert c["cmd"] == "combo-gencode-audit"          # gen-audit's saved cmd
    assert c["label"] == "gen-audit"
    assert c["brief"].endswith("refactor the parser")  # prefix ('' here) + typed brief
    # the trusted allow-list passed to submit includes the preset's own cmd
    assert c["allowed"] is not None and "combo-gencode-audit" in c["allowed"]


async def test_preset_with_prefix_prepends(monkeypatch):
    """A preset that carries a prefix (e.g. deep-audit) must prepend it to the brief."""
    calls = []
    monkeypatch.setattr(dispatch, "submit",
                        lambda cmd, brief, label=None, allowed=None: calls.append(brief) or "/tmp/x")
    app = FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(DispatchModal())
        await pilot.pause()
        modal = app.screen
        modal.query_one("#dispatch_input", TextArea).text = "the diff"
        modal.on_button_pressed(_FakeEvent(_preset_ids(modal)["⚡ deep-audit"]))
    assert calls and calls[0].startswith("Audit the following")   # deep-audit's prefix
    assert calls[0].endswith("the diff")


NAMES = {   # a name in presets.json -> what its button shows
    "nightly audit": "nightly audit", "nightly[audit]": "nightly[audit]", "nightly-audit": "nightly-audit",
    "nightly_audit": "nightly_audit", "[b]x[/b]": "[b]x[/b]", "[/x]": "[/x]", "v1.2": "v1.2", "r\u00e9vision": "r\u00e9vision",
    "\u5831\u544a": "\u5831\u544a", "a/b#c:d": "a/b#c:d", "2": "2", "0": "0", "-1": "-1", "": "", " ": " ",
    "a\nb": "a b", "a\\": "a\\ ", "lone \ud800": "lone ?", "n" * 300: "n" * 300}


async def test_a_preset_of_any_name_opens_the_window_shows_as_itself_and_is_dispatched(monkeypatch, tmp_path):
    """The name was used as the button's id, and an id may hold only letters, digits, "_" and "-"."""
    path = tmp_path / "presets.json"
    path.write_text(json.dumps({name: {"cmd": f"cmd-{i}", "prefix": f"{i}: ", "desc": "d"} for i, name in enumerate(NAMES)}))
    monkeypatch.setattr(presets, "PRESETS_PATH", str(path))
    calls = []
    monkeypatch.setattr(dispatch, "submit", lambda cmd, brief, label=None, allowed=None: calls.append((cmd, brief, label)))
    app = FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(DispatchModal())
        await pilot.pause()
        modal = app.screen
        buttons = [b for b in modal.query(Button) if (b.id or "").startswith("preset-")]
        assert [Content.from_text(b.label).plain for b in buttons] == [f"⚡ {shown}" for shown in NAMES.values()]
        modal.query_one("#dispatch_input", TextArea).text = "the brief"
        for button in buttons:
            button.press()
            await pilot.pause()
    assert calls == [(f"cmd-{i}", f"{i}: the brief", name) for i, name in enumerate(NAMES)]


@pytest.mark.parametrize("entry", [{}, {"desc": "d"}, {"cmd": None}, {"cmd": ["ls"]}, {"cmd": "c", "prefix": 1}, None, "cmd", ["cmd"], 5],
                         ids=repr)
async def test_a_preset_without_a_usable_command_says_so_and_the_next_one_works(monkeypatch, entry):
    monkeypatch.setattr(presets, "load_presets", lambda: {"[odd]": entry, "good": {"cmd": "good-cmd"}})
    calls, said = [], []
    monkeypatch.setattr(dispatch, "submit", lambda cmd, brief, label=None, allowed=None: calls.append((cmd, brief, label)))
    app = FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(DispatchModal())
        await pilot.pause()
        app.screen.query_one("#dispatch_input", TextArea).text = "the brief"
        monkeypatch.setattr(app, "notify", lambda message, **how: said.append(Content.from_markup(message).plain))
        for number in (0, 1):
            app.screen.query_one(f"#preset-{number}", Button).press()
            await pilot.pause()
    assert said[0] == "[odd]: this preset has no usable command"
    assert calls == [("good-cmd", "the brief", "good")]


@pytest.mark.parametrize("bid", ["preset-", "preset-x", "preset-99"])
async def test_control_an_id_of_no_preset_dispatches_nothing(monkeypatch, bid):
    monkeypatch.setattr(dispatch, "submit", lambda *a, **k: pytest.fail("dispatched"))
    app = FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(DispatchModal())
        await pilot.pause()
        app.screen.query_one("#dispatch_input", TextArea).text = "the brief"
        app.screen.on_button_pressed(_FakeEvent(bid))
