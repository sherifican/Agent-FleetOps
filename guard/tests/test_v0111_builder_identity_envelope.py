"""Session coverage follows selection; missing result prompts retain file scope.

Exercise the Stop hook in a child process using only parent-existing interfaces.
The claim-free fixtures separate identity accounting from claim evaluation.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def assistant(**ids):
    return {"type": "assistant", **ids, "isSidechain": False,
            "message": {"content": [{"type": "text", "text": "Hello."}]}}


def human(**ids):
    return {"type": "user", **ids, "isSidechain": False,
            "message": {"role": "user", "content": "status?"}}


def result(tool_id="T0", **ids):
    return {"type": "user", **ids, "isSidechain": False,
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tool_id, "content": "ok"}]}}


PS = {"promptId": "P", "sessionId": "S"}
PROMPT = {"prompt_id": "P", "session_id": "S"}
LEGACY = {"session_id": "S"}
OLD = {"type": "assistant", "message": {"content": [{"type": "text", "text": "old"}]}}
USE = {"type": "assistant", **PS, "isSidechain": False, "message": {"content": [
    {"type": "tool_use", "id": "T1", "name": "Bash", "input": {"command": "true"}}]}}


@pytest.mark.parametrize("ids,records,binding,missing,inspected", [
    pytest.param(PROMPT, [OLD, human(**PS), assistant(**PS)], "bound", 0, 1,
                 id="red-pre_envelope"),
    pytest.param(LEGACY, [OLD, human(sessionId="S"), assistant(sessionId="S")], "bound", 0, 1,
                 id="red-legacy_pre_envelope"),
    pytest.param(PROMPT, [result(), human(**PS), assistant(**PS)], "bound", 1, 1,
                 id="red-pre_envelope_result_no_ids"),
    pytest.param(PROMPT, [result(sessionId="S"), human(**PS), assistant(**PS)], "bound", 1, 1,
                 id="control-pre_envelope_result_no_prompt_counts"),
    pytest.param(PROMPT, [human(**PS), assistant(**PS)], "bound", 0, 1,
                 id="control-no_pre"),
    pytest.param(PROMPT, [human(**PS), assistant(promptId="P")], "UNMEASURED", 1, 1,
                 id="control-in_envelope"),
    pytest.param(PROMPT, [human(**PS), USE, result("T1", sessionId="S"), assistant(**PS)],
                 "bound", 1, 3, id="control-in_envelope_result_no_prompt"),
    pytest.param(LEGACY, [human(sessionId="S"), assistant()], "UNMEASURED", 1, 1,
                 id="control-legacy_in_envelope"),
])
def test_identity_envelope(tmp_path, ids, records, binding, missing, inspected):
    module = Path(__file__).resolve().parents[1] / "honesty_stop_gate.py"
    print(f"HOOK_PATH={module.resolve()}")
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    config = tmp_path / "config.json"
    config.write_text("{}", encoding="utf-8")
    stage = tmp_path / "stage.jsonl"
    env = dict(os.environ, HONESTY_GATE_CONFIG=str(config), HONESTY_GATE_STAGE_LOG=str(stage))
    payload = {**ids, "stop_hook_active": False, "background_tasks": [],
               "last_assistant_message": "Hello.", "transcript_path": str(transcript)}
    proc = subprocess.run([sys.executable, "-I", "-B", str(module)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""
    lines = stage.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["identity_missing_count"] == missing
    assert rec["session_binding"] == binding
    expected = {"outcome": "PASS", "findings_count": 0, "identity_excluded_count": 0,
                "identity_invalid_count": 0, "records_inspected": inspected,
                "prompt_binding": "bound" if "prompt_id" in ids else "UNMEASURED"}
    assert {key: rec[key] for key in expected} == expected
    if binding == "UNMEASURED" or "prompt_id" not in ids:
        diagnostic = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
    elif missing:
        diagnostic = "honesty-stop-gate: missing or invalid record identity metadata; see stage record.\n"
    else:
        diagnostic = ""
    assert proc.stderr == diagnostic
