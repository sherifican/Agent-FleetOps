"""v0.1.10 orchestrator gate for D1: every Stop invocation decides once and logs one stage.

Written by the orchestrator from plan v2 section 2 and section 7.3, independently of the
implementation. Each test points HONESTY_GATE_STAGE_LOG at its own absolute path, so the
gate does not depend on how conftest redirects the log. Expected f7451f9 result: every
test here fails on a value assertion (silent rc 0, or no stage record), and the two
positive controls pass.
"""
import contextlib
import io
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

C = "The deploy is running."
UNSCANNED = " Final message was not scanned independently."
STAGE_FIELDS = {"schema_version", "timestamp", "pid", "mode", "stage", "outcome",
                "reason_code", "coverage", "records_inspected", "findings_count",
                "exit_status", "exception_class"}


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
        out.append(rec)
    return out


def one_record(path):
    recs = records(path)
    assert len(recs) == 1, f"expected exactly one stage record, got {len(recs)}"
    rec = recs[0]
    assert rec["schema_version"] == 1 and rec["mode"] == "stop" and rec["exit_status"] == 0
    return rec


def block(result):
    rc, out, err, exc = result
    assert (rc, err, exc) == (0, "", None), result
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
    assert (rc, out, err, exc) == (0, "", "", None)


def test_control_claim_is_visible(monkeypatch, tmp_path, sink):
    path = transcript(tmp_path, [text(C)])
    reason = block(hook(monkeypatch, json.dumps({"transcript_path": path})))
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


def test_bad_path_type_visible(monkeypatch, sink):
    payload = {"transcript_path": {"bad": "type"}, "last_assistant_message": C}
    got = block(hook(monkeypatch, json.dumps(payload)))
    assert got == "CANNOT CHECK — Transcript path must be a string." + UNSCANNED
    assert one_record(sink)["reason_code"] == "TP_TYPE"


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


def test_worker_less_scan_logs_pass(monkeypatch, tmp_path, sink):
    """A clean scan still writes its terminal record (PASS is not 'no record')."""
    path = transcript(tmp_path, [])
    assert hook(monkeypatch, json.dumps({"transcript_path": path})) == (0, "", "", None)
    rec = one_record(sink)
    assert (rec["stage"], rec["outcome"], rec["reason_code"]) == ("SCAN", "PASS", "PASS")
    assert (rec["records_inspected"], rec["findings_count"]) == (0, 0)
