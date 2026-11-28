"""v0.1.10 orchestrator gate for D1: every Stop invocation decides once and logs one stage.

Written by the orchestrator from plan v2 section 2 and section 7.3, independently of the
implementation. Each test points HONESTY_GATE_STAGE_LOG at its own absolute path, so the
gate does not depend on how conftest redirects the log. Migrated to the 26-key schema-2
stage record; expected ed85730 result: every test fails, each on a schema-2 metadata
assertion (the record's field set, or the identity and background_tasks warnings on
stderr), and none on a decision, reason or code.
"""
import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

C = "The deploy is running."
UNSCANNED = " Final message was not scanned independently."
STAGE_FIELDS = {"schema_version", "timestamp", "pid", "mode", "stage", "outcome",
                "reason_code", "coverage", "records_inspected", "findings_count",
                "exit_status", "exception_class",
                # schema 2 adds exactly these 14 fields
                "prompt_binding", "session_binding", "claim_attribution",
                "identity_excluded_count", "identity_missing_count", "identity_invalid_count",
                "background_coverage", "background_invalid_count", "background_contradictions",
                "config_source", "config_refusal_count", "reentry_flag",
                "protocol_delivery", "delivery_error"}
# Shared record validation: schema 2 keeps every schema-1 stage and code, and adds the
# IDENTITY stage, four reason codes and final-only coverage.
STAGES = {"INPUT_INVALID", "REENTRY", "TRANSCRIPT_UNAVAILABLE", "TRANSCRIPT_INVALID", "CONFIG",
          "IDENTITY", "SCAN"}
CODES = {"INPUT_READ_ERROR", "BAD_JSON", "NON_OBJECT", "STOP_HOOK_ACTIVE", "TP_UNSET", "TP_TYPE",
         "TP_INVALID", "TP_MISSING", "TP_UNREADABLE", "TRANSCRIPT_SHAPE", "EVALUATION_ERROR",
         "SCAN_INCOMPLETE", "UNBACKED_CLAIM", "PASS",
         "CONFIG_REFUSED", "IDENTITY_INPUT_INVALID", "PROMPT_NOT_OBSERVED", "SESSION_NOT_OBSERVED", "BACKGROUND_CONTRADICTION"}
COVERAGE = {"none", "final-only", "transcript+optional-final"}
# The eight counters are JSON integers clamped at 2147483647, or null; true/false is not a count.
COUNTERS = ("records_inspected", "findings_count", "identity_excluded_count", "identity_missing_count",
            "identity_invalid_count", "background_invalid_count", "background_contradictions",
            "config_refusal_count")
COUNT_MAX = 2147483647
# The pre-input initial vector (timestamp and pid aside) and the exact-True reentry tuple built on it.
INIT = dict(
    schema_version=2, mode="stop", stage="INPUT_INVALID", outcome="CANNOT CHECK", reason_code=None,
    coverage="none", records_inspected=None, findings_count=None, exit_status=0, exception_class=None,
    prompt_binding="not-checked", session_binding="not-checked", claim_attribution="not-checked",
    identity_excluded_count=None, identity_missing_count=None, identity_invalid_count=None,
    background_coverage="not-checked", background_invalid_count=None, background_contradictions=None,
    config_source="not-loaded", config_refusal_count=None, reentry_flag="not-checked",
    protocol_delivery="not-required", delivery_error=None)
REENTRY = dict(INIT, stage="REENTRY", outcome="SKIP_REENTRY", reason_code="STOP_HOOK_ACTIVE",
               reentry_flag="true")


def early_exit(code):
    """§2:179 / §7:517: a return before SCAN keeps INIT except what the stages it reached assign. An input exit comes
    before flag classification (reentry_flag stays not-checked); a transcript exit comes after it (the flag is absent
    in these payloads). Both select a reason, so delivery is assigned. TP_UNSET matches test_v0111_stop_boundary.py
    KINDS["input"]."""
    if code in ("BAD_JSON", "NON_OBJECT"):
        return dict(INIT, reason_code=code, protocol_delivery="write-flush-ok")
    return dict(INIT, stage="TRANSCRIPT_UNAVAILABLE", reason_code=code, reentry_flag="absent",
                protocol_delivery="write-flush-ok")
TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
# This gate's own copy of the exact warnings, never read from the hook. A scan of a transcript
# with no prompt/session ids and no background_tasks field reports both, in this order.
I_UNMEASURED = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
B_ABSENT = "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n"
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT
ORDINARY_HEAD = "⚠ UNVERIFIED LIVE-STATE CLAIM IN THIS TURN"


def text(s):
    return {"type": "assistant", "message": {"content": s}}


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


@pytest.fixture
def sink(tmp_path, monkeypatch):
    d = tmp_path / "own-stage-log"
    d.mkdir()
    p = d / "stage.jsonl"
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(p))
    return p


def records(path):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        assert isinstance(rec, dict) and set(rec) == STAGE_FIELDS, rec
        assert rec["stage"] in STAGES and rec["reason_code"] in CODES and rec["coverage"] in COVERAGE, rec
        for key in COUNTERS:
            assert rec[key] is None or (type(rec[key]) is int and 0 <= rec[key] <= COUNT_MAX), (key, rec[key])
        out.append(rec)
    return out


def one_record(path):
    recs = records(path)
    assert len(recs) == 1, f"expected exactly one stage record, got {len(recs)}"
    rec = recs[0]
    assert type(rec["schema_version"]) is int and type(rec["exit_status"]) is int, rec
    assert rec["schema_version"] == 2 and rec["mode"] == "stop" and rec["exit_status"] == 0
    return rec


def assert_vector(rec, want):
    """The whole record against `want`, type-strict (True == 1 in Python, but the plan's counts are integers and its
    flags enum strings), with the timestamp format and this process's pid checked."""
    assert type(rec["pid"]) is int and rec["pid"] == os.getpid(), rec["pid"]
    assert isinstance(rec["timestamp"], str) and TIMESTAMP_RE.fullmatch(rec["timestamp"]), rec["timestamp"]
    got = {k: v for k, v in rec.items() if k not in ("timestamp", "pid")}
    diff = {k: (got.get(k), w) for k, w in want.items() if got.get(k) != w or type(got.get(k)) is not type(w)}
    assert not diff and set(got) == set(want), diff


def block(result, expected_stderr=""):
    """Empty stderr for early input/transcript exits; scanning callers pass their exact warnings."""
    rc, out, err, exc = result
    assert (rc, err, exc) == (0, expected_stderr, None), result
    assert out.endswith("\n") and len(out.splitlines()) == 1, result
    d = json.loads(out)
    assert d.get("decision") == "block", d
    return d["reason"]


def transcript(tmp_path, recs, name="transcript.jsonl"):
    p = tmp_path / name
    p.write_text("\n".join(map(json.dumps, recs)), encoding="utf-8")
    return str(p)


# --- positive controls: both reach the real entry point on f7451f9 and after ---

def test_control_empty_transcript_is_silent(monkeypatch, tmp_path, sink):
    path = transcript(tmp_path, [])
    rc, out, err, exc = hook(monkeypatch, json.dumps({"transcript_path": path}))
    assert (rc, out, err, exc) == (0, "", LEGACY_SCAN_STDERR, None)


def test_control_claim_is_visible(monkeypatch, tmp_path, sink):
    path = transcript(tmp_path, [text(C)])
    reason = block(hook(monkeypatch, json.dumps({"transcript_path": path})),
                   expected_stderr=LEGACY_SCAN_STDERR)
    assert reason.startswith(ORDINARY_HEAD), reason
    assert "deploy" in reason


# --- RED on f7451f9 ---

@pytest.mark.parametrize("payload,code,reason", [
    ("", "BAD_JSON", "CANNOT CHECK — Stop payload is not valid JSON."),
    ("{", "BAD_JSON", "CANNOT CHECK — Stop payload is not valid JSON."),
    ("[]", "NON_OBJECT", "CANNOT CHECK — Stop payload must be an object."),
    ("{}", "TP_UNSET", "CANNOT CHECK — Transcript path is absent." + UNSCANNED),
])
def test_no_payload_cannot_check(monkeypatch, sink, payload, code, reason):
    assert block(hook(monkeypatch, payload)) == reason
    rec = one_record(sink)
    assert (rec["reason_code"], rec["outcome"], rec["coverage"]) == (code, "CANNOT CHECK", "none")
    assert (rec["records_inspected"], rec["findings_count"], rec["exception_class"]) == (None, None, None)
    assert_vector(rec, early_exit(code))


@pytest.mark.parametrize("extra,code,reason", [
    ({}, "TP_UNSET", "Transcript path is absent."),
    ({"transcript_path": "absent"}, "TP_MISSING", "Transcript file is missing."),
])
def test_missing_transcript_does_not_clear_final(monkeypatch, sink, extra, code, reason):
    payload = dict(extra, last_assistant_message=C)
    got = block(hook(monkeypatch, json.dumps(payload)))
    assert got == "CANNOT CHECK — " + reason + UNSCANNED
    rec = one_record(sink)
    assert (rec["stage"], rec["reason_code"], rec["records_inspected"]) == (
        "TRANSCRIPT_UNAVAILABLE", code, None)
    assert_vector(rec, early_exit(code))


def test_bad_path_type_visible(monkeypatch, sink):
    payload = {"transcript_path": {"bad": "type"}, "last_assistant_message": C}
    got = block(hook(monkeypatch, json.dumps(payload)))
    assert got == "CANNOT CHECK — Transcript path must be a string." + UNSCANNED
    rec = one_record(sink)
    assert rec["reason_code"] == "TP_TYPE"
    assert_vector(rec, early_exit("TP_TYPE"))


def test_stage_log_isolated_and_real(monkeypatch, tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    repo_sink = Path(h.HERE) / "honesty_stop_gate.stage.jsonl"
    before = repo_sink.read_bytes() if repo_sink.exists() else None
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(a))
    hook(monkeypatch, "{}")
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(b))
    hook(monkeypatch, "{}")
    assert one_record(a)["reason_code"] == "TP_UNSET"
    assert one_record(b)["reason_code"] == "TP_UNSET"
    after = repo_sink.read_bytes() if repo_sink.exists() else None
    assert before == after, "the repository-side default sink was written during an override"


def test_reentry_control(monkeypatch, sink):
    payload = {"stop_hook_active": True, "last_assistant_message": C}
    assert hook(monkeypatch, json.dumps(payload)) == (0, "", "", None)
    rec = one_record(sink)
    assert (rec["stage"], rec["outcome"], rec["reason_code"]) == ("REENTRY", "SKIP_REENTRY", "STOP_HOOK_ACTIVE")
    assert_vector(rec, REENTRY)


def test_worker_less_scan_logs_pass(monkeypatch, tmp_path, sink):
    """A clean scan still writes its terminal record (PASS is not 'no record')."""
    path = transcript(tmp_path, [])
    assert hook(monkeypatch, json.dumps({"transcript_path": path})) == (0, "", LEGACY_SCAN_STDERR, None)
    rec = one_record(sink)
    assert (rec["stage"], rec["outcome"], rec["reason_code"]) == ("SCAN", "PASS", "PASS")
    assert (rec["records_inspected"], rec["findings_count"]) == (0, 0)
