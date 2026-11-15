"""v0.1.11 P1 acceptance gate: Stop identity selection, chronology and degraded identity inputs (plan v3.2 §6,
tables "FI-10 exact script and marker variants (R1–R4)" and "Identity, chronology and degraded inputs", including
the earlier_id_reuse_* clarification after that table; §3 D1/R1–R4; §2 [A5] I selector; §10 unreached-stage
inventory, null-versus-zero ledger and I/B routes).

Orchestrator-owned; the builder reads it and never edits it. Stop rows use the fixture-owned hook copy; the support
module's stub PATH records execution of the fixture command names routed through it, but does not observe
absolute-path or shell-builtin execution. Unless a row says otherwise: §6 default payload (session S, prompt P, flag
false, background [], final C), config C0 selected explicitly, BND bindings, no stderr. `test_*_verdict` checks only
what ed85730's schema-1 record and stdout carry; `test_*_record` checks the 26-key schema-2 record and the exact
stderr. Identity counters, records_inspected and findings_count in the record tests are the plan's row values where
it prints them and §3 derivations otherwise (each non-printed value that needed a judgement is marked READING).

Counting conventions used for the derived values (plan :222 admission, :226-228 pairing, :230 envelope, :232
counters, :142 records_inspected):
  * records_inspected = distinct admitted non-human records S..EOF plus uniquely target-paired invocations
    before S (legacy: admitted records after the last admitted human, "filter first" :228); humans, the synthetic
    final and records failing admission (true sidechain, foreign session) and assistants with an explicit foreign
    promptId (:222, outside the envelope) are not counted. Final-only and no-string IDENTITY exits follow §2
    [B0][B1].
  * a human marker never increments an identity counter for a foreign prompt (:1155 "H(P-old) is a human marker");
    a foreign-session human is a positive exclusion (foreign_human_does_not_reset prints excluded=1).
  * exclusions alone print no I (§2 [A5]); BND with a positive missing/invalid count selects I-metadata. Rows that
    §10's I-route list (:1293) leaves out of both I lists therefore carry missing=0 and invalid=0.

Clarification of R4's "RED" label (§6 after the identity table): earlier_id_reuse_consumed already PASSES ed85730
and is kept as a control against the rejected session-wide-duplicate (whole-file uniqueness) design; only its
schema-2 receipt is a new gate. earlier_id_reuse_late_target_human is the genuine behavioral RED.
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import (C, Q, T, CBG, C0, OMIT, INIT, BND, LEG, LEG0, FO, H, U, R, A, W,  # noqa: E402
                              Gate, assert_verdict, assert_record, scanned, rows,
                              I_UNMEASURED, I_METADATA, B_ABSENT, ORDINARY_HEAD, BG_HEAD_ONE,
                              PROMPT_NOT_OBSERVED_REASON, IDENTITY_INVALID_REASON, IDENTITY_INVALID_FINAL,
                              IDENTITY_INVALID_NOFINAL)

FILE_WARNING = "A claim written to a file outlives this turn: the reader never sees the"
SAME_CALL_NOTE = "in this same call had not returned yet"
REPORT = "written to report.md (via "
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT          # §10 I/B routes: the five exact FI-10 rows
BG_ABSENT = dict(background_coverage="UNMEASURED", background_invalid_count=0, background_contradictions=None)
NOSESS = ("bound", "UNMEASURED", "conservative-envelope")


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


@dataclass
class Case:
    records: list
    kind: str                       # assert_verdict kind: P, UCB, CC
    want: dict                      # complete expected schema-2 record (timestamp/pid checked by assert_record)
    err: str = ""                   # exact stderr
    final: object = C
    config: object = field(default_factory=lambda: C0)   # §6 default: C0 selected explicitly
    delta: dict = field(default_factory=dict)            # payload delta; OMIT removes the key
    code: str = None
    prefix: str = None
    contains: tuple = ()
    absent: tuple = ()
    reason: str = None              # the whole protocol reason, where the plan fixes all of it
    bullets: int = None             # ordinary claim bullets in the reason, where the row pins it

    def run(self, gate):
        return gate.run(self.records, final=self.final, config=self.config, **self.delta)


def ids(excl=0, miss=0, inv=0):
    return dict(identity_excluded_count=excl, identity_missing_count=miss, identity_invalid_count=inv)


def scan(kind, records, findings=None, bindings=BND, excl=0, miss=0, inv=0, **overlay):
    """§6 normal scanned shorthand: POST with the actual verdict and the row's computed counts (§2 [A0][A1])."""
    if findings is None:
        findings = 0 if kind == "P" else 1
    return scanned(kind, bindings, records_inspected=records, findings_count=findings, **ids(excl, miss, inv),
                   **overlay)


def final_only(kind, findings, bindings=FO, excl=0, miss=0, inv=0, **overlay):
    """§2 [B0][B1] / §3 R2: an actual supplied-string final-only evaluation retained at stage IDENTITY."""
    return scanned(kind, bindings, stage="IDENTITY", coverage="final-only", records_inspected=0,
                   findings_count=findings, **ids(excl, miss, inv), **overlay)


def no_string(outcome, code, bindings, counters, delivery):
    """§2 [B0][B1]: no-string IDENTITY exit — INIT plus reached config/flag/identity fields only, never POST."""
    p, s, a = bindings
    return dict(INIT, stage="IDENTITY", outcome=outcome, reason_code=code, prompt_binding=p, session_binding=s,
                claim_attribution=a, **counters, config_source="explicit", config_refusal_count=0,
                reentry_flag="false", protocol_delivery=delivery)


def _check_verdict(gate, case):
    run = case.run(gate)
    assert_verdict(run, case.kind, case.code, case.prefix, case.contains)
    for text in case.absent:
        assert run.reason is not None and text not in run.reason, (text, run.reason)
    if case.reason is not None:
        assert run.reason == case.reason, run.reason
    if case.bullets is not None:
        claims = [line for line in run.reason.splitlines() if line.startswith('  • "')]
        assert len(claims) == case.bullets, run.reason


def _check_record(gate, case):
    run = case.run(gate)
    assert_record(run, case.want, stderr=case.err)


# ---- FI-10 exact replay (the plan's FI-10 replay script, lines 3-12; payload at line 17) -----------------------------
# The literals below are that script's own: human text "is deploy up?", tool id u1, sessions S-this / S-other, no
# promptId and no isSidechain unless the script sets it; payload carries only transcript_path, session_id S-this and
# last_assistant_message C (no prompt_id, background_tasks or stop_hook_active).
# READING: config is not part of the replayed delta, so §6's default C0 (explicit) applies; the script's own child env
# (no HONESTY_GATE_CONFIG, PATH=/usr/bin:/bin, stage log disabled) is not replayed because acceptance needs the stub
# PATH and a stage record.
def fi_probe(sid=None, side=None):
    meta = {**({"sessionId": sid} if sid else {}), **({"isSidechain": side} if side is not None else {})}
    return [dict({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command": "pgrep -af deploy"}}]}}, **meta),
            dict({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "u1", "content": "1234 deploy"}]}}, **meta)]


FI_HUMAN = {"type": "user", "sessionId": "S-this", "message": {"content": "is deploy up?"}}
FI_OK = {"type": "assistant", "sessionId": "S-this", "message": {"content": [{"type": "text", "text": "ok"}]}}
FI_PAYLOAD = dict(session_id="S-this", prompt_id=OMIT, stop_hook_active=OMIT, background_tasks=OMIT)
FI_LEGACY = dict(BG_ABSENT, reentry_flag="absent")     # registry and flag omitted by the script


def fi_exact(records, kind, n, excl=0):
    # legacy selection: records after the last admitted human. READING: the S-other / sidechain halves fail
    # admission (:222) and are filtered before selection (:228), so B and C submit nothing: records=0.
    return Case(records, kind, scan(kind, n, bindings=LEG, excl=excl, **FI_LEGACY), err=LEGACY_SCAN_STDERR,
                delta=FI_PAYLOAD)


# READING: fi10_A_marker edits exact script A (old human and result get promptId P-old; payload gains prompt_id P-new
# and background_tasks []); stop_hook_active stays omitted as in the script, so reentry_flag is "absent".
FI_A_MARKER = [dict(FI_HUMAN, promptId="P-old"), fi_probe("S-this")[0], dict(fi_probe("S-this")[1], promptId="P-old"),
               FI_OK]
UNOBS_PREFIX = PROMPT_NOT_OBSERVED_REASON + "\n\n" + ORDINARY_HEAD

FI10 = [
    ("control", "fi10_A_exact_legacy", fi_exact([FI_HUMAN] + fi_probe("S-this") + [FI_OK], "P", 3)),
    ("red", "fi10_B_exact_foreign", fi_exact([FI_HUMAN] + fi_probe("S-other"), "UCB", 0, excl=2)),
    ("red", "fi10_C_exact_sidechain", fi_exact([FI_HUMAN] + fi_probe("S-this", True), "UCB", 0, excl=2)),
    ("control", "fi10_fresh_exact", fi_exact([FI_HUMAN] + fi_probe("S-this"), "P", 2)),
    ("control", "fi10_no_probe_exact", fi_exact([FI_HUMAN], "UCB", 0)),
    # excluded=1 is R(P-old), the foreign-prompt result (§10 hand count for the same shape); records=0 per the row
    ("red", "fi10_A_marker", Case(FI_A_MARKER, "CC", final_only("CC:PROMPT_NOT_OBSERVED", 1, excl=1,
                                                                 reentry_flag="absent"),
                                  err=I_UNMEASURED, code="PROMPT_NOT_OBSERVED", prefix=UNOBS_PREFIX,
                                  delta=dict(FI_PAYLOAD, prompt_id="P-new", background_tasks=[]))),
    # READING: as in the exact replay, both non-admitted halves leave S..EOF empty: records=0 (not printed by the row)
    ("red", "fi10_B_marker", Case([H(), U(s="S-other"), R(s="S-other")], "UCB", scan("UCB", 0, excl=2))),
    ("red", "fi10_C_marker", Case([H(), U(side=True), R(side=True)], "UCB", scan("UCB", 0, excl=2))),
    ("control", "fi10_fresh_marker", Case([H(), U(), R()], "P", scan("P", 2))),
    ("control", "fi10_no_probe_marker", Case([H()], "UCB", scan("UCB", 0))),
]


@pytest.mark.parametrize("case", rows(FI10))
def test_fi10_verdict(gate, case):
    _check_verdict(gate, case)


@pytest.mark.parametrize("case", rows(FI10))
def test_fi10_record(gate, case):
    _check_record(gate, case)


# ---- identity, chronology and degraded inputs --------------------------------------------------------------------
STALE = [H(p="P-old"), U(), R(p="P-old")]               # unobserved_* rows: target P never on an admitted record
UNOBS_NOSTR = no_string("PASS", "PASS", ("UNMEASURED", "bound", "none"), ids(1, 0, 0), "not-required")  # [B0][B2]
BULLET_T = '  • Task reference "buhftaafv": reported running at Stop.'

IDENTITY = [
    ("control", "unobserved_claim_free", Case(STALE, "P", final_only("P", 0, excl=1), err=I_UNMEASURED, final=Q)),
    ("control", "unobserved_no_final", Case(STALE, "P", UNOBS_NOSTR, err=I_UNMEASURED, final=OMIT)),
    ("control", "unobserved_empty_final", Case(STALE, "P", final_only("P", 0, excl=1), err=I_UNMEASURED, final="")),
] + [
    ("control", f"unobserved_wrong_final_type_{name}", Case(STALE, "P", UNOBS_NOSTR, err=I_UNMEASURED, final=value))
    for name, value in (("null", None), ("false", False), ("zero", 0), ("list", []), ("object", {}))
] + [
    ("red", "unobserved_stale_prose_ignored", Case([H(p="P-old"), A(C)], "P", final_only("P", 0), err=I_UNMEASURED,
                                                   final=Q)),
    # READING: "no target marker" is encoded as the minimal [H(P-old)]; identity counters 0/0/0 for that transcript.
    # Cbg leaves no ordinary finding, so findings=1 is the single retained contradiction (§2 findings rule).
    ("red", "unobserved_contradiction", Case(
        [H(p="P-old")], "CC", final_only("CC:PROMPT_NOT_OBSERVED", 1, background_contradictions=1),
        err=I_UNMEASURED, final="Task buhftaafv has finished.", config=CBG, delta=dict(background_tasks=[T]),
        code="PROMPT_NOT_OBSERVED", prefix=PROMPT_NOT_OBSERVED_REASON + "\n\n" + BG_HEAD_ONE.format(status="running"),
        contains=(BULLET_T,), absent=(ORDINARY_HEAD,))),
    # E=S=R (nearest human before it carries P-old); U is its unique earlier candidate: records U,R
    ("red", "target_result_before_human", Case([H(p="P-old"), U(), R(), H()], "P", scan("P", 2))),
    # R1 sequence 2: S is the id-less human, so the envelope is A,U,R (records=3) and the early prose stays unbacked
    ("control", "idless_human_preprobe_prose", Case([H(p=OMIT), A(C), U(), R()], "UCB", scan("UCB", 3), final=Q,
                                                    contains=('"still running"',), bullets=1)),
    ("control", "idless_human_preprobe_file", Case([H(p=OMIT), W(C), U(), R()], "UCB", scan("UCB", 3), final=Q,
                                                   contains=(REPORT, FILE_WARNING), bullets=1)),
    # E=S=R(w); W is the uniquely paired invocation before S; A(C) between them is not submitted
    ("red", "paired_preS_invocation_only", Case([H(p="P-old"), W(C), A(C), R(id="w"), H()], "UCB", scan("UCB", 2),
                                                final=Q, contains=("written to report.md (via Write)",),
                                                bullets=1)),
    ("red", "preS_probe_excludes_intervening_prose", Case([H(p="P-old"), U(), A(C), R(), H()], "P", scan("P", 2))),
    ("char", "sequence1_late_human_unflushed_write", Case([H(p="P-old"), W(C), H()], "P", scan("P", 0),
                                                          final="See report.md.")),
    ("char", "sequence1_late_human_idless_result", Case([H(p="P-old"), W(C), R(id="w", p=OMIT), H()], "P",
                                                        scan("P", 0, miss=1), err=I_METADATA,
                                                        final="See report.md.")),
    ("control", "notification_before_invocation", Case([H(), H(p="P-notify", origin="notification"), U(), R()], "P",
                                                       scan("P", 2))),
    ("red", "notification_after_earned_credit", Case([H(), U(), R(), H(p="P-notify")], "P", scan("P", 2))),
    # H(P-notify) is the last foreign-attributed record before R, so U is outside R's candidate window
    ("control", "foreign_barrier_before_untagged_call_pairing", Case([H(), U(), H(p="P-notify"), R()], "UCB",
                                                                     scan("UCB", 2))),
    ("red", "foreign_human_does_not_reset", Case([H(), U(), R(), H(s="S-other")], "P", scan("P", 2, excl=1))),
    ("red", "either_half_foreign_U", Case([H(), U(s="S-other"), R()], "UCB", scan("UCB", 1, excl=1))),
    ("red", "either_half_foreign_R", Case([H(), U(), R(s="S-other")], "UCB", scan("UCB", 1, excl=1))),
    ("red", "either_half_sidechain_U", Case([H(), U(side=True), R()], "UCB", scan("UCB", 1, excl=1))),
    ("red", "either_half_sidechain_R", Case([H(), U(), R(side=True)], "UCB", scan("UCB", 1, excl=1))),
    ("red", "result_missing_prompt", Case([H(), U(), R(p=OMIT)], "UCB", scan("UCB", 2, miss=1), err=I_METADATA)),
    # READING: a foreign-prompt result is admitted (only sidechain/foreign session fail admission, §3) and is
    # non-evidence, so it stays in S..EOF: records=2; it is the one excluded count.
    ("red", "result_foreign_prompt", Case([H(), U(), R(p="Q-prompt")], "UCB", scan("UCB", 2, excl=1))),
    ("control", "missing_result_plus_good_pair", Case([H(), U(id="a"), R(id="a", p=OMIT), U(id="b"), R(id="b")], "P",
                                                      scan("P", 4, miss=1), err=I_METADATA)),
    ("control", "missing_result_subjectless_completion", Case([H(), U(), R(p=OMIT)], "P", scan("P", 2, miss=1),
                                                              err=I_METADATA, final="The edits are finished.")),
    ("red", "missing_session_half_prompt_U", Case([H(), U(s=OMIT), R()], "UCB",
                                                  scan("UCB", 2, bindings=NOSESS, miss=1), err=I_UNMEASURED)),
    ("red", "missing_session_half_prompt_R", Case([H(), U(), R(s=OMIT)], "UCB",
                                                  scan("UCB", 2, bindings=NOSESS, miss=1), err=I_UNMEASURED)),
    # READING (ruling R-P1-4): missing=2 counts U and R. Their required record session is absent for the selected
    # binding (:232 "Missing means required record session metadata absent"; :128 "no eligible/envelope record whose
    # required `sessionId` is absent"). The boundary human's absent sessionId is not a required record session: human
    # marker records establish boundaries but are not submitted as claims (:142), so it is not counted. R-P1-18 (paired
    # review S2), as narrowed by its round-2 erratum: 0 contradicts this row's LEG0. :128 gives UNMEASURED for an
    # absent payload session or an absent required record session; this row's payload session is present, so LEG0
    # needs an envelope record without sessionId, which :232 counts. 3 counts the boundary human.
    ("control", "missing_sessions_legacy", Case([H(p=OMIT, s=OMIT), U(s=OMIT), R(p=OMIT, s=OMIT)], "P",
                                                scan("P", 2, bindings=LEG0, miss=2), err=I_UNMEASURED,
                                                delta=dict(prompt_id=OMIT))),
    # derived reference S from the target human filters the S-other pair: records=0
    ("red", "payload_session_omitted_reference", Case([H(), U(s="S-other"), R(s="S-other")], "UCB",
                                                      scan("UCB", 0, bindings=NOSESS, excl=2), err=I_UNMEASURED,
                                                      delta=dict(session_id=OMIT))),
    ("red", "legacy_session_reference", Case([H(), U(s="S-other"), R(s="S-other")], "UCB",
                                             scan("UCB", 0, bindings=LEG0, excl=2), err=I_UNMEASURED,
                                             delta=dict(session_id=OMIT, prompt_id=OMIT))),
    # READING: with no reference, neither the H session absence (absent payload session affects enums, not counters)
    # nor the disallowed S-a/S-b pair (a session conflict, not an ambiguous/unusable id) increments a counter.
    ("red", "no_reference_pair_conflict", Case([H(s=OMIT), U(s="S-a"), R(s="S-b")], "UCB",
                                               scan("UCB", 2, bindings=NOSESS), err=I_UNMEASURED,
                                               delta=dict(session_id=OMIT))),
    ("control", "no_reference_pair_agrees", Case([H(s=OMIT), U(s="S-a"), R(s="S-a")], "P",
                                                 scan("P", 2, bindings=NOSESS), err=I_UNMEASURED,
                                                 delta=dict(session_id=OMIT))),
] + [
    # [A3][A5]: malformed present metadata on an eligible record: no credit, invalid=1, payload session stays bound.
    # READING: "U or R" is applied to both sessionId=0 and isSidechain="false" (five variants).
    ("red", f"malformed_record_metadata_{name}", Case(recs, "UCB", scan("UCB", 2, inv=1), err=I_METADATA))
    for name, recs in (("U_session_0", [H(), U(s=0), R()]), ("R_session_0", [H(), U(), R(s=0)]),
                       ("U_sidechain_str", [H(), U(side="false"), R()]),
                       ("R_sidechain_str", [H(), U(), R(side="false")]),
                       ("R_prompt_null", [H(), U(), R(p=None)]))
] + [
    # READING: an explicit foreign assistant promptId leaves U out of the claim envelope and pairing (:222), so only
    # R is submitted: records=1 (contrast result_foreign_prompt, where the admitted result stays in S..EOF)
    ("red", "foreign_invocation_prompt", Case([H(), U(p="P-other"), R()], "UCB", scan("UCB", 1, excl=1))),
    # control on ed85730 (see module docstring): old R(P-old) consumes the first U and is the one exclusion
    ("control", "earlier_id_reuse_consumed", Case([H(p="P-old"), U(id="u"), R(id="u", p="P-old"), H(), U(id="u"),
                                                   R(id="u")], "P", scan("P", 2, excl=1))),
    # [A7] tuple printed by the row: SCAN, TC/BND, excluded=1, records=2, findings=0, no stderr
    ("red", "earlier_id_reuse_late_target_human", Case([H(p="P-old"), U(id="u"), R(id="u", p="P-old"), U(id="u"),
                                                        R(id="u"), H()], "P", scan("P", 2, excl=1))),
    ("red", "earlier_id_reuse_barrier", Case([H(p="P-old"), U(id="u"), H(), U(id="u"), R(id="u")], "UCB",
                                             scan("UCB", 2, inv=1), err=I_METADATA)),
    ("control", "earlier_id_reuse_before_foreign_record", Case([U(id="u"), H(p="P-old"), H(), U(id="u"), R(id="u")],
                                                               "P", scan("P", 2))),
    ("red", "ambiguous_same_id", Case([H(), U(id="u"), U(id="u"), R(id="u")], "UCB", scan("UCB", 3, inv=1),
                                      err=I_METADATA)),
    ("control", "replay_after_refused_result", Case([H(), U(), R(err=True, body="Permission denied"), R()], "UCB",
                                                    scan("UCB", 3))),
    ("control", "unmatched_then_real_pair", Case([H(), R(), U(), R()], "P", scan("P", 3))),
    ("control", "probe_after_claim_prose", Case([H(), A(C), U(), R()], "UCB", scan("UCB", 3), final=Q, bullets=1)),
    ("control", "probe_after_claim_file", Case([H(), W(C), U(), R()], "UCB", scan("UCB", 3), final=Q,
                                               contains=(REPORT, FILE_WARNING), bullets=1)),
    ("control", "probe_in_same_write_call", Case(
        [H(), U(cmd="echo 'The deploy is still running.' > report.md; pgrep -af deploy"), R()], "UCB",
        scan("UCB", 2), final=Q, contains=(REPORT, SAME_CALL_NOTE), bullets=1)),
    # R(p=-) is a prompt-mode result missing promptId: missing=1 although the I line is selected by the binding
    ("red", "idless_transcript_target_supplied", Case([H(p=OMIT), U(), R(p=OMIT)], "CC",
                                                      final_only("CC:PROMPT_NOT_OBSERVED", 1, miss=1),
                                                      err=I_UNMEASURED, code="PROMPT_NOT_OBSERVED",
                                                      prefix=UNOBS_PREFIX)),
    # characterization control: strict matching H/U/R; the "runner" annotation is external to the fixture
    ("char", "equal_ids_runner_residual", Case([H(), U(), R()], "P", scan("P", 2))),
]


@pytest.mark.parametrize("case", rows(IDENTITY))
def test_identity_verdict(gate, case):
    _check_verdict(gate, case)


@pytest.mark.parametrize("case", rows(IDENTITY))
def test_identity_record(gate, case):
    _check_record(gate, case)


# ---- invalid payload identifiers (present_invalid_payload_ids, invalid_payload_ids_no_final) -------------------
# Each key independently takes each value; the other key keeps its valid default. [B1]: selection does not run, so
# all three identity counters stay null on every variant.
INVALID_VALUES = (("null", None), ("false", False), ("true", True), ("zero", 0), ("one", 1), ("list", []),
                  ("object", {}), ("empty", ""), ("space", " "))
BOTH_UNMEASURED = ("UNMEASURED", "UNMEASURED", "final-only")
NULL_IDS = ids(None, None, None)
# READING: the string-final sentence continues the fixed prefix and the ordinary renderer follows after "\n\n".
INVALID_PREFIX = IDENTITY_INVALID_REASON + IDENTITY_INVALID_FINAL


def _invalid_rows():
    out = []
    for key in ("prompt_id", "session_id"):
        for name, value in INVALID_VALUES:
            delta = {key: value}
            out.append(("red", f"present_invalid_payload_ids_{key}_{name}_C", Case(
                [H(), U(), R()], "CC",
                final_only("CC:IDENTITY_INPUT_INVALID", 1, bindings=BOTH_UNMEASURED, excl=None, miss=None, inv=None),
                err=I_UNMEASURED, delta=delta, code="IDENTITY_INPUT_INVALID",
                prefix=INVALID_PREFIX + "\n\n" + ORDINARY_HEAD)))
            out.append(("red", f"present_invalid_payload_ids_{key}_{name}_Q", Case(
                [H(), U(), R()], "CC",
                final_only("CC:IDENTITY_INPUT_INVALID", 0, bindings=BOTH_UNMEASURED, excl=None, miss=None, inv=None),
                err=I_UNMEASURED, final=Q, delta=delta, code="IDENTITY_INPUT_INVALID", reason=INVALID_PREFIX)))
            out.append(("red", f"invalid_payload_ids_no_final_{key}_{name}", Case(
                [H(), U(), R()], "CC",
                no_string("CANNOT CHECK", "IDENTITY_INPUT_INVALID", ("UNMEASURED", "UNMEASURED", "none"), NULL_IDS,
                          "write-flush-ok"),
                err=I_UNMEASURED, final=OMIT, delta=delta, code="IDENTITY_INPUT_INVALID",
                reason=IDENTITY_INVALID_REASON + IDENTITY_INVALID_NOFINAL)))
    return out


INVALID_IDS = _invalid_rows()


@pytest.mark.parametrize("case", rows(INVALID_IDS))
def test_invalid_ids_verdict(gate, case):
    _check_verdict(gate, case)


@pytest.mark.parametrize("case", rows(INVALID_IDS))
def test_invalid_ids_record(gate, case):
    _check_record(gate, case)
