"""Configuration boundaries: absent paths never become accidental filesystem targets."""
import importlib
import json
import os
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

    monkeypatch.setattr("subprocess.run", Mock(side_effect=FileNotFoundError("fixture")))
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
    assert text == "(unavailable)"


def test_a_pipe_in_place_of_a_brief_does_not_hold_the_window_of_its_dispatch(files):
    from fleet_tui.sources import dispatch
    brief = files["d/a.out"].parent / "a.brief"
    brief.write_text("the brief")
    assert (dispatch.full_output("a")["brief"], dispatch.full_output("a")["text"]) == ("the brief", files["d/a.out"].read_text())   # control
    brief.unlink()
    os.mkfifo(brief)
    with _at_most(5):
        found = dispatch.full_output("a")
    assert (found["brief"], found["text"]) == ("", "(unavailable)")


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
