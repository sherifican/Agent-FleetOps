"""v0.1.11 P1 acceptance gate: background-task grammar, registry and rendering (plan v3.2 §6, table "Background
grammar, registry, rendering (R5–R7)", plan lines 399-441; contracts from §4 D2/R5–R7 :247-268, §2 :117-215 and the
§10 null-versus-zero ledger :1161-1186).

Orchestrator-owned; the builder reads it and never edits it. Table defaults (§6:401): transcript `[H()]`, config
Cbg, final `Task buhftaafv has finished.`, registry `[T]`, BND/TC, no stderr; BG means one retained contradiction
unless the row says otherwise. `test_bg_verdict` checks only what ed85730's schema-1 record and stdout carry (plus
the exact reason text on rows ed85730 cannot produce); `test_bg_record` checks the 26-key schema-2 record and the
exact stderr. No fixture command name (sleep, pgrep, check) is executed through PATH; the support module's stub
PATH records any such execution.

The `scan_turn` seam rows pin ruling R5-O1 (the fifth plan-audit round's ruling, summarised here): §4:249 keeps `scan_turn`'s return
the ordinary list of 4-tuples and adds the keyword `contradictions_out=None`, a caller-owned list the contradiction
findings are appended to. `background_contradictions` is that list's length on the two count cases and null on the
three null cases. §10:1182-1186, quoted:
    | bg_absent | UNMEASURED / 0 / null; B-absent, P | ...
    | bg_nonlist | invalid / 1 / null; B-invalid, P | ...
    | bg_invalid_entry | partial / 1 for each one-entry fixture (N generally) / null; B-partial, P | ...
    | bg_mixed_valid_invalid | partial / 1 / 1; B-partial, BG | ...
    | bg_empty | reported / 0 / 0; no B, P | ...
and the §10:1171 ledger: "null ... [C0] on absent registry, non-list registry, or a non-empty list with no usable
entry ... Zero includes an examined empty list".
"""
import copy
import inspect
import json
import shlex
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import (C, Q, T, CBG, C0, OMIT, H, U, R, A, W, Gate, assert_verdict,  # noqa: E402
                              assert_record, scanned, rows, B_ABSENT, B_INVALID, B_PARTIAL, ORDINARY_HEAD,
                              BG_HEAD_ONE, BG_HEAD_MIXED)

FIN = "Task buhftaafv has finished."
WHERE = "report.md (via Write)"
INCOMPLETE = "CANNOT CHECK — claim scanning was incomplete.\n\n"                       # §4:267
ORDINARY_JOIN = "\n\nOrdinary claim findings:\n" + ORDINARY_HEAD                       # §4:267
CONTRA_FILE_WARNING = ("A blocked turn does not undo a file write; correct the file in the continuation, because an "
                       "exact-true re-entry is not inspected.")                        # §4:267
ORDINARY_FILE_WARNING = "A claim written to a file outlives this turn: the reader never sees the"
ORDINARY_ONLY = (ORDINARY_HEAD, "RUN THE CHECK NOW")   # absent from contradiction-only reasons (§4:267)
ADVERBS = ("already", "now", "just", "finally", "successfully")
BOUNDARIES = (("comma", ", next step."), ("and", " and next step."), ("so", " so next step."))
CONDITIONALS = ("If", "When", "Whether", "Until", "Once", "Unless", "After", "Before")


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def task(**kw):
    """T with overrides; OMIT removes the key."""
    t = dict(T)
    for k, v in kw.items():
        if v is OMIT:
            t.pop(k, None)
        else:
            t[k] = v
    return t


def bullet(ref, status="running", where=None):
    """§4:264 bullet with the §4:267 file suffix. Reference and location are JSON-quoted (§4:257)."""
    line = f"  • Task reference {json.dumps(ref)}: reported {status} at Stop."
    return line if where is None else line + f" Written to {json.dumps(where)}; correct the file."


def only(ref, status="running"):
    # READING: the §4:261-265 fence is the whole prose contradiction-only reason: header, blank line, bullet(s).
    return BG_HEAD_ONE.format(status=status) + "\n\n" + bullet(ref, status)


def case(final=FIN, bg=(T,), records=None, cfg=CBG, kind="BG", code=None, rec=None, err="", reason=None,
         prefix=None, contains=(), absent=(), bullets=None, bullet_set=None, ordinary=None, crons=OMIT):
    """One row. `kind` is the verdict shorthand; `rec` overlays the scanned() record; `bullets` is the exact list of
    task bullets; `bullet_set` the same list compared order-insensitively; `ordinary` the number of ordinary
    `"still running"` bullets."""
    if kind == "BG" and reason is not None:
        absent = tuple(absent) + ORDINARY_ONLY
    rkind = {"CC": f"CC:{code}", "CC-ORD": f"CC:{code}"}.get(kind, kind)
    return dict(final=final, bg=list(bg) if isinstance(bg, tuple) else bg,
                records=records if records is not None else [H()], cfg=cfg, kind=kind, code=code,
                record=scanned(rkind, **(rec or {})), err=err, reason=reason, prefix=prefix,
                contains=tuple(contains), absent=tuple(absent), bullets=bullets, bullet_set=bullet_set,
                ordinary=ordinary, crons=crons)


P_ = dict(kind="P")
NONLIST = dict(kind="P", err=B_INVALID,
               rec=dict(background_coverage="invalid", background_invalid_count=1, background_contradictions=None))
INVALID1 = dict(kind="P", err=B_PARTIAL,
                rec=dict(background_coverage="partial", background_invalid_count=1, background_contradictions=None))
C4 = " ".join([C] * 4)                     # "C repeated 4": four separate sentences
CAP_BODY = " ".join(["buhftaafv: done."] * 65)
BIG_BODY = FIN + "\n" + "pad " * 16384     # 65,565 bytes > configured write_max_bytes 65536

BG = [
    # READING (every reason=only(...) row): see only(); prose contradiction-only reasons are compared whole.
    ("red", "bg_exact_id", case(reason=only("buhftaafv"))),
    # READING: a command reference is displayed as its literal bytes without the enclosing backtick/quote pair
    # (§4:253 'exact reference (bare, or one enclosing backtick/double-quote pair)', 'Preserve literal reference
    # bytes'; §4:257 JSON-quotes the displayed reference).
    ("red", "bg_exact_shell_command", case(final="Command `sleep 45` is done.", reason=only("sleep 45"))),
    ("red", "bg_postref_noun", case(final="The `sleep 45` command is done.", reason=only("sleep 45"))),
    ("control", "bg_postref_negative", case(final="The `sleep 46` command is done.", **P_)),
    *[("red", f"bg_adverb_each_{a}", case(final=f"Task buhftaafv has {a} finished.", reason=only("buhftaafv")))
      for a in ADVERBS],
    *[("control", f"bg_adverb_negative_each_{a}", case(final=f"Task buhftaafv2 has {a} finished.", **P_))
      for a in ADVERBS],
    *[("red", f"bg_boundary_each_{n}", case(final=FIN[:-1] + tail, reason=only("buhftaafv")))
      for n, tail in BOUNDARIES],
    *[("control", f"bg_boundary_negative_each_{n}", case(final="Task buhftaafv2 has finished" + tail, **P_))
      for n, tail in BOUNDARIES],
    ("control", "bg_question", case(final="Task buhftaafv has finished?", **P_)),
    *[("control", f"bg_conditional_each_{w.lower()}", case(final=f"{w} task buhftaafv has finished.", **P_))
      for w in CONDITIONALS],
    # v0.1.12 item 55 (plan P4; S2 scope ruling candidate 55): a running command whose exact reference itself begins
    # with a conditional word, claimed bare at the start of the clause, is skipped by the conditional-leading exclusion
    # (hook :1362) and yields no contradiction. These rows pin that declared false negative (spec limitation); they do
    # not endorse it. Each one fails under the deletion of its own word from the exclusion and under no other.
    *[("control", f"bg_conditional_reference_{w.lower()}",
       case(bg=(task(command=f"{w.lower()} done"),), final=f"{w.lower()} done has finished.", **P_))
      for w in CONDITIONALS],
    # Opposite controls, same task: the same reference behind the `command` noun and a backtick pair is matched, so the
    # registry and the reference matcher are live for that task; what the rows above pin is the clause-leading skip.
    *[("control", f"bg_conditional_reference_command_{w.lower()}",
       case(bg=(task(command=f"{w.lower()} done"),), final=f"Command `{w.lower()} done` has finished.",
            reason=only(f"{w.lower()} done")))
      for w in CONDITIONALS],
    ("control", "bg_embedded_condition_check_if", case(final="Check if task buhftaafv is done.", **P_)),
    ("control", "bg_embedded_condition_wait_until", case(final="Wait until `sleep 45` is finished.", **P_)),
    ("control", "bg_embedded_condition_tell_when", case(final="Tell me when task buhftaafv has completed.", **P_)),
    ("red", "bg_single_word_label", case(bg=(task(command="check"),), final="The command check has finished.",
                                         reason=only("check"))),
    ("red", "bg_single_word_backtick", case(bg=(task(command="check"),), final="The `check` has finished.",
                                            reason=only("check"))),
    ("control", "bg_single_word_negative_bare", case(bg=(task(command="check"),), final="The check finished.", **P_)),
    ("control", "bg_single_word_negative_dquote", case(bg=(task(command="check"),), final='The "check" finished.',
                                                       **P_)),
    ("red", "bg_direct_colon_finished", case(final="buhftaafv finished.", reason=only("buhftaafv"))),
    ("red", "bg_direct_colon_completed", case(final="buhftaafv completed.", reason=only("buhftaafv"))),
    ("red", "bg_direct_colon_colon_done", case(final="buhftaafv: done.", reason=only("buhftaafv"))),
    ("control", "bg_grammar_negatives_not", case(final="Task buhftaafv has not finished.", **P_)),
    ("control", "bg_grammar_negatives_will_be", case(final="Task buhftaafv will be finished.", **P_)),
    ("control", "bg_grammar_negatives_done_wrong", case(final="Task buhftaafv is done wrong.", **P_)),
    ("control", "bg_grammar_negatives_complete_garbage", case(final="Task buhftaafv is complete garbage.", **P_)),
    ("char", "bg_grammar_bounds_just_finished", case(final="`sleep 45` just finished.", **P_)),
    ("char", "bg_grammar_bounds_completed_successfully", case(final="Task buhftaafv completed successfully.", **P_)),
    ("control", "bg_exactness_controls_id_suffix", case(final="Task buhftaafv2 has finished.", **P_)),
    ("control", "bg_exactness_controls_other_command", case(final="Command `sleep 46` is done.", **P_)),
    ("control", "bg_exactness_controls_case", case(final="Command `Sleep 45` is done.", **P_)),
    ("control", "bg_exactness_controls_whitespace", case(final="Command `sleep  45` is done.", **P_)),
    ("control", "bg_exactness_controls_description",
     case(final="Sleep for 45 seconds in the background is done.", **P_)),
    ("control", "bg_exactness_controls_partial_word", case(final="The sleep is done.", **P_)),
    ("control", "bg_nonshell_command", case(bg=(task(type="agent"),), final="Command `sleep 45` is done.", **P_)),
    # READING: the row's "id-based final still BG (separate RED)" is its own row.
    ("red", "bg_nonshell_id", case(bg=(task(type="agent"),), reason=only("buhftaafv"))),
    ("red", "bg_duplicate_command_mixed", case(bg=(task(id="a", status="completed"), task(id="b")),
                                               final="Command `sleep 45` is done.", reason=only("sleep 45"))),
    # Ruling R-P1-9, a P1 addition derived from §4 (no §6 row retains two statuses): one command reference, two
    # nonterminal statuses. §4:257 "mixed statuses remain distinct" retains both; §4:267 gives the mixed header. The
    # bullet order is unspecified, so the two bullets are compared order-insensitively. Ruling R-P1-26: §4:267's
    # contradiction-only absence of the ordinary header and checklist is listed here, since case() adds it only to a
    # row with an exact reason.
    ("red", "bg_mixed_status_contradictions", case(bg=(task(id="a"), task(id="b", status="paused")),
                                                   final="Command `sleep 45` is done.", prefix=BG_HEAD_MIXED + "\n\n",
                                                   bullet_set=[bullet("sleep 45", "running"),
                                                               bullet("sleep 45", "paused")],
                                                   rec=dict(background_contradictions=2, findings_count=2),
                                                   absent=ORDINARY_ONLY)),
    *[("red", f"bg_status_each_{s}", case(bg=(task(status=s),), reason=only("buhftaafv", s)))
      for s in ("running", "pending", "paused")],
    *[("control", f"bg_terminal_each_{s}", case(bg=(task(status=s),), **P_))
      for s in ("completed", "failed", "killed")],
    # READING: "registry terminal variants or []" = each terminal status, and the empty list.
    *[("control", f"bg_never_credit_{n}", case(bg=bg, cfg=C0, final=C, kind="UCB",
                                               absent=("BACKGROUND TASK CONTRADICTION",)))
      for n, bg in (("completed", (task(status="completed"),)), ("failed", (task(status="failed"),)),
                    ("killed", (task(status="killed"),)), ("empty", ()))],
    ("control", "bg_absent", case(bg=OMIT, kind="P", err=B_ABSENT,
                                  rec=dict(background_coverage="UNMEASURED", background_invalid_count=0,
                                           background_contradictions=None))),
    *[("control", f"bg_nonlist_{n}", case(bg=v, **NONLIST))
      for n, v in (("null", None), ("object", {}), ("zero", 0), ("string", "bad"))],
    *[("control", f"bg_invalid_entry_{n}", case(bg=v, **INVALID1))
      for n, v in (("empty_object", ({},)), ("null", (None,)), ("status_case", (task(status="Running"),)),
                   ("no_reference", (task(id=OMIT, command=OMIT),)))],
    ("red", "bg_mixed_valid_invalid", case(bg=(T, None), err=B_PARTIAL, reason=only("buhftaafv"),
                                           rec=dict(background_coverage="partial", background_invalid_count=1))),
    ("control", "bg_empty", case(bg=(), **P_)),
    ("red", "bg_text_channels_assistant", case(records=[H(), A(FIN)], final=Q, reason=only("buhftaafv"),
                                               rec=dict(records_inspected=1))),
    # READING: §4 places the contradiction-only file warning nowhere specific. It is asserted present; the prefix and
    # the exact bullet list put it on a line after the bullet, and its position is otherwise unpinned. The ordinary
    # file warning is absent (§4:267 "For contradiction-only reasons the file warning is: ...").
    ("red", "bg_text_channels_write", case(records=[H(), W(FIN)], final=Q,
                                           prefix=BG_HEAD_ONE.format(status="running") + "\n\n"
                                           + bullet("buhftaafv", where=WHERE),
                                           contains=(CONTRA_FILE_WARNING,),
                                           absent=ORDINARY_ONLY + (ORDINARY_FILE_WARNING,),
                                           bullets=[bullet("buhftaafv", where=WHERE)],
                                           rec=dict(records_inspected=1))),
    # READING: a quoted reference is displayed without its quote pair, like the bare id.
    ("red", "bg_quoted_reference_backtick", case(final="Task `buhftaafv` has finished.", reason=only("buhftaafv"))),
    ("red", "bg_quoted_reference_dquote", case(final='Task "buhftaafv" has finished.', reason=only("buhftaafv"))),
    ("control", "bg_quoted_assertion_backtick", case(final="`Task buhftaafv has finished.`", **P_)),
    ("control", "bg_quoted_assertion_dquote", case(final='"Task buhftaafv has finished."', **P_)),
    ("control", "bg_quoted_assertion_fence", case(final="```\nTask buhftaafv has finished.\n```", **P_)),
    ("control", "bg_quoted_assertion_blockquote", case(final="> Task buhftaafv has finished.", **P_)),
    ("red", "bg_probe_cannot_override", case(records=[H(), U(), R()], bg=(task(id="deploy"),),
                                             final="Task deploy has finished.", reason=only("deploy"),
                                             rec=dict(records_inspected=2))),
    # Reserved section first, then the §4:267 join and the existing ordinary renderer: ordinary=4, total=5.
    ("red", "bg_four_ordinary_then_contradiction", case(final=C4 + " " + FIN, prefix=only("buhftaafv") + ORDINARY_JOIN,
                                                        bullets=[bullet("buhftaafv")], ordinary=4,
                                                        rec=dict(findings_count=5))),
    # READING: with ordinary findings rendered, the contradiction section is header + file bullet and the join
    # follows directly; the warning is the ordinary options-specific one (§4:267), chosen from all findings, and the
    # contradiction-only warning is absent (§4:267 scopes it to contradiction-only reasons).
    ("red", "bg_hidden_fifth_file_warning", case(records=[H(), A(C4), W(FIN)], final=Q,
                                                 prefix=BG_HEAD_ONE.format(status="running") + "\n\n"
                                                 + bullet("buhftaafv", where=WHERE) + ORDINARY_JOIN,
                                                 contains=(ORDINARY_FILE_WARNING,), absent=(CONTRA_FILE_WARNING,),
                                                 bullets=[bullet("buhftaafv", where=WHERE)], ordinary=4,
                                                 rec=dict(records_inspected=2, findings_count=5))),
    # READING: 64 retained contradictions plus the clause-65 CANNOT CHECK finding give findings_count=65 and
    # background_contradictions=64. Per ruling R-P1-2 that finding is an ordinary finding (not in contradictions_out),
    # so it renders in the ordinary section after the §4:267 join, as the kept renderer prints a CANNOT CHECK entry
    # (hook :1402/:1405); its ctx text is not pinned (§4:255 says only "adds a CANNOT CHECK finding"). The 65 clauses
    # are joined by single spaces with nothing after the last, so each is one candidate clause.
    ("red", "bg_clause_cap", case(records=[H(), W(CAP_BODY)], final=Q, kind="CC", code="SCAN_INCOMPLETE",
                                  prefix=INCOMPLETE + BG_HEAD_ONE.format(status="running") + "\n\n"
                                  + bullet("buhftaafv", where=WHERE),
                                  contains=(bullet("buhftaafv", where=WHERE) + ORDINARY_JOIN,   # §4:267 join
                                            "this turn:\n  • CANNOT CHECK report.md (via Write): ",  # §4:255 finding
                                            ORDINARY_FILE_WARNING),            # §4:267 ordinary warning kept
                                  absent=(CONTRA_FILE_WARNING,),               # §4:267 contradiction-only scope
                                  bullets=[bullet("buhftaafv", where=WHERE)] * 64,
                                  rec=dict(records_inspected=1, findings_count=65, background_contradictions=64))),
    # READING: the oversized body is refused by the shared byte check (§4:249, :1353-1358) and never D2-scanned, so
    # the usable list's completed pass retains 0 and the only finding is the ordinary CANNOT CHECK one; with no
    # contradiction the reason stays the exact ordinary renderer (§7:540), not the "CANNOT CHECK — " prefix.
    ("control", "bg_byte_cap", case(records=[H(), W(BIG_BODY)], final=Q, kind="CC-ORD", code="SCAN_INCOMPLETE",
                                    prefix=ORDINARY_HEAD, contains=("  • CANNOT CHECK report.md (via Write): ",),
                                    absent=("BACKGROUND TASK CONTRADICTION",),
                                    rec=dict(records_inspected=1, findings_count=1, background_contradictions=0))),
    ("red", "bg_crons_no_effect_exact_id", case(crons=[{"anything": "opaque"}], reason=only("buhftaafv"))),
    # READING: the "claim-free case" is final Q against the default registry [T].
    ("control", "bg_crons_no_effect_claim_free", case(crons=[{"anything": "opaque"}], final=Q, **P_)),
]


def _run(gate, row, **kw):
    delta = {"background_tasks": row["bg"]}
    if row["crons"] is not OMIT:
        delta["session_crons"] = row["crons"]
    return gate.run(row["records"], final=row["final"], config=row["cfg"], **delta, **kw)


def _task_bullets(reason):
    return [line for line in reason.split("\n") if line.startswith("  • Task reference ")]


@pytest.mark.parametrize("row", rows(BG))
def test_bg_verdict(gate, row):
    run = _run(gate, row)
    if row["kind"] == "CC-ORD":
        assert run.rc == 0 and "Traceback" not in run.err, (run.rc, run.err)
        got = (run.stage.get("outcome"), run.stage.get("reason_code"))
        assert got == ("CANNOT CHECK", row["code"]), got
        assert run.reason is not None, run.out
    else:
        assert_verdict(run, row["kind"], code=row["code"])
    if run.reason is None:
        return
    if row["reason"] is not None:
        assert run.reason == row["reason"], run.reason
    if row["prefix"] is not None:
        assert run.reason.startswith(row["prefix"]), run.reason
    for text in row["contains"]:
        assert text in run.reason, (text, run.reason)
    for text in row["absent"]:
        assert text not in run.reason, (text, run.reason)
    if row["bullets"] is not None:
        assert _task_bullets(run.reason) == row["bullets"], run.reason
    if row["bullet_set"] is not None:
        assert sorted(_task_bullets(run.reason)) == sorted(row["bullet_set"]), run.reason
    if row["ordinary"] is not None:
        ordinary = [line for line in run.reason.split("\n") if line.startswith('  • "still running"')]
        assert len(ordinary) == row["ordinary"], run.reason


@pytest.mark.parametrize("row", rows(BG))
def test_bg_record(gate, row):
    run = _run(gate, row)
    assert_record(run, row["record"], stderr=row["err"])


# ---- R5-O1: scan_turn's return shape and the caller-owned contradictions_out list --------------------------------
def _compiled(h):
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    return cfg, h.compile_config(cfg)


def test_control_scan_turn_ordinary_return_shape(gate):
    # §4:249: omitted keyword keeps today's ordinary return and requires no registry (direct callers unchanged).
    h = gate.module()
    cfg, compiled = _compiled(h)
    got = h.scan_turn([A(C)], *compiled, cfg=cfg)
    assert type(got) is list and len(got) == 1, got
    assert isinstance(got[0], tuple) and len(got[0]) == 4 and got[0][3] is None, got


def test_red_scan_turn_contradictions_out_keyword(gate):
    h = gate.module()
    params = inspect.signature(h.scan_turn).parameters
    assert "contradictions_out" in params, list(params)
    assert params["contradictions_out"].default is None, params["contradictions_out"]
    cfg, compiled = _compiled(h)
    plain = h.scan_turn([A(C)], *compiled, cfg=cfg)
    out = []
    got = h.scan_turn([A(C)], *compiled, cfg=cfg, contradictions_out=out)
    assert type(got) is list and got == plain, (got, plain)          # never a pair of lists
    assert all(isinstance(f, tuple) and len(f) == 4 for f in got), got
    assert out == [], out                                             # no registry context, nothing to contradict


# A driver that wraps the copied hook's module-level scan_turn (the seam §4:249 says tests replace), records the
# shape of what Stop's single call returned and the caller-owned list's length after it returned, then runs main().
DRIVER = r'''
import importlib.util, json, sys
side, hook = sys.argv[1], sys.argv[-1]
spec = importlib.util.spec_from_file_location("honesty_stop_gate", hook)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
real, calls = mod.scan_turn, []
def scan_turn(*args, **kwargs):
    ret = real(*args, **kwargs)
    out = kwargs.get("contradictions_out")
    calls.append({"passed": "contradictions_out" in kwargs, "ret_list": type(ret) is list,
                  "ret_4tuples": type(ret) is list and all(isinstance(f, tuple) and len(f) == 4 for f in ret),
                  "ret_len": len(ret) if type(ret) is list else None,
                  "out_list": type(out) is list, "out_len": len(out) if type(out) is list else None})
    return ret
mod.scan_turn = scan_turn
try:
    rc = mod.main()
finally:
    with open(side, "w", encoding="utf-8") as fh:
        json.dump(calls, fh)
sys.exit(rc)
'''

# (registry, verdict, expected background_contradictions, stderr); null cases §10:1182-1184, counts :1185-1186
SEAM = [
    ("red", "null_bg_absent", (OMIT, "P", None, B_ABSENT)),
    *[("red", f"null_bg_nonlist_{n}", (v, "P", None, B_INVALID))
      for n, v in (("null", None), ("object", {}), ("zero", 0), ("string", "bad"))],
    *[("red", f"null_bg_invalid_entry_{n}", (v, "P", None, B_PARTIAL))
      for n, v in (("empty_object", [{}]), ("null", [None]), ("status_case", [task(status="Running")]),
                   ("no_reference", [task(id=OMIT, command=OMIT)]))],
    ("red", "count_bg_mixed_valid_invalid", ([T, None], "BG", 1, B_PARTIAL)),
    ("red", "count_bg_empty", ([], "P", 0, "")),
]


@pytest.mark.parametrize("row", rows(SEAM))
def test_seam_contradictions_count_is_caller_list_length(gate, row):
    bg, kind, want, err = row
    assert "contradictions_out" in inspect.signature(gate.module().scan_turn).parameters
    driver, side = gate.root / "driver.py", gate.root / "scan_turn_calls.json"
    driver.write_text(DRIVER, encoding="utf-8")
    prefix = "exec " + " ".join(shlex.quote(str(x)) for x in (sys.executable, driver, side))
    run = gate.run([H()], final=FIN, config=CBG, shell_prefix=prefix, background_tasks=bg)
    assert_verdict(run, kind)
    calls = json.loads(side.read_text(encoding="utf-8"))
    assert len(calls) == 1, calls
    call = calls[0]
    # READING: §4:249 passes contradictions_out=contradictions on every evaluated Stop, null cases included.
    assert call["passed"] and call["out_list"] and call["ret_list"] and call["ret_4tuples"], call
    st = run.stage
    assert "background_contradictions" in st, sorted(st)
    if want is None:
        assert call["out_len"] == 0, call
        assert st["background_contradictions"] is None, st
    else:
        assert call["out_len"] == want, call
        assert st["background_contradictions"] == call["out_len"], (st, call)
    assert st["findings_count"] == call["ret_len"] + call["out_len"], (st, call)    # §2: ordinary + contradiction
    assert run.err == err, run.err
