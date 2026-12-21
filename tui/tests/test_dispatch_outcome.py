"""Orchestrator-authored RED gate for package 1: no false green in the TUI dispatch box.

Defect (read in source at v0.1.12 / 63b5544): sources/dispatch.py submit() runs
`<cmd> … > log 2>&1; touch <base>.done`, so the worker's exit status is discarded, and app.py renders
`[green]✓ done[/]` for any finished dispatch without a .PARTIAL marker. A worker that exits non-zero with no
output (timeout 124, crash, the dispatch-wrapper template's empty-output `exit 1`) shows as a green done.

Contract:
  * dispatch._shell_command(cmd, base) returns EXACTLY
      f"{cmd} {q(base+'.brief')} {q(base+'.out')} > {q(base+'.log')} 2>&1; "
      f"echo $? > {q(base+'.rc.tmp')}; mv {q(base+'.rc.tmp')} {q(base+'.rc')}; touch {q(base+'.done')}"
    (q = shlex.quote) and submit() passes that string as the 4th element of ['setsid','sh','-c', …].
  * dispatch.outcome_of(base) -> "running" | "partial" | "ok" | "failed" | "unknown"
      running = no .done; partial = .done + a .PARTIAL marker (marker wins over rc);
      ok = .done + .rc holds 0; failed = .done + .rc holds a non-zero integer;
      unknown = .done but .rc missing or not one decimal integer after stripping whitespace.
  * recent() rows and full_output() add "outcome" and "rc" (int or None); "running"/"partial" keep meaning.
  * dispatch.status_markup(outcome, rc) is the only outcome→markup mapping; only "ok" contains "green";
    "failed" names the rc; "unknown" says unknown. app.py has no hard-coded "[green]✓ done[/]".
  * clear_done() also archives .rc and .rc.tmp.
  * tests/_isolation.py _dispatch_fixture accepts exactly the new string for worker `true` or `false`, and the
    isolation-module pin is re-stamped by its documented procedure.
Pure-source tests: no textual import."""
import json
import os
import pathlib
import shlex
import time

import pytest

from fleet_tui.sources import dispatch

APP = pathlib.Path(dispatch.__file__).resolve().parents[1] / "app.py"


def _finish(base, secs=6.0):
    end = time.time() + secs
    while time.time() < end:
        if os.path.exists(base + ".done"):
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def ddir(tmp_path, monkeypatch):
    d = tmp_path / "d"
    d.mkdir()
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", str(d))
    return d


def _fake(ddir, name="20261221-000000-t", done=True, rc=None, partial=False, out=""):
    base = str(ddir / name)
    pathlib.Path(base + ".meta").write_text(json.dumps({"leg": "t", "cmd": "x", "brief": "b", "started": name[:15]}))
    pathlib.Path(base + ".brief").write_text("b")
    if out:
        pathlib.Path(base + ".out").write_text(out)
    if rc is not None:
        pathlib.Path(base + ".rc").write_text(rc)
    if partial:
        pathlib.Path(base + ".out.PARTIAL").write_text("{}")
    if done:
        pathlib.Path(base + ".done").write_text("")
    return base


# ---- end to end: the real submit() path records the worker status -------------------------------------------

@pytest.mark.parametrize("cmd,want_rc,want", [("true", 0, "ok"), ("false", 1, "failed")])
def test_submit_records_rc(ddir, cmd, want_rc, want):
    base = dispatch.submit(cmd, "task", label="t", allowed={cmd})
    assert base and _finish(base)
    assert os.path.exists(base + ".rc"), "submit() must record the worker exit status in <base>.rc"
    assert open(base + ".rc").read().strip() == str(want_rc)
    assert not os.path.exists(base + ".rc.tmp")
    assert dispatch.outcome_of(base) == want
    row = dispatch.recent()[0]
    assert row["outcome"] == want and row["rc"] == want_rc and row["running"] is False
    o = dispatch.full_output(os.path.basename(base))
    assert o["outcome"] == want and o["rc"] == want_rc


def test_shell_command_exact_form(tmp_path):
    base = str(tmp_path / "d" / "20261221-000000-a b'c")      # space + quote: quoting must hold
    q = shlex.quote
    want = (f"true {q(base + '.brief')} {q(base + '.out')} > {q(base + '.log')} 2>&1; "
            f"echo $? > {q(base + '.rc.tmp')}; mv {q(base + '.rc.tmp')} {q(base + '.rc')}; "
            f"touch {q(base + '.done')}")
    assert dispatch._shell_command("true", base) == want


def test_shell_command_orders_rc_before_done(tmp_path):
    s = dispatch._shell_command("true", str(tmp_path / "x"))
    assert s.index("echo $?") > s.index("2>&1;")          # status captured right after the worker
    assert s.index("mv ") < s.index("touch ")             # rc lands before .done
    assert s.count(";") == 3


# ---- outcome classification from file state (covers timeout/crash shapes the harness cannot spawn) -------------

@pytest.mark.parametrize("rc,want_rc,want", [
    ("0\n", 0, "ok"),
    ("1\n", 1, "failed"),          # zero-output crash / wrapper template empty-output exit 1
    ("124\n", 124, "failed"),      # zero-output timeout
    ("2\n", 2, "failed"),
    ("  7  ", 7, "failed"),
])
def test_outcome_from_rc_file(ddir, rc, want_rc, want):
    base = _fake(ddir, rc=rc)
    assert dispatch.outcome_of(base) == want
    row = dispatch.recent()[0]
    assert row["outcome"] == want and row["rc"] == want_rc


@pytest.mark.parametrize("rc", [None, "", "abc", "1 2", "0x1", "-1", "1.0"])
def test_missing_or_torn_rc_is_unknown_never_ok(ddir, rc):
    base = _fake(ddir, rc=rc, out="looks fine")
    assert dispatch.outcome_of(base) == "unknown"
    row = dispatch.recent()[0]
    assert row["outcome"] == "unknown" and row["rc"] is None
    assert "green" not in dispatch.status_markup(row["outcome"], row["rc"])


def test_partial_marker_wins_over_rc(ddir):
    base = _fake(ddir, rc="0\n", partial=True, out="some")
    assert dispatch.outcome_of(base) == "partial"
    row = dispatch.recent()[0]
    assert row["partial"] is True and row["outcome"] == "partial"


def test_running_outcome(ddir):
    base = _fake(ddir, done=False)
    assert dispatch.outcome_of(base) == "running"
    row = dispatch.recent()[0]
    assert row["outcome"] == "running" and row["running"] is True and row["rc"] is None


def test_full_output_unknown_dispatch_safe():
    o = dispatch.full_output("does-not-exist")
    assert o["running"] is False and o["outcome"] == "unknown" and o["rc"] is None


def test_full_output_carries_outcome(ddir):
    base = _fake(ddir, rc="124\n")
    o = dispatch.full_output(os.path.basename(base))
    assert o["outcome"] == "failed" and o["rc"] == 124 and o["partial"] is False


# ---- rendering ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("outcome,rc", [("ok", 0), ("failed", 1), ("failed", 124), ("partial", 2),
                                        ("unknown", None), ("running", None)])
def test_status_markup_green_only_for_ok(outcome, rc):
    s = dispatch.status_markup(outcome, rc)
    assert isinstance(s, str) and s
    assert ("green" in s) == (outcome == "ok")
    if outcome == "failed":
        assert str(rc) in s
    if outcome == "unknown":
        assert "unknown" in s.lower()


@pytest.mark.parametrize("bad", ["", "done", None, "OK", "success"])
def test_status_markup_unexpected_value_is_not_green(bad):
    assert "green" not in dispatch.status_markup(bad, 0)


def test_app_has_no_hardcoded_green_done():
    src = APP.read_text()
    assert "[green]✓ done[/]" not in src, "app.py must render dispatch status via dispatch.status_markup"
    assert src.count("status_markup(") >= 2, "both dispatch status sites in app.py must use status_markup"


# ---- archive -----------------------------------------------------------------------------------------------------

def test_clear_done_archives_rc(ddir):
    base = _fake(ddir, rc="1\n")
    pathlib.Path(base + ".rc.tmp").write_text("1\n")
    assert dispatch.clear_done() == 1
    arc = ddir / ".archive"
    for ext in (".rc", ".rc.tmp"):
        assert (arc / (os.path.basename(base) + ext)).exists(), ext
        assert not os.path.exists(base + ext), ext


# ---- harness grammar ---------------------------------------------------------------------------------------------

def _args(worker, base):
    return ("setsid", "sh", "-c", dispatch._shell_command(worker, base))


@pytest.mark.parametrize("worker", ["true", "false"])
def test_isolation_fixture_accepts_new_form(tmp_path, worker):
    from ._isolation import _dispatch_fixture
    base = str(tmp_path / "d" / "20261221-000000-t")
    assert _dispatch_fixture(_args(worker, base), tmp_path) is True


@pytest.mark.parametrize("worker", ["sh", "rm", "touch", "true; rm", "/bin/true"])
def test_isolation_fixture_refuses_other_workers(tmp_path, worker):
    from ._isolation import _dispatch_fixture
    base = str(tmp_path / "d" / "20261221-000000-t")
    assert _dispatch_fixture(_args(worker, base), tmp_path) is False


def test_isolation_fixture_refuses_mismatched_rc_path(tmp_path):
    from ._isolation import _dispatch_fixture
    base = str(tmp_path / "d" / "20261221-000000-t")
    s = dispatch._shell_command("true", base).replace(shlex.quote(base + ".rc") + ";",
                                                     shlex.quote(str(tmp_path / "elsewhere.rc")) + ";")
    assert _dispatch_fixture(("setsid", "sh", "-c", s), tmp_path) is False


def test_isolation_fixture_refuses_outside_scratch(tmp_path):
    from ._isolation import _dispatch_fixture
    assert _dispatch_fixture(_args("true", "/var/tmp/x/20261221-000000-t"), tmp_path) is False
