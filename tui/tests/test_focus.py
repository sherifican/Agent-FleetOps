"""Tests for the focus source module."""

import json
import os
import sys
import tempfile
from unittest import mock

import pytest

from fleet_tui.sources.focus import (
    is_on,
    read_state,
    turn_on,
    turn_off,
    _lock_path
)


@pytest.fixture(autouse=True)
def setup_lock_path(tmp_path, monkeypatch):
    """Set up a temporary lock file path for each test."""
    lock_file = tmp_path / "watchers.lock"
    monkeypatch.setenv("FLEET_TUI_CURATION_DIR", str(lock_file.parent))
    return lock_file


def test_absent_lock_file(setup_lock_path):
    """Test behavior when lock file is absent."""
    # Ensure the file doesn't exist
    assert not os.path.exists(setup_lock_path)
    
    # is_on should return False
    assert is_on() is False
    
    # read_state should return FocusState(on=False, scope="noisy")
    state = read_state()
    assert state.on is False
    assert state.scope == "noisy"


def test_turn_on(setup_lock_path):
    """Test turning on focus mode."""
    # Initially off
    assert is_on() is False
    
    # Turn on
    state = turn_on("noisy")
    
    # Should be on now
    assert is_on() is True
    
    # Check the returned state
    assert state.on is True
    assert state.scope == "noisy"
    assert state.by == "tui"
    assert state.since != ""
    
    # Verify file content
    with open(setup_lock_path, "r") as f:
        data = json.load(f)
        assert "since" in data
        assert data["by"] == "tui"
        assert data["scope"] == "noisy"


def test_turn_off(setup_lock_path):
    """Test turning off focus mode."""
    # Turn on first
    turn_on()
    
    # Should be on
    assert is_on() is True
    
    # Turn off
    turn_off()
    
    # Should be off now
    assert is_on() is False


def test_turn_off_already_absent(setup_lock_path):
    """Test that turning off when already absent doesn't raise."""
    # File doesn't exist yet
    assert not os.path.exists(setup_lock_path)
    
    # This should not raise
    turn_off()


def test_turn_on_idempotent(setup_lock_path):
    """Test that turning on multiple times is idempotent."""
    # Turn on first time
    state1 = turn_on("noisy")
    
    # Turn on second time
    state2 = turn_on("all")
    
    # Should still be on
    assert is_on() is True
    
    # Should have the latest values
    assert state2.scope == "all"
    assert state2.by == "tui"
    
    # File should contain the latest data
    with open(setup_lock_path, "r") as f:
        data = json.load(f)
        assert data["scope"] == "all"


def test_malformed_lock_file(setup_lock_path):
    """Test behavior with malformed lock file."""
    # Create a malformed file
    with open(setup_lock_path, "w") as f:
        f.write("garbage{")
    
    # is_on should return True (file exists)
    assert is_on() is True
    
    # read_state should not raise and should return on=True with default values
    state = read_state()
    assert state.on is True
    assert state.scope == "noisy"
    assert state.since == ""
    assert state.by == ""


@pytest.fixture
def digit_limit():
    """Python's own limit. With PYTHONINTMAXSTRDIGITS=0 a number of 5000 digits would be read like any other."""
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    yield
    sys.set_int_max_str_digits(before)


LONG = "9" * 5000
# Valid JSON that is no object, and a number Python refuses to read; "%s" is where the object has it.
NO_OBJECT = {"empty-list": "[]", "list": '[{"by": "me"}]', "number": "5", "text": '"on"', "null": "null", "long-number": LONG,
             "nested-list": "[" * 100_000 + "]" * 100_000}
UNUSABLE = {**NO_OBJECT, "long-number-inside": '{"since": %s, "by": "me", "scope": "all"}' % LONG,
            "deeply-nested": "[" * 100_000, "no-text": b"\xff\xfe\x00"}


@pytest.mark.parametrize("content", UNUSABLE.values(), ids=UNUSABLE)
def test_an_unusable_lock_file_gives_the_same_state_as_a_malformed_one(setup_lock_path, digit_limit, content):
    setup_lock_path.write_bytes(content if isinstance(content, bytes) else content.encode())
    state = read_state()
    assert (state.on, state.scope, state.since, state.by) == (True, "noisy", "", "")
    assert is_on() is True
    # The next write replaces it, and the next toggle removes it.
    assert (turn_on("all", by="me").scope, read_state().by) == ("all", "me")
    turn_off()
    assert read_state().on is False


# --- the other state files of the monitor, with the same content ----------------------------------------------

def _inbox_flags(tmp_path, monkeypatch, content):
    from fleet_tui.sources import inbox
    (tmp_path / "gh").write_text("an alert")
    monkeypatch.setattr(inbox, "GITHUB_ALERT", str(tmp_path / "gh"))
    found = []
    for name in ("BACKUP_ALERT", "SUPPLY_ALERT", "DEP_TRIGGER", "CURATION_TRIGGER", "TELEGRAM_TRIGGER"):
        (tmp_path / name).write_text(content)
        monkeypatch.setattr(inbox, name, str(tmp_path / name))
        found.append([item.source for item in inbox.list_inbox()])
        (tmp_path / name).unlink()
    return found, [["github", source] for source in ("backup", "supply", "dep", "curation", "telegram")]


def _dispatches(tmp_path, monkeypatch, content):
    from fleet_tui.sources import dispatch
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", str(tmp_path))
    for age, (name, text) in enumerate([("b", '{"leg": "good"}'), ("a", content)]):
        (tmp_path / f"{name}.meta").write_text(text)
        os.utime(tmp_path / f"{name}.meta", (1000 + age, 1000 + age))
    return [(row["base"], row["leg"]) for row in dispatch.recent()], [("a", "?"), ("b", "good")]


def _ratings(tmp_path, monkeypatch, content):
    from fleet_tui.sources import ratings
    (tmp_path / "r").write_text('{"target": "x", "up": true}\n' + content + '\n{"target": "x", "up": true}\n')
    return {name: row["up"] for name, row in ratings.summary(str(tmp_path / "r")).items()}, {"x": 2}


def _requests(tmp_path, monkeypatch, content):
    from fleet_tui.sources import research_playlists
    monkeypatch.setenv("FLEET_RESEARCH_REQUEST_DIR", str(tmp_path))
    (tmp_path / "a.json").write_text(content)
    (tmp_path / "b.json").write_text('{"pending": true}')
    return research_playlists.pending_requests(), [{"pending": True}]


def _events(tmp_path, monkeypatch, content):
    from fleet_tui.fleet_cli import events
    monkeypatch.setattr(events, "EVENTS_PATH", str(tmp_path / "e"))
    (tmp_path / "e").write_text('{"kind": "a"}\n' + content + "\n")
    return events.read_events(), [{"kind": "a"}]


def _presets(tmp_path, monkeypatch, content):
    from fleet_tui.fleet_cli import presets
    monkeypatch.setattr(presets, "PRESETS_PATH", str(tmp_path / "p"))
    (tmp_path / "p").write_text(content)
    found = presets.load_presets()
    return (found, (tmp_path / "p").read_text()), (presets.DEFAULT_PRESETS, content)   # the file stays as it is


READERS = {"inbox": _inbox_flags, "dispatches": _dispatches, "ratings": _ratings, "requests": _requests,
           "events": _events, "presets": _presets}


@pytest.mark.parametrize("content", NO_OBJECT.values(), ids=NO_OBJECT)
@pytest.mark.parametrize("reader", READERS.values(), ids=READERS)
def test_another_state_file_that_is_no_object_costs_only_itself(tmp_path, monkeypatch, digit_limit, reader, content):
    found, expected = reader(tmp_path, monkeypatch, content)
    assert found == expected


def test_a_long_number_in_a_preset_leaves_the_other_presets(tmp_path, monkeypatch, digit_limit):
    from fleet_tui.fleet_cli import presets
    monkeypatch.setattr(presets, "PRESETS_PATH", str(tmp_path / "p"))
    (tmp_path / "p").write_text('{"mine": {"cmd": "c", "n": %s}, "yours": {"cmd": "d"}}' % LONG)
    assert {name: row["cmd"] for name, row in presets.load_presets().items()} == {"mine": "c", "yours": "d"}


@pytest.mark.parametrize("content", [b'{"mine": "\xff"}', b"[" * 100_000 + b"]" * 100_000, None],
                         ids=["no-text", "deeply-nested", "directory"])
def test_a_presets_file_that_cannot_be_read_gives_the_defaults(tmp_path, monkeypatch, content):
    from fleet_tui.fleet_cli import presets
    path = tmp_path / "p"
    path.mkdir() if content is None else path.write_bytes(content)
    monkeypatch.setattr(presets, "PRESETS_PATH", str(path))
    assert presets.load_presets() == presets.DEFAULT_PRESETS
    assert path.is_dir() if content is None else path.read_bytes() == content


def test_control_an_absent_presets_file_and_one_that_is_not_json_are_written_with_the_defaults(tmp_path, monkeypatch):
    """As README.md says; keep a copy of a file edited by hand."""
    from fleet_tui.fleet_cli import presets
    path = tmp_path / "new" / "p"
    monkeypatch.setattr(presets, "PRESETS_PATH", str(path))
    for _ in range(2):
        assert presets.load_presets() == json.loads(path.read_text()) == presets.DEFAULT_PRESETS
        path.write_text('{"mine": ')


@pytest.mark.parametrize("row", ['{"target": ["y"], "up": true}', '{"target": {"y": 1}}'], ids=["list", "object"])
def test_a_rating_whose_target_is_no_name_costs_only_itself(tmp_path, monkeypatch, row):
    found, expected = _ratings(tmp_path, monkeypatch, row)
    assert found == expected


@pytest.mark.parametrize("speed", ["9" * 4000, "1e999", "NaN"], ids=["4000-digits", "infinity", "nan"])
def test_a_rating_with_an_impossible_speed_keeps_its_vote(tmp_path, speed):
    from fleet_tui.sources import ratings
    path = tmp_path / "r"
    path.write_text('{"target": "x", "up": true, "speed_s": 4}\n{"target": "x", "up": true, "speed_s": %s}\n' % speed)
    row = ratings.summary(str(path))["x"]
    assert (row["up"], row["avg_speed_s"]) == (2, 4)
