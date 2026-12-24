#!/usr/bin/env bash
# run_guards.sh — the single entry point for the research-pipeline drift guards.
#
# Adapted from a peer agent's `_breaker/` guard stack (2026-07-31). The transferable part was
# the META-harness: machinery that keeps invariants honest, not the invariants themselves.
#
# ORDER MATTERS. The teeth-prover runs FIRST because every result below it is worth nothing until we
# know the guards can actually fail. A green light from an unproven guard is a green light wired to
# nothing — that is the single most expensive failure mode in the sibling system's history.
#
# EXIT CODES (the same three everywhere in this subsystem):
#   0 = clean · 1 = a real violation · 2 = UNMEASURED (something did not get checked)
# 2 DOMINATES 1. A check that did not run is absent, and absent must be loud: not knowing whether a
# guard ran can hide any number of violations beneath it.
# ANY OTHER child status — a crash, a usage error, 127 (command not found), a signal — is NOT a
# verdict. It is rolled as UNMEASURED (never as a violation), named with its step and raw value.
# A step called with --verdict (see run_guard_step) states its result in a file; its output is not
# searched, and a missing or different statement is UNMEASURED. The next two rules are for the others.
# Guard-script exit 1 with a traceback on stderr, where Python prints its own, is also UNMEASURED (see
# crash below); a guard that quotes one on stdout is not a crash. pytest keeps raw status.
# An rc-1 exit without the traceback string, including SystemExit(1) and some usage errors, still
# rolls as a violation until a shared rule exists that separates a real rejection from any other exit 1.
# Measured on an earlier internal build (2026-09-23): an injected 127 was counted as a violation and its
# raw value never appeared in the output, so a missing interpreter read as "one real finding".
#
# Usage:  guard/run_guards.sh [--with-canary] [--release]
#   --with-canary  also probe every cloud leg for liveness (costs one trivial cloud call per leg).
#                  Without it the canary runs --dry-run, which proves the WIRING only and says so.
#   --release      count coverage is MANDATORY: the documented-counts step runs
#                  `guard/doc_count_drift.py --release`, so a count instrument that cannot be
#                  read here is 2 = UNMEASURED (with the affected claim sites listed) instead of a
#                  disclosed skip. Run it, with both suites' dependencies installed, against the
#                  staged publication snapshot before tagging a release (guard/README.md).
# Any other argument is refused with exit 2 BEFORE any guard runs: a misspelt flag that is
# silently ignored produces a run that looks complete and measured something else.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

WITH_CANARY=0
RELEASE=0
for arg in "$@"; do
  case "$arg" in
    --with-canary) WITH_CANARY=1 ;;
    --release) RELEASE=1 ;;
    *) # Quoted by Bash, so it is one line. Only its $'...' form leaves a `[` as it is, and a CI log reads `##[error]` as a
       # command: there it is shown as \x5b, which means the same.
       printf -v arg '%q' "$arg"
       [[ $arg != "$'"* ]] || arg=${arg//\[/\\x5b}
       printf 'unknown option: %s\nusage: guard/run_guards.sh [--with-canary] [--release]\n' "$arg" >&2
       exit 2 ;;
  esac
done

worst=0
n_ok=0; n_violation=0; n_unmeasured=0; n_skipped=0
# How many steps a run accounts for, whichever options are set: every step ends in exactly one roll
# or skip. RESULT compares. Adding or removing a step means changing this number.
planned_steps=31
unset GUARD_VERDICT_FILE  # only run_guard_step --verdict sets it, for one command
note() { printf '\n\033[1m== %s ==\033[0m\n' "$1"; }
# roll <raw child status> <step> — the ONE place a child's exit becomes accounting.
# 2 must win over 1, so never take a plain max of the raw codes. Only 0/1/2 are verdicts; anything
# else (4, 127, 137, ...) means the child did not answer the question, so it is UNMEASURED — it
# must never be read as a violation (that is "one real finding"), and it is named with its raw
# value so the cause is visible rather than inferred.
roll() { local rc=$1 step=$2
  case "$rc" in
    0) n_ok=$((n_ok + 1)) ;;
    1) n_violation=$((n_violation + 1)) ;;
    2) n_unmeasured=$((n_unmeasured + 1)) ;;
    *) n_unmeasured=$((n_unmeasured + 1))
       printf '   UNMEASURED — %s exited %s; not a verdict (0 clean · 1 violation · 2 unmeasured)\n' \
         "$step" "$rc"
       rc=2 ;;
  esac
  if [ "$rc" = 2 ] || [ "$worst" = 2 ]; then worst=2; elif [ "$rc" != 0 ]; then worst=1; fi; }
# NOT CONFIGURED is a THIRD outcome, and keeping it distinct is the point: 2 = UNMEASURED means
# a check that WAS configured did not run, and you do not know what it would have said. An
# optional integration nobody supplied is not that — there is nothing to run and nothing missing.
# Rolling it in as UNMEASURED made every pristine clone report worse-than-a-violation forever,
# which is the same zero-information failure as always reporting clean.
skip() { n_skipped=$((n_skipped + 1)); printf '   NOT CONFIGURED (skipped, not UNMEASURED): %s\n' "$1"; }


# A traceback of Python's own on stderr: at the start of a line, or at the end of one, because a guard
# can have begun a line there before it crashed, and an exception group puts "  + " in front. A guard
# that quotes the sentence at the end of a stderr line cannot be told from that, so it reads as a crash.
crash='^Traceback \(most recent call last\)|Traceback \(most recent call last\):[[:space:]]*$'
# Stream guard output while retaining a capture under TMPDIR for verdict inspection.
# Retain captures, including failed ones, for the caller's scratch/receipt lifecycle.
# stderr_pipe <directory>: make it, with a named pipe that this user can open at both ends whatever the
# umask is. The guard and its reader wait for each other when they open it, so an end that cannot be
# opened must be found here, where nothing waits. The clean-up does not decide the answer.
stderr_pipe() {
  mkdir -m 700 "$1" || return 1
  mkfifo -m 600 "$1/pipe" && [ -p "$1/pipe" ] && true <>"$1/pipe" && return 0
  rm -f "$1/pipe"; rmdir "$1"
  return 1
}
# A utility's diagnostic can quote TMPDIR or span lines. Keep it on the summary line.
scratch_failed() {
  local reason=$3
  reason=${reason//$'\r'/\\r}
  reason=${reason//$'\n'/\\n}
  reason=${reason//\[/\\x5b}
  printf '   UNMEASURED — %s %s creation failed; child not run%s\n' "$1" "$2" "${reason:+: $reason}"
  roll 2 "$1"
}
# run_guard_step [--verdict] <step> <command...>
# --verdict: the command writes its exit status and a newline to the file named by
# GUARD_VERDICT_FILE (guard/verdict_file.py). The file is kept beside the capture, for the caller.
run_guard_step() {
  local verdict='' stated=''
  if [ "$1" = --verdict ]; then verdict=1; shift; fi
  local step=$1 capture errors rc tee_rc scan_rc quoted reason
  local -a statuses
  shift
  if ! capture=$(mktemp "${TMPDIR:-/tmp}/guard-step.XXXXXXXX" 2>&1); then
    scratch_failed "$step" capture "$capture"
    return
  fi
  errors=$capture.stderr
  if [ -z "$verdict" ] && ! reason=$(stderr_pipe "$errors" 2>&1); then
    scratch_failed "$step" capture "$reason"
    return
  fi
  # As for an unknown option, protect brackets in Bash's $'...' form only.
  printf -v quoted '%q' "$capture"
  [[ $quoted != "$'"* ]] || quoted=${quoted//\[/\\x5b}
  printf 'capture: step=%q path=%s\n' "$step" "$quoted"
  if [ -n "$verdict" ]; then
    case "$capture" in /*) verdict=$capture.verdict ;; *) verdict=$PWD/$capture.verdict ;; esac
    if ! reason=$(mkdir -m 700 "$verdict" 2>&1); then
      scratch_failed "$step" "verdict directory" "$reason"
      return
    fi
    verdict=$verdict/status
    GUARD_VERDICT_FILE=$verdict PYTHONUNBUFFERED=1 "$@" 2>&1 | tee "$capture"
    statuses=("${PIPESTATUS[@]}")
  else
    # One process reads both streams and passes them on by whole lines, because two writers would break
    # into each other's lines. stderr comes through a named pipe, so that it can be told from stdout; a
    # copy of it is searched for a crash and then removed. An unfinished last line waits for the end of
    # both streams. If this process fails, the copy may be incomplete and the result is UNMEASURED.
    PYTHONUNBUFFERED=1 "$@" 2>"$errors/pipe" | python3 -I -S -c '
import os, signal, sys, threading
signal.signal(signal.SIGINT, signal.SIG_DFL)      # ends without a traceback, as tee does
turn, tails, bad = threading.Lock(), {0: [], 3: []}, []
def send(fd, data):
    data = memoryview(data)
    while data:
        data = data[os.write(fd, data):]
def copy(fd, keep=None):
    try:
        kept = keep and os.open(keep, os.O_WRONLY | os.O_CREAT, 0o600)
        while True:
            data = os.read(fd, 65536)
            if not data:
                return
            if keep and not bad:
                try:
                    send(kept, data)
                except OSError:                   # the guard goes on; its result is UNMEASURED
                    bad.append(1)
            lines, end, tail = data.rpartition(b"\n")
            if end:
                with turn:
                    send(1, b"".join(tails[fd]) + lines + end)
                tails[fd].clear()
            tails[fd].append(tail)
    except BaseException:                         # nobody reads any more: do not keep the guard waiting
        os._exit(1)
stderr = threading.Thread(target=copy, args=(3, sys.argv[1]))
stderr.start()
copy(0)
stderr.join()
send(1, b"".join(tails[0] + tails[3]))
sys.exit(len(bad))
' "$errors/text" 3<"$errors/pipe" | tee "$capture"
    statuses=("${PIPESTATUS[@]}")
    scan_rc=2
    if [ "${statuses[1]}" = 0 ]; then LC_ALL=C grep -Eq "$crash" "$errors/text"; scan_rc=$?; fi
    rm -rf "$errors"
    statuses[1]=${statuses[2]}
  fi
  # Every line the runner prints itself starts a line, also after an unfinished one. The last byte is
  # read as its number, because bash cannot hold a NUL.
  case $(tail -c 1 "$capture" | od -An -tu1 | tr -d '[:space:]') in ''|10) ;; *) echo ;; esac
  rc=${statuses[0]}; tee_rc=${statuses[1]}
  if [ "$tee_rc" != 0 ]; then
    printf '   UNMEASURED — %s capture failed (tee %s, child %s)\n' "$step" "$tee_rc" "$rc"
    roll 2 "$step"
    return
  fi
  if [ -n "$verdict" ]; then
    case "$rc" in 0|1|2) ;; *) roll "$rc" "$step"; return ;; esac
    if [ ! -f "$verdict" ]; then
      printf '   UNMEASURED — %s exited %s; no verdict file\n' "$step" "$rc"
      roll 2 "$step"
      return
    fi
    # cmp gives three answers: 0 equal, 1 different, anything else could not compare. read cannot
    # tell the end of the file from a failed read, so it only fetches a preview for the message.
    # Equal counts only if printf worked too: an empty file equals the output of a failed printf.
    printf '%s\n' "$rc" 2>/dev/null | cmp -s "$verdict" - 2>/dev/null
    statuses=("${PIPESTATUS[@]}")
    case "${statuses[1]}" in
      0) if [ "${statuses[0]}" = 0 ]; then
           roll "$rc" "$step"
         else
           printf '   UNMEASURED — %s exited %s; verdict file could not be compared (printf %s)\n' \
             "$step" "$rc" "${statuses[0]}"
           roll 2 "$step"
         fi ;;
      1) IFS= read -r -n 16 -d '' stated 2>/dev/null <"$verdict"
         printf -v quoted '%q' "$stated"
         [[ $quoted != "$'"* ]] || quoted=${quoted//\[/\\x5b}
         printf '   UNMEASURED — %s exited %s; verdict file starts with %s, not that status and a newline\n' \
           "$step" "$rc" "$quoted"
         roll 2 "$step" ;;
      *) printf '   UNMEASURED — %s exited %s; verdict file could not be read (cmp %s)\n' \
           "$step" "$rc" "${statuses[1]}"
         roll 2 "$step" ;;
    esac
    return
  fi
  if [ "$scan_rc" -gt 1 ]; then
    printf '   UNMEASURED — %s capture inspection failed (%s, child %s)\n' "$step" "$scan_rc" "$rc"
    roll 2 "$step"
  elif [ "$rc" = 1 ] && [ "$scan_rc" = 0 ]; then
    printf '   UNMEASURED — %s exited %s; traceback is not a verdict\n' "$step" "$rc"
    roll 2 "$step"
  else
    roll "$rc" "$step"
  fi
}

# pytest_receipt <report> — only called after pytest's exit 0, so any exit but 0 and 2 is a script that
# broke. roll would take a 1 for a failed test, and would name pytest beside every other status.
pytest_receipt() {
  local rc
  python3 guard/pytest_receipt.py "$1"
  rc=$?
  case "$rc" in 0|2) return "$rc" ;; esac
  printf '   UNMEASURED — guard/pytest_receipt.py exited %s; not a verdict on the tests\n' "$rc"
  return 2
}

# run_pytest_step <target> — pytest's status is the result, except that its exit 0 is not enough: it
# is also the exit of a run in which every test was skipped, and of a process that something ended
# with status 0 before the tests were done. So exit 0 needs a receipt, the report that pytest writes at
# the end of the session. The directory is new for each run, so an old report cannot be read as this one.
# The option is an argument, not PYTEST_ADDOPTS: a pytest that a test starts would inherit that and
# write to the same file.
run_pytest_step() {
  local step="pytest guard/tests/" report rc
  if ! report=$(mktemp -d "${TMPDIR:-/tmp}/guard-pytest.XXXXXXXX" 2>&1); then
    scratch_failed "$step" "report directory" "$report"
    return
  fi
  report=$report/report.xml
  PYTEST_ADDOPTS= python3 -m pytest "$1" -q --junitxml="$report"
  rc=$?
  if [ "$rc" = 0 ]; then
    run_guard_step "$step" pytest_receipt "$report"
  else
    roll "$rc" "$step"
  fi
}

note "1. TEETH-PROVER — can each of the 10 judging checks in research_properties actually fail?"
echo "   (nothing below this line means anything until this passes)"
run_guard_step guard/teeth_prover.py python3 guard/teeth_prover.py
# --verify-anchors proves every mutation needle still binds exactly once in its target file —
# a stale needle silently stops proving the guard has teeth. It does NOT prove the mutants die;
# that is the full harness below, which needs the measurement corpus.
run_guard_step guard/mutation_harness.py python3 guard/mutation_harness.py --verify-anchors
if [ -n "${RUN_MUTATION_HARNESS:-}" ]; then
  run_guard_step --verdict guard/mutation_harness.py python3 guard/mutation_harness.py
else
  skip "the full mutation harness needs the measurement corpus this clone does not carry (set RUN_MUTATION_HARNESS=1 on a maintainer box); --verify-anchors above ran without it"
fi

note "2. CONTRACT AGREEMENT — do all surfaces state the same contract?"
run_guard_step guard/contract_agreement.py python3 guard/contract_agreement.py
echo "   A count written into prose is a surface too, and it does not recompute itself."
if [ "$RELEASE" = 1 ]; then
  echo "   RELEASE MODE: every count instrument must answer; a skipped one is UNMEASURED."
  run_guard_step guard/doc_count_drift.py python3 guard/doc_count_drift.py --release
else
  run_guard_step guard/doc_count_drift.py python3 guard/doc_count_drift.py
fi
echo "   So is a rendered image: the banner PNG must still match the SVG it came from."
run_guard_step guard/banner_render.py python3 guard/banner_render.py
echo "   And the published voice is a surface: this repo is written by one person."
run_guard_step --verdict guard/voice_check.py python3 guard/voice_check.py

note "3. GUARD UNIT GATES — do the guards themselves still behave?"
# Four live runner calls come from the outer suite; it and the workflow already run
# the full tree once. Nested children exercise only the cheap pytest seam.
# Without pytest the step below would exit 1 ("No module named pytest") and be counted as one real
# finding, so look first: a suite that cannot start is UNMEASURED, and RESULT repeats it.
pytest_missing=""
if ! python3 -c 'import pytest' >/dev/null 2>&1; then
  pytest_missing="python3 cannot import pytest, so NO guard unit test ran. Install it: python3 -m pip install pytest PyYAML (adopt/30_guards.md step 2 shows a route through a virtual environment)"
  printf '   UNMEASURED — %s\n' "$pytest_missing"
  roll 2 "pytest guard/tests/"
elif [ "${GUARD_RUNNER_NESTED:-}" = 1 ]; then
  echo "   GUARD_RUNNER_NESTED=1: pytest narrowed to guard/tests/test_runner_nested_seam.py"
  run_pytest_step guard/tests/test_runner_nested_seam.py
else
  run_pytest_step guard/tests/
fi

note "4. GUARD SELF-TESTS — every proof-carrying tool must prove itself"
run_guard_step guard/honesty_stop_gate.py python3 guard/honesty_stop_gate.py --self-test
run_guard_step guard/envelope_tap.py python3 guard/envelope_tap.py --selftest
run_guard_step guard/scrub_arm.py python3 guard/scrub_arm.py --selftest
run_guard_step guard/population_arm.py python3 guard/population_arm.py --selftest
run_guard_step guard/one_writer_gate.py python3 guard/one_writer_gate.py --selftest
run_guard_step guard/reconcile_gate.py python3 guard/reconcile_gate.py --selftest
run_guard_step guard/brief_scan.py python3 guard/brief_scan.py --selftest
run_guard_step guard/curation_gate.py python3 guard/curation_gate.py --selftest
run_guard_step guard/org_lint.py python3 guard/org_lint.py --selftest
run_guard_step guard/reader_record.py python3 guard/reader_record.py --selftest
run_guard_step guard/doc_count_drift.py python3 guard/doc_count_drift.py --selftest
run_guard_step guard/banner_render.py python3 guard/banner_render.py --selftest
run_guard_step guard/voice_check.py python3 guard/voice_check.py --selftest
run_guard_step guard/pytest_receipt.py python3 guard/pytest_receipt.py --selftest
# The PID binder's self-test needs a live child process and /proc. Where there is no /proc
# it returns 2 = UNMEASURED on its own, which is correct: the mechanism was not exercised.
run_guard_step guard/verify_running_build_pid.py python3 guard/verify_running_build_pid.py --selftest
# The roster arm is a TEMPLATE, so its proof is its gate rather than a --selftest flag: the
# gate runs the template unedited against fake rosters. Wiring the gate here keeps the
# "every proof-carrying tool proves itself" step honest for it too.
run_guard_step guard/tests/test_roster_check.py python3 guard/tests/test_roster_check.py
if [ -f detect_poison.py ]; then
  run_guard_step guard/fetch_gate.py python3 guard/fetch_gate.py --selftest
else
  skip "the fetch-gate selftest needs the adopter-supplied detector (detect_poison.py at the repo root)"
fi
# The passback teeth test needs an outbox that exists on THIS box. There is no default: a
# fallback would ship one machine's directory layout to every adopter, and a check aimed at a
# path that does not exist reads "outbox empty" — a clean-looking result for a check that was
# never aimed at anything.
if [ -n "${PASSBACK_OUTBOX:-}" ]; then
  export PASSBACK_OUTBOX
  PASSBACK_TEETH_FILE="$PASSBACK_OUTBOX/replies/${PASSBACK_TEETH_TARGET:-REPLY_example.md}"
  if [ -f "$PASSBACK_TEETH_FILE" ]; then
    run_guard_step guard/tests/teeth_passback_send_check.py python3 guard/tests/teeth_passback_send_check.py
  else
    echo "   PASSBACK_OUTBOX is set but no teeth target sits at \$PASSBACK_OUTBOX/replies (set"
    echo "   PASSBACK_TEETH_TARGET to a reply this box has already sent). This check WAS"
    echo "   configured and could not run: 2 = UNMEASURED."
    roll 2 guard/tests/teeth_passback_send_check.py
  fi
else
  skip "the passback teeth test needs PASSBACK_OUTBOX (an outbox directory on this box)"
fi
# The comms-filing check has no default root either: one machine's directory layout is not an
# adopter's, and a check aimed at a guessed path reads "nothing misfiled" — a clean-looking result
# for a check that was never aimed at anything.
if [ -n "${COMMS_ROOT:-}" ]; then
  run_guard_step guard/comms_filing.py python3 guard/comms_filing.py --root "$COMMS_ROOT"
else
  skip "the comms-filing check needs COMMS_ROOT (a comms directory on this box)"
fi

note "5. NEGATIVE CONTROL — the runner itself must be able to fail"
echo "   A committed, deliberately broken config MUST read as broken. If it reads clean, every"
echo "   green above is a light wired to nothing."
# The acceptance test lives in guard/negative_control.py, where it can be unit-gated against
# impostors. It used to be two lines here: non-zero exit AND the token appearing anywhere in the
# output — which `echo <token>; exit 13` satisfies, as does any crash that prints the config it
# just read. Both were measured being accepted as proof the runner can fail.
run_guard_step guard/negative_control.py python3 guard/negative_control.py

note "6. PUBLIC-BYTE SCRUB — no private material in public-bound bytes"
echo "   Two pattern classes: private material and quoted speech. A rule name generalizes;"
echo "   a quoted person does not — removal is the only fix, so the arm catches it pre-publish."
run_guard_step --verdict guard/scrub_arm.py python3 guard/scrub_arm.py --profile "${SCRUB_PROFILE:-adopter}"
if [ "${SCRUB_PROFILE:-adopter}" = "adopter" ]; then
  echo "   NOTE: adopter profile = the shipped generic baseline only. A maintainer with a private"
  echo "   overlay (kept OUTSIDE the repo) runs SCRUB_PROFILE=maintainer SCRUB_OVERLAY=<path>;"
  echo "   under that profile an absent overlay is CANNOT_CHECK (2), never a pass."
fi

note "7. LEG LIVENESS"
if [ "$WITH_CANARY" = 1 ]; then
  run_guard_step --verdict guard/leg_canary.py python3 guard/leg_canary.py
else
  run_guard_step guard/leg_canary.py python3 guard/leg_canary.py --dry-run
  echo "   NOTE: dry-run proves the WIRING only — no leg was probed, so this returns 2 = UNMEASURED"
  echo "   and 2 DOMINATES a violation. That is deliberate: until 2026-08-03 the dry run wrote"
  echo "   fabricated ALIVE state and reported a PASS, so the staleness check could never fire."
  echo "   Run with --with-canary (or the daily cron) for real liveness."
fi

note "8. REPO SHAPE — no stray files at the repository root"
echo "   Exception classes (skills/file-organization): tool-required anchors; runnable entry"
echo "   points named in the README; directories. Everything else at the root is a stray."
# UNCONDITIONAL on purpose, and it is not the same kind of step as the gated ones above.
# The fetch-gate and passback checks are OPTIONAL INTEGRATIONS: they need something an
# adopter supplies, and without it there is nothing to run. This one needs only a README,
# which every clone of this repository has — so there is no configuration to be absent and
# nothing to skip.
# WHAT IT LINTS: THIS repository's root, not an adopter's project. Point it at your own
# tree with ORG_LINT_ROOT=/path/to/your/repo (or --root); the exception classes travel, the
# subject does not. A green here says this repo's root is clean and says nothing about yours.
run_guard_step guard/org_lint.py python3 guard/org_lint.py --root "${ORG_LINT_ROOT:-.}"

note "RESULT"
# Compared once, before the difference itself is counted. More is as wrong as fewer. Only the sum is
# compared, so one step counted twice while another is gone still adds up.
accounted=$((n_ok + n_violation + n_unmeasured + n_skipped))
if [ "$accounted" != "$planned_steps" ]; then
  printf '   UNMEASURED — %s steps accounted for, %s planned\n' "$accounted" "$planned_steps"
  roll 2 "step accounting"
fi
# One machine-readable line, so the step accounting can be asserted instead of eyeballed.
printf 'steps: ok=%d violations=%d unmeasured=%d skipped=%d\n' \
  "$n_ok" "$n_violation" "$n_unmeasured" "$n_skipped"
case "$worst" in
  0) printf 'clean — executed steps returned success; optional steps skipped=%d\n' "$n_skipped" ;;
  1) echo "VIOLATIONS found (see above)" ;;
  2) echo "UNMEASURED — something did not get checked. Treat as worse than a violation." ;;
esac
# Last on purpose: the liveness dry run ends every default run with 2, and would hide this one.
[ -z "${pytest_missing:-}" ] || printf 'NOT THE EXPECTED UNMEASURED: %s\n' "$pytest_missing"
exit "$worst"
