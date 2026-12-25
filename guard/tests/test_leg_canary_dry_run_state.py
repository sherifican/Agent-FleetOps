"""A dry run of guard/leg_canary.py writes nothing, whatever it finds in the state file."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from guard import leg_canary  # noqa: E402

BAD_BYTES = b"{this is not valid json at all"


@pytest.mark.parametrize("mode, options, message, files", [
    ("real", [], "UNMEASURED: no leg is configured", []),
    ("dry", ["--dry-run"], "DRY RUN: wiring proved; NO leg was probed -> UNMEASURED", []),
    ("explicit", ["--legs", ""], "SELECTION UNMEASURED: empty --legs selection", []),
    ("disabled", [], "DISABLED ONLY: no active leg was probed -> UNMEASURED", ["state.json.last-run"]),
])
def test_no_active_leg(tmp_path, monkeypatch, capsys, mode, options, message, files):
    legs = [leg_canary.Leg("off", ["unused"], disabled="test")] if mode == "disabled" else []
    monkeypatch.setattr(leg_canary, "LEGS", legs)
    monkeypatch.setattr(leg_canary, "_default_runner", lambda *args: pytest.fail("unexpected probe"))
    folder = tmp_path / "state"
    folder.mkdir()
    rc = leg_canary.main(["--state", str(folder / "state.json"), *options])
    out = capsys.readouterr().out
    assert (rc, sorted(p.name for p in folder.iterdir()), message in out) == (2, files, True), out


def test_a_dry_run_reports_a_corrupt_state_file_and_writes_nothing(tmp_path, capsys):
    """It used to leave a `.corrupt-<timestamp>` copy behind, one per dry run."""
    folder = tmp_path / "state"
    folder.mkdir()
    state = folder / "state.json"
    state.write_bytes(BAD_BYTES)

    rc = leg_canary.main(["--state", str(state), "--dry-run"])
    out = capsys.readouterr().out

    assert [p.name for p in folder.iterdir()] == ["state.json"], "a dry run writes no file"
    assert state.read_bytes() == BAD_BYTES
    assert rc == 2
    assert f"UNMEASURED: state file at {state} did not parse" in out, "the corrupt state is still reported"
    assert "bytes preserved at" not in out, "and no copy is claimed"
    assert "DRY RUN: wiring proved; NO leg was probed -> UNMEASURED" in out


def test_control_a_real_run_still_preserves_the_bytes(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state.json"
    state.write_bytes(BAD_BYTES)
    monkeypatch.setattr(leg_canary, "LEGS", [leg_canary.Leg("testleg", ["echo"])])
    monkeypatch.setattr(leg_canary, "_default_runner", lambda argv, prompt, timeout: (0, "no token"))

    rc = leg_canary.main(["--state", str(state)])
    out = capsys.readouterr().out

    copies = list(tmp_path.glob("state.json.corrupt-*"))
    assert len(copies) == 1 and copies[0].read_bytes() == BAD_BYTES == state.read_bytes()
    assert f"UNMEASURED: state file at {state} did not parse — bytes preserved at {copies[0]}" in out
    assert rc == 2
