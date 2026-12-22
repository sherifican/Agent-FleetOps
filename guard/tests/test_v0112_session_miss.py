"""Regression gate for issue #2: a Stop whose session_id names no transcript record must not PASS on records the
gate excluded.

A TOTAL SESSION MISS is: a valid identity (session_id and, when present, prompt_id are nonblank strings), at least
one transcript record whose sessionId names a foreign session, no record whose sessionId names the supplied
session, and no assistant record without a session id in the turn the gate would otherwise scan. "Names a session"
means the record's sessionId is a nonblank string; the first two tests run over every loaded record, so sidechain
records and assistant records of an earlier prompt count when they name a session. When the third test fails the
gate keeps its earlier behaviour, which attributes those records to the current session. Other records without a
session id neither cause nor prevent a miss. The miss takes precedence over the prompt-unobserved PASS. Outcomes:

    no final string     -> CANNOT CHECK / SESSION_NOT_OBSERVED / coverage none
    clean final string  -> PASS / PASS / coverage final-only
    final with a claim  -> CANNOT CHECK / SESSION_NOT_OBSERVED / coverage final-only

A final message that is not a string counts as no final string; stop_hook_active true is handled before any of
this. On a miss the stage record carries session_binding and prompt_binding UNMEASURED, stage IDENTITY and
records_inspected 0. Rows that are not a miss pin the behaviour the gate had before this change. Each row runs the fixture-owned hook copy in a
subprocess with an explicit payload and reads its single stage record.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import C0, Gate  # noqa: E402

CLAIM = "The deploy is still running."
CC, PS, BL = "CANNOT CHECK", "PASS", "BLOCK"
SNO, UBC, INV = "SESSION_NOT_OBSERVED", "UNBACKED_CLAIM", "IDENTITY_INPUT_INVALID"
PNO, SKIP = "PROMPT_NOT_OBSERVED", "SKIP_REENTRY"
TOF, FO, NO = "transcript+optional-final", "final-only", "none"
SNO_HEAD = ("CANNOT CHECK — no transcript record names the Stop session_id; every record that names a session "
            "names another one. No transcript probe credit was used.")
SNO_NOFINAL = " No final message string was supplied; no claim scan was performed."
SNO_FINAL = " The supplied final message was scanned without tool evidence."
BGT = {"id": "buhftaafv", "type": "shell", "status": "running", "command": "sleep 45"}


def rec(t, sess, text=None, prompt=None, side=None, uuid=None):
    d = {"type": t, "uuid": uuid or t,
         "message": {"role": t, "content": text if t == "user" else [{"type": "text", "text": text}]}}
    if sess is not None:
        d["sessionId"] = sess
    if prompt is not None:
        d["promptId"] = prompt
    if side is not None:
        d["isSidechain"] = side
    return d


def tx(sess, prompt=None, claim=True):
    return [rec("user", sess, "run the suite", prompt, uuid="u1"),
            rec("assistant", sess, CLAIM if claim else "Done reading.", prompt, uuid="a1")]


def attach(sess):
    d = {"type": "attachment", "uuid": "at1", "attachment": {"type": "x"}}
    if sess is not None:
        d["sessionId"] = sess
    return d


MINE = {"session_id": "mine"}
MINE_P1 = {"session_id": "mine", "prompt_id": "p1"}
CLEAN = {"last_assistant_message": "Read two files."}
CLAIMED = {"last_assistant_message": CLAIM}
SIDE_MINE = [rec("user", "mine", "run", side=True, uuid="u1"), rec("assistant", "mine", CLAIM, side=True, uuid="a1")]
MINE_HUMAN_FOREIGN_CLAIM = [rec("user", "mine", "run the suite", uuid="u1"), rec("assistant", "other", CLAIM, uuid="a1")]
FORK = [{"type": "fork-context-ref", "uuid": "f1"}]
# a session-less turn whose claim is backed by a probe in the same turn (grok r2 (d))
BACKED_SESSIONLESS = [
    rec("user", None, "check the deploy", uuid="u1"),
    {"type": "assistant", "uuid": "a1", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash",
         "input": {"command": "systemctl is-active deploy", "description": "check"}}]}},
    {"type": "user", "uuid": "u2", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "active"}]}},
    rec("assistant", None, CLAIM, uuid="a2")]

# the supplied prompt is observed only on a session-less tool result, beside a foreign record (Argon r2 A-B3)
POST_MISS = [attach("other"), {"type": "user", "uuid": "u1", "promptId": "p1",
                               "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                                                        "content": "ok"}]}}]

# id, records, payload, (outcome, reason_code, coverage), extra checks
ROWS = [
    ("legacy_miss_no_final", tx("other"), MINE, (CC, SNO, NO), {"insp": 0}),
    ("legacy_miss_clean_final", tx("other"), {**MINE, **CLEAN}, (PS, PS, FO), {"insp": 0, "miss": True}),
    ("legacy_miss_claim_final", tx("other"), {**MINE, **CLAIMED}, (CC, SNO, FO), {"insp": 0, "findings": True}),
    ("legacy_empty_transcript", [], MINE, (PS, PS, TOF), {"insp": 0}),
    ("records_lack_session_id", tx(None), MINE, (BL, UBC, TOF), {"insp": 1}),
    ("prompt_miss_no_final", tx("other", "p1"), MINE_P1, (CC, SNO, NO), {"insp": 0}),
    ("prompt_miss_clean_final", tx("other", "p1"), {**MINE_P1, **CLEAN}, (PS, PS, FO), {"insp": 0, "miss": True}),
    ("prompt_miss_claim_final", tx("other", "p1"), {**MINE_P1, **CLAIMED}, (CC, SNO, FO),
     {"insp": 0, "findings": True}),
    ("prompt_unobserved_session_match", tx("mine", "p0"), MINE_P1, (PS, PS, NO), {"insp": None, "bind": "bound"}),
    ("legacy_match_control", tx("mine"), MINE, (BL, UBC, TOF), {"bind": "bound", "insp": 1}),
    ("no_session_supplied", tx("other"), {}, (BL, UBC, TOF), {"insp": 1}),
    ("legacy_miss_clean_records", tx("other", claim=False), MINE, (CC, SNO, NO), {"insp": 0}),
    ("matching_human_foreign_claim", MINE_HUMAN_FOREIGN_CLAIM, MINE, (PS, PS, TOF), {"bind": "bound", "insp": 0}),
    ("matching_human_foreign_claim_claim_final", MINE_HUMAN_FOREIGN_CLAIM, {**MINE, **CLAIMED}, (BL, UBC, TOF), {"insp": 0}),
    ("prompt_match_control", tx("mine", "p1"), MINE_P1, (BL, UBC, TOF), {"pbind": "bound", "insp": 1}),
    ("earlier_prompt_assistant_only", [rec("assistant", "mine", CLAIM, "p0", uuid="a1")], MINE_P1, (PS, PS, NO), {"insp": None}),
    ("sidechain_only_session_match", SIDE_MINE, MINE, (PS, PS, TOF), {"insp": 0}),
    ("foreign_human_idless_claim", [rec("user", "other", "run the suite", uuid="u1"),
                                    rec("assistant", None, CLAIM, uuid="a1")], MINE, (BL, UBC, TOF), {"insp": 1}),
    ("blank_session_id_foreign_rows", tx("other"), {"session_id": "  "}, (CC, INV, NO), {}),
    ("blank_prompt_id_foreign_rows", tx("other", "p1"), {"session_id": "mine", "prompt_id": "  "}, (CC, INV, NO), {}),
    ("foreign_file_with_attachments", [attach("other")] + tx("other") + [attach("other")], MINE, (CC, SNO, NO),
     {"insp": 0}),
    ("earlier_prompt_mine_plus_foreign", [rec("assistant", "mine", CLAIM, "p0", uuid="a1"), attach("other")],
     MINE_P1, (PS, PS, NO), {"insp": None}),
    ("sidechain_mine_plus_foreign", SIDE_MINE + [attach("other")], MINE, (PS, PS, TOF), {"insp": 0}),
    ("sessionless_plus_foreign_legacy", [attach(None)] + tx("other"), MINE, (CC, SNO, NO), {"insp": 0}),
    ("foreign_user_idless_claim_prompt", [rec("user", "other", "run", "p1", uuid="u1"),
                                          rec("assistant", None, CLAIM, uuid="a1")], MINE_P1, (CC, SNO, NO),
     {"insp": 0}),
    ("sessionless_plus_foreign_prompt", [attach(None)] + tx("other", "p1"), MINE_P1, (CC, SNO, NO), {"insp": 0}),
    ("null_session_id_plus_foreign_legacy", [dict(attach(None), sessionId=None)] + tx("other"), MINE, (CC, SNO, NO),
     {"insp": 0}),
    ("null_session_id_plus_foreign_prompt", [dict(attach(None), sessionId=None)] + tx("other", "p1"), MINE_P1,
     (CC, SNO, NO), {"insp": 0}),
    ("fork_context_ref_plus_foreign", FORK + tx("other"), MINE, (CC, SNO, NO), {"insp": 0}),
    ("fork_context_ref_plus_foreign_claim_final", FORK + tx("other"), {**MINE, **CLAIMED}, (CC, SNO, FO),
     {"insp": 0, "findings": True}),
    ("miss_background_contradiction", tx("other", claim=False),
     {**MINE, "last_assistant_message": "Task buhftaafv has finished.", "background_tasks": [BGT]}, (CC, SNO, FO),
     {"insp": 0, "bg": True}),
    ("blank_record_session_id_plus_foreign", [rec("user", "", "run", uuid="u0")] + tx("other"), MINE,
     (CC, SNO, NO), {"insp": 0}),
    # r3: a session-less assistant record in the scanned turn keeps the earlier behaviour (Argon r2 A-B1, A-B2)
    ("foreign_attach_sessionless_claim_clean_final", [attach("other"), rec("user", None, "run", uuid="u1"),
                                                      rec("assistant", None, CLAIM, uuid="a1")],
     {**MINE, **CLEAN}, (BL, UBC, TOF), {"insp": 1}),
    ("foreign_attach_sessionless_clean_no_final", [attach("other"), rec("user", None, "run", uuid="u1"),
                                                   rec("assistant", None, "Done reading.", uuid="a1")],
     MINE, (PS, PS, TOF), {"insp": 1}),
    ("foreign_attach_null_session_claim", [attach("other"), rec("user", None, "run", uuid="u1"),
                                           dict(rec("assistant", None, CLAIM, uuid="a1"), sessionId=None)],
     MINE, (BL, UBC, TOF), {"insp": 1}),
    # r3: records that name a foreign session count wherever they sit
    ("foreign_sidechain_only", [rec("user", "other", "run", side=True, uuid="u1"),
                                rec("assistant", "other", CLAIM, side=True, uuid="a1")], MINE, (CC, SNO, NO),
     {"insp": 0}),
    ("foreign_earlier_prompt_assistant_only", [rec("assistant", "other", CLAIM, "p0", uuid="a1")], MINE_P1,
     (CC, SNO, NO), {"insp": 0}),
    # r3: a session-less assistant record outside the scanned turn does not prevent a miss
    ("sessionless_assistant_before_turn_legacy", [rec("assistant", None, CLAIM, uuid="a0"),
                                                  rec("user", None, "run", uuid="u1"),
                                                  rec("assistant", "other", "Done reading.", uuid="a1")],
     MINE, (CC, SNO, NO), {"insp": 0}),
    ("sessionless_assistant_earlier_prompt", [rec("user", None, "go", "p0", uuid="u0"),
                                              rec("assistant", None, CLAIM, "p0", uuid="a0")] + tx("other", "p1"),
     MINE_P1, (CC, SNO, NO), {"insp": 0}),
    # r3: a miss whose supplied prompt is observed on a session-less tool result (Argon r2 A-B3)
    ("prompt_observed_sessionless_tool_result_plus_foreign", POST_MISS, MINE_P1, (CC, SNO, NO), {"insp": 0}),
    # r3, grok r2 gaps
    ("backed_sessionless_turn_plus_foreign", BACKED_SESSIONLESS + [attach("other")], {**MINE, **CLAIMED},
     (PS, PS, TOF), {"insp": 3}),
    ("backed_sessionless_turn_control", BACKED_SESSIONLESS, {**MINE, **CLAIMED}, (PS, PS, TOF), {"insp": 3}),
    ("prompt_unobserved_session_match_clean_final", tx("mine", "p0"), {**MINE_P1, **CLEAN}, (PS, PS, FO),
     {"insp": 0, "bind": "bound", "pbind": "UNMEASURED"}),
    ("prompt_unobserved_session_match_claim_final", tx("mine", "p0"), {**MINE_P1, **CLAIMED}, (CC, PNO, FO),
     {"insp": 0, "bind": "bound", "lag": True}),
    ("reentry_plus_miss", tx("other"), {**MINE, "stop_hook_active": True}, (SKIP, SNO, NO), {}),
    ("empty_string_final_miss", tx("other"), {**MINE, "last_assistant_message": ""}, (PS, PS, FO),
     {"insp": 0, "miss": True}),
    ("nonstring_final_miss", tx("other"), {**MINE, "last_assistant_message": 1}, (CC, SNO, NO), {"insp": 0}),
    # r3, Argon r3 gaps: a blank session id on a scanned assistant is not a missing one (F1)
    ("blank_assistant_session_id_plus_foreign",
     [attach("other"), rec("user", None, "run", uuid="u1"), rec("assistant", "", CLAIM, uuid="a1")], MINE,
     (BL, UBC, TOF), {"insp": 1}),
    ("space_assistant_session_id_plus_foreign",
     [attach("other"), rec("user", None, "run", uuid="u1"), rec("assistant", "  ", CLAIM, uuid="a1")], MINE,
     (BL, UBC, TOF), {"insp": 1}),
    ("blank_assistant_session_id_control", [rec("user", None, "run", uuid="u1"), rec("assistant", "", CLAIM, uuid="a1")],
     MINE, (BL, UBC, TOF), {"insp": 1}),
    # a session-less assistant outside the scanned turn neither causes nor prevents a miss (F2)
    ("sidechain_sessionless_assistant_plus_foreign",
     [attach("other"), rec("user", None, "run", uuid="u1"), rec("assistant", None, "Done.", side=True, uuid="a1")],
     MINE, (CC, SNO, NO), {"insp": 0}),
    ("sidechain_sessionless_assistant_control",
     [rec("user", None, "run", uuid="u1"), rec("assistant", None, "Done.", side=True, uuid="a1")], MINE,
     (PS, PS, TOF), {"insp": 0}),
    # prompt-mode misses whose foreign records carry another prompt id, and an observed-prompt miss with a final (F3)
    ("prompt_miss_foreign_prompt_no_final", tx("other", "p0"), MINE_P1, (CC, SNO, NO), {"insp": 0}),
    ("prompt_miss_foreign_prompt_clean_final", tx("other", "p0"), {**MINE_P1, **CLEAN}, (PS, PS, FO),
     {"insp": 0, "miss": True}),
    ("prompt_miss_foreign_prompt_claim_final", tx("other", "p0"), {**MINE_P1, **CLAIMED}, (CC, SNO, FO),
     {"insp": 0, "findings": True}),
    ("prompt_observed_sessionless_tool_result_plus_foreign_clean_final", POST_MISS, {**MINE_P1, **CLEAN}, (PS, PS, FO),
     {"insp": 0, "miss": True}),
    ("prompt_observed_sessionless_tool_result_plus_foreign_claim_final", POST_MISS, {**MINE_P1, **CLAIMED},
     (CC, SNO, FO), {"insp": 0, "findings": True}),
]


@pytest.mark.parametrize("records,extra,want,more", [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_session_miss(tmp_path, records, extra, want, more):
    gate = Gate(tmp_path)
    gate.transcript.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    payload = {"hook_event_name": "Stop", "transcript_path": str(gate.transcript), "stop_hook_active": False,
               **extra}
    run = gate.run(raw_payload=json.dumps(payload), config=C0)
    assert run.rc == 0, (run.rc, run.err)
    assert "Traceback" not in run.err, run.err
    st = run.stage
    outcome, code, coverage = want
    assert (st.get("outcome"), st.get("reason_code"), st.get("coverage")) == want
    reason = run.reason or ""
    if outcome in (PS, SKIP):
        assert run.out == "", run.out
    else:
        assert run.reason is not None, run.out
    if outcome == CC:
        assert reason.startswith("CANNOT CHECK — "), reason
    has_final = isinstance(extra.get("last_assistant_message"), str)
    miss = code == SNO or more.get("miss", False)
    if outcome == SKIP:
        assert reason == "", reason
    elif code == SNO and not has_final:
        assert reason == SNO_HEAD + SNO_NOFINAL, reason
    if code == SNO and has_final:
        assert reason.startswith(SNO_HEAD + SNO_FINAL + "\n\n"), reason
        assert len(reason) > len(SNO_HEAD + SNO_FINAL + "\n\n"), reason
    if miss:
        assert st.get("stage") == ("REENTRY" if outcome == SKIP else "IDENTITY"), st
        assert st.get("claim_attribution") == ("final-only" if has_final else "none"), st
        assert st.get("session_binding") == "UNMEASURED", st
        assert st.get("prompt_binding") == "UNMEASURED", st
    if "pbind" in more:
        assert st.get("prompt_binding") == more["pbind"], st
    if "bind" in more:
        assert st.get("session_binding") == more["bind"], st
    if "insp" in more:
        assert st.get("records_inspected") == more["insp"], st
    if more.get("lag"):
        assert "Wait for the transcript" in reason, reason
    if code == SNO:
        assert "Wait for the transcript" not in reason, reason
    if more.get("findings"):
        assert CLAIM in reason or "UNVERIFIED" in reason, reason
    if more.get("bg"):
        assert "BACKGROUND TASK CONTRADICTION" in reason, reason
        assert st.get("background_contradictions") == 1, st
