"""Orchestrator-authored gate for package 1 ROUND 2 (canonical rc only, and gate hardening from the round-1 review).

Runs beside the round-1 gate tests/test_dispatch_outcome.py (unchanged). Pure-source tests: no textual import.

Canonical rc only. After stripping surrounding ASCII whitespace (" \\t\\n\\r\\v\\f" only), the .rc text
  counts as "ok" only when it is exactly "0", and as "failed" only when it matches [1-9][0-9]* (rc = that integer).
  Everything else is "unknown", rc None: leading zeros ("00", "007"), a sign, non-ASCII digits, non-ASCII whitespace
  padding, an embedded newline. `echo $?` in the dispatch shell only ever writes the canonical form, so this
  narrows nothing the real path produces; it removes the one reading the two reviewers disagreed on.

Gate hardening (rows the round-1 reviewers named):
  grok F1  full_output with a torn or missing .rc -> unknown/None; with .done but no .out/.log -> placeholder text.
  grok F2  the two status_markup calls in app.py pass the outcome and rc fields, not constants (AST read).
  grok F3  .rc holding 0 with no .done -> running, rc None.
  grok F4  exact markup: ok == "[green]✓ done[/]", running == "[yellow]▶ running…[/]"; failed starts "[red]",
           contains "FAILED" and "rc <n>"; unknown starts "[yellow]" and says unknown.
  grok F5  a cmd carrying fixed args is inserted unquoted at the front of the shell string.
  Sol F6   submit() calls Popen with exactly (["setsid","sh","-c",_shell_command(cmd, base)], stdout=DEVNULL,
           stderr=DEVNULL, start_new_session=True); a partial row has rc None in recent() and full_output();
           clear_done() still archives every other extension of the set.
"""
import ast
import json
import os
import pathlib
import subprocess

import pytest

from fleet_tui.sources import dispatch

APP = pathlib.Path(dispatch.__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def ddir(tmp_path, monkeypatch):
    d = tmp_path / "d"
    d.mkdir()
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", str(d))
    return d


def _fake(ddir, name="20261221-000000-t", done=True, rc=None, partial=False, out=None, log=None):
    base = str(ddir / name)
    pathlib.Path(base + ".meta").write_text(json.dumps({"leg": "t", "cmd": "x", "brief": "b", "started": name[:15]}))
    pathlib.Path(base + ".brief").write_text("b")
    if out is not None:
        pathlib.Path(base + ".out").write_text(out)
    if log is not None:
        pathlib.Path(base + ".log").write_text(log)
    if rc is not None:
        pathlib.Path(base + ".rc").write_text(rc, encoding="utf-8")
    if partial:
        pathlib.Path(base + ".out.PARTIAL").write_text("{}")
    if done:
        pathlib.Path(base + ".done").write_text("")
    return base


def _all_views(ddir, base):
    row = dispatch.recent()[0]
    full = dispatch.full_output(os.path.basename(base))
    return dispatch.outcome_of(base), row, full


# ---- canonical rc only ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rc", [
    "00", "00\n", "000", "007", "0007\n", "+0", "+1", "0\n0", "1\n2",
    "٠",            # ARABIC-INDIC DIGIT ZERO: str.isdigit() is True, not an ASCII digit
    "０",            # FULLWIDTH DIGIT ZERO
    " 0",           # NO-BREAK SPACE padding: not ASCII whitespace
    "0 ",           # LINE SEPARATOR padding
    "1_0",               # int() accepts underscores
])
def test_noncanonical_rc_is_unknown(ddir, rc):
    base = _fake(ddir, rc=rc, out="looks fine")
    outcome, row, full = _all_views(ddir, base)
    assert outcome == "unknown", (rc, outcome)
    assert row["outcome"] == "unknown" and row["rc"] is None
    assert full["outcome"] == "unknown" and full["rc"] is None
    assert "green" not in dispatch.status_markup(row["outcome"], row["rc"])


@pytest.mark.parametrize("rc,want_rc,want", [
    ("0", 0, "ok"), ("0\n", 0, "ok"), (" \t0\r\n", 0, "ok"), ("\v0\f", 0, "ok"),
    ("1", 1, "failed"), ("10\n", 10, "failed"), ("255\n", 255, "failed"),
])
def test_canonical_rc_classified(ddir, rc, want_rc, want):
    base = _fake(ddir, rc=rc)
    outcome, row, full = _all_views(ddir, base)
    assert outcome == want
    assert row["outcome"] == want and row["rc"] == want_rc and type(row["rc"]) is int
    assert full["outcome"] == want and full["rc"] == want_rc


def test_very_long_nonzero_rc_is_failed_never_raises(ddir):
    digits = "1" + "0" * 5000                 # longer than the default int-to-string digit limit
    base = _fake(ddir, rc=digits + "\n")
    outcome, row, full = _all_views(ddir, base)
    assert outcome == "failed" and row["outcome"] == "failed" and full["outcome"] == "failed"
    assert isinstance(row["rc"], int) and row["rc"] > 0
    s = dispatch.status_markup(row["outcome"], row["rc"])
    assert s.startswith("[red]") and "FAILED" in s and "green" not in s


# ---- grok F1: full_output with torn/missing parts ----------------------------------------------------------------

@pytest.mark.parametrize("rc", [None, "", "abc", "00"])
def test_full_output_torn_or_missing_rc(ddir, rc):
    base = _fake(ddir, rc=rc, out="partial text")
    o = dispatch.full_output(os.path.basename(base))
    assert o["outcome"] == "unknown" and o["rc"] is None and o["running"] is False
    assert o["text"] == "partial text"


def test_full_output_done_without_out_or_log(ddir):
    base = _fake(ddir, rc="1\n")
    o = dispatch.full_output(os.path.basename(base))
    assert o["outcome"] == "failed" and o["rc"] == 1
    assert o["text"] == "(no output yet)"


def test_full_output_reads_log_when_out_missing(ddir):
    base = _fake(ddir, rc="124\n", log="timed out")
    o = dispatch.full_output(os.path.basename(base))
    assert o["outcome"] == "failed" and o["rc"] == 124 and "timed out" in o["text"]


# ---- grok F2: app.py passes the fields, not constants ------------------------------------------------------------

def _status_calls():
    tree = ast.parse(APP.read_text())
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr == "status_markup"
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "dispatch"]


def test_app_status_calls_pass_outcome_and_rc_fields():
    calls = _status_calls()
    assert len(calls) == 2, len(calls)
    for c in calls:
        assert len(c.args) == 2 and not c.keywords
        for arg, key in zip(c.args, ("outcome", "rc")):
            assert not isinstance(arg, ast.Constant), ast.dump(arg)
            src = ast.unparse(arg)
            assert f"'{key}'" in src or f'"{key}"' in src, src


# ---- grok F3: rc present without .done is still running ----------------------------------------------------------

@pytest.mark.parametrize("rc", ["0\n", "1\n"])
def test_rc_without_done_is_running(ddir, rc):
    base = _fake(ddir, done=False, rc=rc)
    outcome, row, full = _all_views(ddir, base)
    assert outcome == "running"
    assert row["outcome"] == "running" and row["running"] is True and row["rc"] is None
    assert full["outcome"] == "running" and full["running"] is True and full["rc"] is None


# ---- grok F4: exact markup --------------------------------------------------------------------------------------

def test_markup_exact_literals():
    assert dispatch.status_markup("ok", 0) == "[green]✓ done[/]"
    assert dispatch.status_markup("running", None) == "[yellow]▶ running…[/]"


@pytest.mark.parametrize("rc", [1, 2, 124, 255])
def test_markup_failed_shape(rc):
    s = dispatch.status_markup("failed", rc)
    assert s.startswith("[red]") and s.endswith("[/]")
    assert "FAILED" in s and f"rc {rc}" in s and "green" not in s


@pytest.mark.parametrize("outcome", ["unknown", None, "", "OK", "done"])
def test_markup_unknown_shape(outcome):
    s = dispatch.status_markup(outcome, None)
    assert s.startswith("[yellow]") and "unknown" in s.lower() and "green" not in s


def test_markup_partial_is_red_not_green():
    s = dispatch.status_markup("partial", None)
    assert s.startswith("[red]") and "PARTIAL" in s and "green" not in s


# ---- grok F5: fixed-arg cmd stays unquoted -----------------------------------------------------------------------

def test_fixed_arg_cmd_unquoted(tmp_path):
    cmd = "fleet-model-dispatch qwen3.8:27b"
    s = dispatch._shell_command(cmd, str(tmp_path / "x"))
    assert s.startswith(cmd + " "), s[:80]
    assert "'fleet-model-dispatch" not in s


# ---- Sol F6: Popen options, partial rc, clear_done keeps every extension -----------------------------------------

def test_submit_popen_arguments_exact(ddir, monkeypatch):
    seen = []

    class _P:
        def __init__(self, args, **kw):
            seen.append((list(args), dict(kw)))

    monkeypatch.setattr(dispatch.subprocess, "Popen", _P)
    base = dispatch.submit("true", "task", label="t", allowed={"true"})
    assert base
    assert len(seen) == 1
    args, kw = seen[0]
    assert args == ["setsid", "sh", "-c", dispatch._shell_command("true", base)]
    assert kw == {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}


def test_partial_row_has_no_rc(ddir):
    base = _fake(ddir, rc="2\n", partial=True, out="some")
    outcome, row, full = _all_views(ddir, base)
    assert outcome == "partial"
    assert row["outcome"] == "partial" and row["rc"] is None
    assert full["outcome"] == "partial" and full["rc"] is None


def test_clear_done_archives_whole_set(ddir):
    base = _fake(ddir, rc="0\n", out="o", log="l")
    for ext in (".feedback_required", ".rc.tmp"):
        pathlib.Path(base + ext).write_text("x")
    exts = (".meta", ".brief", ".out", ".log", ".done", ".feedback_required", ".rc", ".rc.tmp")
    assert dispatch.clear_done() == 1
    arc = ddir / ".archive"
    for ext in exts:
        assert (arc / (os.path.basename(base) + ext)).exists(), ext
        assert not os.path.exists(base + ext), ext
