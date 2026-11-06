"""v0.1.10 orchestrator gate for D3: a probe earns credit only when its status was observed.

Written by the orchestrator from plan v2 section 4, section 7.5 and the re-audit rulings
RN-2 and RN-7 (planaudit/ADJ_reaudit.md), independently of the implementation. Expected
f7451f9 result: every test marked RED returns Scan=[] (the masked probe is credited) or a
silent hook; every control passes.
"""
import contextlib
import copy
import io
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

I_UNMEASURED = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
B_ABSENT = "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n"
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT

C = "The deploy is running."
A = "The deploy has not started."
BOTH = "Both deploy and build are still running."
LATER = "  • Probe of deploy: status masked by a later command; run the probe as its own call."
BACKGROUND = ("  • Probe of deploy: run in the background, so its status was not observed; "
              "run the probe as its own call.")


def call(command, ident="p"):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": ident, "name": "Bash", "input": {"command": command}}]}}


def result(body="ok", flag=None, ident="p"):
    block = {"type": "tool_result", "tool_use_id": ident, "content": body}
    if flag is not None:
        block["is_error"] = flag
    return {"type": "user", "message": {"content": [block]}}


def text(s):
    return {"type": "assistant", "message": {"content": s}}


def write(s):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "w", "name": "Write",
         "input": {"file_path": "report.md", "content": s}}]}}


def T(command, body="ok", flag=None, claim=C, sink="prose"):
    return [call(command), result(body, flag), text(claim) if sink == "prose" else write(claim)]


def scan(turn):
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    return h.scan_turn(turn, *h.compile_config(cfg), cfg=cfg)


def missing(bad):
    return {s for f in bad for s in f[1]}


def legacy(command):
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    _, _, mr, sr, _ = h.compile_config(cfg)
    return h.measurement_subjects({"command": command}, mr, sr)


# --- controls: pass on f7451f9 and must keep passing ---

@pytest.mark.parametrize("command", [
    "pgrep -af deploy",
    "ps aux | grep deploy",
    "pgrep -af deploy && pgrep -af build",
])
def test_control_direct_probe_credited(command):
    assert scan(T(command)) == []


def test_control_unbacked_claim_blocks():
    assert "deploy" in missing(scan([text(C)]))


# --- RED on f7451f9 (plan v2 section 7.5) ---

@pytest.mark.parametrize("sink", ["prose", "file"])
@pytest.mark.parametrize("command", [
    "pgrep -af deploy; echo done",
    "pgrep -af deploy || true",
    "pgrep -af deploy | tail",
])
def test_r2_j4_three_masks(command, sink):
    assert "deploy" in missing(scan(T(command, sink=sink)))


def test_trailing_background():
    assert "deploy" in missing(scan(T("pgrep -af deploy &")))


def test_literal_loop():
    command = "for s in deploy\ndo\n  pgrep -f deploy\ndone"
    assert "deploy" in missing(scan(T(command)))
    assert "deploy" in legacy(command), "lexical extraction must stay unchanged"


def test_unexecuted_and_rhs():
    assert "deploy" in missing(scan(T("false && pgrep -af deploy", "Exit code 1", True, A)))


def test_semicolon_pair_loses_first():
    assert "deploy" in missing(scan(T("pgrep -af deploy; pgrep -af build", claim=BOTH)))
    assert scan(T("pgrep -af deploy; pgrep -af build", claim="The build is running.")) == []


def test_pipeamp_tail_mask():
    assert "deploy" in missing(scan(T("pgrep -af deploy |& tail")))


@pytest.mark.parametrize("command", ["pgrep -af deploy &&", "pgrep -af deploy ||"])
def test_dangling_operator(command):
    assert "deploy" in missing(scan(T(command)))


# --- RED on f7451f9 (re-audit RN-2: reserved heads at stage heads and later statements) ---

@pytest.mark.parametrize("command", [
    "echo hi | {\npgrep -af deploy",
    "echo hi | if false; pgrep -af deploy",
    "pgrep -af deploy; case x in a) echo hi;; esac",
])
def test_reserved_head_anywhere_voids_call(command):
    assert "deploy" in missing(scan(T(command)))


# --- RN-7: |& keeps nominal credit and repairs lexical pipeline extraction ---

def test_pipeamp_filter_credit_and_lexical_extraction():
    assert legacy("ps aux |& grep deploy") == {"deploy"}
    assert scan(T("ps aux |& grep deploy")) == []


# --- message layout through the real entry point ---

def hook(monkeypatch, payload):
    monkeypatch.setattr(sys, "argv", ["hook"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    monkeypatch.setattr(h, "load_config", lambda: h.DEFAULT_CONFIG)
    out, err = io.StringIO(), io.StringIO()
    rc = exc = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = h.main()
        except Exception as e:
            exc = type(e).__name__
    return rc, out.getvalue(), err.getvalue(), exc


@pytest.mark.parametrize("command,note", [
    ("pgrep -af deploy; echo done", LATER),
    ("pgrep -af deploy &", BACKGROUND),
])
def test_masked_message(monkeypatch, tmp_path, command, note):
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", "")
    p = tmp_path / "transcript.jsonl"
    p.write_text("\n".join(map(json.dumps, T(command))), encoding="utf-8")
    rc, out, err, exc = hook(monkeypatch, json.dumps({"transcript_path": str(p)}))
    assert (rc, err, exc) == (0, LEGACY_SCAN_STDERR, None)
    assert out, "the masked probe was credited: the hook stayed silent"
    lines = json.loads(out)["reason"].split("\n")
    i = next(k for k, line in enumerate(lines) if line.startswith('  • "deploy is running"'))
    assert lines[i + 1].startswith("      …"), lines[i:i + 3]
    assert lines[i + 2] == note, lines[i:i + 3]
    assert sum(line == note for line in lines) == 1


# --- OR explanations and background precedence through the direct scanner ---

OR_NOTE = "  • Probe of deploy: status masked by an OR chain; run the probe as its own call."


@pytest.mark.parametrize("command,note", [
    pytest.param("true || cd work && pgrep -af deploy", OR_NOTE, id="red-before-probe"),
    pytest.param("pgrep -af deploy || true", OR_NOTE, id="red-after-probe"),
    pytest.param("pgrep -af deploy | tail || true", OR_NOTE, id="red-pipeline"),
    pytest.param("true || pgrep -af deploy", OR_NOTE, id="control-or-rhs"),
    pytest.param("pgrep -af deploy | tail", LATER, id="control-later"),
    pytest.param("pgrep -af deploy &", BACKGROUND, id="control-background"),
    pytest.param("pgrep -af deploy || true &", BACKGROUND, id="control-background-or"),
    pytest.param("true || (cd work && pgrep -af deploy)", None, id="control-group"),
])
def test_or_cause_and_background_precedence(command, note):
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    notes = {}
    bad = h.scan_turn(T(command), *h.compile_config(cfg), cfg=cfg, status_notes=notes)
    assert "deploy" in missing(bad)
    lines = h.block_message(bad, cfg, status_notes=notes).splitlines()
    probe_lines = [line for line in lines if line.startswith("  • Probe of ")]
    assert probe_lines == ([] if note is None else [note])
