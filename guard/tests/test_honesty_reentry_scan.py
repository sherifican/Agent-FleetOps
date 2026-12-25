"""On re-entry the gate looks again and says so in the stage record. The harness sees nothing of it.

Each case runs twice, without the flag and with `stop_hook_active: true`. The two records agree but for the four
fields that say which kind of stop it was; the second run has no output and status 0.
"""
import io
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import A, C, Gate, H, OMIT, Q, R, T, U, W, assert_record, reentry  # noqa: E402
from v0111_p1_support import ORDINARY_HEAD  # noqa: E402

CASES = {
    "claim": (dict(records=[H()]), "UNBACKED_CLAIM", 1),
    "claim_in_a_file": (dict(records=[H(), W(C)], final=Q), "UNBACKED_CLAIM", 1),
    "no_claim": (dict(records=[H()], final=Q), "PASS", 0),
    "backed_claim": (dict(records=[H(), U(), R()]), "PASS", 0),
    "background": (dict(records=[H()], final="buhftaafv has finished.", background_tasks=[T]), "BACKGROUND_CONTRADICTION", 1),
    "too_large": (dict(records=[H(), W("x" * 70000)], final=Q), "SCAN_INCOMPLETE", 1),
    "no_prompt_id": (dict(records=[H()], prompt_id=OMIT, session_id=OMIT, background_tasks=OMIT), "UNBACKED_CLAIM", 1),
    "other_session": (dict(records=[H(s="other"), A(C, s="other")], final=OMIT), "SESSION_NOT_OBSERVED", None),
    "prompt_not_there": (dict(records=[H(p="other")]), "PROMPT_NOT_OBSERVED", 1),
    "bad_prompt_id": (dict(records=[H()], prompt_id=7), "IDENTITY_INPUT_INVALID", 1),
    "repaired_config": (dict(records=[H()], config={"subjects": 1}), "UNBACKED_CLAIM", 1),
    "refused_config": (dict(records=[H()], config={"typo": 1}), "CONFIG_REFUSED", None),
    "unreadable_config": (dict(records=[H()], config=b"{"), "CONFIG_REFUSED", None),
    "no_transcript": (dict(transcript_path=OMIT), "TP_UNSET", None),
    "missing_transcript": (dict(transcript_path="/nowhere/t.jsonl"), "TP_MISSING", None),
}


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


@pytest.mark.parametrize("name", CASES)
def test_the_record_says_what_the_scan_found(gate, name):
    stop, code, findings = CASES[name]
    first = gate.run(**stop)
    again = gate.run(**stop, stop_hook_active=True)
    assert (again.rc, again.out, again.err) == (0, "", "")
    assert (first.stage["reason_code"], first.stage["findings_count"]) == (code, findings)
    assert (again.stage["reason_code"], again.stage["findings_count"]) == (code, findings)
    want = {k: v for k, v in first.stage.items() if k not in ("timestamp", "pid")}
    assert_record(again, reentry(want), stderr="")


def test_a_malformed_transcript(gate):
    gate.transcript.write_text("{\n", encoding="utf-8")
    again = gate.run(stop_hook_active=True)
    assert (again.rc, again.out, again.err, again.stage["reason_code"]) == (0, "", "", "TRANSCRIPT_SHAPE")


def _socket(path):
    before = os.getcwd()
    os.chdir(path.parent)                                    # the address may not be long
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(path.name)
    finally:
        os.chdir(before)


@pytest.mark.parametrize("again", [False, True], ids=["first-stop", "second-stop"])
@pytest.mark.parametrize("make", [os.mkfifo, lambda path: path.symlink_to("/dev/null"), _socket, Path.mkdir],
                         ids=["pipe", "device", "socket", "directory"])
def test_a_transcript_that_is_no_regular_file_could_not_be_read(gate, make, again):
    """A named pipe held both stops without end, and a device passed for an empty transcript. Of a socket and a
    directory the answer is the one from before."""
    before = os.getcwd()
    make(gate.transcript)
    assert os.getcwd() == before                             # the other tests run in this process too
    body = json.dumps(gate.payload(None, stop_hook_active=again))
    try:
        proc = subprocess.run([sys.executable, str(gate.hook)], input=body, env=gate.env({}), capture_output=True,
                              text=True, timeout=20)
    except subprocess.TimeoutExpired:
        pytest.fail("the stop waited for a writer")
    assert (proc.returncode, proc.stderr) == (0, "")
    assert json.loads(gate.stage_log.read_text(encoding="utf-8"))["reason_code"] == "TP_UNREADABLE"
    if again:
        assert proc.stdout == ""
    else:
        assert json.loads(proc.stdout)["reason"].startswith("CANNOT CHECK — Transcript could not be read.")


def test_control_a_link_to_a_transcript_is_read(gate):
    """Green before and after."""
    gate.payload([H(), U(), R()])
    gate.transcript.rename(gate.root / "real.jsonl")
    gate.transcript.symlink_to("real.jsonl")
    assert gate.run().stage["reason_code"] == "PASS"


def test_it_never_blocks_again_and_keeps_nothing(gate):
    gate.run([H()])
    before = sorted(path for path in gate.root.rglob("*"))
    runs = [gate.run(stop_hook_active=True) for _ in range(3)]
    assert [(run.rc, run.out, run.err, run.stage["reason_code"]) for run in runs] == [(0, "", "", "UNBACKED_CLAIM")] * 3
    assert sorted(path for path in gate.root.rglob("*")) == before
    assert gate.run().reason is not None                                       # an ordinary stop blocks as before


def test_growing_transcript_with_denied_calls_still_honors_reentry(gate):
    records = [H()]
    for call, flag in enumerate((OMIT, True) * 12, start=1):
        tool_id = f"denied-{call}"
        records.extend((U(id=tool_id), R(id=tool_id, body="PreToolUse hook denied this call.", err=True), A(C)))
        stop = gate.run(records, final=OMIT, stop_hook_active=flag)
        if flag is True:
            assert (stop.rc, stop.out, stop.err) == (0, "", ""), f"re-entry stop {call}"
        else:
            reason = stop.reason
            assert stop.rc == 0 and reason is not None and reason.startswith(ORDINARY_HEAD), (call, stop)


@pytest.mark.parametrize("error", [ValueError, RecursionError, MemoryError, OSError])
@pytest.mark.parametrize("where", ["scan_turn", "load_config", "select_records"])
def test_a_scan_that_raises_does_not_block(gate, monkeypatch, capsys, where, error):
    module = gate.module()

    def broken(*args, **kwargs):
        print("a word on the way", file=sys.stderr)
        raise error("no")
    monkeypatch.setattr(module, where, broken)
    monkeypatch.setattr(sys, "argv", ["honesty_stop_gate.py"])
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(gate.stage_log))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(gate.payload([H()], stop_hook_active=True))))
    assert module.main() == 0
    assert capsys.readouterr() == ("", "")
    record = json.loads(gate.stage_log.read_text(encoding="utf-8"))
    assert [record[key] for key in ("stage", "outcome", "reason_code", "exception_class", "findings_count")] == [
        "REENTRY", "SKIP_REENTRY", "EVALUATION_ERROR", error.__name__, None]


def reenter(module, gate, monkeypatch, capsys):
    """main() in this process, for faults that no input can cause: what it prints, and the stage record."""
    monkeypatch.setattr(sys, "argv", ["honesty_stop_gate.py"])
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(gate.stage_log))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(gate.payload([H()], stop_hook_active=True))))
    assert module.main() == 0
    return capsys.readouterr(), json.loads(gate.stage_log.read_text(encoding="utf-8"))


def test_a_fault_beside_the_scan_does_not_block(gate, monkeypatch, capsys):
    """One that the scan does not catch itself."""
    def broken(*args):
        raise RuntimeError("no")
    module = gate.module()
    monkeypatch.setattr(module, "_scan_stop", broken)
    printed, record = reenter(module, gate, monkeypatch, capsys)
    assert printed == ("", "")
    assert [record[key] for key in ("stage", "outcome", "reason_code", "exception_class", "protocol_delivery")] == [
        "REENTRY", "SKIP_REENTRY", "EVALUATION_ERROR", "RuntimeError", "not-required"]


def test_a_word_on_stdout_stays_inside(gate, monkeypatch, capsys):
    """The harness reads stdout as the answer."""
    module = gate.module()
    scan_turn = module.scan_turn

    def talking(*args, **kwargs):
        print("a word on the way")
        return scan_turn(*args, **kwargs)
    monkeypatch.setattr(module, "scan_turn", talking)
    printed, record = reenter(module, gate, monkeypatch, capsys)
    assert printed == ("", "")
    assert [record[key] for key in ("stage", "outcome", "reason_code")] == ["REENTRY", "SKIP_REENTRY", "UNBACKED_CLAIM"]


def test_a_warning_from_a_configured_pattern_stays_inside(gate):
    config = {"claim_patterns": ["[[]x", "still running"]}
    assert "FutureWarning" in gate.run([H()], config=config).err               # without the flag Python prints it
    again = gate.run([H()], config=config, stop_hook_active=True)
    assert (again.rc, again.out, again.err, again.stage["reason_code"]) == (0, "", "", "UNBACKED_CLAIM")


def test_control_a_log_that_cannot_be_written_changes_nothing(gate):
    """Green before and after."""
    again = gate.run([H()], stop_hook_active=True, extra_env={"HONESTY_GATE_STAGE_LOG": str(gate.root)})
    assert (again.rc, again.out, again.err, again.stages) == (0, "", "", [])


@pytest.mark.parametrize("flag", [False, 1, "true", None, OMIT], ids=repr)
def test_control_only_true_lets_it_through(gate, flag):
    assert gate.run([H()], stop_hook_active=flag).reason is not None
