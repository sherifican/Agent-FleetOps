"""Tests for the dispatch-target registry (default + file override + allow-list)."""
import json

import pytest

from fleet_tui.sources import targets


def test_default_registry():
    groups = targets.list_groups("/no/such/file.json")   # missing → built-in default
    names = [g["name"] for g in groups]
    assert "Cloud legs" in names and "Local models" in names and "Combos" in names and "Teams" in names
    # every target has an id + cmd
    for t in targets.all_targets("/no/such/file.json"):
        assert t.get("id") and t.get("cmd")


def test_allowed_cmds_is_the_allowlist():
    allowed = targets.allowed_cmds("/no/such/file.json")
    assert "grok-research" in allowed
    assert "fleet-model-dispatch qwen3-coder:30b" in allowed
    assert "combo-gencode-audit" in allowed
    assert "reconcile-dispatch" in allowed
    # a team target reuses codex-driver (router)
    assert "codex-driver" in allowed


def test_file_override(tmp_path):
    p = tmp_path / "targets.json"
    p.write_text(json.dumps({"groups": [{"name": "Mine", "targets": [{"id": "x", "cmd": "echo"}]}]}))
    groups = targets.list_groups(str(p))
    assert groups == [{"name": "Mine", "targets": [{"id": "x", "cmd": "echo"}]}]
    assert targets.allowed_cmds(str(p)) == {"echo"}
    # corrupt file → falls back to default (never raises)
    p.write_text("{ not json")
    assert any(g["name"] == "Cloud legs" for g in targets.list_groups(str(p)))


GOOD = [{"name": "A", "targets": [{"id": "a", "cmd": "ca"}]}, {"name": "B", "targets": [{"id": "b", "cmd": "cb", "desc": "d"}]}]
ODD = {"text": ("[b]notes[/x]", '"[b]notes[/x]"'), "list": ([{"name": "C"}], "a list"), "null": (None, "null"),
       "number": (5, "5"), "flag": (True, "true"), "long-text": ("n" * 90, '"' + "n" * 59)}


def _file(tmp_path, *groups):
    path = tmp_path / "targets.json"
    path.write_text(json.dumps({"groups": groups}))
    return str(path)


def _left_out(number, shown):
    return f"⚠ group {number} of the targets file is left out, it is no object: {shown}"


@pytest.mark.parametrize("odd,shown", ODD.values(), ids=ODD)
@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_group_that_is_no_object_costs_only_itself_and_is_named(tmp_path, odd, shown, position):
    groups = list(GOOD)
    groups.insert(position, odd)
    path = _file(tmp_path, *groups)
    found = targets.list_groups(path)
    assert found.pop(position) == {"name": _left_out(position + 1, shown), "targets": []} and found == GOOD
    assert [target["id"] for target in targets.all_targets(path)] == ["a", "b"] and targets.allowed_cmds(path) == {"ca", "cb"}


def test_a_file_with_only_such_groups_does_not_bring_the_default_commands_back(tmp_path):
    path = _file(tmp_path, "x", 5)
    assert [group["name"] for group in targets.list_groups(path)] == [_left_out(1, '"x"'), _left_out(2, "5")]
    assert targets.allowed_cmds(path) == set()


def test_control_groups_that_are_objects_come_back_as_they_are(tmp_path):
    odd = {"name": 5, "targets": []}
    assert targets.list_groups(_file(tmp_path, *GOOD, odd, {})) == [*GOOD, odd, {}]


def _use(monkeypatch, path):
    """The readers take the path from their default argument."""
    for name in ("list_groups", "all_targets", "allowed_cmds"):
        monkeypatch.setattr(getattr(targets, name), "__defaults__", (path,))


def test_preflight_knows_the_other_targets(tmp_path, monkeypatch):
    """It ended in "preflight check degraded" and let an unknown target pass."""
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import preflight
    _use(monkeypatch, _file(tmp_path, GOOD[0], "x"))
    monkeypatch.setattr(preflight.health, "snapshot", lambda: SimpleNamespace(services={}, gpu=[]))
    (tmp_path / "brief").write_text("b")
    assert preflight.preflight("a", str(tmp_path / "brief"))["blocks"] == []
    found = preflight.preflight("rm", str(tmp_path / "brief"))
    assert found["ok"] is False and found["blocks"] == ["target 'rm' is neither a registered id nor an allowed command"]


def test_preflight_lets_no_target_pass_if_no_group_is_usable(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import preflight
    _use(monkeypatch, _file(tmp_path, "x", 5))
    monkeypatch.setattr(preflight.health, "snapshot", lambda: SimpleNamespace(services={}, gpu=[]))
    (tmp_path / "brief").write_text("b")
    for target in ("codex-driver", "x"):   # a default command, and the text itself
        found = preflight.preflight(target, str(tmp_path / "brief"))
        assert found["ok"] is False
        assert found["blocks"] == [f"target {target!r} is neither a registered id nor an allowed command"]


@pytest.mark.parametrize("ranked", [False, True])
def test_the_targets_command_lists_the_other_targets_and_names_the_group(tmp_path, monkeypatch, capsys, ranked):
    """It ended in an error message."""
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import __main__ as cli
    _use(monkeypatch, _file(tmp_path, GOOD[0], "x", GOOD[1]))
    monkeypatch.setattr(cli.ratings, "summary", lambda: {"b": {"wins": 1}})
    cli.fleet_targets(SimpleNamespace(ranked=ranked, json=True))
    printed = capsys.readouterr()
    found = json.loads(printed.out)
    assert printed.err == ""
    assert [target["id"] for target in found["targets"]] == (["b", "a"] if ranked else ["a", "b"])
    assert [group["name"] for group in found["groups"]] == ["A", _left_out(2, '"x"'), "B"]


async def test_the_dispatch_window_names_the_group_and_the_next_button_works(tmp_path, monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.fleet_cli import presets
    _use(monkeypatch, _file(tmp_path, GOOD[0], "[b]notes[/x]", GOOD[1]))
    monkeypatch.setattr(presets, "load_presets", lambda: {})
    monkeypatch.setattr(app_module.dispatch, "recent", lambda: [])
    sent = []
    monkeypatch.setattr(app_module.dispatch, "submit", lambda cmd, brief, **kw: sent.append((cmd, brief, kw["label"])) or "/x/out")
    app = app_module.FleetTUI()
    async with app.run_test(size=(160, 60)) as pilot:
        modal = app_module.DispatchModal()
        await app.push_screen(modal)
        await pilot.pause()
        names = [str(widget.render()) for widget in modal.query(".tgtgroup")]
        assert names == ["A", _left_out(2, '"[b]notes[/x]"'), "B"]
        assert _left_out(2, '"[b]notes[/x]"') + "\nB\n  b — d" in str(modal.query_one("#dispatch_legend").render())
        assert [str(button.label) for button in modal.query("#dispatch_targets Button")] == ["a", "b"]
        modal.query_one("#dispatch_input").text = "do it"
        modal.query_one("#tgt-1").press()
        await pilot.pause()
    assert sent == [("cb", "do it", "b")]


GROUPS_LEFT_OUT = {   # the group -> what the empty group in its place is called
    "null": ({"name": "C", "targets": None}, "its targets are no list: null"),
    "number": ({"name": "C", "targets": 5}, "its targets are no list: 5"),
    "text": ({"targets": "[b]x"}, 'its targets are no list: "[b]x"'),
    "object": ({"targets": {"id": "c", "cmd": "cc"}}, "its targets are no list: an object"),
    "name-list": ({"name": ["C"], "targets": [{"id": "c", "cmd": "cc"}]}, "its name is no text: a list")}
ENTRIES_LEFT_OUT = {
    "text": ("[b]x[/y]", 'it is no object: "[b]x[/y]"'), "null": (None, "it is no object: null"),
    "number": (5, "it is no object: 5"), "list": (["c"], "it is no object: a list"),
    "cmd-list": ({"id": "c", "cmd": ["cc", "-v"]}, "its cmd is no text: a list"),
    "cmd-object": ({"id": "c", "cmd": {}}, "its cmd is no text: an object"),
    "id-list": ({"id": ["c"], "cmd": "cc"}, "its id is no text: a list"),
    "no-id": ({"cmd": "cc"}, "its id is missing or empty: null"), "null-id": ({"id": None, "cmd": "cc"}, "its id is missing or empty: null"),
    "empty-id": ({"id": "", "cmd": "cc"}, 'its id is missing or empty: ""'), "number-id": ({"id": 1, "cmd": "cc"}, "its id is no text: 1"),
    "no-cmd": ({"id": "c"}, "its cmd is missing or empty: null"), "null-cmd": ({"id": "c", "cmd": None}, "its cmd is missing or empty: null"),
    "empty-cmd": ({"id": "c", "cmd": ""}, 'its cmd is missing or empty: ""'), "blank-cmd": ({"id": "c", "cmd": " "}, 'its cmd is missing or empty: " "'),
    "number-prefix": ({"id": "c", "cmd": "cc", "prefix": 5}, "its prefix is no text: 5"), "false-prefix": ({"id": "c", "cmd": "cc", "prefix": False}, "its prefix is no text: false"),
    "list-prefix": ({"id": "c", "cmd": "cc", "prefix": []}, "its prefix is no text: a list"),
    "number-cmd": ({"id": "c", "cmd": 2}, "its cmd is no text: 2"), "neither": ({}, "its id is missing or empty: null")}


def _named(what, why):
    return {"name": f"⚠ {what} of the targets file is left out, {why}", "targets": []}


def _usable(path):
    return [target["id"] for target in targets.all_targets(path)], targets.allowed_cmds(path)


@pytest.mark.parametrize("odd,why", GROUPS_LEFT_OUT.values(), ids=GROUPS_LEFT_OUT)
@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_group_without_usable_targets_costs_only_itself_and_is_named(tmp_path, odd, why, position):
    groups = list(GOOD)
    groups.insert(position, odd)
    path = _file(tmp_path, *groups)
    found = targets.list_groups(path)
    assert found.pop(position) == _named(f"group {position + 1}", why) and found == GOOD
    assert _usable(path) == (["a", "b"], {"ca", "cb"})


@pytest.mark.parametrize("odd,why", ENTRIES_LEFT_OUT.values(), ids=ENTRIES_LEFT_OUT)
@pytest.mark.parametrize("position", [0, 1, 2])
def test_an_unusable_entry_costs_no_other_and_is_named_after_its_group(tmp_path, odd, why, position):
    first, second = {"id": "a", "cmd": "ca"}, {"id": "a2", "cmd": "ca2", "note": 1}
    entries = [first, second]
    entries.insert(position, odd)
    path = _file(tmp_path, {"name": "A", "targets": entries, "note": 2}, GOOD[1])
    assert targets.list_groups(path) == [{"name": "A", "targets": [first, second], "note": 2},
                                         _named(f"entry {position + 1} of group 1", why), GOOD[1]]
    assert _usable(path) == (["a", "a2", "b"], {"ca", "ca2", "cb"})


def test_several_unusable_entries_are_named_in_order_and_the_groups_keep_their_numbers(tmp_path):
    path = _file(tmp_path, {"name": "A", "targets": [5, None]}, "x", {"name": "C", "targets": None})
    assert targets.list_groups(path) == [
        {"name": "A", "targets": []}, _named("entry 1 of group 1", "it is no object: 5"), _named("entry 2 of group 1", "it is no object: null"),
        _named("group 2", 'it is no object: "x"'), _named("group 3", "its targets are no list: null")]
    assert _usable(path) == ([], set())      # and no default command


def test_control_odd_values_that_every_reader_can_use_stay(tmp_path):
    groups = [{"name": 5, "targets": [{"id": "x", "cmd": "c -v", "desc": 5, "more": None}, {"id": "x", "cmd": "c -v"}]}, {"targets": []}]
    assert targets.list_groups(_file(tmp_path, *groups)) == groups


@pytest.mark.parametrize("odd", [GROUPS_LEFT_OUT["null"][0], {"targets": ["x"]}, {"targets": [{"id": "x", "cmd": ["cc"]}]},
                                 {"targets": [{"id": ["x"], "cmd": "cc"}]}, {"targets": [{"cmd": "cc"}]}, {"targets": [{"id": "x"}]}],
                         ids=["targets", "entry", "cmd", "id", "no-id", "no-cmd"])
def test_preflight_and_the_targets_command_work_beside_an_unusable_part(tmp_path, monkeypatch, capsys, odd):
    """preflight let every target pass and the command ended in an error message."""
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import __main__ as cli, preflight
    _use(monkeypatch, _file(tmp_path, GOOD[0], odd, GOOD[1]))
    monkeypatch.setattr(preflight.health, "snapshot", lambda: SimpleNamespace(services={}, gpu=[]))
    (tmp_path / "brief").write_text("b")
    assert preflight.preflight("b", str(tmp_path / "brief"))["blocks"] == []
    assert preflight.preflight("rm", str(tmp_path / "brief"))["blocks"] == ["target 'rm' is neither a registered id nor an allowed command"]
    monkeypatch.setattr(cli.ratings, "summary", lambda: {})
    cli.fleet_targets(SimpleNamespace(ranked=True, json=False))
    printed = capsys.readouterr()
    assert printed.err == "" and "\nB\n  b — d" in printed.out and "of the targets file is left out, " in printed.out


async def test_the_dispatch_window_names_unusable_parts_and_the_next_button_works(tmp_path, monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.fleet_cli import presets
    bad = [GROUPS_LEFT_OUT["null"], GROUPS_LEFT_OUT["name-list"]]
    entry, why = ENTRIES_LEFT_OUT["text"]
    _use(monkeypatch, _file(tmp_path, {"name": "A", "targets": [entry, *GOOD[0]["targets"], ENTRIES_LEFT_OUT["cmd-list"][0]]},
                            *[group for group, _ in bad], GOOD[1]))
    monkeypatch.setattr(presets, "load_presets", lambda: {})
    monkeypatch.setattr(app_module.dispatch, "recent", lambda: [])
    sent = []
    monkeypatch.setattr(app_module.dispatch, "submit", lambda cmd, brief, **kw: sent.append((cmd, brief, kw["label"])) or "/x/out")
    app = app_module.FleetTUI()
    async with app.run_test(size=(160, 60)) as pilot:
        modal = app_module.DispatchModal()
        await app.push_screen(modal)
        await pilot.pause()
        names = [_named(what, reason)["name"] for what, reason in (
            ("entry 1 of group 1", why), ("entry 3 of group 1", ENTRIES_LEFT_OUT["cmd-list"][1]), ("group 2", bad[0][1]), ("group 3", bad[1][1]))]
        assert [str(widget.render()) for widget in modal.query(".tgtgroup")] == ["A", *names, "B"]
        assert "\n".join(["A", "  a — ", *names, "B", "  b — d"]) in str(modal.query_one("#dispatch_legend").render())
        assert [str(button.label) for button in modal.query("#dispatch_targets Button")] == ["a", "b"]
        modal.query_one("#dispatch_input").text = "do it"
        modal.query_one("#tgt-1").press()
        await pilot.pause()
    assert sent == [("cb", "do it", "b")]


@pytest.mark.parametrize("entry,why", [({"id": "x"}, "null"), ({"id": "x", "cmd": ""}, '""'), ({"id": "x", "cmd": " "}, '" "')], ids=["none", "empty", "blank"])
async def test_an_entry_without_a_cmd_has_no_button(tmp_path, monkeypatch, entry, why):
    """Pressing it ended the monitor, or started the brief itself as a program."""
    app_module = pytest.importorskip("fleet_tui.app")
    _use(monkeypatch, _file(tmp_path, {"name": "A", "targets": [entry, *GOOD[0]["targets"]]}))
    monkeypatch.setattr(app_module.dispatch, "recent", lambda: [])
    sent = []
    monkeypatch.setattr(app_module.dispatch, "submit", lambda cmd, brief, **kw: sent.append(cmd) or "/x/out")
    app = app_module.FleetTUI()
    async with app.run_test(size=(160, 60)) as pilot:
        modal = app_module.DispatchModal()
        await app.push_screen(modal)
        await pilot.pause()
        assert _named("entry 1 of group 1", f"its cmd is missing or empty: {why}")["name"] in [str(w.render()) for w in modal.query(".tgtgroup")]
        modal.query_one("#dispatch_input").text = "do it"
        modal.query_one("#tgt-0").press()
        await pilot.pause()
    assert sent == ["ca"]


@pytest.mark.parametrize("prefix,sent_brief", [({"prefix": None}, "do it"), ({}, "do it"), ({"prefix": ""}, "do it"), ({"prefix": "P: "}, "P: do it")],
                         ids=["null", "missing", "empty", "text"])
async def test_a_target_whose_prefix_is_null_has_none(tmp_path, monkeypatch, prefix, sent_brief):
    """Pressing its button ended the monitor. The others are controls."""
    app_module = pytest.importorskip("fleet_tui.app")
    _use(monkeypatch, _file(tmp_path, {"name": "A", "targets": [{"id": "a", "cmd": "ca", **prefix}]}))
    monkeypatch.setattr(app_module.dispatch, "recent", lambda: [])
    sent = []
    monkeypatch.setattr(app_module.dispatch, "submit", lambda cmd, brief, **kw: sent.append((cmd, brief, kw["label"])) or "/x/out")
    app = app_module.FleetTUI()
    async with app.run_test(size=(160, 60)) as pilot:
        modal = app_module.DispatchModal()
        await app.push_screen(modal)
        await pilot.pause()
        modal.query_one("#dispatch_input").text = "do it"
        modal.query_one("#tgt-0").press()
        await pilot.pause()
    assert sent == [("ca", sent_brief, "a")]


@pytest.mark.parametrize("prefix,start", [({"prefix": None}, "BRIEF"), ({"prefix": "P: "}, "P: BRIEF")], ids=["null", "text"])
async def test_the_scorecard_button_takes_a_team_target_without_a_prefix(tmp_path, monkeypatch, prefix, start):
    app_module = pytest.importorskip("fleet_tui.app")
    _use(monkeypatch, _file(tmp_path, {"name": "Teams", "targets": [{"id": "visual/vega", "cmd": "cv", **prefix}]}))
    monkeypatch.setattr(app_module.dispatch, "recent", lambda: [{"base": "b", "leg": "a", "when": "10:00", "brief": "x", "running": False, "outcome": "ok", "rc": 0}])
    monkeypatch.setattr(app_module.ratings, "summary", lambda: {"a": {"n": 1, "win_rate": 100}})
    monkeypatch.setattr(app_module, "SCORECARD_FILE", "/x/card.html")
    monkeypatch.setattr(app_module, "_scorecard_brief", lambda summary: "BRIEF")
    sent = []
    monkeypatch.setattr(app_module.dispatch, "submit", lambda cmd, brief, **kw: sent.append((cmd, brief)) or "/x/out")
    app = app_module.FleetTUI()
    async with app.run_test(size=(160, 60)) as pilot:
        modal = app_module.DispatchModal()
        await app.push_screen(modal)
        await pilot.pause()
        modal.query_one("#card-0").press()
        await pilot.pause()
    assert sent == [("cv", start)]
