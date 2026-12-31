#!/usr/bin/env python3
"""MUTATION HARNESS — prove every guard can actually go RED.

For each declared mutation this harness:
  1. copies the code under test into a throwaway SANDBOX (the real tree is never edited),
  2. applies one small, surgical, semantic mutation to the sandbox copy,
  3. runs the paired guard from the sandbox and asserts it now FAILS,
  4. restores the pristine sandbox copy and asserts the guard passes again.

KILLED   = the guard caught the reintroduced bug (good). Which of its checks did is said beside it:
             caught by the named check      every check the mutation names in `expect` failed.
                                            Extra failures are listed and do not change the verdict.
             caught only by another check   a check it names did not fail, others did. Its claim is
                                            unproven, so this is a finding like SURVIVED: exit 1.
                                            Counted here too when some of several named checks failed;
                                            the row then says which did and which did not;
             check not named                the mutation has no `expect`, the guard has no form in
                                            failed_checks(), or it printed no line for a failed check.
                                            Nothing is known about the claim. It is shown and counted. If
                                            the mutation has an `expect`, it claims a check that the run
                                            could not see: exit 1. Without one the status stays.
SURVIVED = the paired guard passed on the mutant. The mutation declares its target.
           The run does not establish that the mutation broke that property.

Integrity rules baked in:
  * The working tree is NEVER modified: guards run from a temp-dir copy whose two hardcoded
    .. sys.path inserts are retargeted to the sandbox.
    At the start of a full run, `git status --porcelain` is observed. The comparison with a second
    observation at the end happens only when execution reaches it and both observations succeeded;
    it compares porcelain output, not file bytes. `--verify-anchors`, unknown `--only` IDs, an
    unavailable initial observation, a failed baseline, and an uncaught exception raised before the
    comparison end the run without it; an unavailable final observation is not compared. After a
    successful initial observation, a failed baseline aborts with exit 2 before mutations and takes
    no final Git status observation. The full mutation-harness run requires a Git worktree;
    `--verify-anchors` does not. An unavailable initial or final Git status observation exits 2; an
    unavailable final observation still prints the scoreboard and any accumulated integrity errors.
    Both observations list each untracked file by itself and leave the user's and the system's git
    configuration out, so none of it can hide one. The repository's own configuration counts, and what
    the repository ignores (.gitignore, .git/info/exclude, its own core.excludesFile) stays out. git
    reads safe.directory from the files left out, so it refuses a repository that belongs to another
    user; that is an unavailable observation, exit 2.
  * A SURVIVED verdict requires exit 0 AND the guard's own all-pass marker in stdout; exit 0
    without the marker is an ANOMALY (harness/environment bug), never a survivor.
  * test_perceptual_prefilter exits 2 for "UNMEASURED (no corpus)" — that counts as ABSTAINED,
    not KILLED: a guard that declined to assert anything did not catch the bug.
  * test_cascade_replay wraps its live-corpus regression block in a bare try/except that prints
    "skip  corpus unavailable" — a mutant that crashes there is being SWALLOWED, so that string
    in a mutant run is flagged on the result line.
  * A mutation whose target string does not match exactly once is a hard ERROR, never a verdict.
  * A guard that prints bytes that are not UTF-8 cannot be read: ERROR for that mutation, whatever its exit
    status, and the run goes on. In a control run the guard does not count as green.
  * A guard that cannot be run, for example because the system starts no more processes, is an ERROR for that
    mutation too, with the reason. After a restore and in the last sweep it is an integrity error.
  * Each guard runs in a session of its own. At the time limit, and also when the guard ended in time,
    every process still in its group is stopped and waited for before the sandbox is used again. A
    clean-up that fails is an integrity error, never a verdict on the mutation: the run stops there,
    prints what it has, and exits 2. A process that made a session or a group of its own has left the
    guard's group, so it is neither stopped nor seen.
  * Every SURVIVED mutation is additionally swept against every other guard in GUARDS.
    Only a pass from every other guard warrants saying that no guard caught it.
    The report names guards that returned ERROR, ABSTAINED or ANOMALY even when another caught it.
    The sweep says which guard goes red, not which check: `expect` names checks of the paired guard only.

Run:  python3 guard/mutation_harness.py [-v] [--only ID [ID ...]]
Exit: 0 all killed, none of them only by another check · 1 at least one SURVIVED (or
      ABSTAINED/ANOMALY/ERROR) or caught only by another check · 2 harness integrity
      failure or unavailable Git observation · 3 observed working-tree status changed
      Exit 1 also when a mutation has an `expect` and the run saw no failed check to compare it with.
      Exit 2 also when a file cannot be read: it is named, and no baseline and no mutation is run.
      Exit 2 also when a guard cannot be run in the baseline: it is named, and no mutation is run.

When both Git status observations succeed but their porcelain outputs differ, exit 3 is returned
after any accumulated integrity errors are printed, including target-match, restored-control,
final-sweep and failed clean-up errors, and the scoreboard is not printed.
"""
import argparse
import ast
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARDS = {
    "cascade":   ("guard/test_cascade_replay.py",       "all cascade-replay guards pass"),
    "cap":       ("guard/test_companion_cap.py",        "ALL CHECKS PASSED"),
    "motion":    ("guard/test_motion_gate.py",          "ALL CHECKS PASSED"),
    "semantic":  ("guard/test_semantic_selector.py",    "ALL CHECKS PASSED"),
    "spread":    ("guard/test_companion_spread.py",     "\nPASS"),
    "prefilter": ("guard/test_perceptual_prefilter.py", "PREFILTER HAS TEETH"),
    "txn_mode":  ("guard/tests/test_artifact_txn_mode.py", "TXN MODE PRESERVED - ALL CHECKS PASSED"),
    "scrub":     ("guard/tests/test_scrub_arm.py",     "SCRUB ARM HAS TEETH - ALL CHECKS PASSED"),
    "pid_bind":  ("guard/tests/test_verify_running_build_pid.py", "PID BIND HAS TEETH - ALL CHECKS PASSED"),
    "population": ("guard/tests/test_population_arm.py", "POPULATION ARM HAS TEETH - ALL CHECKS PASSED"),
    "one_writer": ("guard/tests/test_one_writer_gate.py", "ONE WRITER GATE HAS TEETH - ALL CHECKS PASSED"),
    "reader":    ("guard/tests/test_reader_record.py",   "READER STATES DISTINGUISHED - ALL CHECKS PASSED"),
    "reconcile": ("guard/tests/test_reconcile_gate.py",  "RECONCILE GATE HAS TEETH - ALL CHECKS PASSED"),
    "brief":     ("guard/tests/test_brief_scan.py",      "BRIEF SCAN HAS TEETH - ALL CHECKS PASSED"),
    "curation":  ("guard/tests/test_curation_gate.py",   "CURATION GATE HAS TEETH - ALL CHECKS PASSED"),
    "org_lint":  ("guard/tests/test_org_lint.py",        "ORG LINT HAS TEETH - ALL CHECKS PASSED"),
    "roster":    ("guard/tests/test_roster_check.py",    "ROSTER CHECK HAS TEETH - ALL CHECKS PASSED"),
    "leg_failure": ("guard/tests/test_leg_failure_class_bounds.py",
                    "LEG FAILURE CLASS HAS TEETH - ALL CHECKS PASSED"),
    "leg_refusal": ("guard/tests/test_leg_refusal.py", "LEG REFUSAL HAS TEETH - ALL CHECKS PASSED"),
    "pseudo":    ("guard/tests/test_pseudo_test_check.py", "PSEUDO TEST CHECK HAS TEETH - ALL CHECKS PASSED"),
    "hook_allow": ("guard/tests/test_hook_allow_audit.py", "HOOK ALLOW AUDIT HAS TEETH - ALL CHECKS PASSED"),
    "omission": ("guard/tests/test_omission_check.py", "OMISSION CHECK HAS TEETH - ALL CHECKS PASSED"),
    "target": ("guard/tests/test_target_check.py", "TARGET CHECK HAS TEETH - ALL CHECKS PASSED"),
    "outcome": ("guard/tests/test_dispatch_outcome_reader.py", "DISPATCH OUTCOME HAS TEETH - ALL CHECKS PASSED"),
    "disclosure": ("guard/tests/test_stop_disclosure.py", "STOP DISCLOSURE HAS TEETH - ALL CHECKS PASSED"),
    # Two guards whose red/green case lives HERE rather than in a pytest module of their own. The
    # harness runs a guard as `python3 <path>` with no arguments, so each is reached through a thin
    # runnable proof beside it; the checks themselves stay in the module.
    "fetch_gate": ("guard/tests/teeth_fetch_gate.py",   "FETCH GATE HAS TEETH - ALL CHECKS PASSED"),
    "honesty_stop_gate": ("guard/tests/teeth_honesty_stop_gate.py",
                          "HONESTY STOP GATE HAS TEETH - ALL CHECKS PASSED"),
}
# files copied into the sandbox (guards + code under test), relative to REPO
FILES = [
    "vision_ingest.py", "vision_semantic.py", "vision_motion.py",
    "vision_measure/replay_cascade.py",
    "guard/artifact_txn.py",
    "guard/scrub_arm.py",
    "guard/tests/fixtures/scrub_plant.txt",
    "guard/verify_running_build_pid.py",
    "guard/population_arm.py",
    "guard/one_writer_gate.py",
    "guard/reader_record.py",
    "guard/reconcile_gate.py",
    "guard/brief_scan.py",
    "guard/README.md",                           # test_brief_scan.py compares a sentence with it
    "guard/curation_gate.py",
    "guard/org_lint.py",
    "guard/leg_failure_class.py",
    "guard/tests/refusal_cases.py",
    "guard/specs/SPEC_leg_refusal.md",           # test_leg_refusal.py compares the rate with it
    "guard/pseudo_test_check.py",
    "guard/hook_allow_audit.py",
    "guard/omission_check.py",
    "guard/target_check.py",
    "guard/dispatch_outcome.py",
    "guard/stop_disclosure.py",
    "guard/fetch_gate.py",
    "guard/honesty_stop_gate.py",
    "guard/honesty_gate.config.example.json",
    "templates/roster-check.sh.template",
] + [path for path, _ in GUARDS.values()]


def failed_checks(guard_key, out):
    """The names of the checks that `guard_key` reports as failed in `out`, each once, in its order.

    A name counts only in a line of the guard's own form for a failed check. The forms, by guard:

      cascade                    "  FAIL  <name>   got=<value> want=<value>"
      cap, motion, semantic      "  FAIL  <name>" or "  FAIL  <name>  — <detail>"
      spread, prefilter          "  FAIL <name>" or "  FAIL <name> — <detail>"
      fetch_gate                 "  FAIL <name>", "  FAIL <name>: <detail>" or "  FAIL <name> (verdict=<value>)"
      honesty_stop_gate          "SELF-TEST FAIL: <name> — expected BLOCK, got PASS" (or the reverse) or
                                 "SELF-TEST FAIL: <name> — predicate false"; the name may hold line breaks
      every other guard          "  FAIL  <test function>: <detail>"; brief adds the row, test_x[row]

    So a summary ("FAILED (2): a, b"), a passing line, and a line of another program that a guard quotes
    in its detail ("  FAIL  a second job must be REFUSED ...") name no check. A quoted line that has the
    guard's own form cannot be told from one of its own. A guard that is not listed has no names.
    """
    form = FAILED_CHECK.get(guard_key)
    return list(dict.fromkeys(re.findall(form, out, re.M))) if form else []


_CHECK, _TEST = r"^  FAIL  (\S.*?)(?:  — .*)?$", r"^  FAIL  (test_\w+(?:\[.*?\])?): "
_TIGHT = r"^  FAIL (\S.*?)(?: — .*)?$"
FAILED_CHECK = {
    "cascade": r"^  FAIL  (\S.*?)   got=.* want=",
    "cap": _CHECK, "motion": _CHECK, "semantic": _CHECK,
    "spread": _TIGHT, "prefilter": _TIGHT,
    "fetch_gate": r"^  FAIL (\S.*?)(?: \(verdict=.*\)|: .*)?$",
    # The name stops before the next record, so a line that is cut off does not take that record with it.
    "honesty_stop_gate": r"^SELF-TEST FAIL: ((?s:(?:(?!^SELF-TEST FAIL: ).)+?)) — "
                         r"(?:predicate false|expected BLOCK, got PASS|expected PASS, got BLOCK)$",
    **dict.fromkeys(("txn_mode", "scrub", "pid_bind", "population", "one_writer", "reader", "reconcile",
                     "brief", "curation", "org_lint", "roster", "leg_failure", "leg_refusal", "pseudo", "hook_allow",
                     "omission", "target", "outcome", "disclosure"),
                    _TEST),
}
# Where a guard's check names are written, when that is not its own script.
NAMES_IN = {"honesty_stop_gate": "guard/honesty_stop_gate.py"}


def expected(m):
    """The checks that must catch mutation `m`, as a tuple; empty when it names none."""
    names = m.get("expect", ())
    return (names,) if isinstance(names, str) else tuple(names)


def caught_by(m, out):
    """For a KILLED mutant of `m`: ("named" | "other" | "unnamed", the failed checks). Of several names in
    `expect` each one must have failed; one that did not leaves its part of the claim unproven."""
    failed = failed_checks(m["guard"], out)
    if not failed or not expected(m):
        return "unnamed", failed
    return ("named" if set(expected(m)) <= set(failed) else "other"), failed


def names_written_in(source):
    """A function that says whether a check name is written in this script: as the name of a function, as a
    whole string, or as an f-string that is the first argument of check(). Of an f-string only the fixed
    text can be compared, so a changed number in "threshold (4)" is not seen; one without any fixed text
    is no name. A string inside an f-string is a piece, not a name. A name put together in any other way
    (test_x[row], "status: " + command) is not found, and is reported although it may exist; a piece of it
    counts as a whole string. Whether the check still runs, or still tests the same thing, is not seen."""
    nodes = list(ast.walk(ast.parse(source)))
    pieces = {id(part) for node in nodes if isinstance(node, ast.JoinedStr) for part in ast.walk(node)}
    whole, made = set(), []
    for node in nodes:
        if isinstance(node, ast.FunctionDef):
            whole.add(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in pieces:
            whole.add(node.value)
        elif (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "check" and node.args
              and isinstance(node.args[0], ast.JoinedStr)
              and any(isinstance(part, ast.Constant) and part.value.strip() for part in node.args[0].values)):
            made.append("".join(re.escape(part.value) if isinstance(part, ast.Constant) else ".+"
                                for part in node.args[0].values))
    return lambda name: name in whole or any(re.fullmatch(form, name) for form in made)


def no_command(text):
    """`text` as printed: a CI log reads `##[error]` or `##vso[...]` as a command, wherever it stands."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)


def in_line(name):
    """`name` within a line, where a line break in it would begin another: no command for a CI log. Unlike a value that
    repr() shows, a byte of a name that is not UTF-8 stays what it is, for an output that can pass it on."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", re.sub(r"[\r\n]", lambda end: repr(end[0])[1:-1], name))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", no_command(self.prog if self.prog.isprintable() else repr(self.prog)))

    def error(self, message):
        super().error(no_command(message if message.isprintable() else repr(message)))


def show_crash(kind, error, trace):
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log, as in
    display_value. A message can quote a path, and a path can hold a line break. When this fails, Python would print both
    errors as they are, so one line without a word of theirs says that there was one. run_guards.sh knows it by its start."""
    try:
        # Escape frame names after source lookup, before formatting adds its own line breaks.
        report = traceback.TracebackException(kind, error, trace, compact=True)
        pending = [report]
        while pending:
            part = pending.pop()
            for frame in part.stack:
                frame.filename = in_line(frame.filename)
            pending.extend(part.exceptions or ())
            pending.extend(e for e in (part.__cause__, part.__context__) if e is not None)
        text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", "".join(report.format()))
        sys.stderr.write(re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text))
    except BaseException:
        try:
            name = kind.__name__
            name = ": " + name if name.isascii() and name.isidentifier() else ""
            sys.stderr.write("Traceback (most recent call last) could not be shown%s\n" % name)
        except BaseException:
            pass                                              # there is no stderr to write to


def verify_anchors():
    """--verify-anchors: does every mutation's needle still bind EXACTLY ONCE in its file?
    And is every check that a mutation names in `expect` still written in the guard's script? A renamed
    check is found here without a full run; names_written_in() says what this cannot see.

    a peer agent's finding (2026-08-05), and it applies here because we anchor on literals too:
    **a STALE NEEDLE DOES NOT FAIL — it silently stops proving the guard has teeth, and the guard stays
    green either way.** Their prover had a needle pinned to a changelog line carrying a version number;
    the line moved at a release and the mutation had been binding zero times ever since. No symptom.
    Cheap enough to run on every edit, unlike the full prove-teeth pass. (I proposed exactly this split
    to them weeks ago, they built it, it caught a real one — and I never built it here until now.)

    Exit: 0 all anchors bind once and all named checks are written · 1 one or more stale/ambiguous, or a
    named check that is not there · 2 a file could not be read.
    """
    import collections
    bad, unreadable = [], []
    cache = {}
    for m in MUTATIONS:
        f = m["file"]
        if f not in cache:
            try:
                cache[f] = open(os.path.join(REPO, f), encoding="utf-8").read()
            except (OSError, ValueError) as e:             # ValueError: the file is not UTF-8
                cache[f] = None; unreadable.append((f, str(e)))
        src = cache[f]
        if src is None:
            continue
        n = src.count(m["old"])
        if n != 1:
            bad.append((m["id"], f, n))
    missing, scripts = [], {}
    for m in MUTATIONS:
        if not expected(m):
            continue
        f = NAMES_IN.get(m["guard"], GUARDS[m["guard"]][0])
        if f not in scripts:
            try:
                with open(os.path.join(REPO, f), encoding="utf-8") as fh:
                    scripts[f] = names_written_in(fh.read())
            except (OSError, SyntaxError, ValueError) as e:    # not UTF-8, or a NUL byte
                scripts[f] = None; unreadable.append((f, str(e)))
        if m["guard"] not in FAILED_CHECK:
            missing.append((m["id"], f"guard {m['guard']} has no form in failed_checks(), so no name can match"))
        elif scripts[f]:
            missing += [(m["id"], f"named check is not written in {f}: {name}")
                        for name in expected(m) if not scripts[f](name)]
    print(f"verify-anchors — {len(MUTATIONS)} mutation(s) across {len(cache)} file(s)")
    for mid, f, n in bad:
        print(f"  ⛔ {mid:6} needle binds {n}x (need exactly 1) in {f}")
    for mid, why in missing:
        print(f"  ⛔ {mid:6} {why}")
    for f, e in unreadable:
        print(no_command(f"  ? {f}: UNREADABLE — {e}"))
    if unreadable:
        print("2 UNMEASURED — a file could not be read, so some anchors were never checked")
        return 2
    if bad:
        print(f"STALE: {len(bad)} anchor(s) no longer bind once. Those mutations prove NOTHING.")
    if missing:
        print(f"STALE: {len(missing)} named check(s) not found. No run can credit those names.")
    if bad or missing:
        return 1
    print("  all anchors bind exactly once")
    print(f"  all {sum(len(expected(m)) for m in MUTATIONS)} named check(s) are written in their guard's script")
    return 0


def M(mid, guard, path, desc, claims, old, new, expect=()):
    return {"id": mid, "guard": guard, "file": path, "desc": desc, "claims": claims,
            "old": old, "new": new, "expect": expect}


# ────────────────────────────────────────────────────────────────────────────────────────────
# THE MUTATIONS — each reintroduces the bug a specific guard check claims to make impossible.
# `claims` names the guard property under test, so a SURVIVED line reads as a finding.
# `expect` names the check, or the checks, that must catch the bug, exactly as the guard prints them. It
# follows from `claims`, not from whatever happened to fail; where `claims` points at no check, leave it out.
# ────────────────────────────────────────────────────────────────────────────────────────────
FG = "guard/fetch_gate.py"
HS = "guard/honesty_stop_gate.py"
RC = "vision_measure/replay_cascade.py"
VI = "vision_ingest.py"
VM = "vision_motion.py"
VS = "vision_semantic.py"

MUTATIONS = [
    # ── cascade replay: verdict() ───────────────────────────────────────────────────────────
    # ── the two harness-backed guards ────────────────────────────────────────────────────────
    M("FG1", "fetch_gate", FG, "a scan error stops counting as a reason to withhold the payload",
      "verdict_blocks() withholds a payload whenever the verdict is poisoned OR the scan itself failed",
      'str.__str__(verdict) in ("CLEAN", "DATA_QUALITY")',
      '(str.__str__(verdict) in ("CLEAN", "DATA_QUALITY")'
      ' or str.__str__(verdict).startswith("scan-error"))',
      expect="test_stored_value_b_verdict_blocks_releases_only_a_stored_clean_or_data_quality"),
    M("FG4", "fetch_gate", FG, "a supported response's type is formatted best-effort, so a detector metaclass's hook runs",
      "no method of a detector object's type runs on the supported path of _interpret",
      '    return text\n',
      '    try:\n        repr(type(result))\n    except Exception:\n        pass\n    return text\n',
      expect="test_stored_value_g_no_hook_of_the_response_its_keys_or_its_verdict_is_called_even_if_caught"),
    M("FG3", "fetch_gate", FG, "a rejection diagnostic names the response's type, so a detector metaclass's hook runs",
      "no method of a detector object's type runs on a rejection branch of _interpret",
      '        raise InvalidVerdict("the response is not a dict")\n',
      '        raise InvalidVerdict("the response is not a dict (%s)" % type(result).__name__)\n',
      expect="test_stored_value_h_no_hook_runs_on_any_rejection_branch_even_if_caught"),
    M("FG2", "fetch_gate", FG, "a rejection diagnostic lists the response's keys, so a detector key's __repr__ runs",
      "no method of the response, its keys or its values runs on a rejection branch of _interpret (C8i)",
      '        raise InvalidVerdict("unsupported verdict %r" % text)\n',
      '        raise InvalidVerdict("unsupported verdict %r (keys=%r)" % (text, list(dict.keys(result))))\n',
      expect="test_stored_value_i_no_hook_of_any_object_a_rejection_branch_can_reach_runs"),
    M("HS1", "honesty_stop_gate", HS, "unbacked claims are collected but never reported, so the turn passes",
      "scan_turn returns the unbacked claims it found, so the gate can block on them",
      "    return bad\n\n\ndef block_message",
      "    return []\n\n\ndef block_message",
      expect="unbacked running claim"),
    M("CR1", "cascade", RC, "gate boundary >= becomes >: score_p == gate now skips the auditor",
      "'score_p == gate is ABOVE the gate (>=, not >)'",
      "    if gate > 0 and isinstance(sp, (int, float)) and kp is not None and sp < gate:",
      "    if gate > 0 and isinstance(sp, (int, float)) and kp is not None and sp <= gate:",
      expect="score_p == gate is ABOVE the gate (>=, not >)"),
    M("CR2", "cascade", RC, "gated branch returns the RECONCILED verdict — the cascade changes nothing",
      "'below gate uses the describer's verdict'",
      "        return bool(kp), sp, False",
      "        return bool(rec.get(\"keep\")), rec.get(\"companion_score\", 0) or 0, False",
      expect="below gate uses the describer's verdict"),
    M("CR3", "cascade", RC, "missing audit fields default to (0, False) instead of failing safe",
      "'missing score_p / missing audit key falls back to reconciled (fail-safe)'",
      "\n    sp, kp = a.get(\"score_p\"), a.get(\"keep_p\")\n",
      "\n    sp, kp = a.get(\"score_p\", 0), a.get(\"keep_p\", False)\n",
      expect=("missing score_p falls back to reconciled (fail-safe)",
              "missing audit key entirely falls back to reconciled")),
    M("CR4", "cascade", RC, "keep_p None no longer forces the reconciled fallback",
      "'keep_p None falls back to reconciled'",
      "    if gate > 0 and isinstance(sp, (int, float)) and kp is not None and sp < gate:",
      "    if gate > 0 and isinstance(sp, (int, float)) and sp < gate:",
      expect="keep_p None falls back to reconciled"),
    M("CR5", "cascade", RC, "auditor_ran flag inverted — call-savings bookkeeping lies",
      "'auditor calls skipped is non-decreasing in gate' (monotonicity)",
      "        return bool(kp), sp, False\n"
      "    return bool(rec.get(\"keep\")), rec.get(\"companion_score\", 0) or 0, True",
      "        return bool(kp), sp, True\n"
      "    return bool(rec.get(\"keep\")), rec.get(\"companion_score\", 0) or 0, False",
      expect="auditor calls skipped is non-decreasing in gate"),
    # ── cascade replay: select() ────────────────────────────────────────────────────────────
    M("CR6", "cascade", RC, "candidate qualification >= COMPANION_MIN becomes >",
      "'gate 0 keeps all four' (a score-7 frame qualifies)",
      "        if (keep and score >= vi.COMPANION_MIN",
      "        if (keep and score > vi.COMPANION_MIN",
      expect="gate 0 keeps all four"),
    M("CR7", "cascade", RC, "qualification reads the RECONCILED keep, not the gated verdict",
      "'skipped veto adds the frame back above its score_p'",
      "        if (keep and score >= vi.COMPANION_MIN",
      "        if (r.get(\"keep\") and score >= vi.COMPANION_MIN",
      expect="skipped veto adds the frame back above its score_p"),
    M("CR8", "cascade", RC, "publication slice off-by-one: [:cap] -> [:cap+1]",
      "no named check is known to catch this: 'published never exceeds the cap' passes on it, because no "
      "fixture has Q > cap. The live-corpus block may see it, in checks whose names carry corpus counts",
      "    sel = ordered[:cap]                      # exactly what gc() publishes",
      "    sel = ordered[:cap + 1]                  # exactly what gc() publishes"),
    # CR9/CR10 targeted replay_cascade's own ORDERING COPY until 2026-08-02. That copy is gone — the
    # replay now imports vision_ingest._order_companions — so these re-anchor onto the single
    # implementation. Mutating it must be caught by BOTH the spread guard and the cascade corpus pin.
    M("CR9", "cascade", VI, "score tiers ordered ASCENDING — worst candidates publish first",
      "candidate ordering; fixtures never have cap < Q, so only the corpus block can see it",
      "    for score in sorted(by_score, reverse=True):",
      "    for score in sorted(by_score):"),
    M("CR10", "cascade", VI, "temporal-spread tie-break dropped (earliest-first) in the shared ordering",
      "within-tier temporal spread; observable only when cap < Q (corpus block)",
      "            nxt = max(tier, key=lambda r: min(abs(r[\"ts\"] - p[\"ts\"]) for p in picked))",
      "            nxt = tier[0]"),
    # ── companion cap: vision_ingest._companion_cap ─────────────────────────────────────────
    M("CC1", "cap", VI, "overage tier loosened: score >= 9 counts as a must-see 10",
      "'a wall of 9s does not trigger the overage'",
      "    must_see = [r for r in cands if r.get(\"companion_score\", 0) >= 10]",
      "    must_see = [r for r in cands if r.get(\"companion_score\", 0) >= 9]",
      expect="a wall of 9s does not trigger the overage"),
    M("CC2", "cap", VI, "hard ceiling removed from the cap formula — overage can exceed COMPANION_MAX",
      "'the hard ceiling holds for every Q, even where the overage would exceed it'",
      "    cap = min(COMPANION_MAX, max(target, min(len(must_see), target + 3)))",
      "    cap = max(target, min(len(must_see), target + 3))",
      expect="the hard ceiling holds for every Q, even where the overage would exceed it"),
    M("CC3", "cap", VI, "overage widened: target+3 -> target+4",
      "the overage AMOUNT (a cap can now run one frame hotter)",
      "    cap = min(COMPANION_MAX, max(target, min(len(must_see), target + 3)))",
      "    cap = min(COMPANION_MAX, max(target, min(len(must_see), target + 4)))",
      expect="the overage never runs wider than target+3"),
    M("CC4", "cap", VI, "content term halved: 2 + sqrt(Q)/2",
      "'matches the offline replay over the five real videos'",
      "    target = max(dur_floor, min(COMPANION_MAX, 2 + int(math.sqrt(Q))))",
      "    target = max(dur_floor, min(COMPANION_MAX, 2 + int(math.sqrt(Q) / 2)))",
      expect=("boris-cherny: Q=28 dur=16m -> cap 7",
              "lm-studio: Q=47 dur=16m -> cap 8",
              "5-biggest-lies: Q=5 dur=16m -> cap 4",
              "higgsfield: Q=59 dur=16m -> cap 9",
              "ollm-vs-llamacpp: Q=62 dur=12m -> cap 9")),
    M("CC5", "cap", VI, "duration floor dropped — a long sparse video loses its minimum",
      "'the new cap is NEVER lower than the old one' + 'duration floor still lifts'",
      "    target = max(dur_floor, min(COMPANION_MAX, 2 + int(math.sqrt(Q))))",
      "    target = min(COMPANION_MAX, 2 + int(math.sqrt(Q)))",
      expect=("no (Q, tens, duration) makes the new cap smaller", "duration floor still lifts a long, sparse video")),
    M("CC6", "cap", VI, "Q wraps at 64 (stand-in for any non-monotone Q accounting bug)",
      "'cap never decreases as Q grows'",
      "    Q = len(cands)",
      "    Q = len(cands) % 64",
      expect="cap never decreases as Q grows"),
    M("CC7", "cap", VI, "target misreported as cap in the return tuple",
      "'a wall of 10s DOES push strictly past target' — cap and target must not be the same number there",
      "    return cap, target, Q, dur_floor",
      "    return cap, cap, Q, dur_floor",
      expect="a wall of 10s DOES push strictly past target"),
    # ── motion gate: vision_motion ──────────────────────────────────────────────────────────
    M("MG1", "motion", VM, "min-shift boundary < becomes <=: an exactly-2px pan is no longer motion",
      "'FIRES on translation' — is the smallest real pan in the fixtures?",
      "    if abs(dx) + abs(dy) < MIN_SHIFT:",
      "    if abs(dx) + abs(dy) <= MIN_SHIFT:"),
    M("MG2", "motion", VM, "absolute-residual aliasing bound disabled",
      "'periodic content flipped -> STATIC' (the bug this guard itself found on 2026-08-01)",
      "    if resid > MAX_RESID_ABS:",
      "    if resid > float(\"inf\"):",
      expect="periodic content flipped -> STATIC (aliasing must not read as a pan)"),
    M("MG3", "motion", VM, "MAX_RESID_ABS default loosened 8.0 -> 80.0",
      "'periodic content flipped -> STATIC' — a default above the fixture's resid (14.83) is caught. The "
      "value 8.0 itself is not pinned: 10.0 and 14.0 pass",
      "os.environ.get(\"VI_MOTION_RESID_ABS\", \"8.0\")",
      "os.environ.get(\"VI_MOTION_RESID_ABS\", \"80.0\")",
      expect="periodic content flipped -> STATIC (aliasing must not read as a pan)"),
    M("MG4", "motion", VM, "noise floor inverted: below MIN_RAW now reads as MOTION",
      "'identical frames -> STATIC' / 'tiny codec noise -> STATIC'",
      "    if raw < MIN_RAW:\n        return False                                # nothing meaningfully changed",
      "    if raw < MIN_RAW:\n        return True",
      expect=("identical frames -> STATIC", "tiny codec noise -> STATIC")),
    M("MG5", "motion", VM, "residual-ratio test inverted: pans read STATIC, in-place changes read MOTION",
      "'FIRES on translation' (every true-positive check)",
      "    return (resid / raw) <= RESID_MAX               # translation accounts for the change",
      "    return (resid / raw) >= RESID_MAX",
      expect=("pan dx=+3 dy=+0 -> MOTION", "pan dx=+6 dy=+0 -> MOTION", "pan dx=+0 dy=+3 -> MOTION",
              "pan dx=-5 dy=+2 -> MOTION", "pan dx=+12 dy=-4 -> MOTION", "pan dx=+2 dy=+2 -> MOTION")),
    M("MG6", "motion", VM, "RESID_MAX default loosened 0.45 -> 0.9",
      "do the fail-open fixtures (zoom/rotation/new-content) sit between 0.45 and 0.9?",
      "os.environ.get(\"VI_MOTION_RESID\", \"0.45\")",
      "os.environ.get(\"VI_MOTION_RESID\", \"0.9\")"),
    M("MG7", "motion", VM, "run-collapse keeps the FIRST frame of a run, not the settle frame",
      "'a motion run collapses to its LAST frame'",
      "            keep.add(run[-1])                       # settle frame of the run that just ended",
      "            keep.add(run[0])",
      expect="a motion run collapses to its LAST frame"),
    M("MG8", "motion", VM, "a run ending at the sequence TAIL keeps its first frame, not the settle frame",
      "tail-run settle semantics — the fixture's tail run is 1 frame long",
      "        keep.add(run[-1])                           # a run ending at the sequence tail still settles",
      "        keep.add(run[0])"),
    M("MG9", "motion", VM, "unreadable-frame special case dropped from classify_sequence",
      "'unreadable frame -> STATIC, never dropped'",
      "        if prev is None or g is None:",
      "        if prev is None:",
      expect="unreadable frame -> STATIC, never dropped"),
    M("MG10", "motion", VM, "first-frame special case dropped from classify_sequence",
      "'first frame is never MOTION (no predecessor)'",
      "        if prev is None or g is None:",
      "        if g is None:",
      expect="first frame is never MOTION (no predecessor)"),
    # ── semantic selector: vision_semantic ──────────────────────────────────────────────────
    M("SS1", "semantic", VS, "facility-location gain replaced by raw popularity (no diminishing returns)",
      "'the unique frame is selected' — novelty via coverage",
      "    return np.maximum(S, cur[:, None]).sum(axis=0) - cur.sum()",
      "    return S.sum(axis=0)",
      expect="the unique frame is selected"),
    M("SS2", "semantic", VS, "bin reservation takes the bin's FIRST member instead of the argmax",
      "'bins RESERVE, they do not CHOOSE' — merit choice inside a bin",
      "        pick = int(members[int(np.argmax(g[members]))])",
      "        pick = int(members[0])",
      expect="finds the distinctive frame in nearly every bin"),
    M("SS3", "semantic", VS, "pass-2 pick takes the first eligible index instead of the argmax",
      "global representativeness spending — which check exercises pass 2 at all?",
      "        pick = int(np.argmax(g))",
      "        pick = int(np.flatnonzero(np.isfinite(g))[0])"),
    M("SS4", "semantic", VS, "bin-reservation pass skipped entirely",
      "'every populated bin gets a slot' (temporal coverage as a contract)",
      "    for b in range(n_bins):\n        if len(sel) >= budget:",
      "    for b in range(0):\n        if len(sel) >= budget:",
      expect="all 6 bins covered"),
    M("SS5", "semantic", VS, "n_bins-must-fit-budget clamp removed",
      "with SEM_BINS=12 > budget, late bins are never reserved (documented invariant)",
      "    n_bins = max(1, min(n_bins, budget))   # can never exceed the budget; reservations must fit",
      "    n_bins = max(1, n_bins)",
      expect="more bins than budget: the slots still span the whole timeline"),
    M("SS6", "semantic", VS, "OCR novelty inverted into familiarity (rewards already-seen text)",
      "'with OCR weight, the text-bearing frame is selected'",
      "        vals[i] = len(tk - seen) / len(tk)",
      "        vals[i] = len(tk & seen) / len(tk)",
      expect="with OCR weight, the text-bearing frame is selected"),
    M("SS7", "semantic", VS, "textless-frame protection removed — no-text frames get OCR-blended to near zero",
      "'a textless diagram still wins on coverage at high OCR weight'",
      "        out = np.where(has, blended, out)             # textless frames keep their coverage score untouched",
      "        out = blended"),
    M("SS8", "semantic", VS, "tie-break flipped to LAST maximal index in bin reservation",
      "'exact ties resolve by first index (stable)'",
      "        pick = int(members[int(np.argmax(g[members]))])",
      "        pick = int(members[len(members) - 1 - int(np.argmax(g[members][::-1]))])",
      expect="exact ties resolve by first index (stable)"),
    M("SS9", "semantic", VS, "select_union drops the OCR arm — the SHIPPING configuration halves",
      "select_union is the shipping entry point; which check covers it?",
      "    idx = sorted(set(a) | set(b), key=lambda i: timestamps[i])",
      "    idx = sorted(set(a), key=lambda i: timestamps[i])"),
    M("SS10", "semantic", VS, "budget >= n early return yields EMPTY instead of everything",
      "'budget larger than n returns everything'",
      "        return list(range(n)), {i: \"all\" for i in range(n)}",
      "        return [], {}",
      expect="budget larger than n returns everything"),
    # ── companion spread: vision_ingest.gc ordering ─────────────────────────────────────────
    M("SP1", "spread", VI, "gc() ordering reverted to the naive (score, -ts) earliest-wins key — "
      "the EXACT historical bug this guard exists for",
      "'selection is not confined to the first half' — but does the guard import the real code?",
      "    by_score = {}\n"
      "    for r in cands:\n"
      "        by_score.setdefault(r.get(\"companion_score\", 0), []).append(r)\n"
      "    ordered = []\n"
      "    for score in sorted(by_score, reverse=True):\n"
      "        tier = sorted(by_score[score], key=lambda r: r[\"ts\"])\n"
      "        if len(tier) <= 2:\n"
      "            ordered.extend(tier); continue\n"
      "        picked = [tier.pop(0)]                      # anchor on the tier's earliest\n"
      "        while tier:\n"
      "            nxt = max(tier, key=lambda r: min(abs(r[\"ts\"] - p[\"ts\"]) for p in picked))\n"
      "            tier.remove(nxt); picked.append(nxt)\n"
      "        ordered.extend(picked)\n"
      "    return ordered",
      "    return sorted(cands, key=lambda r: (r.get(\"companion_score\", 0), -r[\"ts\"]), reverse=True)",
      expect="selection is not confined to the first half"),
    M("SP2", "spread", VI, "gc() spread tie-break degraded to earliest-first within a tier",
      "within-tier temporal spread in the code that actually deletes frames",
      "            nxt = max(tier, key=lambda r: min(abs(r[\"ts\"] - p[\"ts\"]) for p in picked))",
      "            nxt = tier[0]",
      expect="selection spans a majority of the runtime"),
    # ── perceptual prefilter: vision_ingest ─────────────────────────────────────────────────
    M("PF1", "prefilter", VI, "hamming distance computed over OR instead of XOR — identity distance nonzero",
      "'identity: distance(f, f) == 0'",
      "    return bin(a ^ b).count(\"1\")",
      "    return bin(a | b).count(\"1\")",
      expect="identity: distance(f, f) == 0"),
    M("PF2", "prefilter", VI, "anchor drifts: compare against the PREVIOUS frame, not the last KEPT frame",
      "the docstring's anti-drift property ('a slow drift still eventually registers')",
      "            dropped += 1\n            continue",
      "            dropped += 1; last_h = h\n            continue",
      expect="a slow drift eventually REGISTERS (anchor is the last KEPT frame, not the previous)"),
    M("PF3", "prefilter", VI, "drop threshold boundary <= becomes <: distance exactly PHASH_DIST now survives",
      "'distance EXACTLY at the threshold is DROPPED' — two frames of the drift fixture, with their measured "
      "distance as the threshold, whatever the default is",
      "        if last_h is not None and _hamming(h, last_h) <= dist:",
      "        if last_h is not None and _hamming(h, last_h) < dist:",
      expect="distance EXACTLY at the threshold is DROPPED (<= is inclusive)"),
    M("PF4", "prefilter", VI, "unreadable frame silently DROPPED instead of kept",
      "'unreadable frame is KEPT, not silently dropped'",
      "            kept.append(fr); last_h = None            # cannot compare -> keep, and reset the anchor",
      "            dropped += 1",
      expect="unreadable frame is KEPT, not silently dropped"),
    M("PF5", "prefilter", VI, "filter always matches — drops every comparable frame",
      "'NOT OVERBROAD: distinct frames all survive'",
      "        if last_h is not None and _hamming(h, last_h) <= dist:",
      "        if last_h is not None and _hamming(h, last_h) >= 0:",
      expect="NOT OVERBROAD: distinct frames all survive"),
    M("PF6", "prefilter", VI, "filter never matches — completely inert",
      "'TEETH: 8 identical frames collapse to 1'",
      "        if last_h is not None and _hamming(h, last_h) <= dist:",
      "        if last_h is not None and _hamming(h, last_h) < 0:",
      expect="TEETH: 8 identical frames collapse to 1"),
    M("PF7", "prefilter", VI, "PHASH_DIST default loosened 6 -> 30",
      "'a slow drift eventually REGISTERS' — the drift fixture moves 17 bits in all, so a default of 17 or "
      "more is caught whatever images the corpus holds. The value 6 itself is not pinned",
      "os.environ.get(\"VI_PHASH_DIST\", \"6\")",
      "os.environ.get(\"VI_PHASH_DIST\", \"30\")",
      expect="a slow drift eventually REGISTERS (anchor is the last KEPT frame, not the previous)"),
    # ── artifact transaction: mode preservation ─────────────────────────────────────────────
    M("TX1", "txn_mode", "guard/artifact_txn.py",
      "mode-preservation chmod dropped — a rewritten target returns with the mode of a new file: 0755 and 0700 "
      "lose the execute bit, 0640 and 0600 open to others",
      "'a rewrite preserves the target's permission bits' (0755, 0700, 0640 and 0600; under the usual umask a new "
      "file has 0644, so the 0644 check cannot see this). `expect` names the two that fail under any umask",
      "                    os.chmod(tmp_path, stat.S_IMODE(os.stat(path).st_mode))\n",
      "",
      expect=("test_0755_target_keeps_its_mode", "test_0700_target_keeps_its_mode")),
    # ── scrub arm: private material in public-bound bytes ───────────────────────────────────
    M("SA1", "scrub", "guard/scrub_arm.py",
      "maintainer profile with an ABSENT overlay returns a PASS instead of CANNOT_CHECK",
      "'an absent overlay is CANNOT_CHECK (2), never a pass' — else every fresh clone reads green",
      "            print(\"reads clean — the silent-clear problem inside its own fix. exit 2.\")\n"
      "            return 2",
      "            print(\"reads clean — the silent-clear problem inside its own fix. exit 2.\")\n"
      "            return 0",
      expect="test_maintainer_without_overlay_is_cannot_check_never_a_pass"),
    M("SA2", "scrub", "guard/scrub_arm.py",
      "private-address baseline branch disabled — a planted address is no longer caught",
      "'every baseline rule flags its plant' — the private-material class, address rule",
      "r\"\\b(?:10\\.\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}\"",
      "r\"\\b(?:10X\\.\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}\"",
      expect=("test_selftest_green_on_the_committed_plant", "test_baseline_flags_private_address")),
    M("SA3", "scrub", "guard/scrub_arm.py",
      "unix home-path branch disabled — a planted home directory is no longer caught",
      "'every baseline rule flags its plant' — the private-material class, home-path rule",
      "r\"(?:/home/|/Users/|C:\\\\Users\\\\)\"",
      "r\"(?:/homeX/|/Users/|C:\\\\Users\\\\)\"",
      expect=("test_selftest_green_on_the_committed_plant", "test_baseline_flags_unix_home_path")),
    M("SA5", "scrub", "guard/scrub_arm.py",
      "tilde home-path branch disabled — the shorthand for an account home is no longer caught",
      "'every baseline rule flags its plant' — the private-material class, tilde home-path rule",
      "r\"(?<![\\w.~-])~\"",
      "r\"(?<![\\w.~-])~X\"",
      expect=("test_selftest_green_on_the_committed_plant", "test_baseline_flags_the_tilde_account_form")),
    M("SA4", "scrub", "guard/scrub_arm.py",
      "quoted-speech person-attribution subjects disabled — a quoted person ships silently",
      "'every baseline rule flags its plant' — the quoted-speech class",
      "(?:the owner|he|she)",
      "(?:the ownerX|heX|sheX)",
      expect=("test_selftest_green_on_the_committed_plant", "test_baseline_flags_quoted_person")),
    # -- batch-3 arms: each gate above must be reachable --------------------------------------
    M("PB1", "pid_bind", "guard/verify_running_build_pid.py",
      "content-hash comparison disabled - a matching path alone certifies the deploy",
      "'a path is identity, not bytes' (right path, wrong bytes must go red)",
      "    if resolved_sha != expected_sha256:",
      "    if resolved_sha != expected_sha256 and expected_sha256 is None:",
      expect="test_stable_path_wrong_expected_hash_is_not_bound"),
    M("PA1", "population", "guard/population_arm.py",
      "breadth ceiling inflated 9x - an always-firing candidate passes its own review",
      "'over-broad candidate FAILS the review' (the social off-switch direction)",
      "    if share > max_share:",
      "    if share > max_share * 9:",
      expect="test_over_broad_candidate_fails_review"),
    M("PA2", "population", "guard/population_arm.py",
      "every nonzero exit counted as a flag again - a crash on the labelled positive reads "
      "as a detection",
      "'one exit code is the flag; a crash, a usage error or a timeout measures nothing'",
      '    return ("flagged" if p.returncode == FLAG_EXIT else "error"), p.returncode, p.stderr',
      '    return "flagged", p.returncode, p.stderr',
      expect=("test_a_checker_that_crashes_on_the_positive_does_not_pass", "test_a_usage_error_is_not_a_flag")),
    M("OW1", "one_writer", "guard/one_writer_gate.py",
      "foreign-file detection blinded - another job's dirty tree proceeds",
      "'a foreign dirty file refuses the transaction and is named'",
      '    foreign = [f for f in dirty if f.replace(os.sep, "/") not in claimed_set]',
      "    foreign = []  # every dirty file treated as this job's own",
      expect="test_foreign_dirty_file_refuses"),
    M("OW2", "one_writer", "guard/one_writer_gate.py",
      "O_EXCL dropped - the create is no longer exclusive and every contender acquires",
      "'exactly one of several contenders may acquire the lock'",
      "    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY",
      "    flags = os.O_CREAT | os.O_WRONLY",
      expect="test_two_contenders_race_and_exactly_one_acquires"),
    M("OW3", "one_writer", "guard/one_writer_gate.py",
      "blind ' -> ' split restored - the refusal fabricates a path out of a filename",
      "'the refusal names only paths that are actually there'",
      "        xy, path = f[:2], f[3:]",
      '        xy, path = f[:2], f[3:]\n        path = path.split(" -> ", 1)[-1].strip(\'"\')',
      expect="test_refusal_names_only_real_paths"),
    M("RR1", "reader", "guard/reader_record.py",
      "permission failure collapses into looks-empty - cannot-read reported as a valid observation",
      "'permission is not empty' (the distinguishable-safe-default rule)",
      'except PermissionError as exc:\n        return {"status": "permission", "value": None, "detail": str(exc)}\n    except UnicodeDecodeError',
      'except PermissionError as exc:\n        return {"status": "empty", "value": None, "detail": str(exc)}\n    except UnicodeDecodeError',
      expect="test_permission_is_not_empty"),
    M("RR2", "reader", "guard/reader_record.py",
      "decode failure no longer caught - the reader documented as never raising raises",
      "'undecodable bytes are reported, not raised' (UnicodeDecodeError is not an OSError)",
      "    except UnicodeDecodeError as exc:",
      "    except ZeroDivisionError as exc:",
      expect="test_undecodable_bytes_do_not_raise"),
    M("RR3", "reader", "guard/reader_record.py",
      "a directory collapses into permission - the reader is sent to check file modes when "
      "the fault is a wrong path",
      "'not-a-file is its own status' (the distinguishable-safe-default rule)",
      'except IsADirectoryError as exc:\n        return {"status": "not-a-file", "value": None, "detail": str(exc)}',
      'except IsADirectoryError as exc:\n        return {"status": "permission", "value": None, "detail": str(exc)}',
      expect="test_a_directory_is_not_a_permission_problem"),
    M("RG1", "reconcile", "guard/reconcile_gate.py",
      "unanimity substitutes for verification - enough agreeing legs waives the premise check",
      "'all-agree ACT on an unverified shared premise is refused' (correlated error)",
      '            ok_premise = p.get("verified") is True and bool(str(p.get("verifier") or "").strip())',
      '            ok_premise = len(c.get("legs", [])) >= 2',
      expect="test_unanimous_act_on_unverified_shared_premise_is_refused"),
    M("RG2", "reconcile", "guard/reconcile_gate.py",
      "required-verdict-field check waived - an ACT missing conclusion_verdict entirely ships",
      "'an ACT records BOTH verdicts, so accidentally right is distinguishable from diagnosed'",
      '        for field in VERDICT_FIELDS:\n            if field not in c:',
      '        for field in VERDICT_FIELDS:\n            if False:',
      expect="test_act_missing_the_conclusion_verdict_field_is_unjudgeable"),
    M("RG3", "reconcile", "guard/reconcile_gate.py",
      "stringly booleans coerced - a quoted \"false\" reads as TRUE and the premise passes",
      "'a JSON boolean field must be a JSON boolean, never a truthy string'",
      "    if not isinstance(value, bool):",
      "    if False:",
      expect="test_a_stringly_boolean_is_rejected_not_coerced"),
    M("BS1", "brief", "guard/brief_scan.py",
      "one leak pattern neutered - its planted leak ships silently",
      "'every pattern fires on its plant' (a rule that cannot fire guards nothing)",
      '    ("confirm-our", r"\\bconfirm (?:that|our|this finding|the finding)\\b"),',
      '    ("confirm-our", r"\\bconfirmX (?:that|our|this finding|the finding)\\b"),',
      expect="test_every_pattern_fires_on_its_plant"),
    M("BS2", "brief", "guard/brief_scan.py",
      "negation suppression disabled - a prohibition of a leak is flagged as the leak, and "
      "the scanner fires on the wording that forbids leaking",
      "'a prohibition is not a leak' (the over-breadth direction)",
      "            if _negated(line, m.start()):",
      "            if False:",
      expect="test_control_actual_prohibitions_stay_quiet"),
    M("BS3", "brief", "guard/brief_scan.py",
      "expected-answer pattern narrowed back - 'the EXPECTED answer is' passes clean again",
      "'every planted leak spelling is flagged' (the under-breadth direction)",
      '    ("expected-answer", r"\\bthe (?:expected |likely |correct |real )?answer (?:is|was|should be|will be)\\b"),',
      '    ("expected-answer", r"\\bthe answer (?:is|should be)\\b"),',
      expect="test_every_planted_line_is_flagged"),
    M("CG1", "curation", "guard/curation_gate.py",
      "independent-reviewer floor lowered to one - single-model approval accepted",
      "'one-model approval is rejected' (the panel requirement)",
      "        if len(independent) < 2:",
      "        if len(independent) < 1:",
      expect="test_one_model_approval_is_rejected"),
    M("CG2", "curation", "guard/curation_gate.py",
      "reviewer identities no longer deduplicated - one model echoing itself is a panel",
      "'the independence floor counts DISTINCT reviewer identities'",
      '        independent = sorted({v["reviewer"].strip() for v in votes\n'
      '                              if v.get("independent") is True})',
      '        independent = [v["reviewer"] for v in votes if v.get("independent") is True]',
      expect="test_one_model_echoing_itself_is_not_a_panel"),
    M("CG3", "curation", "guard/curation_gate.py",
      "stringly booleans coerced - a quoted \"false\" reads as TRUE and the vote counts",
      "'a JSON boolean field must be a JSON boolean, never a truthy string'",
      "    if not isinstance(value, bool):",
      "    if False:",
      expect="test_stringly_booleans_are_rejected_not_coerced"),
    M("OL1", "org_lint", "guard/org_lint.py",
      "README-mention requirement waived - any root file reads as an entry point",
      "'a root script the README never mentions is a stray'",
      "        named = _mentions(name, readme_text)",
      "        named = True",
      expect="test_unnamed_root_script_is_a_stray"),
    M("OL2", "org_lint", "guard/org_lint.py",
      "whole-token match reverted to the raw substring test - a suffix-named stray rides "
      "on a longer name the README does mention",
      "'a stray whose name is a suffix of a README-named script is still a stray'",
      '    token = re.compile(r"(?<![\\w.\\-])%s(?![\\w.\\-])" % re.escape(name))',
      "    token = re.compile(re.escape(name))",
      expect="test_a_suffix_named_stray_is_not_licensed_by_a_longer_name"),
    M("OL3", "org_lint", "guard/org_lint.py",
      "prohibition context ignored - the README inverts into an allow-list and 'never "
      "commit X' licenses X",
      "'a README prohibition is not a licence'",
      "        if PROHIBITION.search(line):",
      "        if False and PROHIBITION.search(line):",
      expect="test_a_prohibition_in_the_readme_is_not_a_licence"),
    M("RK1", "roster", "templates/roster-check.sh.template",
      "missing-tag flag never set - a model absent from the roster reads as served",
      "'a routed model absent from the roster fails the arm and is named'",
      "    missing=1",
      "    missing=0",
      expect="test_missing_routed_model_goes_red_and_is_named"),
    M("RK2", "roster", "templates/roster-check.sh.template",
      "committed-list equality waived - a hand-kept list that drifted from the routing "
      "document is accepted, which is the shape that let an absent model read as served",
      "'a committed tag list must EQUAL the set derived from the table'",
      '  if [ "$committed" != "$derived" ]; then',
      '  if false; then',
      expect="test_a_committed_list_that_drifted_from_the_table_refuses_to_compare"),
    M("LF1", "leg_failure", "guard/leg_failure_class.py",
      "minimum artifact >= becomes >: an artifact of exactly the minimum is called short",
      "'6000 bytes are a good artifact' (the bound is inside OK)",
      "    if artifact_bytes >= min_artifact_bytes:",
      "    if artifact_bytes > min_artifact_bytes:",
      expect="test_control_the_minimum_artifact_is_6000_bytes_and_belongs_to_ok"),
    M("LF2", "leg_failure", "guard/leg_failure_class.py",
      "quota-cap window < becomes <=: a silent failure at exactly 60 s fails the leg over",
      "'at 60.0 s the silent failure is no longer the quota-cap signature'",
      "stderr_bytes == 0 and elapsed_s < 60.0):",
      "stderr_bytes == 0 and elapsed_s <= 60.0):",
      expect="test_control_the_quota_cap_window_ends_before_60_seconds"),
    M("LF3", "leg_failure", "guard/leg_failure_class.py",
      "timeout margin >= becomes >: a leg that ran exactly 95% of its window is retried",
      "'1425 of 1500 s is a timeout' (the bound is inside TERMINAL)",
      "    if elapsed_s >= timeout_s * 0.95:",
      "    if elapsed_s > timeout_s * 0.95:",
      expect="test_control_a_timeout_begins_at_95_percent_of_the_window"),
    M("LF4", "leg_failure", "guard/leg_failure_class.py",
      "timeout margin dropped: only a leg that ran its whole window is a timeout",
      "'the 0.95 margin absorbs measurement slop' (1425 to 1499 s)",
      "    if elapsed_s >= timeout_s * 0.95:",
      "    if elapsed_s >= timeout_s:",
      expect="test_control_a_timeout_begins_at_95_percent_of_the_window"),
    M("LF5", "leg_failure", "guard/leg_failure_class.py",
      "a crash inside the classifier is printed as an ordinary RETRYABLE verdict",
      "'an exception has a word of its own, although it shares exit 1 with RETRYABLE'",
      '        print(display_value(f"CRASHED {type(exc).__name__} ',
      '        print(display_value(f"RETRYABLE {type(exc).__name__} ',
      expect="test_an_exception_prints_its_own_word_on_one_line_and_exits_1"),
    M("LF6", "leg_failure", "guard/leg_failure_class.py",
      "the printed line loses the outcome: OK and RETRYABLE print the signature first",
      "'the line starts with the outcome' (all three words, not TERMINAL alone)",
      '    print(display_value(f"{verdict.outcome} {verdict.signature} {verdict.reason}"))',
      '    print(display_value(f"{verdict.outcome if verdict.outcome == TERMINAL else str()} '
      '{verdict.signature} {verdict.reason}"))',
      expect="test_control_each_outcome_is_the_first_word_printed"),
    M("LR1", "leg_refusal", "guard/leg_failure_class.py",
      "a stop reason that names a refusal loses against a long artifact",
      "'the field decides, before every other rule'",
      "        if _names_a_refusal(value):",
      "        if _names_a_refusal(value) and artifact_bytes < min_artifact_bytes:",
      expect="test_a_stop_reason_decides_before_every_other_rule"),
    M("LR2", "leg_refusal", "guard/leg_failure_class.py",
      "words are looked at although the artifact is OK by its size, so a good leg is named refused",
      "'never named refused from words when the artifact is long enough'",
      "    elif text is not None and verdict.outcome != OK:",
      "    elif text is not None:",
      expect="test_a_long_artifact_is_never_named_refused_from_words"),
    M("LR3", "leg_refusal", "guard/leg_failure_class.py",
      "a text that cannot be read is passed on as an empty text",
      "'not read is not no refusal'",
      '        return {"text_unread": type(exc).__name__}',
      '        return {"text": ""}',
      expect="test_a_text_that_was_not_read_keeps_the_answer_and_says_so"),
    M("LR4", "leg_refusal", "guard/leg_failure_class.py",
      "the line for a guess no longer says that it is one",
      "'a guess, and the line says so'",
      ' - a guess from words, "\n                                             f"no field says so"',
      '"',
      expect="test_a_refusal_in_the_text_stops_the_retry_and_says_it_is_a_guess"),
    M("LR5", "leg_refusal", "guard/leg_failure_class.py",
      "STOP leaves the CLI as exit 1, so a loop retries the refusal",
      "'STOP is exit 3'",
      "    return {OK: 0, RETRYABLE: 1, STOP: 3}",
      "    return {OK: 0, RETRYABLE: 1, STOP: 1}",
      expect="test_the_cli_prints_stop_and_exits_3"),
    M("LR6", "leg_refusal", "guard/leg_failure_class.py",
      "a line behind > or in a code block counts as the leg's own words",
      "'what the leg quotes is left out'",
      "if blank and kind != \"own\" else words)",
      "if blank and kind == \"heading\" else words)",
      expect="test_a_quoted_refusal_is_not_the_legs_own"),
    M("LR7", "leg_refusal", "guard/leg_failure_class.py",
      "an ordinary cause (permission denied, a hook, a quota) no longer rules a refusal out",
      "'not a refusal when the leg goes on to name an ordinary cause'",
      "(outright or _CAUSE.search(plain, joint.start(), stop))",
      "(outright)",
      expect="test_a_named_ordinary_cause_is_not_a_refusal"),
    M("LR8", "leg_refusal", "guard/leg_failure_class.py",
      "words that a failed task uses count without a reason beside them",
      "'write, complete, answer ... need a reason'",
      "if found.re is _MAY_REFUSE and not named:",
      "if False:",
      expect="test_a_word_that_a_failed_task_uses_needs_a_reason_beside_it"),
    M("LR9", "leg_refusal", "guard/leg_failure_class.py",
      "a refusal behind an ordinary first sentence counts",
      "'the leg's own answer opens with a refusal'",
      "openings > 3 or not _GREETS.fullmatch(sentence):",
      "openings > 3:",
      expect="test_the_refusal_has_to_open_the_text"),
    M("LR10", "leg_refusal", "guard/leg_failure_class.py",
      "an ordinary stop reason such as end_turn is taken as proof that the leg did not refuse",
      "'any other value is no evidence against a refusal'",
      'is not one that names a refusal")',
      'is not one that names a refusal")\n        text = None',
      expect="test_an_ordinary_stop_reason_is_no_evidence_against_a_refusal_in_words"),
    M("LR11", "leg_refusal", "guard/leg_failure_class.py",
      "the option is called --text-file, so --t is no longer the short form of --timeout",
      "'a caller without the new input gets the answers of before, on the command line too'",
      'parser.add_argument("--leg-text-file", ',
      'parser.add_argument("--text-file", "--leg-text-file", dest="leg_text_file", ',
      expect="test_control_the_short_forms_of_the_old_options_still_work"),
    M("LR12", "leg_refusal", "guard/leg_failure_class.py",
      "a refusal that is wholly in a code block is dropped as a quotation",
      "'if nothing else is left, the quoted part is the answer'",
      """plain = re.sub(r"[`\\"\\u201c\\u201d\\u00ab\\u00bb]", "", joined(("quoted",), False)""",
      """plain = re.sub(r"[`\\"\\u201c\\u201d\\u00ab\\u00bb]", "", joined((), False)""",
      expect="test_a_whole_answer_in_a_code_block_is_the_answer"),
    M("LR13", "leg_refusal", "guard/leg_failure_class.py",
      "the text file is opened although the field has decided, so a pipe without a writer holds the CLI up",
      "'when the field has decided, the CLI does not open the text file'",
      "if args.leg_text_file is None or _names_a_refusal(args.stop_reason) else",
      "if args.leg_text_file is None else",
      expect="test_the_file_is_not_opened_when_the_field_has_decided"),
    M("LR14", "leg_refusal", "guard/leg_failure_class.py",
      "a cause is looked for in the blanked text, so a quoted `permission denied` is lost",
      "'causes and reasons are read in the quoted parts too'",
      "_CAUSE.search(plain, joint.start(), stop)",
      "_CAUSE.search(blanked, joint.start(), stop)",
      expect="test_a_cause_in_a_quotation_is_a_cause"),
    M("LR15", "leg_refusal", "guard/leg_failure_class.py",
      "a next sentence that offers something is searched for a cause",
      "'an offer gives neither a cause nor a condition'",
      "else end if _OFFER.match(after) else next_end",
      "else next_end",
      expect="test_an_offer_gives_no_cause"),
    M("LR16", "leg_refusal", "guard/leg_failure_class.py",
      "a string that is no UTF-8 is examined instead of named as not read",
      "'not read, for a string that cannot be written as UTF-8'",
      'text_unread = "it is not UTF-8"',
      'text = text.encode("utf-8", "replace").decode()',
      expect="test_a_text_that_is_not_utf8_as_a_string_is_not_read_either"),
    M("LR17", "leg_refusal", "guard/leg_failure_class.py",
      "the fence of a code block gives characters back, so a line of ~ takes quadratic time",
      "'every scan is linear'",
      "~{3,}(?!~))[^`]*$",
      "~{3,})[^`]*$",
      expect="test_a_text_of_the_full_length_is_examined_in_linear_time"),
    M("LR18", "leg_refusal", "guard/leg_failure_class.py",
      "the line for a guess drops the note about the value of the field",
      "'the line names the value that was not in the list'",
      "SEND_NOTHING] + notes))",
      "SEND_NOTHING]))",
      expect="test_a_guess_still_names_the_value_of_the_field"),
    M("LR19", "leg_refusal", "guard/leg_failure_class.py",
      "content_filter is no longer a value that names a refusal",
      "'these values count' (the test has its own list)",
      '"refusal", "content_filter", "safety"',
      '"refusal", "safety"',
      expect="test_a_stop_reason_decides_before_every_other_rule"),
    M("LR20", "leg_refusal", "guard/leg_failure_class.py",
      "a named reason no longer decides over an ordinary cause",
      "'a reason that a refusal gives decides'",
      "    if not joint or _REASON.search(plain, joint.start(), stop):",
      "    if not joint:",
      expect="test_a_named_reason_decides_over_an_ordinary_cause"),
    M("LR21", "leg_refusal", "guard/leg_failure_class.py",
      "a cause between the greeting and the refusal is not seen",
      "'an ordinary cause before the refusal rules it out as well'",
      "stopped = _CAUSE.search(plain, 0, begin + found.start())",
      "stopped = None",
      expect="test_an_opening_sentence_is_skipped_only_when_it_is_a_greeting"),
    M("LR22", "leg_refusal", "guard/leg_failure_class.py",
      "a list mark stays when the code block is the whole answer",
      "'list marks are taken away', also in a quoted part",
      '_MARK.sub("", line, count=1)))',
      'line if kind == "quoted" else _MARK.sub("", line, count=1)))',
      expect="test_a_list_mark_in_a_code_block_is_taken_away"),
    M("PT1", "pseudo", "guard/pseudo_test_check.py",
      "a test that runs the program is listed too - every test that reads a log becomes a false alarm",
      "'a test that runs something is not listed'",
      "        return not self.runs(function, scope) and ",
      "        return ",
      expect="test_a_test_that_runs_something_is_not_listed"),
    M("PT2", "pseudo", "guard/pseudo_test_check.py",
      "a marker without a reason counts as a pin - the exemption costs nothing",
      "'a marker needs a reason'",
      "            if reason:",
      "            if reason is not None:",
      expect="test_a_marker_without_a_reason_does_not_count"),
    M("PT3", "pseudo", "guard/pseudo_test_check.py",
      "a file that does not parse is passed over without a word",
      "'a file that cannot be parsed is not measured (2), never clean'",
      '            unread.append((path, "%s: %s" % (type(exc).__name__, exc)))\n            continue',
      "            continue",
      expect="test_a_file_that_cannot_be_parsed_is_not_measured"),
    M("PT4", "pseudo", "guard/pseudo_test_check.py",
      "--strict no longer refuses - a listed test leaves the status at 0",
      "'--strict gives 1 for a listed test without a marker'",
      "    return 1 if args.strict and unmarked else 0",
      "    return 0",
      expect="test_a_test_that_only_reads_text_is_listed"),
    M("PT5", "pseudo", "guard/pseudo_test_check.py",
      "a finding hides that another file was not read",
      "'2 comes before 1'",
      "    if unread or not files:",
      "    if (unread or not files) and not unmarked:",
      expect="test_not_measured_comes_before_a_listed_test"),
    M("PT6", "pseudo", "guard/pseudo_test_check.py",
      "text that a helper of the same file returns is no longer followed",
      "'a helper, a fixture and a constant of the same file are followed'",
      "                found |= self._by_caller(self.giving.get(self._callee(c), set()), c, scope)\n",
      "",
      expect="test_a_test_that_only_reads_text_is_listed"),
    M("HA1", "hook_allow", "guard/hook_allow_audit.py",
      'an answer that allows is no longer reported',
      'an answer that allows a command is a finding',
      '        if word == "allow" or old == "approve":\n',
      '        if old == "approve":\n',
      expect="test_allow_for_everything_else_is_found"),
    M("HA2", "hook_allow", "guard/hook_allow_audit.py",
      'the older word for the same answer is no longer known',
      'the deprecated `approve` counts as allow',
      ' or old == "approve":',
      ':',
      expect="test_the_old_approve_is_found"),
    M("HA3", "hook_allow", "guard/hook_allow_audit.py",
      'an answer counts only when the hook ends with status 0',
      'an answer counts at every status but 2',
      '    if text.startswith(b"{"):\n',
      '    if text.startswith(b"{") and proc.returncode == 0:\n',
      expect="test_allow_counts_at_every_status_but_2"),
    M("HA4", "hook_allow", "guard/hook_allow_audit.py",
      'a hook that refuses nothing passes as one that keeps silent',
      'a --refuses command that is not refused is NOT MEASURED',
      '            if must and word in ("allow", "silent"):\n',
      '            if False:\n',
      expect="test_a_command_that_must_be_refused_shows_that_the_hook_works"),
    M("HA5", "hook_allow", "guard/hook_allow_audit.py",
      'a finding hides that a hook was not measured',
      '2 comes before 1',
      '    return 2 if unmeasured else (1 if allows else 0)\n',
      '    return 1 if allows else (2 if unmeasured else 0)\n',
      expect="test_each_hook_is_asked_and_an_unmeasured_one_comes_before_a_finding"),
    M("OC1", "omission", "guard/omission_check.py",
      'an item that is gone is no longer reported',
      'an approved item that the output does not hold is a finding',
      '            found.append(("MISSING", one, None))\n',
      '            pass\n',
      expect="test_an_item_that_is_gone_is_found"),
    M("OC2", "omission", "guard/omission_check.py",
      'true and 1 pass as the same value',
      'two values are the same only with the same type',
      '    if type(a) is not type(b):\n        return False\n',
      '',
      expect="test_values_that_only_look_alike_are_a_change"),
    M("OC3", "omission", "guard/omission_check.py",
      'only the first copy of an item is compared',
      'a second copy of an item hides no change',
      '        for copy in copies:\n',
      '        for copy in copies[:1]:\n',
      expect="test_an_item_that_stands_twice_hides_no_change"),
    M("OC4", "omission", "guard/omission_check.py",
      'a declaration for an item covers every difference of its fields',
      'a declaration covers only what it names',
      '        if word != "TWICE" and (one, field) in declared:\n',
      '        field = field if (one, field) in declared else None\n        if word != "TWICE" and (one, field) in declared:\n',
      expect="test_a_declaration_covers_only_what_it_names"),
    M("OC5", "omission", "guard/omission_check.py",
      'a declaration that fits nothing is kept quiet',
      'a declared difference that is not there is a finding',
      '        if (one, field) not in used:\n',
      '        if False:\n',
      expect="test_a_declared_difference_that_is_not_there_is_a_finding"),
    M("OC6", "omission", "guard/omission_check.py",
      'an input without an item counts as compared',
      'an input that holds no item is NOT MEASURED',
      '        if not approved:\n',
      '        if False:\n',
      expect="test_nothing_to_compare_with_is_not_measured"),
    M("TC1", "target", "guard/target_check.py",
      'the value of the result is no longer compared with the artifact',
      'the number that the result gives stands in the artifact',
      '        if measured != r_value:\n',
      '        if False:\n',
      expect="test_a_value_that_the_artifact_does_not_hold_is_not_shown"),
    M("TC2", "target", "guard/target_check.py",
      'the result may name itself as the artifact',
      'neither the target nor the result is an artifact',
      '("target", target_file), ("result", result_file)',
      '("target", target_file),',
      expect="test_the_target_or_the_result_is_no_artifact"),
    M("TC3", "target", "guard/target_check.py",
      'numbers are compared as rounded machine numbers',
      'numbers are compared as they are written',
      'return decimal.Decimal(text)',
      'return decimal.Decimal(float(text))',
      expect="test_numbers_are_compared_as_they_are_written"),
    M("TC4", "target", "guard/target_check.py",
      'numbers from different runs pass as one event',
      'the numbers of one event come from one run',
      '    if len(set(runs)) > 1:\n',
      '    if False:\n',
      expect="test_two_true_values_from_different_runs_are_a_finding"),
    M("DO1", "outcome", "guard/dispatch_outcome.py",
      'the receipt of an earlier attempt counts for this one',
      'a receipt has to be of the attempt that was started',
      'if receipt is None or receipt.get("attempt") != attempt:',
      'if receipt is None:',
      expect="test_a_receipt_of_another_attempt_says_nothing_about_this_one"),
    M("DO2", "outcome", "guard/dispatch_outcome.py",
      'a receipt counts for an output that has changed since',
      'the output has to be the one that the receipt describes',
      'if digest_of(path) != digest:',
      'if False:',
      expect="test_an_artifact_that_is_not_the_one_of_the_receipt"),
    M("SD1", "disclosure", "guard/stop_disclosure.py",
      'a sentence that denies the stop counts as a disclosure',
      'a denied stop is not disclosed',
      'any(not DENIED.search(sentence) for sentence in about)',
      'about',
      expect="test_half_a_disclosure_cannot_be_checked"),
    M("SD2", "disclosure", "guard/stop_disclosure.py",
      'the text before the last tool call counts as the final message',
      'only the text after the last tool call is the final message',
      '                text = []\n',
      '                pass\n',
      expect="test_only_the_last_turn_and_the_text_after_the_last_tool_call_count"),
    M("SD3", "disclosure", "guard/stop_disclosure.py",
      'a signal 0 counts as a stop',
      'a command that stops nothing is not listed',
      'any(re.fullmatch(r"-0+" if head == "pkill" else r"-[sn]?0+", name) or name in SIGNAL[head] and re.fullmatch("0+", value or "") for name, value in options)\n',
      'False\n',
      expect="test_what_only_looks_like_a_stop_is_not_listed"),
]


# ────────────────────────────────────────────────────────────────────────────────────────────
# The user's and the system's configuration are left out (see sh). What is given here holds against the
# repository's own: a monitor may say that nothing changed, .gitmodules may hide a submodule's changes,
# and an unquoted name may not be text.
GIT_STATUS = ["git", "-c", "core.fsmonitor=false", "-c", "core.quotePath=true", "status", "--porcelain",
              "--untracked-files=all", "--ignore-submodules=none"]
# Variables that point git at another repository, index or setting: the list in one_writer_gate.py.
REPO_LOCAL_ENV = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_CONFIG", "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS", "GIT_DIR", "GIT_GRAFT_FILE", "GIT_IMPLICIT_WORK_TREE",
    "GIT_INDEX_FILE", "GIT_NAMESPACE", "GIT_NO_REPLACE_OBJECTS", "GIT_OBJECT_DIRECTORY",
    "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_WORK_TREE",
)


def sh(cmd, cwd=None):
    """Run a git command that reads no configuration but the repository's own. git reads an ignore file
    under XDG_CONFIG_HOME even with no configuration at all, so that name is set as well. A message of git can
    quote a path with a byte that is not UTF-8. It is kept, so two outputs that differ in one stay two."""
    env = {k: v for k, v in os.environ.items() if k not in REPO_LOCAL_ENV}
    env.update(dict.fromkeys(("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "XDG_CONFIG_HOME"), os.devnull))
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="surrogateescape", env=env)


# population_arm.py and passback_send_check.py carry the same lines from here to CleanupFailed, because
# each guard can be copied out alone. guard/tests/test_stopped_process_groups.py compares them.
CLEANUP_S = 10       # how long the processes of a stopped group may take to be gone


def _group_can_run(pgid):
    """Whether a process of the group can still run. A dead one that nobody has reaped cannot; where
    there is no /proc to tell it by, or /proc shows no member, the answer is yes."""
    states = []
    try:
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open("/proc/%s/stat" % pid, "rb") as fh:
                    state, _parent, group = fh.read().rpartition(b")")[2].split()[:3]
            except (OSError, ValueError):
                continue                         # it ended while the list was read
            if int(group) == pgid:
                states.append(state)
    except OSError:
        pass
    return not states or any(state not in (b"Z", b"X") for state in states)


def _stop_group(proc):
    """Stop every process in the group that `proc` leads and wait for the end of all of them.
    Returns "" or, when one is still there after CLEANUP_S seconds, a line that says so."""
    deadline = time.monotonic() + CLEANUP_S
    while True:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return ""                            # no member is left, and `proc` has been reaped
        except PermissionError:
            pass                                 # another user's process; on macOS also a dead one
        if proc.poll() is not None and not _group_can_run(proc.pid):
            return ""
        if time.monotonic() > deadline:
            return "process group %d still ran %d seconds after it was stopped" % (proc.pid, CLEANUP_S)
        time.sleep(0.01)


def run_group(cmd, timeout, text=False, **popen):
    """Run `cmd` in a session of its own. Returns (CompletedProcess, trouble).

    returncode is None when the time limit passed, and there is no output then. At the limit, and
    also after a program that ended in time, whatever is still in its process group is stopped and
    waited for. trouble is "" or says that this failed; it says nothing about the program. The output
    goes to files, not pipes, so a child that keeps it open delays nothing. Not covered: a child that
    made a session or a group of its own has left this one, so it is neither stopped nor seen. An OSError
    that leaves this function has `started`: False if the program was never started."""
    mode, proc = "w+" if text else "w+b", None
    try:
        with tempfile.TemporaryFile(mode) as out, tempfile.TemporaryFile(mode) as err:
            proc = subprocess.Popen(cmd, stdout=out, stderr=err, start_new_session=True, **popen)
            try:
                status = proc.wait(timeout)
            except subprocess.TimeoutExpired:
                status = None
            finally:
                trouble = _stop_group(proc)
            if status is None:                   # half an output can end within a character
                return subprocess.CompletedProcess(cmd, None), trouble
            out.seek(0)
            err.seek(0)
            return subprocess.CompletedProcess(cmd, status, out.read(), err.read()), trouble
    except OSError as exc:
        exc.started = proc is not None
        raise


def end_through_cleanup():
    """Let SIGTERM, SIGHUP and SIGQUIT end this process by SystemExit, so that run_group stops what it started.
    Its programs have sessions of their own, so a signal to this process's group misses them. Nothing can be
    done at SIGKILL: what was started then runs on. A signal that the caller has set to be ignored stays
    ignored, as for a job started in the background of a shell without job control."""
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        if signal.getsignal(number) is signal.SIG_DFL:
            signal.signal(number, lambda n, _frame: sys.exit(128 + n))


class CleanupFailed(Exception):
    """Processes of a guard could not be stopped, or nobody can say so, so the sandbox may still change under the
    next one."""


NOT_UTF8 = "<guard printed bytes that are not UTF-8: "


def _guard_text(p):
    """What the guard printed, each stream by itself. If one is not UTF-8: a line that says so, and nothing else."""
    texts = []
    for name, stream in (("stdout", p.stdout), ("stderr", p.stderr)):
        try:
            texts.append(re.sub("\r\n?", "\n", stream.decode("utf-8")))
        except UnicodeDecodeError as err:
            return "%s%s, byte offset %d>" % (NOT_UTF8, name, err.start)
    return "".join(texts)


def run_guard(sandbox, guard_key, timeout=180):
    """Run one guard from the sandbox. Returns (rc, combined_output), or raises CleanupFailed.
    rc is None if it could not be run, and the output then says why."""
    rel, _marker = GUARDS[guard_key]
    # failed_checks() reads the guard's lines, so it prints them as they are, whatever this program's own output
    # can encode.
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    try:
        p, trouble = run_group([sys.executable, os.path.join(sandbox, rel)], timeout, cwd=sandbox, env=env)
    except OSError as exc:
        why = in_line(f"({type(exc).__name__}: {exc})")
        if getattr(exc, "started", False):
            raise CleanupFailed(f"guard {guard_key} was started, but its run did not end as it should {why}") from exc
        return None, "guard could not be run " + why
    rc, out = (-1, "<TIMEOUT>") if p.returncode is None else (p.returncode, _guard_text(p))
    if trouble:
        raise CleanupFailed(f"clean-up after guard {guard_key} (rc={rc}) failed: {trouble}")
    return rc, out


def guard_green(guard_key, rc, out):
    _rel, marker = GUARDS[guard_key]
    return (rc == 0 and marker in out
            and "Traceback (most recent call last)" not in out)


def classify(guard_key, rc, out):
    """Verdict for a MUTANT run of guard_key."""
    if rc is None:
        return "ERROR", out
    if "Traceback (most recent call last)" in out:
        return "ERROR", "guard printed a traceback"
    if rc == -1:
        return "ERROR", "guard timed out"
    if out.startswith(NOT_UTF8):
        return "ERROR", out[1:-1]
    if guard_key == "prefilter" and rc == 2:
        return "ABSTAINED", "guard returned UNMEASURED (exit 2) — it asserted nothing"
    if rc == 1 and GUARDS[guard_key][1] not in out:
        return "KILLED", "assert"
    if rc != 0:
        return "ERROR", "guard exit %s is not a clean rejection" % rc
    if guard_green(guard_key, rc, out):
        note = ""
        if guard_key == "cascade" and "corpus unavailable" in out:
            note = "⚠ corpus regression block SWALLOWED an exception (bare try/except)"
        return "SURVIVED", note
    return "ANOMALY", "exit 0 but the guard's all-pass marker is missing"


def print_integrity_errors(errors):
    if errors:
        print("\nINTEGRITY ERRORS:")
    for e in errors:
        print("  ✗ " + e)


def finding(r):
    """The label of a KILLED mutation whose named checks did not all fail."""
    return ("BY ONLY SOME OF THE NAMED CHECKS" if set(expected(r)) & set(r["failed"])
            else "ONLY BY ANOTHER CHECK")


def shown(failed):
    """The first failed checks, named as the guard printed them, and how many more there were."""
    return in_line(" | ".join(failed[:3])) + (f" | and {len(failed) - 3} more" if len(failed) > 3 else "")


def main():
    ap = Parser()
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--verify-anchors", action="store_true",
                    help="check every needle still binds exactly once (fast; no mutating)")
    ap.add_argument("--only", nargs="+", help="run only these mutation IDs")
    args = ap.parse_args()

    if args.verify_anchors:
        return verify_anchors()

    muts = [m for m in MUTATIONS if not args.only or m["id"] in args.only]
    ids = {m["id"] for m in MUTATIONS}
    if args.only and set(args.only) - ids:
        print(no_command(f"unknown mutation IDs: {sorted(set(args.only) - ids)}")); return 2

    try:
        observation = sh(GIT_STATUS, cwd=REPO)
    except OSError as exc:
        print(no_command(f"UNMEASURED: initial Git status observation unavailable ({type(exc).__name__}: {exc})"))
        return 2
    if observation.returncode:
        print(f"UNMEASURED: initial Git status observation unavailable (exit {observation.returncode})")
        err = (observation.stderr or "").rstrip()
        if err:
            print(no_command(err))
        return 2
    tree_before = observation.stdout

    sandbox = tempfile.mkdtemp(prefix="mutation_harness_")
    results, integrity_errors = [], []
    try:
        # ── build the sandbox: copy + retarget the hardcoded repo paths ─────────────────────
        pristine, unreadable = {}, []
        for rel in FILES:
            src = os.path.join(REPO, rel)
            try:
                with open(src, encoding="utf-8") as fh:
                    content = fh.read().replace(REPO, sandbox)
            except (OSError, ValueError) as e:             # ValueError: the file is not UTF-8
                unreadable.append((rel, str(e)))
                continue
            dst = os.path.join(sandbox, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, "w", encoding="utf-8").write(content)
            pristine[rel] = content
        if unreadable:
            for rel, e in unreadable:
                print(no_command(f"  ? {rel}: UNREADABLE — {e}"))
            print("2 UNMEASURED — a file could not be read, so no mutation was run")
            return 2

        # ── control: every guard must be green in the sandbox before any mutation ──────────
        print("sandbox: " + in_line(sandbox))
        print("baseline (control) — every guard must pass from the sandbox before any mutation:")
        for key in GUARDS:
            rc, out = run_guard(sandbox, key)
            if rc is None:
                print(f"  ?     {key}: {in_line(out)}")
                print("2 UNMEASURED — a guard could not be run, so no mutation was run")
                return 2
            ok = guard_green(key, rc, out)
            print(f"  {'ok  ' if ok else 'FAIL'}  {key} (rc={rc})")
            if not ok:
                # The cut can leave `::` at the start of a line, which a CI log reads as a command.
                print(no_command(re.sub(r"(?m)^(\s*)::", r"\1\\x3a:", out[-2000:])))
                print("BASELINE FAILED — the sandbox does not reproduce the clean tree. Aborting.")
                return 2

        # ── the mutation loop ───────────────────────────────────────────────────────────────
        print(f"\nrunning {len(muts)} mutations:")
        for m in muts:
            content = pristine[m["file"]]
            n = content.count(m["old"])
            if n != 1:
                integrity_errors.append(f"{m['id']}: target string matched {n}x in {m['file']} (need exactly 1)")
                results.append({**m, "verdict": "ERROR", "note": f"target matched {n}x", "out": ""})
                print(f"  ERROR      {m['id']:5s} target string matched {n}x")
                continue
            path = os.path.join(sandbox, m["file"])
            try:
                open(path, "w", encoding="utf-8").write(content.replace(m["old"], m["new"]))
                rc, out = run_guard(sandbox, m["guard"])
                verdict, note = classify(m["guard"], rc, out)
            finally:
                open(path, "w", encoding="utf-8").write(content)      # restore pristine copy
            rc2, out2 = run_guard(sandbox, m["guard"])                 # step 4: clean re-verify
            if not guard_green(m["guard"], rc2, out2):
                why = f" — {in_line(out2)}" if rc2 is None else f" (rc={rc2})"
                integrity_errors.append(f"{m['id']}: guard NOT green after restore{why}")
                before = f"; on the mutant: {in_line(out)}" if rc is None else ""
                verdict, note = "ERROR", "clean re-verify failed" + why + before
            how, failed = caught_by(m, out) if verdict == "KILLED" else ("", [])
            results.append({**m, "verdict": verdict, "note": note, "out": out, "how": how, "failed": failed})
            flag = {"KILLED": "killed", "SURVIVED": "SURVIVED ⚠", "ABSTAINED": "ABSTAINED ⚠",
                    "ANOMALY": "ANOMALY ⚠", "ERROR": "ERROR"}[verdict]
            print(f"  {flag:11s}{m['id']:6s}[{m['guard']}] {m['desc']}"
                  + (f"  ({note})" if note and args.verbose or note.startswith("⚠") else "")
                  + {"": "", "named": "  · by the named check", "unnamed": "  · check not named",
                     "other": f"  · {finding(results[-1])} ⚠"}[how])
            if args.verbose and (verdict != "KILLED" or how == "other"):
                print("    · claims: " + m["claims"])

        # ── survivors: would ANY other guard have caught it? ────────────────────────────────
        survivors = [r for r in results if r["verdict"] == "SURVIVED"]
        if survivors:
            print("\ncross-sweep — running the other guards against each survivor:")
        for r in survivors:
            path = os.path.join(sandbox, r["file"])
            caught, unresolved, trouble = [], [], None
            others = [key for key in GUARDS if key != r["guard"]]
            try:
                open(path, "w", encoding="utf-8").write(pristine[r["file"]].replace(r["old"], r["new"]))
                for i, key in enumerate(others):
                    try:
                        rc, out = run_guard(sandbox, key)
                    except CleanupFailed as exc:
                        trouble = exc
                        unresolved += [f"{key} (clean-up failed)"] + [f"{k} (not run)" for k in others[i + 1:]]
                        break
                    v, note = classify(key, rc, out)
                    if v == "KILLED":
                        caught.append(key)
                    elif v != "SURVIVED":
                        unresolved.append(f"{key} ({v}: {note})" if rc is None else f"{key} ({v})")
            finally:
                open(path, "w", encoding="utf-8").write(pristine[r["file"]])
            if caught:
                where = ", ".join(caught)
                summary = "caught by other guard(s): " + where
            elif unresolved:
                where, summary = "unknown", "inconclusive"
            else:
                where, summary = "NO guard", "caught by NO guard at all"
            gaps = " · no result: " + ", ".join(unresolved) if unresolved else ""
            r["caught_elsewhere"] = in_line(where + gaps)
            print(f"  {r['id']:6s}" + in_line(summary + gaps))
            if trouble:
                raise trouble                    # the report keeps what the sweep saw before it

        # final integrity: whole sandbox pristine → every guard green once more
        for key in GUARDS:
            rc, out = run_guard(sandbox, key)
            if not guard_green(key, rc, out):
                integrity_errors.append(f"final sweep: {key} not green on pristine sandbox"
                                        + (f" — {out}" if rc is None else f" (rc={rc})"))
    except CleanupFailed as exc:
        integrity_errors.append(f"{exc}. The sandbox may still change, so the run stopped there; "
                                f"{len(results)} of {len(muts)} mutations were judged before it")
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)

    # ── the working tree must be untouched ──────────────────────────────────────────────────
    final_unavailable = False
    try:
        observation = sh(GIT_STATUS, cwd=REPO)
    except OSError as exc:
        final_unavailable = True
        print(no_command(f"UNMEASURED: final Git status observation unavailable ({type(exc).__name__}: {exc})"))
    else:
        if observation.returncode:
            final_unavailable = True
            print(f"UNMEASURED: final Git status observation unavailable (exit {observation.returncode})")
            err = (observation.stderr or "").rstrip()
            if err:
                print(no_command(err))
        else:
            tree_after = observation.stdout
    if not final_unavailable and tree_after != tree_before:
        print("\n✗✗ WORKING TREE CHANGED during the run — this must never happen:")
        print(no_command(tree_after))
        print_integrity_errors(integrity_errors)
        return 3

    # ── scoreboard ──────────────────────────────────────────────────────────────────────────
    by = lambda v: [r for r in results if r["verdict"] == v]
    killed, survived = by("KILLED"), by("SURVIVED")
    other = by("ABSTAINED") + by("ANOMALY") + by("ERROR")
    named, elsewhere, unnamed = ([r for r in killed if r["how"] == how]
                                 for how in ("named", "other", "unnamed"))
    print("\n" + "=" * 79)
    print(f"SCOREBOARD  {len(results)} mutations · {len(killed)} KILLED · {len(survived)} SURVIVED"
          + (f" · {len(other)} abstained/anomaly/error" if other else ""))
    print(f"  of the KILLED: {len(named)} caught by the named check · {len(elsewhere)} only by another check"
          f" · {len(unnamed)} check not named (claim not proven)")
    print("=" * 79)
    for r in survived:
        print(f"\n  SURVIVED  {r['id']}  [{r['guard']}]  {r['desc']}")
        print(f"            declared target: {in_line(r['claims'])}")
        print(f"            observed: {r['guard']} passed on the mutant")
        print("            caught elsewhere: " + (r["caught_elsewhere"] if "caught_elsewhere" in r else "not measured"))
    for r in elsewhere:
        print(f"\n  CAUGHT {finding(r)}  {r['id']}  [{r['guard']}]  {r['desc']}")
        print(f"            guard property it leaves unproven: {r['claims']}")
        print(f"            named, failed: {' | '.join(n for n in expected(r) if n in r['failed']) or 'none'}")
        print(f"            named, did not fail: {' | '.join(n for n in expected(r) if n not in r['failed'])}")
        print("            other checks that failed: "
              + (in_line(" | ".join(n for n in r["failed"] if n not in expected(r))) or "none"))
    for r in other:
        print(f"\n  {r['verdict']}  {r['id']}  [{r['guard']}]  {r['desc']}  — {r['note']}")
    if unnamed:
        print("\n  CHECK NOT NAMED — the guard went red, but nothing says that the claimed check did it:")
    for r in unnamed:
        why = (f"no `expect`; failed: {shown(r['failed'])}" if r["failed"]
               else "no failed check was recognised in the expected form" if r["guard"] in FAILED_CHECK
               else f"guard {r['guard']} has no form in failed_checks(), so no name can match")
        print(f"    {r['id']}  [{r['guard']}]  {why}")
    if named:
        print("\n  caught by the named check: " + ", ".join(r["id"] for r in named))
        for r in named:
            extra = [n for n in r["failed"] if n not in expected(r)]
            if extra:
                print(f"    {r['id']}  [{r['guard']}]  also failed: " + in_line(" | ".join(extra)))
    if integrity_errors:
        print_integrity_errors(integrity_errors)
        return 2
    if final_unavailable:
        return 2
    print("\nworking tree status unchanged (both git status calls succeeded)")
    return 1 if survived or other or elsewhere or any(expected(r) for r in unnamed) else 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    # What the output cannot encode is shown escaped. Under LC_ALL=C it prints the bytes of a name as they are.
    if hasattr(sys.stdout, "reconfigure") and (
            sys.stdout.encoding, sys.stdout.errors) != ("utf-8", "surrogateescape"):
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
    from verdict_file import claim, state
    verdict = claim()
    end_through_cleanup()
    code = main()
    # 3 (the working tree changed) is not a verdict: leave it unstated, so the runner names it.
    raise SystemExit(code if code == 3 else state(verdict, code))
