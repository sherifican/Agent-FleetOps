"""Package 1 gate hardening (round-2 review gaps). Test-only: no source change.

Closes the three gate holes both round-2 reviewers measured on the accepted build:
  grok F1 / Sol mixed-digit row  a leading ASCII 1 followed by a non-ASCII decimal digit must stay unknown.
                                 The `[1-9]\\d*` mutant (m7) turns "1" + U+0660 into failed with rc 10.
  grok F2 / Sol F2               a very long nonzero rc must be reported as its exact value in recent() and
                                 full_output(). A truncating converter still returned a positive int.
  grok F3                        the four ASCII separators for which str.isspace() is true (U+001C..U+001F) are
                                 not in the strip set, so "0" padded with one of them is unknown. A bare
                                 str.strip() mutant would turn each into ok, which is a false green.
Every non-ASCII or control character below is written as an escape, so the source holds none.
"""
import json
import os
import pathlib

import pytest

from fleet_tui.sources import dispatch


@pytest.fixture
def ddir(tmp_path, monkeypatch):
    d = tmp_path / "d"
    d.mkdir()
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", str(d))
    return d


def _fake(ddir, rc, name="20261221-000000-t"):
    base = str(ddir / name)
    pathlib.Path(base + ".meta").write_text(json.dumps({"leg": "t", "cmd": "x", "brief": "b", "started": name[:15]}))
    pathlib.Path(base + ".brief").write_text("b")
    pathlib.Path(base + ".out").write_text("looks fine")
    pathlib.Path(base + ".rc").write_text(rc, encoding="utf-8")
    pathlib.Path(base + ".done").write_text("")
    return base


def _views(base):
    row = dispatch.recent()[0]
    full = dispatch.full_output(os.path.basename(base))
    return dispatch.outcome_of(base), row, full


def _assert_unknown(base, rc):
    outcome, row, full = _views(base)
    assert outcome == "unknown", (repr(rc), outcome)
    assert row["outcome"] == "unknown" and row["rc"] is None, (repr(rc), row["outcome"], row["rc"])
    assert full["outcome"] == "unknown" and full["rc"] is None, (repr(rc), full["outcome"], full["rc"])
    assert "green" not in dispatch.status_markup(row["outcome"], row["rc"])


@pytest.mark.parametrize("rc", [
    "1\u0660",        # ASCII 1 + ARABIC-INDIC DIGIT ZERO (the measured m7 case: mutant gives failed, rc 10)
    "1\u0663\n",      # ASCII 1 + ARABIC-INDIC DIGIT THREE
    "2\u0966",        # ASCII 2 + DEVANAGARI DIGIT ZERO
    "9\uff10",        # ASCII 9 + FULLWIDTH DIGIT ZERO
    "1\U0001d7ce",    # ASCII 1 + MATHEMATICAL BOLD DIGIT ZERO (outside the BMP)
], ids=["arabic0", "arabic3-nl", "devanagari0", "fullwidth0", "mathbold0"])
def test_ascii_lead_then_nonascii_digit_is_unknown(ddir, rc):
    _assert_unknown(_fake(ddir, rc), rc)


@pytest.mark.parametrize("rc", [
    "0\x1c", "0\x1d", "0\x1e", "0\x1f",      # trailing: a bare str.strip() would make each ok (false green)
    "\x1c0", "\x1f0\n",                      # leading
    "1\x1e",                                 # on a failure code: must not become failed either
], ids=["fs-tail", "gs-tail", "rs-tail", "us-tail", "fs-head", "us-head-nl", "rs-on-1"])
def test_ascii_isspace_separators_are_not_stripped(ddir, rc):
    assert rc.replace("0", "").replace("1", "").replace("\n", "").isspace()  # positive control: str.isspace() is True
    _assert_unknown(_fake(ddir, rc), rc)


@pytest.mark.parametrize("digits", [
    "1" + "0" * 5000,           # the round-2 row; a truncating converter returned 10**4999
    "1" + "0" * 4999 + "7",     # last digit differs, so a cut that drops it cannot equal the value
    "9" * 5001,
], ids=["1e5000", "1e5000-plus-7", "nines-5001"])
def test_very_long_rc_is_reported_exactly(ddir, digits):
    want = 0
    for ch in digits:                         # build the expected int without int(str), which the digit limit refuses
        want = want * 10 + (ord(ch) - 48)
    base = _fake(ddir, digits + "\n")
    outcome, row, full = _views(base)
    assert outcome == "failed" and row["outcome"] == "failed" and full["outcome"] == "failed"
    assert type(row["rc"]) is int and row["rc"] == want
    assert type(full["rc"]) is int and full["rc"] == want
