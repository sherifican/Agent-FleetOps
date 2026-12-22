"""orchestrator-authored gate for sources/curation.py — pass-log parsing + the trigger control. No textual."""
import importlib
import json
import os
import sys

import pytest

from fleet_tui.sources import curation
from .test_passback import _at_most


LEDGER = """\
## PASS 65 — 2026-07-06 — CHANGE (1 memory-update) — validate-at-shipping-level ADDENDUM 3
- CONTEXT: watcher fired at the B2 ship-gate result.
- APPLIED (1 gated): ADDENDUM 3 to feedback-validate-at-shipping-level — a swap's win can invert.
- HYGIENE: clean (126 files).

## PASS 59 — 2026-07-06T07:43:58 — NO-OP
- no activity: lines=+0 mem=N harvest=N

## PASS 66 — 2026-07-06 — CHANGE (2 memory-create + 4 revise) — Fable-5 handover capture
- CONTEXT: owner had 3 legs review two PDFs.
- APPLIED (2 NEW + 4 revise): NEW feedback-boundary-first-verification · NEW dependency-cascade.
- HYGIENE: clean (128 files).
"""


def _wire(tmp_path, monkeypatch, ledger=LEDGER, trigger=None):
    lg = tmp_path / "CURATION_LEDGER.md"; lg.write_text(ledger)
    tg = tmp_path / ".trigger"; tg.write_text(json.dumps(trigger if trigger is not None else {}))
    monkeypatch.setattr(curation, "LEDGER", str(lg))
    monkeypatch.setattr(curation, "TRIGGER", str(tg))
    return lg, tg


def test_recent_passes_sorted_by_date_not_file_order(tmp_path, monkeypatch):
    # ordering is by DATE (newest first), NOT file order — the ledger isn't chronological. Date-only
    # CHANGE passes (2026-07-06) normalize to end-of-day, so they sort above the same-day 07:43 NO-OP.
    _wire(tmp_path, monkeypatch)
    passes = curation.recent_passes()
    assert [p["pass_n"] for p in passes] == ["65", "66", "59"]
    p66 = next(p for p in passes if p["pass_n"] == "66")
    assert p66["kind"] == "CHANGE" and "Fable-5 handover" in p66["headline"]
    assert "APPLIED (2 NEW + 4 revise)" in p66["summary"]
    p59 = next(p for p in passes if p["pass_n"] == "59")
    assert p59["kind"] == "NO-OP" and "no activity" in p59["summary"]


def test_cross_day_ordering_newest_day_first(tmp_path, monkeypatch):
    _wire(tmp_path, monkeypatch, ledger=(
        "## PASS 70 — 2026-07-06T10:00:00 — NO-OP\n- no activity: lines=+0\n\n"
        "## PASS 71 — 2026-07-08 — CHANGE (1) — newer day\n- APPLIED (1): x\n\n"
        "## PASS 72 — 2026-07-07T09:00:00 — NO-OP\n- no activity: lines=+0\n"))
    assert [p["pass_n"] for p in curation.recent_passes()] == ["71", "72", "70"]   # 07-08, 07-07, 07-06


def test_recent_passes_limit_and_empty(tmp_path, monkeypatch):
    _wire(tmp_path, monkeypatch)
    assert len(curation.recent_passes(limit=2)) == 2
    _wire(tmp_path, monkeypatch, ledger="")
    assert curation.recent_passes() == []
    # missing file → [], never raises
    monkeypatch.setattr(curation, "LEDGER", str(tmp_path / "nope.md"))
    assert curation.recent_passes() == []


def test_trigger_status(tmp_path, monkeypatch):
    _wire(tmp_path, monkeypatch, trigger={"pending": True, "pass_n": 66, "reasons": ["+1742 lines"]})
    st = curation.trigger_status()
    assert st["pending"] is True and st["pass_n"] == 66 and st["reasons"] == ["+1742 lines"]
    # corrupt/missing trigger → safe defaults
    monkeypatch.setattr(curation, "TRIGGER", str(tmp_path / "gone"))
    st2 = curation.trigger_status()
    assert st2["pending"] is False and st2["reasons"] == []


def test_queue_pass_flips_pending_true_preserving_json(tmp_path, monkeypatch):
    _, tg = _wire(tmp_path, monkeypatch, trigger={"pending": False, "pass_n": 66, "signal": {"x": 1}})
    assert curation.queue_pass() is True
    d = json.loads(tg.read_text())
    assert d["pending"] is True
    assert d["signal"] == {"x": 1}                 # preserved the rest of the trigger
    assert d["reasons"] == ["manual trigger from TUI"]
    assert curation.trigger_status()["pending"] is True


def _spoil(path, how):
    path.unlink()
    if how == "pipe":
        os.mkfifo(path)
    else:
        path.write_bytes(b"\xff" if how == "no-text" else b"{}")
        path.chmod(0 if how == "no-permission" else 0o600)


async def _window(size=(120, 60)):
    app_module = pytest.importorskip("fleet_tui.app")
    app = app_module.FleetTUI()
    async with app.run_test(size=size) as pilot:
        await app.push_screen(app_module.CurationModal())
        await pilot.pause()
        return [str(widget.render()) for widget in app.screen.query(".itembody, #modalbody Static")]


@pytest.mark.parametrize("name,shown", [("CURATION_LEDGER.md", ["no pass queued right now", "the pass log could not be read"]),
                                        (".trigger", ["the trigger file could not be read", "no curation passes logged yet."])])
@pytest.mark.parametrize("how", ["pipe", "no-permission", "no-text"])
async def test_a_file_that_could_not_be_read_is_not_an_empty_one(tmp_path, monkeypatch, name, shown, how):
    """A pipe stopped the window, and with it the monitor; the others looked like no log and no pass."""
    _wire(tmp_path, monkeypatch, ledger="")
    assert await _window() == ["no pass queued right now", "no curation passes logged yet."]   # control
    _spoil(tmp_path / name, how)
    with _at_most(2):
        status, passes = curation.trigger_status(), curation.recent_passes()
    assert await _window() == shown
    assert status["unread"] is (name == ".trigger") and (passes, getattr(passes, "unusable", 0)) == ([], int(name != ".trigger"))


def test_no_pass_is_queued_into_a_pipe(tmp_path, monkeypatch):
    """The reader, and behind it the writer that is used without fleet_state, waited for the other end."""
    try:
        with monkeypatch.context() as patch:
            patch.setitem(sys.modules, "fleet_state", None)
            importlib.reload(curation)
        _, trigger = _wire(tmp_path, monkeypatch)
        assert curation.queue_pass() is True and json.loads(trigger.read_text())["pending"] is True   # control
        _spoil(trigger, "pipe")
        with _at_most(2):
            assert curation.queue_pass() is False
        assert trigger.is_fifo()
    finally:
        importlib.reload(curation)
