"""guard/headless_turn_end.py on a turn that did not end as it should, and on earlier answers.

The captures of `check` are MADE, after the Claude Code documentation as read on 2026-12-23. The ones in
fixtures/headless_turn_end/real-client-ends.json are what a real client wrote when a made server ended the turn in each way
(see its provenance file), and real-success.json is a run against the real service.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "guard/headless_turn_end.py"
CLAIM = "The deploy is running."
END = {"stop_reason": "end_turn", "terminal_reason": "completed", "api_error_status": None}
FIELDS = [*END, "api_error"]          # what the receipt repeats; an ordinary capture has no api_error
TERMINAL = ("max_turns tool_deferred aborted_streaming aborted_tools hook_stopped stop_hook_prevented background_requested blocking_limit "
            "rapid_refill_breaker prompt_too_long image_error model_error api_error malformed_tool_use_exhausted budget_exhausted "
            "structured_output_retry_exhausted tool_deferred_unavailable turn_setup_failed").split()
MISSING = object()          # no capture is written
OUT = {"PASS": ("PASS", 0), "UNBACKED_CLAIM": ("BLOCK", 1)}


def check(tmp_path, code, raw=None, worker=0, form="json", **fields):
    """Run the program on a made capture and return `turn_end`. A field given as `...` is left out."""
    made = {"type": "result", "subtype": "success", "is_error": False, "result": "ordinary prose", **END, **fields}
    capture = tmp_path / "made.json"
    if raw is not MISSING:
        capture.write_text(json.dumps({k: v for k, v in made.items() if v is not ...}) if raw is None else raw)
    env = {k: v for k, v in os.environ.items() if not k.startswith("HONESTY_GATE_")}
    p = subprocess.run([sys.executable, "-B", str(SCRIPT), "--format", form, "--capture", str(capture), "--worker-exit-code", str(worker)],
                       env={**env, "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=60)
    assert p.stderr == "" and len(p.stdout.splitlines()) == 1, p.stdout + p.stderr
    end = json.loads(p.stdout, parse_constant=lambda name: pytest.fail("no JSON: " + name))["turn_end"]
    verdict, status = OUT.get(code, ("CANNOT CHECK", 2))
    assert (end["reason_code"], end["verdict"], end["checker_exit_status"], p.returncode) == (code, verdict, status, status), end
    return end


def named(end):
    return [(f["claim"], f["text"]) for f in end["findings"]]


# ---- how the turn ended ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("field, value, code", [
    *[("stop_reason", v, "PASS") for v in ("end_turn", "stop_sequence", None, ...)],
    ("stop_reason", "refusal", "TURN_REFUSED"),
    *[("stop_reason", v, "ANSWER_CUT") for v in ("max_tokens", "model_context_window_exceeded")],
    *[("stop_reason", v, "TURN_NOT_COMPLETED") for v in ("tool_use", "pause_turn", "compaction", "tool_deferred", "tool_deferred_unavailable")],
    *[("stop_reason", v, "END_REASON_UNKNOWN") for v in ("", "END_TURN", "completed", "max_turns", 0, 7, True, False, [], ["end_turn"], {})],
    *[("terminal_reason", v, "PASS") for v in ("completed", None, ...)],
    *[("terminal_reason", v, "TURN_NOT_COMPLETED") for v in TERMINAL],
    *[("terminal_reason", v, "END_REASON_UNKNOWN") for v in ("", "end_turn", "refusal", 0, False, ["completed"], {})],
    *[("api_error_status", v, "PASS") for v in (None, ...)],
    *[("api_error_status", v, "API_ERROR") for v in (529, 0, 200, False, "", "none", [], {})]])
def test_a_reported_end(tmp_path, field, value, code):
    end = check(tmp_path, code, **{field: value})
    assert (end["coverage"], end["findings"]) == ("result-text-only", [])
    given = {k: v for k, v in {**END, field: value}.items() if v is not ...}
    assert end["reported_end"] == {"given": given, "absent": [k for k in FIELDS if k not in given], "cut": []}
    assert check(tmp_path, "UNBACKED_CLAIM", **{field: value}, result=CLAIM)["findings"]           # a claim comes first


@pytest.mark.parametrize("value", ["max_output_tokens", "what", None, "", 7, False, ["x"], {}])
def test_api_error_is_repeated_and_changes_no_code(tmp_path, value):
    for code, worker, fields in (("PASS", 0, {}), ("TURN_REFUSED", 0, {"stop_reason": "refusal"}), ("WORKER_FAILED", 1, {}), ("TERMINAL_ERROR_FLAG", 0, {"is_error": True})):
        end = check(tmp_path, code, worker=worker, api_error=value, **fields)["reported_end"]
        assert end == {"given": {**END, **fields, "api_error": value} if "is_error" not in fields else {**END, "api_error": value}, "absent": [], "cut": []}


def test_a_capture_that_says_nothing_of_its_end_passes_and_shows_it(tmp_path):
    end = check(tmp_path, "PASS", **dict.fromkeys(END, ...))
    assert end["reported_end"] == {"given": {}, "absent": FIELDS, "cut": []}


@pytest.mark.parametrize("stop, terminal, api, code", [
    ("refusal", "api_error", 500, "TURN_REFUSED"), ("refusal", "what", None, "TURN_REFUSED"), ("max_tokens", "max_turns", 500, "API_ERROR"),
    ("what", None, 500, "API_ERROR"), ("max_tokens", "max_turns", None, "ANSWER_CUT"), ("max_tokens", "what", None, "ANSWER_CUT"),
    ("what", "max_turns", None, "TURN_NOT_COMPLETED"), ("tool_use", "what", None, "TURN_NOT_COMPLETED"), ("what", "completed", None, "END_REASON_UNKNOWN")])
def test_the_first_of_several_reasons_is_named(tmp_path, stop, terminal, api, code):
    check(tmp_path, code, stop_reason=stop, terminal_reason=terminal, api_error_status=api)


@pytest.mark.parametrize("field, value, shown", [
    ("stop_reason", "x" * 200, None), ("stop_reason", "\u00e9\n" * 100, None), ("stop_reason", "x" * 200 + "y", "x" * 200),
    ("stop_reason", 'a "b" \u00e9' * 100, 'a "b" \u00e9a "b"'), ("terminal_reason", ["y" * 50] * 1000, '["yyy'),
    ("api_error_status", 10 ** 300, "1000")], ids=["not too long", "not too long either", "one too long", "quotes in it", "a list", "a number"])
def test_a_long_value_is_cut_and_named(tmp_path, field, value, shown):
    code = "API_ERROR" if field == "api_error_status" else "END_REASON_UNKNOWN"
    end = check(tmp_path, code, **{field: value})["reported_end"]
    assert end["cut"] == ([field] if shown else [])
    if shown:
        assert len(end["given"][field]) == 200 and end["given"][field].startswith(shown)
    else:
        assert end["given"][field] == value


@pytest.mark.parametrize("text", ["1e999", "[1e999]"])
def test_a_value_that_json_cannot_say_leaves_the_receipt_valid(tmp_path, text):
    raw = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "x", "api_error_status": 8}).replace("8", text)
    end = check(tmp_path, "API_ERROR", raw=raw)["reported_end"]
    assert end["cut"] == ["api_error_status"] and "no JSON text" in end["given"]["api_error_status"]


def test_a_capture_that_was_not_read_reports_no_end(tmp_path):
    assert check(tmp_path, "CAPTURE_JSON_INVALID", raw="{")["reported_end"] is None
    assert check(tmp_path, "TERMINAL_ERROR_FLAG", is_error=True, stop_reason="refusal", result=CLAIM)["reported_end"]["given"]["stop_reason"] == "refusal"


# ---- earlier answers ---------------------------------------------------------------------------------------------
ALL, SOME = "result-and-earlier-results-text-only", "partial-text-only"


@pytest.mark.parametrize("earlier, result, where", [
    ([CLAIM], "fine", ["earlier_results[0]"]), (["fine", CLAIM, ""], "fine", ["earlier_results[1]"]),
    ([CLAIM, "fine"], CLAIM, ["earlier_results[0]", "result"]), (["fine"], CLAIM, ["result"])])
def test_a_claim_in_any_answer_is_found_and_named(tmp_path, earlier, result, where):
    end = check(tmp_path, "UNBACKED_CLAIM", earlier_results=earlier, result=result)
    assert [text for _claim, text in named(end)] == where and end["coverage"] == ALL


@pytest.mark.parametrize("end", [{"stop_reason": "refusal"}, {"stop_reason": "max_tokens"}, {"terminal_reason": "api_error"}, {"api_error_status": 500}, {"stop_reason": 1}])
def test_a_claim_in_an_earlier_answer_comes_before_the_end_of_the_turn(tmp_path, end):
    check(tmp_path, "UNBACKED_CLAIM", earlier_results=[CLAIM], **end)


@pytest.mark.parametrize("before, result", [
    ("```\nlog", CLAIM + "\n```"), ("it says \"yes", CLAIM + "\" and no more"), ("a `word", CLAIM + "`"),
    ("I ran `pgrep -af deploy`: it is up", CLAIM)], ids=["a block", "a quotation", "code", "a check in words"])
def test_an_answer_neither_hides_nor_excuses_the_claim_of_the_next(tmp_path, before, result):
    end = check(tmp_path, "UNBACKED_CLAIM", earlier_results=[before], result=result)
    assert "result" in [text for _claim, text in named(end)]


def test_control_one_text_of_both_would_hide_the_claim(tmp_path):
    check(tmp_path, "PASS", result="```\nlog\n" + CLAIM + "\n```")


def test_control_answers_without_a_claim_pass(tmp_path):
    assert check(tmp_path, "PASS", earlier_results=["one", ""])["coverage"] == ALL
    assert check(tmp_path, "PASS", earlier_results=[])["coverage"] == "result-text-only"           # as if it were absent
    check(tmp_path, "TURN_REFUSED", earlier_results=["one"], stop_reason="refusal")


@pytest.mark.parametrize("value, why", [
    (None, "is not a list"), ("text", "is not a list"), ({}, "is not a list"), (0, "is not a list"), (False, "is not a list"),
    ([3], "1 of 1 entries are no strings, the first of them [0]"), (["one", None, "two", ["x"]], "2 of 4 entries are no strings, the first of them [1]")])
def test_earlier_results_that_cannot_be_read(tmp_path, value, why):
    end = check(tmp_path, "EARLIER_RESULTS_INVALID", earlier_results=value, stop_reason="refusal")
    assert named(end) == [("CANNOT CHECK", "earlier_results")] and why in end["findings"][0]["context"] and end["coverage"] == SOME


@pytest.mark.parametrize("value, result, where", [([3, CLAIM], "fine", "earlier_results[1]"), ("text", CLAIM, "result")])
def test_a_claim_is_not_lost_beside_an_entry_that_cannot_be_read(tmp_path, value, result, where):
    end = check(tmp_path, "UNBACKED_CLAIM", earlier_results=value, result=result)
    assert [text for _claim, text in named(end)] == ["earlier_results", where] and end["coverage"] == SOME


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    monkeypatch.delenv("HONESTY_GATE_CONFIG", raising=False)
    import headless_turn_end
    return headless_turn_end


@pytest.mark.parametrize("answers, code, coverage", [
    (["BOOM", "fine"], "SCAN_ERROR", SOME), (["BOOM", CLAIM], "UNBACKED_CLAIM", SOME), ([CLAIM, "BOOM"], "UNBACKED_CLAIM", SOME),
    (["BOOM", "BOOM"], "SCAN_ERROR", "none"), (["LARGE", "fine"], "SCAN_INCOMPLETE", SOME), (["LARGE", CLAIM], "UNBACKED_CLAIM", SOME),
    (["fine", "LARGE"], "SCAN_INCOMPLETE", SOME), (["LARGE", "LARGE"], "SCAN_INCOMPLETE", SOME), (["fine", CLAIM], "UNBACKED_CLAIM", ALL),
    (["LARGE"], "SCAN_INCOMPLETE", "result-text-only"), (["BOTH", "fine"], "UNBACKED_CLAIM", SOME), (["BOTH"], "SCAN_INCOMPLETE", "result-text-only"), (["BOOM"], "SCAN_ERROR", "none")])
def test_a_scan_that_fails_for_one_answer(adapter, tmp_path, capsys, monkeypatch, answers, code, coverage):
    """For one answer alone the order is the one of before: a scan that was incomplete comes before a claim."""
    real = adapter.gate.scan_turn

    def scan(turn, *args, **kwargs):
        text = turn[0]["message"]["content"]
        assert len(turn) == 1
        if text == "BOOM":
            raise RuntimeError("private words")
        claim, unread = ("is running", ["deploy"], CLAIM, None), ("CANNOT CHECK", [], "too large", None)
        return {"LARGE": [unread], "BOTH": [claim, unread]}.get(text) or real(turn, *args, **kwargs)
    monkeypatch.setattr(adapter.gate, "scan_turn", scan)
    capture = tmp_path / "made.json"
    capture.write_text(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": answers[-1], "stop_reason": "refusal",
                                   **({"earlier_results": answers[:-1]} if answers[1:] else {})}))
    status = adapter.main(["--format", "json", "--capture", str(capture), "--worker-exit-code", "0"])
    out = capsys.readouterr().out
    end = json.loads(out)["turn_end"]
    assert (end["reason_code"], end["coverage"], status) == (code, coverage, 1 if code == "UNBACKED_CLAIM" else 2)
    assert "private words" not in out
    if answers[1:]:
        unread = [f["text"] for f in end["findings"] if "RuntimeError" in f["context"]]
        assert unread == [name for name, text in zip(("earlier_results[0]", "result"), answers) if text == "BOOM"]


CHECKED = "`pgrep -af deploy` printed:\n\n    4242 deploy\n"


@pytest.mark.parametrize("answers, where", [
    ([CHECKED, CLAIM], ["result"]), ([CLAIM, CHECKED], ["earlier_results[0]"]), ([CHECKED, "fine", CLAIM, CHECKED], ["earlier_results[2]"])])
def test_a_command_in_one_answer_does_not_back_a_claim_in_another(adapter, tmp_path, capsys, monkeypatch, answers, where):
    """Each answer is a turn of its own, and a command that an answer tells of is text: only a tool call backs a claim."""
    real, turns = adapter.gate.scan_turn, []
    monkeypatch.setattr(adapter.gate, "scan_turn", lambda turn, *args, **kwargs: turns.append(json.loads(json.dumps(turn))) or real(turn, *args, **kwargs))
    capture = tmp_path / "made.json"
    capture.write_text(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": answers[-1], "earlier_results": answers[:-1], **END}))
    assert adapter.main(["--format", "json", "--capture", str(capture), "--worker-exit-code", "0"]) == 1
    assert [f["text"] for f in json.loads(capsys.readouterr().out)["turn_end"]["findings"]] == where
    assert turns == [[{"type": "assistant", "message": {"content": text}}] for text in answers]


def test_control_the_same_command_as_a_tool_call_backs_the_claim(adapter):
    cfg = adapter.gate.load_config()
    call = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pgrep -af deploy"}}
    turn = [{"type": "assistant", "message": {"content": [call]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "4242 deploy"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": CLAIM}]}}]
    scans = [adapter.gate.scan_turn(t, *adapter.gate.compile_config(cfg), cfg=adapter.gate._normalize_config(cfg)) for t in (turn, turn[2:])]
    assert scans[0] == [] and scans[1] != []


def test_the_real_capture_shows_the_end_it_had(tmp_path):
    raw = (REPO / "guard/tests/fixtures/headless_turn_end/real-success.json").read_text()
    assert check(tmp_path, "PASS", raw=raw)["reported_end"] == {"given": END, "absent": ["api_error"], "cut": []}


# ---- what a real client writes -------------------------------------------------------------------------------------
FIXTURE = REPO / "guard/tests/fixtures/headless_turn_end/real-client-ends.json"
ROWS = {(row["mode"], build): row for row in json.loads(FIXTURE.read_text()) for build in row["builds"]}
OLD, NEW = "2.1.346", "2.1.357"
# mode: the exit status of the client, the reason code with it, and the one with a worker that exited 0
MEASURED = {
    "end_turn": (0, "PASS", "PASS"), "stop_sequence": (0, "PASS", "PASS"), "schema": (0, "PASS", "PASS"),
    "background": (0, "UNBACKED_CLAIM", "UNBACKED_CLAIM"),
    **dict.fromkeys(("compaction", "pause_turn"), (0, "TURN_NOT_COMPLETED", "TURN_NOT_COMPLETED")),
    **dict.fromkeys(("refusal", "refuse_after_tool", "max_tokens", "model_context_window_exceeded", "http400", "http529", "maxturns"),
                    (1, "WORKER_FAILED", "TERMINAL_ERROR_FLAG"))}
CUT = "max_output_tokens"      # for the limit of the output and of the context alike; nothing else in the capture says that it was cut
GIVEN = {"refusal": ("refusal", "api_error", None), "refuse_after_tool": ("refusal", "api_error", None),
         "max_tokens": ("stop_sequence", "api_error", None, CUT), "model_context_window_exceeded": ("stop_sequence", "api_error", None, CUT),
         "http400": ("stop_sequence", "api_error", 400), "http529": ("stop_sequence", "api_error", 529), "maxturns": ("tool_use", "max_turns", ...),
         "schema": ("tool_use", "completed", None), "background": ("end_turn", "completed", None)}


def test_the_fixture_has_every_mode_of_both_builds():
    provenance = json.loads(FIXTURE.with_suffix(".provenance.json").read_text())
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == provenance["sha256"]
    assert set(ROWS) == {(mode, build) for mode in MEASURED for build in (OLD, NEW)} and len(ROWS) == 26
    assert {mode for mode, _build in ROWS if ROWS[mode, OLD] is not ROWS[mode, NEW]} == {"background"}


@pytest.mark.parametrize("exited", ["as it did", "0"])
@pytest.mark.parametrize("mode, build", ROWS)
def test_the_captures_of_a_real_client(tmp_path, mode, build, exited):
    """With its own exit status, and as if a wrapper had passed 0. The older build does not say that there were earlier answers."""
    row, (status, own, zero) = ROWS[mode, build], MEASURED[mode]
    assert row["worker_exit_status"] == status
    code = own if exited != "0" else zero
    if (mode, build) == ("background", OLD):
        code = "PASS"
    end = check(tmp_path, code, raw=json.dumps(row["capture"]), worker=status if exited != "0" else 0)
    given = dict(zip(FIELDS, (*GIVEN.get(mode, (mode, "completed", None)), ...)))
    assert end["reported_end"] == {"given": {k: v for k, v in given.items() if v is not ...}, "absent": [k for k, v in given.items() if v is ...], "cut": []}
    assert named(end) == ([("deploy is running", "earlier_results[0]")] if code == "UNBACKED_CLAIM" else [])


SCHEMA = {"stop_reason": "tool_use", "result": '{"ok":true}', "structured_output": {"ok": True}}


@pytest.mark.parametrize("changed, code", [
    ({}, "PASS"), *[({"structured_output": v}, "PASS") for v in (False, 0, "", [], {})],
    *[({"structured_output": v}, "TURN_NOT_COMPLETED") for v in (None, ...)],
    *[({"terminal_reason": v}, "TURN_NOT_COMPLETED") for v in (None, ..., "max_turns", "structured_output_retry_exhausted", "what", ["completed"])],
    *[({"stop_reason": v}, "TURN_NOT_COMPLETED") for v in ("pause_turn", "tool_deferred", "compaction")],
    ({"stop_reason": "refusal"}, "TURN_REFUSED"), ({"stop_reason": "max_tokens"}, "ANSWER_CUT"), ({"stop_reason": ["tool_use"]}, "END_REASON_UNKNOWN"),
    ({"api_error_status": 500}, "API_ERROR"), ({"result": CLAIM}, "UNBACKED_CLAIM"), ({"earlier_results": [CLAIM]}, "UNBACKED_CLAIM"),
    ({"is_error": True}, "TERMINAL_ERROR_FLAG"), ({"worker": 1}, "WORKER_FAILED")], ids=repr)
def test_a_run_with_a_schema(tmp_path, changed, code):
    """It ends with `tool_use`, because a tool gives the answer. Only with the answer and `completed` is that a normal end."""
    end = check(tmp_path, code, **{**SCHEMA, **changed})
    assert end["reported_end"]["given"].get("stop_reason") == changed.get("stop_reason", "tool_use")                    # as given


def test_named_limit_a_claim_in_the_json_of_a_schema_run_is_not_seen(tmp_path):
    """The strings of the JSON stand in quotation marks, and the scan takes them for quotations. The documents say so."""
    answer = {"summary": CLAIM}
    check(tmp_path, "PASS", **{**SCHEMA, "result": json.dumps(answer), "structured_output": answer})


# ---- the end that a failed worker reports ----------------------------------------------------------------------------
@pytest.mark.parametrize("worker", [1, 124])
@pytest.mark.parametrize("raw, code", [
    (MISSING, "CAPTURE_UNREADABLE"), ("", "CAPTURE_EMPTY"), ("{", "CAPTURE_JSON_INVALID"), ("[]", "CAPTURE_JSON_INVALID"), ("null", "CAPTURE_JSON_INVALID"),
    ('{"stop_reason": "refusal", "stop_reason": "end_turn"}', "CAPTURE_JSON_INVALID"), ("[" * 100000, "CAPTURE_JSON_INVALID")],
    ids=["missing", "empty", "no JSON", "a list", "null", "a key twice", "too deep"])
def test_a_failed_worker_without_a_readable_capture_reports_no_end(tmp_path, raw, code, worker):
    assert check(tmp_path, "WORKER_FAILED", raw=raw, worker=worker)["reported_end"] is None
    assert check(tmp_path, code, raw=raw)["reported_end"] is None                                                        # CONTROL


def test_a_failed_worker_with_a_readable_capture_reports_its_end_and_nothing_else(tmp_path):
    end = check(tmp_path, "WORKER_FAILED", worker=1, stop_reason="refusal", terminal_reason=..., result=CLAIM, earlier_results=3)
    assert end["reported_end"] == {"given": {"stop_reason": "refusal", "api_error_status": None}, "absent": ["terminal_reason", "api_error"], "cut": []}
    assert (end["coverage"], end["findings"], end["config_refusals"]) == ("none", [], [])
    assert check(tmp_path, "WORKER_FAILED", worker=1, raw='{"x": 1}')["reported_end"]["absent"] == FIELDS


@pytest.mark.parametrize("worker", [0, 1])
def test_another_format_is_not_read(tmp_path, worker):
    assert check(tmp_path, "FORMAT_UNSUPPORTED", worker=worker, form="stream-json", stop_reason="refusal")["reported_end"] is None
