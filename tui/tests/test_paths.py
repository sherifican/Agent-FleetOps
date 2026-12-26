"""Configuration boundaries: absent paths never become accidental filesystem targets."""
import importlib
import json
import os
import re
import stat
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from fleet_tui import paths
from .test_passback import _at_most

try:   # as it is before conftest.py puts a fixed snapshot in its place
    from fleet_tui.app import gather_data
except ImportError:
    gather_data = None


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    for key in paths.KEYS:
        monkeypatch.delenv('FLEET_TUI_' + key.upper(), raising=False)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))


def test_no_configuration():
    assert all(paths.resolve(key) is None for key in paths.KEYS)
    assert paths.resolve('curation_dir', '.trigger') is None


def test_env_override(monkeypatch):
    monkeypatch.setenv('FLEET_TUI_CURATION_DIR', 'fixture/curation')
    assert paths.resolve('curation_dir', '.trigger') == 'fixture/curation/.trigger'


def test_json_and_env_precedence(monkeypatch, tmp_path):
    config = tmp_path / 'fleet_tui' / 'paths.json'
    config.parent.mkdir()
    config.write_text(json.dumps({'curation_dir': 'fixture/json'}))
    assert paths.resolve('curation_dir') == 'fixture/json'
    monkeypatch.setenv('FLEET_TUI_CURATION_DIR', 'fixture/env')
    assert paths.resolve('curation_dir') == 'fixture/env'
    monkeypatch.setenv('FLEET_TUI_CURATION_DIR', '')
    assert paths.resolve('curation_dir') is None  # explicit disable beats JSON


@pytest.mark.parametrize('body', ['{', '[]', 'null', '{"curation_dir": 5}', '{"curation_dir": ""}', '{"curation_dir": "\\u0000"}'])
def test_bad_config_fails_closed(tmp_path, body):
    config = tmp_path / 'fleet_tui' / 'paths.json'
    config.parent.mkdir()
    config.write_text(body)
    assert paths.resolve('curation_dir') is None


def test_unknown_key():
    with pytest.raises(KeyError):
        paths.resolve('typo_dir')


def test_example_covers_every_key():
    p = Path(__file__).parents[1] / 'paths.example.json'
    assert "authors' instance" in p.read_text().splitlines()[0]
    data = json.loads(p.read_text())
    assert set(data) - {'_comment'} == set(paths.KEYS)
    assert all(isinstance(data[k], str) and data[k] for k in paths.KEYS)


def test_unconfigured_sources_do_not_touch_filesystem(monkeypatch):
    names = ('actions', 'curation', 'failures', 'focus', 'health', 'inbox',
             'joboutput', 'jobs', 'network', 'passback', 'posture')
    modules = {n: importlib.reload(importlib.import_module('fleet_tui.sources.' + n)) for n in names}
    # Configuration discovery is allowed; external source I/O is not.
    monkeypatch.setattr(paths, '_read_config', lambda: {})
    with monkeypatch.context() as io:
        spy = Mock(side_effect=AssertionError('unexpected filesystem access'))
        io.setattr('builtins.open', spy)
        for target in ('os.path.exists', 'os.path.getmtime', 'os.stat', 'os.makedirs',
                       'os.remove', 'glob.glob', 'sqlite3.connect', 'shutil.disk_usage'):
            io.setattr(target, spy)
        a, c, f = (modules[n] for n in ('actions', 'curation', 'focus'))
        assert a.pending_count() == 0 and a.request_action('test', 'test') is False
        assert c.recent_passes() == [] and c.trigger_status()['pending'] is False
        assert c.queue_pass() is False
        assert f.is_on() is False and f.read_state().on is False
        assert f.turn_on().on is False
        f.turn_off()
        assert modules['failures'].recent_failures() == []
        assert modules['inbox'].list_inbox() == []
        for source in ('github', 'dep', 'curation', 'automation', 'hive', 'backup', 'supply'):
            assert modules['inbox'].ack(source) is False
        assert modules['joboutput'].job_output_tail('fixture-job') == ''
        assert modules['joboutput'].recent_outputs([]) == []
        assert modules['jobs'].read_hermes_jobs() == []
        assert modules['jobs'].build_jobs([], '') == []
        assert modules['passback'].list_passback() == []
        assert modules['posture'].snapshot()['backup']['last'] is None
        h = modules['health']
        assert h.read_reliability_tail() == '' and h.read_disk() == {}
        assert h.build_snapshot({}, [], {}).loaded == []
        n = modules['network']
        for name, value in [('read_ip_addr', ''), ('read_pc_reachable', False),
                            ('read_gateway', False), ('read_cron_list', '')]:
            io.setattr(n, name, lambda v=value: v)
        bridges = n.status()  # no bridge is set up either, so none is reported
        assert bridges == {} and n.read_telegram_seen_mtime() == 0
        spy.assert_not_called()  # caught exceptions alone cannot make this test pass


@pytest.mark.parametrize('route', ['env', 'json'])
def test_configured_reader_positive_control(monkeypatch, tmp_path, route):
    from fleet_tui.sources import jobs
    cron = tmp_path / 'cron'
    cron.mkdir()
    p = cron / 'jobs.json'
    p.write_text('{"jobs": [{"id": "fixture-job"}]}')
    with monkeypatch.context() as config_env:
        config_env.setenv('XDG_CONFIG_HOME', str(tmp_path))
        if route == 'env':
            config_env.setenv('FLEET_TUI_HERMES_CRON_DIR', str(cron))
        else:
            config = tmp_path / 'fleet_tui' / 'paths.json'
            config.parent.mkdir()
            config.write_text(json.dumps({'hermes_cron_dir': str(cron)}))
        try:
            importlib.reload(jobs)
            assert jobs.HERMES_JOBS_PATH == paths.resolve('hermes_cron_dir', 'jobs.json') == str(p)
            assert jobs.read_hermes_jobs() == [{'id': 'fixture-job'}]
        finally:
            if route == 'json':
                config.unlink()
    # Restore the import-time default so later tests cannot inherit this fixture.
    importlib.reload(jobs)


def test_playlist_panel_tracks_only_external_notification_dependency(monkeypatch):
    # Playlist config/state/requests are TUI-owned. Only the notification button
    # needs the external curation script; research_dir is not a panel dependency.
    assert paths.PANEL_KEYS['research_playlists'] == ('curation_dir',)
    assert paths.panel_notices()['research_playlists'] == paths.notice(['curation_dir'])
    monkeypatch.setenv('FLEET_TUI_CURATION_DIR', 'fixture/curation')
    assert paths.resolve('research_dir') is None
    assert paths.panel_notices()['research_playlists'] == ''


def test_muted_panel_notice():
    assert paths.notice(['curation_dir']) == '[dim]not configured: curation_dir[/]'
    assert paths.notice([]) == ''


# ---- a refresh reads only regular files ----

BOX = {"receipts_path": "receipts.jsonl", "models_path": "models.json", "ledger_path": "ledger.json",
       "downloads_path": "downloads.jsonl", "throughput_path": "rates.json"}
# Every file one refresh may open below the configured places, with an ordinary content.
READ = {
    "cur/BACKUP_LOG.md": "- 2026-01-02 03:04 ✓ repos pushed\n", "cur/SUPPLY_CHAIN_LOG.md": "- 2026-01-02 03:04 · alerts:0 · install-hooks:1 · new-since-last:0\n",
    "cur/UPSTREAM_UPDATES.md": "## check 2026-01-02\n- x: local `1` / latest `2` — BEHIND\n", "cur/watchers.lock": '{"scope": "all"}',
    **{"cur/" + name: "{}" for name in (".backup_alert", ".supply_chain_alert", ".dep_update_trigger", ".trigger", ".telegram_trigger")},
    **{"cur/" + name: "" for name in (".github_action_alert", ".automation_alert", "HF_WATCH_DIGEST.md", "CURATION_REJECTS_REVIEW.md")},
    "hive": "", "cron/jobs.json": '{"jobs": [{"id": "1", "name": "nightly"}]}', "xid.log": "all quiet\n", "health.txt": "tool returned error 3\n", "ssd": "41\n",
    "d/a.meta": '{"leg": "one", "brief": "b"}', "d/a.out": "done\n", "d/a.rc": "0\n", "d/b.meta": '{"leg": "two"}', "d/b.log": "working\n",
    "boxes.json": json.dumps([{"name": "here", "kind": "local", **BOX}]), "receipts.jsonl": '{"name": "r"}\n', "models.json": '[{"name": "m", "loaded": true}]',
    "ledger.json": '{"lanes": [{"lane": "l", "admits": 1}]}', "downloads.jsonl": '{"file": "f"}\n', "rates.json": '{"m": {"tok_s": 3}}',
    "playlists.json": '{"playlists": [{"name": "p"}]}', "playlists_state.json": '{"p": {}}', "codex_link.json": '{"enabled": false}', "seen.json": "{}",
    "PASSBACK_x.md": "# T\n", "fleet_tui/paths.json": "{}"}


@pytest.fixture
def files(tmp_path, monkeypatch):
    """READ as files, and every reader of a refresh pointed at them. No process is started and no server asked."""
    app = pytest.importorskip("fleet_tui.app")
    from fleet_tui.sources import boxes, cloud_legs, codex_link, dispatch, health, inbox, jobs, passback, posture, research_playlists
    where = {name: tmp_path / name for name in READ}
    for name, path in where.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(READ[name].replace('_path": "', f'_path": "{tmp_path}/'), encoding="utf-8")
    (tmp_path / "d/a.done").touch()
    for key, name in (("CURATION_DIR", "cur"), ("HERMES_CRON_DIR", "cron"), ("GPU_FORENSICS_LOG", "xid.log"), ("EXTERNAL_SSD_TEMP", "ssd")):
        monkeypatch.setenv("FLEET_TUI_" + key, str(tmp_path / name))
    for name, key in (("playlists.json", "PLAYLISTS"), ("playlists_state.json", "STATE")):
        monkeypatch.setenv("FLEET_RESEARCH_" + key, str(where[name]))
    monkeypatch.setenv("FLEET_CODEX_LINK_CONFIG", str(where["codex_link.json"]))
    cur = tmp_path / "cur"
    for module, names in ((posture, {"BACKUP_LOG": "BACKUP_LOG.md", "SUPPLY_LOG": "SUPPLY_CHAIN_LOG.md", "UPSTREAM": "UPSTREAM_UPDATES.md"}),
                          (inbox, {"DEP_TRIGGER": ".dep_update_trigger", "CURATION_TRIGGER": ".trigger", "TELEGRAM_TRIGGER": ".telegram_trigger",
                                   "GITHUB_ALERT": ".github_action_alert", "AUTOMATION_ALERT": ".automation_alert",
                                   "HF_DIGEST": "HF_WATCH_DIGEST.md", "REJECTS": "CURATION_REJECTS_REVIEW.md"})):
        for constant, name in {**names, "BACKUP_ALERT": ".backup_alert", "SUPPLY_ALERT": ".supply_chain_alert"}.items():
            monkeypatch.setattr(module, constant, str(cur / name))
    for module, constant, name in ((inbox, "HIVE_ALERT", "hive"), (dispatch, "DISPATCH_DIR", "d"), (boxes, "CONFIG_PATH", "boxes.json"),
                                   (passback, "SEEN_FILE", "seen.json"), (passback, "PC_GLOB", "PASSBACK_*.md")):
        monkeypatch.setattr(module, constant, str(tmp_path / name))
    monkeypatch.setattr(jobs.read_hermes_jobs, "__defaults__", (str(where["cron/jobs.json"]),))
    monkeypatch.setattr(health.read_reliability_tail, "__defaults__", (str(where["health.txt"]), 6))
    sensors = health.read_sensors
    monkeypatch.setattr(health, "read_sensors", lambda: {**sensors(), "cpu_temp": 40})   # a hot machine raised an alert of its own

    monkeypatch.setattr("subprocess.run", Mock(side_effect=FileNotFoundError("fixture")))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))   # there is none: a real nvidia-smi there would count as one that does not answer
    monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=OSError("fixture")))
    monkeypatch.setattr(cloud_legs, "cloud_snapshot", lambda dispatches: [])
    monkeypatch.setattr(jobs, "_crontab_cache", {})

    def gather():
        health._cache.clear()
        codex_link._cache.update(t=0.0, v=None)
        monkeypatch.setattr(app, "_net_cache", {"t": 0.0, "v": None})
        return gather_data()
    where["gather"] = gather
    yield where
    health._cache.clear()
    codex_link._cache.update(t=0.0, v=None)


def test_every_file_a_refresh_opens_goes_through_the_opener_for_regular_files(files, tmp_path, monkeypatch):
    """The logs, jobs.json, the dispatch files, the box relays and others were opened as they came."""
    opened, real = {}, open

    def recorded(name, *args, **options):
        if str(name).startswith(str(tmp_path)) and os.path.exists(name):
            opened.setdefault(os.path.relpath(name, tmp_path), set()).add(getattr(options.get("opener"), "__name__", None))
        return real(name, *args, **options)
    with monkeypatch.context() as patch:
        for where in ("builtins.open", "io.open"):   # pathlib uses the second name
            patch.setattr(where, recorded)
        files["gather"]()
    assert {name for name, openers in opened.items() if openers != {"regular"}} == set()
    assert set(opened) == set(READ)   # control: each of them was read


@pytest.mark.parametrize("name", READ)
def test_a_pipe_in_place_of_any_file_does_not_hold_the_refresh(files, name):
    files[name].unlink()
    os.mkfifo(files[name])
    with _at_most(5):
        data = files["gather"]()
    for part, own in (("jobs", "cron/jobs.json"), ("receipts", "receipts.jsonl"), ("downloads", "downloads.jsonl"), ("lanes", "ledger.json"),
                      ("research_playlists", "playlists.json"), ("passback", "")):   # the other files are still read
        assert len(data[part]) == int(name != own and not (name == "boxes.json" and part in ("receipts", "downloads", "lanes"))), part
    assert [row["leg"] for row in sorted(data["dispatches"], key=lambda row: row["base"])] == ["?" if name == "d/a.meta" else "one", "?" if name == "d/b.meta" else "two"]
    assert data["focus"].on is True and data["focus"].scope == ("noisy" if name == "cur/watchers.lock" else "all")
    assert data["health"].ssd_ext_temp == (0 if name == "ssd" else 41)
    assert data["health"].reliability_tail == ("" if name == "health.txt" else "3 tool-err")


@pytest.mark.parametrize("how", ["pipe", "no-permission"])
@pytest.mark.parametrize("name,row", [("d/a.out", "one"), ("d/b.log", "two")])
def test_an_output_that_could_not_be_read_costs_the_list_no_row(files, name, row, how):
    """One file that may not be opened emptied the rest of the list."""
    from fleet_tui.sources import dispatch
    (files["d/a.out"].parent / "a.log").write_text("what the wrapper said\n")   # does not stand in for the output
    files[name].unlink()
    if how == "pipe":
        os.mkfifo(files[name])
    else:
        files[name].touch(mode=0)
    with _at_most(5):
        tails = {found["leg"]: found["tail"] for found in files["gather"]()["dispatches"]}
        text = dispatch.full_output(name[2])["text"]
    why = "Not a regular file" if how == "pipe" else "Permission denied"
    assert tails == {**{"one": "done", "two": "working"}, row: f"{name[2:]} could not be read: {why}"}
    assert text == tails[row]


def test_a_pipe_in_place_of_a_brief_does_not_hold_the_window_of_its_dispatch(files):
    from fleet_tui.sources import dispatch
    brief = files["d/a.out"].parent / "a.brief"
    brief.write_text("the brief")
    assert (dispatch.full_output("a")["brief"], dispatch.full_output("a")["text"]) == ("the brief", files["d/a.out"].read_text())   # control
    brief.unlink()
    os.mkfifo(brief)
    with _at_most(5):
        found = dispatch.full_output("a")
    assert (found["brief"], found["text"]) == ("a.brief could not be read: Not a regular file", files["d/a.out"].read_text())


@pytest.mark.parametrize("how,shown", [("pipe", "could not be read"), ("no-permission", "could not be read"), ("missing", "none"), ("quiet", "none"),
                                       ("hit", "NVRM: Xid 79"), ("closed-folder", "could not be read"), ("nothing-after-KERR", "Jan 1 Xid 79 KERR")])
async def test_a_gpu_log_that_could_not_be_read_is_not_a_clean_one(files, monkeypatch, how, shown):
    """"Xid: none" stands for a log without an error; missing, quiet and hit are controls. It is no alert either. A line with
    nothing after KERR looked like a log that could not be read, and one in a folder that may not be searched like none."""
    app_module = pytest.importorskip("fleet_tui.app")
    path = files["xid.log"]
    if how in ("pipe", "missing"):
        path.unlink()
    if how == "pipe":
        os.mkfifo(path)
    elif how == "no-permission":
        path.chmod(0)
    elif how == "hit":
        path.write_text("KERR NVRM: Xid 79\n")
    elif how == "nothing-after-KERR":
        path.write_text("Jan 1 Xid 79 KERR \n")
    elif how == "closed-folder":
        closed = path.parent / "closed"
        closed.mkdir()
        monkeypatch.setenv("FLEET_TUI_GPU_FORENSICS_LOG", str(path.rename(closed / "xid.log")))
        closed.chmod(0)
    try:
        with _at_most(5):
            data = files["gather"]()
    finally:
        if how == "closed-folder":
            closed.chmod(0o755)
    data["health"].uptime = "3d 4h"
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        app._apply(data)
        lines = str(app.query_one("#health").render()).split("\n")
    assert f"up 3d 4h  ·  Xid: {shown}" in lines
    assert [alert for alert in data["alerts"] if "GPU" in alert] == ([f"⚠ GPU error logged: {shown}"] if how in ("hit", "nothing-after-KERR") else [])

@pytest.mark.parametrize("how,note", [("pipe", True), ("no-permission", True), ("directory", True), ("missing", False), ("whole", False)])
async def test_a_background_agent_file_that_could_not_be_read_is_named(files, how, note):
    """It looked like a file without agents. The last two are controls."""
    app_module = pytest.importorskip("fleet_tui.app")
    path = files["ledger.json"]
    if how == "no-permission":
        path.chmod(0)
    elif how != "whole":
        path.unlink()
    if how == "pipe":
        os.mkfifo(path)
    elif how == "directory":
        path.mkdir()
    with _at_most(5):
        data = files["gather"]()
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        app._apply(data)
        lines = str(app.query_one("#models").render()).split("\n")
    assert [line for line in lines if "background-agent" in line] == ["⚠ 1 background-agent file could not be read"] * note

@pytest.mark.parametrize("order", [("bad", "good"), ("good", "bad")], ids=["bad-first", "good-first"])
async def test_an_agent_of_one_box_does_not_hide_the_unread_file_of_another(files, order):
    """The panel shows the agents of one box and the counts of all."""
    app_module = pytest.importorskip("fleet_tui.app")
    folder = files["boxes.json"].parent
    (folder / "good.jsonl").write_text(json.dumps({"key": "k", "state": "running", "ts": time.time() - 5, "model": "helper"}) + "\nno row\n")
    (folder / "bad.jsonl").touch(mode=0)
    files["boxes.json"].write_text(json.dumps([{"name": name, "kind": "local", "ledger_path": str(folder / f"{name}.jsonl")} for name in order]))
    with _at_most(5):
        data = files["gather"]()
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        app._apply(data)
        lines = str(app.query_one("#models").render()).split("\n")
    assert [agent["name"] for agent in data["bg_agents"]] == ["helper"] and any("helper" in line for line in lines)
    assert [line for line in lines if "background-agent" in line] == ["⚠ 1 background-agent row could not be used",
                                                                      "⚠ 1 background-agent file could not be read"]


# ---- a settings file that could not be read is not an empty one ----

SETTINGS = {   # the file -> the panel, what is said in it, its title, and its lines without the file
    "cron/jobs.json": ("jobs", "⚠ jobs.json could not be read", "JOBS (0, file not read) · body / o = output", ["(no jobs)"]),
    "playlists.json": ("research_playlists", "⚠ Research playlists could not be read (~/.fleet_tui/research_playlists.json).",
                       "RESEARCH PLAYLISTS (0, file not read)", ["No research playlists configured (~/.fleet_tui/research_playlists.json)."]),
    "boxes.json": ("models", "⚠ boxes.json could not be read: only this machine is shown, without its relay files", "MODELS (boxes.json not read)", ["local MODELS", "n/a"])}
KEY = {"cron/jobs.json": "jobs", "playlists.json": "playlists", "boxes.json": "boxes"}
NOT_READ = {"empty": "", "cut-off": '{"KEY": [{', "nested": "[" * 100_000, "null": "null", "number": "5", "null-list": '{"KEY": null}',
            "number-as-list": '{"KEY": 5}', "object-as-list": '{"KEY": {"a": {"name": "a"}}}', "no-text": b"\xff"}
READ_AND_EMPTY = {"no-key": "{}", "empty-list": '{"KEY": []}'}


def _put(path, how):
    """`how` in the place of the file: a key of NOT_READ or READ_AND_EMPTY, a kind of file, or "whole" for the file as it is."""
    if how in ("whole", "no-permission"):
        path.chmod(0o600 if how == "whole" else 0)
        return
    path.unlink()
    content = {**NOT_READ, **READ_AND_EMPTY}.get(how)
    if how == "pipe":
        os.mkfifo(path)
    elif how == "directory":
        path.mkdir()
    elif how == "dangling-link":
        path.symlink_to(path.parent / "nowhere")
    elif content is not None:
        path.write_bytes(content if isinstance(content, bytes) else content.replace("KEY", KEY[path.name if path.name in KEY else "cron/jobs.json"]).encode())


async def _painted(data, width=120):
    """The lines and the title of each of the three panels for this data."""
    app_module = pytest.importorskip("fleet_tui.app")
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 80)) as pilot:
        await pilot.pause()
        app._apply({**data, "path_notices": {}})
        panels = {pid: app.query_one("#" + pid) for pid in ("jobs", "research_playlists", "models")}
        return {pid: (str(panel.render()).split("\n"), str(panel.border_title)) for pid, panel in panels.items()}


def _drawn(data):
    """The lines of the three panels' parts for this data, without the app."""
    from textual.content import Content
    from fleet_tui.widgets import format as fmt
    parts = {"jobs": fmt.format_jobs(data["jobs"]), "research_playlists": fmt.format_research_playlists(data["research_playlists"]),
             "models": fmt.format_box_models(data["boxes"], data["models_by_box"], data["throughput"])}
    return {pid: Content.from_markup(text).plain.split("\n") for pid, text in parts.items()}


@pytest.mark.parametrize("name", SETTINGS)
@pytest.mark.parametrize("how", [*NOT_READ, "pipe", "directory", "no-permission"])
def test_a_settings_file_that_could_not_be_read_is_named(files, name, how):
    """The panel said that there are no jobs or no playlists, or showed one box as if no other was configured. A playlist
    file that is nested too deeply stopped the refresh."""
    before = _drawn(files["gather"]())
    _put(files[name], how)
    with _at_most(5):
        data = files["gather"]()
    panel, said, *_ = SETTINGS[name]
    assert _drawn(data) == {**before, panel: [said, "local MODELS", "n/a"] if panel == "models" else [said]}
    assert data["alerts"] == []


@pytest.mark.parametrize("name", SETTINGS)
async def test_the_panel_and_its_title_name_the_file_that_could_not_be_read(files, name):
    before = await _painted(files["gather"]())
    _put(files[name], "cut-off")
    shown = await _painted(files["gather"]())
    panel, said, title, _ = SETTINGS[name]
    lines = shown[panel][0]
    assert lines.count(said) == 1 and shown[panel][1] == "▼ " + title
    assert ("local MODELS" in lines) if panel == "models" else lines == [said]
    assert {pid: shown[pid] for pid in shown if pid != panel} == {pid: before[pid] for pid in before if pid != panel}


@pytest.mark.parametrize("name", SETTINGS)
@pytest.mark.parametrize("how", ["missing", "dangling-link", *READ_AND_EMPTY])
def test_control_without_the_file_or_with_an_empty_list_the_panel_is_as_before(files, name, how):
    before = _drawn(files["gather"]())
    _put(files[name], how)
    data = files["gather"]()
    panel, _, _, without = SETTINGS[name]
    assert _drawn(data) == {**before, panel: without}
    assert not any(getattr(data[key], "unread", 0) for key in ("jobs", "research_playlists", "boxes"))


async def test_an_unread_jobs_file_is_named_after_the_jobs_of_the_crontab(files, monkeypatch):
    """A click on a row counts from the top of the panel, so nothing may stand above the rows."""
    from fleet_tui.sources import jobs
    monkeypatch.setattr(jobs, "read_crontab", lambda: "0 4 * * * /x/backup.sh\n")
    whole, _ = (await _painted(files["gather"]()))["jobs"]
    _put(files["cron/jobs.json"], "cut-off")
    lines, title = (await _painted(files["gather"]()))["jobs"]
    assert [line.split()[0] for line in whole] == ["nightly", "backup.sh"]   # control
    assert lines == [whole[1], "⚠ jobs.json could not be read"] and title == "▼ JOBS (1, file not read) · body / o = output"


@pytest.mark.parametrize("how,said", [("cut-off", True), ("missing", False), ("whole", False)])
async def test_the_other_views_of_the_jobs_name_an_unread_file_too(files, monkeypatch, capsys, how, said):
    """The digest, `fleet status` and `fleet context` counted no jobs, and the window of the outputs said there are none."""
    from types import SimpleNamespace
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.fleet_cli import __main__ as cli, digest
    _put(files["cron/jobs.json"], how)
    note = " (jobs.json could not be read)" * said
    jobs_line, = [line for line in digest.build_digest()["raw"].split("\n") if line.startswith("jobs:")]
    assert jobs_line == "jobs: ok=0 fail=0 running=0" + note
    for command, line in ((cli.fleet_status, "Running jobs: 0"), (cli.fleet_context, "- Running jobs: 0")):
        capsys.readouterr()
        command(SimpleNamespace(json=False))
        assert line + note in capsys.readouterr().out.split("\n")
    app = app_module.FleetTUI()
    async with app.run_test(size=(120, 60)) as pilot:
        app.action_show_jobs()
        await pilot.pause()
        text = "\n".join(str(widget.render()) for widget in app.screen.query("#modalbody Static"))
    assert text.startswith("⚠ jobs.json could not be read: the output of its jobs is not listed" if said else "No recent job output on disk")


def test_an_unread_state_of_the_playlists_costs_no_playlist(files):
    """One nested too deeply stopped the refresh."""
    _put(files["playlists_state.json"], "nested")
    data = files["gather"]()["research_playlists"]
    assert [playlist.name for playlist in data] == ["p"] and not getattr(data, "unread", 0)


# ---- an entry of a settings file that cannot be used is counted ----

BOXES_LEFT_OUT = {"no-kind": ('[{"name": "desk", "kind": "local"}, {"name": "rack"}]', "desk", 1), "other-kind": ('[{"name": "rack", "kind": "lokal"}, {"name": "desk", "kind": "local"}]', "desk", 1),
                  "no-name": ('{"boxes": [{"name": "desk", "kind": "remote"}, {"kind": "local"}, {"name": " ", "kind": "local"}]}', "desk", 2),
                  "no-object": ('[5, null, {"name": "desk", "kind": "local"}]', "desk", 2), "all": ('[{"name": "rack"}]', "local", 1)}
PLAYLISTS_LEFT_OUT = {"no-name": ('[{"name": "a"}, {"url": "u"}, {"name": "[/b]"}]', ["a", "[/b]"], 1), "blank-and-null": ('[{"name": " "}, {"name": null}, {"name": "a"}]', ["a"], 2),
                      "no-object": ('["x", {"name": "a"}]', ["a"], 1), "all": ('[{}]', [], 1)}
HINT = "click a playlist → the orchestrator checks it for new videos + stages them for the research team"


def _rows(count):
    return f"{count} row{'s' * (count > 1)} could not be used"


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("text,name,count", BOXES_LEFT_OUT.values(), ids=BOXES_LEFT_OUT)
async def test_a_box_that_cannot_be_used_is_counted_in_its_panel(files, text, name, count, width):
    """It was dropped without a word."""
    files["boxes.json"].write_text(text)
    lines, _ = (await _painted(files["gather"](), width))["models"]
    assert [line for line in lines if "boxes.json" in line] == [f"⚠ boxes.json: {_rows(count)}"]
    assert [line for line in lines if line.endswith(" MODELS")] == [name + " MODELS"]


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("text,names,count", PLAYLISTS_LEFT_OUT.values(), ids=PLAYLISTS_LEFT_OUT)
async def test_a_playlist_that_cannot_be_used_is_counted_under_the_others(files, text, names, count, width):
    """One without a name was dropped without a word, and one whose name is null was called None. A click counts rows from the top."""
    files["playlists.json"].write_text('{"playlists": %s}' % text)
    lines, title = (await _painted(files["gather"](), width))["research_playlists"]
    assert lines == [f"▶ check  {name}   never checked" for name in names] + [f"⚠ research_playlists.json: {_rows(count)}"] + [HINT] * bool(names)
    assert title == f"▼ RESEARCH PLAYLISTS ({len(names)})"


JOBS_LEFT_OUT = {"one": ('[{"name": "a"}, 5, {"name": "[/b]"}]', ["a", "[/b]"], 1), "each-kind": ('[null, "x", ["y"], 1.5, true, {"name": "a"}]', ["a"], 5), "all": ('["[/x]"]', [], 1)}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("cron", ["", "0 4 * * * /x/backup.sh\n"], ids=["no-crontab", "crontab"])
@pytest.mark.parametrize("text,names,count", JOBS_LEFT_OUT.values(), ids=JOBS_LEFT_OUT)
async def test_an_entry_of_the_jobs_that_is_no_job_is_counted_under_the_others(files, monkeypatch, text, names, count, cron, width):
    """It was dropped without a word, and with nothing else in the file the panel said that there are no jobs."""
    from fleet_tui.sources import jobs
    monkeypatch.setattr(jobs, "read_crontab", lambda: cron)
    files["cron/jobs.json"].write_text('{"jobs": %s}' % text)
    lines, title = (await _painted(files["gather"](), width))["jobs"]
    names = names + ["backup.sh"] * bool(cron)
    assert [line.split()[0] for line in lines[:-1]] == names and lines[-1] == f"⚠ jobs.json: {_rows(count)}"
    assert title == f"▼ JOBS ({len(names)}) · body / o = output"


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("text,shown", [('[{"name": "a"}, {}]', ["a", "?"]), ("[]", ["(no"])], ids=["jobs", "no-jobs"])
async def test_control_jobs_that_can_be_used_look_as_before(files, text, shown, width):
    files["cron/jobs.json"].write_text('{"jobs": %s}' % text)
    lines, title = (await _painted(files["gather"](), width))["jobs"]
    assert [line.split()[0] for line in lines] == shown and title.startswith(f"▼ JOBS ({len(shown) * (text != '[]')}) ")


@pytest.mark.parametrize("width", [80, 120, 200])
async def test_control_boxes_and_playlists_that_can_be_used_look_as_before(files, width):
    files["boxes.json"].write_text('[{"name": "desk", "kind": " Local "}, {"name": 5, "kind": "remote", "other": 1}]')
    files["playlists.json"].write_text('{"playlists": [{"name": " a "}, {"name": 0, "url": null}]}')
    shown = await _painted(files["gather"](), width)
    assert shown["research_playlists"][0] == ["▶ check  a   never checked", "▶ check  0   never checked", HINT]
    lines = shown["models"][0]
    first = next(at for at, line in enumerate(lines) if line.endswith(" MODELS"))
    assert [line for line in lines if line.endswith(" MODELS")] == ["desk MODELS", "5 MODELS"] and "IN-FLIGHT" not in lines[first - 1]
    assert "could not be used" not in "\n".join(lines)


# ---- an unreadable file of the last checks stays as it is ----

STATE_NOTE = "⚠ research_playlists_state.json could not be read and is left as it is"
CHECKED = '{"talks": {"last_checked": "2026-01-02T00:00:00+00:00", "last_result": "3 new"}, "ai": {"last_checked": "2026-01-03T00:00:00+00:00"}}'
STATES = {"empty": "", "cut-off": CHECKED[:-20], "nested": "[" * 100_000, "null": "null", "list": "[]", "no-text": b"\xff" + CHECKED.encode()}


def _state(files, how):
    """`how` in the place of the file of the last checks, and two playlists; the path."""
    files["playlists.json"].write_text('{"playlists": [{"name": "talks"}, {"name": "ai"}]}')
    path = files["playlists_state.json"]
    path.write_bytes(STATES[how] if isinstance(STATES.get(how), bytes) else STATES.get(how, CHECKED).encode())
    if how not in STATES:
        _put(path, how)
    return path


def _as_it_is(path):
    """What stands at `path`: what kind of file and which one, and its bytes if it is a file."""
    if not os.path.lexists(path):
        return None
    found = os.lstat(path)
    if stat.S_ISREG(found.st_mode):
        path.chmod(0o600)
        content = path.read_bytes()
        path.chmod(stat.S_IMODE(found.st_mode))
        return found.st_ino, found.st_mode, found.st_mtime_ns, content
    return found.st_ino, found.st_mode


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("how", [*STATES, "pipe", "directory", "no-permission"])
async def test_a_request_leaves_an_unreadable_state_of_the_playlists_as_it_is(files, tmp_path, monkeypatch, how, width):
    """Each playlist said "never checked", and the request wrote the file anew with its one entry. A pipe held the monitor."""
    from fleet_tui.sources import research_playlists
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(tmp_path / "requests"))
    path = _state(files, how)
    said = [["▶ check  talks   last check not known", "▶ check  ai   last check not known", STATE_NOTE, HINT], "▼ RESEARCH PLAYLISTS (2)"]
    with _at_most(5):
        data = files["gather"]()
    assert list((await _painted(data, width))["research_playlists"]) == said
    before = _as_it_is(path)
    with _at_most(5):
        assert research_playlists.request_check("talks") and [row["playlist"] for row in research_playlists.pending_requests()] == ["talks"]
        data = files["gather"]()
    assert _as_it_is(path) == before
    assert list((await _painted(data, width))["research_playlists"]) == said


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("how", ["whole", "missing", "dangling-link", "no-entry"])
async def test_control_a_request_is_recorded_in_a_state_that_can_be_read_or_is_not_there(files, tmp_path, monkeypatch, how, width):
    from fleet_tui.sources import research_playlists
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(tmp_path / "requests"))
    path = _state(files, "whole" if how == "no-entry" else how)
    if how == "no-entry":
        path.write_text("{}")
    lines = (await _painted(files["gather"](), width))["research_playlists"][0]
    old = json.loads(CHECKED) if how == "whole" else {}
    assert [re.sub(r"checked \d+d ago", "checked days ago", line) for line in lines] == [
        *(f"▶ check  {name}   {'checked days ago' if old else 'never checked'}" for name in ("talks", "ai")), HINT]
    assert research_playlists.request_check("talks")
    found = json.loads(path.read_text())
    assert found == {**old, "talks": {**old.get("talks", {}), "last_checked": found["talks"]["last_checked"]}}
    lines = (await _painted(files["gather"](), width))["research_playlists"][0]
    assert lines[0] == "▶ check  talks   checked just now" and STATE_NOTE not in lines


NOT_KNOWN, NEVER = "last check not known", "never checked"
RECORDED = {"null": ('{"last_checked": null}', NOT_KNOWN), "text": ('"x"', NOT_KNOWN), "nothing": ("null", NOT_KNOWN), "list": ('[{"last_checked": ""}]', NOT_KNOWN),
            "a-number": ('{"last_checked": 1767312000}', NOT_KNOWN), "false": ('{"last_checked": false}', NOT_KNOWN), "no-time": ('{"last_checked": "[/b] soon"}', NOT_KNOWN),
            "control-a-number-that-is-a-date": ('{"last_checked": 20260102}', "checked days ago"), "control-none": ('{"last_result": "3 new"}', NEVER), "control-blank": ('{"last_checked": ""}', NEVER), "control-object": ("{}", NEVER)}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("entry,said", RECORDED.values(), ids=RECORDED)
async def test_a_last_check_that_is_not_known_is_neither_recent_nor_none(files, entry, said, width):
    """A null, like any value that is no time, was shown as "checked recently", and an entry that is no object as "never checked"."""
    path = _state(files, "whole")
    path.write_text('{"ai": %s, "talks": {"last_checked": "2026-01-02T00:00:00+00:00"}}' % entry)
    lines, title = (await _painted(files["gather"](), width))["research_playlists"]
    assert [re.sub(r"\d+d", "days", line) for line in lines] == ["▶ check  talks   checked days ago", f"▶ check  ai   {said}", HINT]
    assert title == "▼ RESEARCH PLAYLISTS (2)"


def test_a_request_gives_a_playlist_whose_last_check_is_not_known_a_new_one(files, tmp_path, monkeypatch):
    from fleet_tui.sources import research_playlists
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(tmp_path / "requests"))
    _state(files, "whole").write_text('{"ai": "x", "talks": 5}')
    assert research_playlists.request_check("ai")
    assert _drawn(files["gather"]())["research_playlists"][:2] == ["▶ check  talks   last check not known", "▶ check  ai   checked just now"]


def test_without_a_playlist_the_state_is_not_named(files):
    _state(files, "cut-off")
    files["playlists.json"].write_text('{"playlists": []}')
    assert _drawn(files["gather"]())["research_playlists"] == SETTINGS["playlists.json"][3]


# ---- without the jobs of jobs.json nobody knows that none failed ----

FAILED = '{"jobs": [{"id": "1", "name": "nightly", "last_status": "error", "state": "running"}]}'
CLEAR = "no alerts this session — all clear."
JOBS_FILE = {   # what stands there, the counters of the header, the colour of the dot of HEALTH, and the window of the alerts
    "cut-off": ("  jobs.json not read", "yellow", ["⚠ jobs.json could not be read: its failed jobs raise no alert", "no alerts this session."]),
    "failed": ("  ⚠1", "red", [CLEAR]), "whole": ("  ✓clear", "palegreen", [CLEAR]), "missing": ("  ✓clear", "palegreen", [CLEAR]),
    "empty-list": ("  ✓clear", "palegreen", [CLEAR]),
    "one-left-out": ("  jobs.json: 1 row not used", "yellow", ["⚠ jobs.json: 1 row could not be used: a failed job there raises no alert", "no alerts this session."]),
    "two-left-out": ("  jobs.json: 2 rows not used", "yellow", ["⚠ jobs.json: 2 rows could not be used: a failed job there raises no alert", "no alerts this session."]),
    "one-failed-and-one-left-out": ("  ⚠1 jobs.json: 1 row not used", "red", ["⚠ jobs.json: 1 row could not be used: a failed job there raises no alert", "no alerts this session."])}
WITH_JOBS = {"failed": FAILED, "one-left-out": '{"jobs": [{"id": "1", "name": "a", "last_status": "ok"}, 5]}', "two-left-out": '{"jobs": [["failed"], "[/x]"]}',
             "one-failed-and-one-left-out": FAILED.replace("[{", "[null, {")}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("how", JOBS_FILE)
async def test_the_header_is_not_clear_while_the_jobs_are_not_known(files, how, width):
    """It said ✓clear, and so did the window of the alerts, both without the file and without one of its entries. The others are controls."""
    app_module = pytest.importorskip("fleet_tui.app")
    _put(files["cron/jobs.json"], "whole" if how in WITH_JOBS else how)
    if how in WITH_JOBS:
        files["cron/jobs.json"].write_text(WITH_JOBS[how])
    data = {**files["gather"](), "inbox": [], "passback": []}
    data["health"].no_doctor = data["health"].caps_unread = False
    data["alerts"] = [alert for alert in data["alerts"] if "job" in alert]
    chips, colour, window = JOBS_FILE[how]
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._apply(data)
        app._apply(data)   # the history begins with the second
        await pilot.pause()
        header = "".join(part.text for part in app.query_one("HeaderTitle").render_line(0)).strip()
        dot = re.findall(r"\[(?:b |dim )?(\w+)\]●", str(app.query_one("#health").border_title))
        app.action_alerts()
        await pilot.pause()
        shown = [str(widget.render()) for widget in app.screen.query("#modalbody Static")]
    assert header == f"Fleet TUI — v{app_module.VERSION}{chips} · {app.theme}"
    assert (dot, shown, data["alerts"]) == ([colour], window, ["⚠ job failed: nightly"] * ("failed" in how))


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("load,row", [(None, "? big could not be checked (nvidia-smi)"), (0, "◍ big idle"), (95, "▶ big busy")], ids=["not-known", "idle", "busy"])
async def test_the_gpu_load_goes_from_the_real_gather_to_the_panel_and_the_animation(files, monkeypatch, load, row, width):
    """None from the reader, in the data, in the panel and in the timer of the animation, which compares it with a number."""
    import io
    from types import SimpleNamespace
    from fleet_tui.sources import modelstate
    app_module = pytest.importorskip("fleet_tui.app")

    def run(args, **kw):
        if args[0] == "nvidia-smi" and load is not None and "memory" not in args[1]:   # HEALTH asks for its cards itself
            return SimpleNamespace(stdout=f"{load}, 0\n" if args[1].endswith(",index") else f"{load}\n", returncode=0)
        raise FileNotFoundError(args[0])

    def web(url, **kw):
        if str(url).endswith("/api/ps"):
            return io.BytesIO(b'{"models": [{"name": "big", "size": 5000000000, "size_vram": 5000000000}]}')
        raise OSError("nobody")
    files["boxes.json"].unlink()   # one box, `local`, with the models of this machine
    monkeypatch.setattr(modelstate, "_util_cache", {})
    monkeypatch.setattr("subprocess.run", run)
    monkeypatch.setattr("urllib.request.urlopen", web)
    data = {**files["gather"](), "inbox": [], "passback": [], "dispatches": []}
    assert data["util"] is load
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 80)) as pilot:
        await pilot.pause()
        app._cos = {"cats": {"health": False, "posture": False}}   # these two are always animated
        app._apply(data)
        assert app._anything_active() is (load == 95)
        app._cosmetic_tick()
        await pilot.pause()
        lines = str(app.query_one("#models").render()).split("\n")
    assert lines[lines.index("local MODELS") + 1] == row and app.sub_title.split(" · ")[0].endswith("✓clear")


async def test_the_window_of_the_alerts_names_the_file_above_older_alerts(files):
    app_module = pytest.importorskip("fleet_tui.app")
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.pause()
        app._apply(files["gather"]())
        app._alert_history.append(("10:00:00", "⚠ an [/x] alert"))
        shown = []
        for how in ("whole", "cut-off"):
            _put(files["cron/jobs.json"], how)
            app._apply(files["gather"]())
            app.action_alerts()
            await pilot.pause()
            shown.append([str(widget.render()) for widget in app.screen.query("#modalbody Static")])
            await pilot.press("escape")
    assert shown == [["10:00:00  ⚠ an [/x] alert"], [JOBS_FILE["cut-off"][2][0], "10:00:00  ⚠ an [/x] alert"]]


@pytest.mark.parametrize("how,running,unread", [("cut-off", 0, True), ("directory", 0, True), ("running", 1, False), ("missing", 0, False), ("empty-list", 0, False)])
def test_the_json_answers_say_that_the_jobs_could_not_be_read(files, monkeypatch, capsys, how, running, unread):
    """They said 0 and no more. In the last three the file is read or missing, and only the key is new."""
    import sys
    from fleet_tui.fleet_cli import __main__ as cli
    if how == "running":
        files["cron/jobs.json"].write_text(FAILED)
    else:
        _put(files["cron/jobs.json"], how)
    for verb in ("status", "context", "digest"):
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["fleet", verb, "--json"])
        cli.main()
        found = json.loads(capsys.readouterr().out)
        if verb == "digest":
            assert list(found["counts"]) == ["jobs_ok", "jobs_fail", "jobs_running", "jobs_file_unread", "dispatches_recent", "dispatches_running",
                                             "open_feedback_debts", "pending_alerts", "services_down"]
            assert found["counts"]["jobs_running"] == running and found["counts"]["jobs_file_unread"] is unread
            assert [type(found["counts"][key]) for key in ("jobs_ok", "jobs_fail", "jobs_running")] == [int] * 3
        else:
            assert list(found) == ["services", "loaded_models", "gpu", "gpu_unread", "cpu_temp", "ssd_temp", "uptime", "disk_free_gb", "disk_total_gb",
                                   "running_jobs_count", "jobs_file_unread", "active_cloud_legs_count"]
            assert found["running_jobs_count"] == running and type(found["running_jobs_count"]) is int and found["jobs_file_unread"] is unread


UNUSED = {**JOBS_LEFT_OUT, "control-whole": ('[{"name": "a"}]', ["a"], 0), "control-none": ("[]", [], 0)}


@pytest.mark.parametrize("text,left_out", [(text, left_out) for text, _, left_out in UNUSED.values()], ids=UNUSED)
def test_the_command_line_says_that_a_row_of_the_jobs_could_not_be_used(files, monkeypatch, capsys, text, left_out):
    """The monitor says it; these three gave a count that was too low and no word. The key is there only then: ordinary JSON is as before."""
    import sys
    from fleet_tui.fleet_cli import __main__ as cli
    files["cron/jobs.json"].write_text('{"jobs": %s}' % text)

    def run(*args):
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["fleet", *args])
        cli.main()
        return capsys.readouterr().out
    note = f" (jobs.json: {left_out} row{'s' * (left_out > 1)} could not be used)" * bool(left_out)
    for verb, line in (("status", "Running jobs: 0"), ("context", "- Running jobs: 0")):
        shown = run(verb).split("\n")
        assert [one for one in shown if "jobs" in one] == [line + note], shown
        assert sum("jobs.json" in one for one in shown) == bool(left_out)
    line, = (one for one in run("digest").split("\n") if one.startswith("jobs: ok="))
    assert line == "jobs: ok=0 fail=0 running=0" + note
    for verb in ("status", "context", "digest"):
        found = json.loads(run(verb, "--json"))
        counts = found["counts"] if verb == "digest" else found
        keys = list(counts)
        assert counts["jobs_file_unread"] is False and counts.get("jobs_rows_unused", 0) == left_out
        assert ("jobs_rows_unused" in keys) is bool(left_out) and (not left_out or keys.index("jobs_rows_unused") == keys.index("jobs_file_unread") + 1)
        assert ("jobs.json" in json.dumps(found)) is bool(verb == "digest" and left_out)   # its lines are there as text too


# ---- what a collapsed panel and the command line say of an unreadable settings file ----

@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("name,how", [(name, how) for name in SETTINGS for how in ("cut-off", "directory", "whole", "missing")])
async def test_a_collapsed_panel_names_the_file_that_could_not_be_read(files, name, how, width):
    """The title of MODELS did not. The last two are controls."""
    from textual.geometry import Region
    app_module = pytest.importorskip("fleet_tui.app")
    _put(files[name], how)
    data = {**files["gather"](), "path_notices": {}, "bg_agents": []}
    panel, _, title, _ = SETTINGS[name]
    if how in ("whole", "missing"):
        title = {"jobs": "JOBS (N) · body / o = output", "research_playlists": "RESEARCH PLAYLISTS (N)", "models": "MODELS"}[panel].replace("N", str(int(how == "whole")))
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._apply({**data, "cloud": [{"name": "leg"}] if panel == "models" else []})
        app._toggle_section(panel)
        await pilot.pause()
        widget = app.query_one("#" + panel)
        lines = ["".join(part.text for part in line) for line in widget.render_lines(Region(0, 0, widget.outer_size.width, widget.outer_size.height))]
    assert len(lines) == 3 and lines[0].strip("╭╮─ ") == f"▶ {title}" + " · ☁ 1" * (panel == "models") and lines[1].strip("│ ") == ""


UNREAD_LINES = {"boxes.json": "⚠ boxes.json could not be read", "playlists.json": "⚠ research_playlists.json could not be read"}


@pytest.mark.parametrize("how", ["cut-off", "empty", "pipe", "no-permission", "whole", "missing", "no-key", "empty-list"])
@pytest.mark.parametrize("names", [["boxes.json"], ["playlists.json"], list(UNREAD_LINES)], ids=["boxes", "playlists", "both"])
def test_the_command_line_names_an_unreadable_settings_file_at_the_end(files, monkeypatch, capsys, names, how):
    """It said nothing. The last four are controls: their output is the same as with the files as they were."""
    import sys
    from fleet_tui.fleet_cli import __main__ as cli

    def views():
        found = {}
        for verb in (("status",), ("context",), ("digest",), ("status", "--json"), ("context", "--json")):
            monkeypatch.setattr(sys, "argv", ["fleet", *verb])
            cli.main()
            found[verb] = capsys.readouterr().out.split("\n")
        return found
    before = views()
    for name in names:
        _put(files[name], how)
    with _at_most(5):
        after = views()
    said = [UNREAD_LINES[name] for name in names] if how in ("cut-off", "empty", "pipe", "no-permission") else []
    assert after.pop(("digest",)) == before[("digest",)][:-2] + said + before.pop(("digest",))[-2:]   # the last line says that nothing was sent
    assert after.pop(("status",)) == before.pop(("status",))[:-1] + said + [""]
    assert after.pop(("context",)) == before.pop(("context",))[:-1] + ["- " + line for line in said] + [""]
    assert after == before   # the JSON answers
