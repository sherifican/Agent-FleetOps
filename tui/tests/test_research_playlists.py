"""Hermetic tests for sources/research_playlists.py — pure readers + the thin request-writer.
No live fleet, no network; all paths redirected to tmp via env vars."""
import json
import os

import pytest

from fleet_tui.sources import research_playlists as rp
from fleet_tui.models import Playlist


def _cfg(tmp_path, playlists):
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps({"playlists": playlists}))
    return str(p)


def test_read_playlists_valid(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_RESEARCH_PLAYLISTS",
                       _cfg(tmp_path, [{"name": "AI Stuff", "url": "http://x", "kind": "youtube"}]))
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(tmp_path / "state.json"))
    pls = rp.read_playlists()
    assert len(pls) == 1 and isinstance(pls[0], Playlist)
    assert pls[0].name == "AI Stuff" and pls[0].url == "http://x"
    assert pls[0].last_checked == "" and pls[0].kind == "youtube"


def test_read_playlists_missing_config_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_RESEARCH_PLAYLISTS", str(tmp_path / "nope.json"))
    assert rp.read_playlists() == []


def test_read_playlists_malformed_safe(tmp_path, monkeypatch):
    bad = tmp_path / "bad.json"
    bad.write_text("{ not json")
    monkeypatch.setenv("FLEET_RESEARCH_PLAYLISTS", str(bad))
    assert rp.read_playlists() == []


def test_read_playlists_skips_nameless(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_RESEARCH_PLAYLISTS",
                       _cfg(tmp_path, [{"url": "http://x"}, {"name": "Good", "url": "y"}]))
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(tmp_path / "s.json"))
    pls = rp.read_playlists()
    assert len(pls) == 1 and pls[0].name == "Good"


def test_request_check_writes_intent_and_stamps(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_RESEARCH_PLAYLISTS",
                       _cfg(tmp_path, [{"name": "AI Stuff", "url": "http://x"}]))
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(tmp_path / "req"))

    path = rp.request_check("AI Stuff", "http://x")
    assert path and os.path.exists(path)
    d = json.load(open(path))
    assert d["playlist"] == "AI Stuff"
    assert d["pending"] is True
    assert d["action"] == "check_playlist_and_stage"

    # last_checked is stamped and reflected on the next read
    pls = rp.read_playlists()
    assert pls[0].last_checked != ""

    # pending_requests surfaces it (for the orchestrator to process)
    pend = rp.pending_requests()
    assert len(pend) == 1 and pend[0]["playlist"] == "AI Stuff"


def test_request_check_bad_dir_returns_empty(tmp_path, monkeypatch):
    # request dir under a path that can't be created (a file in the way) -> safe "" , never raises
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(blocker / "sub"))
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(tmp_path / "state.json"))
    assert rp.request_check("AI Stuff") == ""


@pytest.mark.parametrize("levels,refused", [(3000, False), (3000, True), (1, True)], ids=["deep", "deep-refused", "shallow-refused"])
def test_a_state_that_cannot_be_written_costs_neither_the_request_nor_the_state(tmp_path, monkeypatch, levels, refused):
    """The request was on disk and request_check() raised, and the state was cut off. How deep Python can write is not the same
    in every version, so two cases have a refusal of their own; the shallow one is read by every version."""
    state, asked = tmp_path / "state.json", []
    deep = '"other": ' + "[" * levels + "]" * levels
    state.write_text("{" + deep + "}")
    if refused:
        def fails(data, **kw):
            asked.append(list(data))
            raise RecursionError
        monkeypatch.setattr(rp.json, "dumps", fails)
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(state))
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(tmp_path / "req"))
    assert os.path.exists(rp.request_check("AI Stuff")) and [row["playlist"] for row in rp.pending_requests()] == ["AI Stuff"]
    assert state.read_text().startswith("{" + deep) and state.read_text().endswith("}")   # with the new time or, if refused, without
    assert not refused or state.read_text() == "{" + deep + "}"
    assert asked == [["other", "AI Stuff"]] * refused or levels > 1 and not asked   # a version that cannot read the deep one does not write it


def _in_the_way(folder):
    folder.write_text("a file")


def _not_writable(folder):
    folder.mkdir(mode=0o500)


def _script(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(tmp_path))


def _raises(tmp_path, monkeypatch):
    def fails(*args):
        raise ValueError("no path")
    _script(tmp_path, monkeypatch)
    monkeypatch.setattr(rp, "request_check", fails)


def _no_script(tmp_path, monkeypatch):
    monkeypatch.delenv("FLEET_TUI_CURATION_DIR", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)


def _own_folder(tmp_path, monkeypatch):
    _no_script(tmp_path, monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", "/x/[b]")


def _switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", "")


REQUESTED = "▶ Requested check: [/b] talks — the orchestrator will stage any new videos"
NO_MESSAGE = "▶ Requested check: [/b] talks — no message sent, not configured: curation_dir "
NOT_REQUESTED = "Check not requested: [/b] talks — the request could not be written"
ASKED = {"in-the-way": (_in_the_way, _script, NOT_REQUESTED), "not-writable": (_not_writable, _script, NOT_REQUESTED),
         "in-the-way-no-script": (_in_the_way, _no_script, NOT_REQUESTED), "raises": (lambda folder: None, _raises, NOT_REQUESTED),
         "control": (lambda folder: None, _script, REQUESTED), "no-script": (lambda folder: None, _no_script, NO_MESSAGE + "(set FLEET_TUI_CURATION_DIR, or curation_dir in ~/.config/fleet_tui/paths.json)"),
         "no-script-own-folder": (lambda folder: None, _own_folder, NO_MESSAGE + "(set FLEET_TUI_CURATION_DIR, or curation_dir in /x/[b]/fleet_tui/paths.json)"),
         "switched-off": (lambda folder: None, _switched_off, NO_MESSAGE + "(FLEET_TUI_CURATION_DIR has no usable value; while it is set, paths.json is not read)")}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("prepare,script,said", ASKED.values(), ids=ASKED)
async def test_a_check_is_announced_only_if_the_request_was_written(tmp_path, monkeypatch, prepare, script, said, width):
    """A click said "Requested check" and sent the message also when nothing had been written. Without `curation_dir` it said only
    that this is not configured, not where to set it and not that the request was there."""
    app_module = pytest.importorskip("fleet_tui.app")
    from textual.widgets._toast import Toast
    requests, state, sent = tmp_path / "requests", tmp_path / "state.json", []
    prepare(requests)
    script(tmp_path, monkeypatch)
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(requests))
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(state))
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None
    async with app.run_test(size=(width, 60), notifications=True) as pilot:
        await pilot.pause()
        monkeypatch.setattr("subprocess.Popen", lambda args, **kw: sent.append(args))
        app._apply({**app_module.gather_data(), "path_notices": {}, "research_playlists": [Playlist("[/b] talks", "u")]})
        await pilot.pause()
        assert await pilot.click("#research_playlists", offset=(6, 1))
        await pilot.pause()
        toast, = app.query(Toast)
        assert " ".join(str(toast.render()).split()).removeprefix("Research ") == said   # the title stands above it
        shown = toast._notification
    written = [row["playlist"] for row in rp.pending_requests()]
    assert (written, state.exists()) == (([], False) if said == NOT_REQUESTED else (["[/b] talks"], True))
    assert [args[1] for args in sent] == [str(tmp_path / "claude_tg.sh")] * (said == REQUESTED)
    assert shown.severity == ("warning" if said == NOT_REQUESTED else "information")
