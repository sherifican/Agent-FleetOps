# SPEC — leg_failure_class.py (classify a leg failure: TERMINAL vs RETRYABLE)

Status: Implemented. The classifier returns a verdict from sizes, elapsed time and exit status.

Write the file COMPLETELY at `../guard/leg_failure_class.py`.

## Why

The dispatch loop (`dispatch_video_research.sh:109-115`) is `for attempt in 1 2` with **no delay and
no classification** — every failure retried identically. Two measured costs:

- **2026-07-31:** kimi's Allegretto quota cap burned both attempts. The cap presents as `rc=1` with
  **empty stdout AND empty stderr**, failing in seconds. Retrying it is guaranteed waste.
- A **timeout** failure costs `2 × 1500s = 50 minutes` before failover fires — and failover to codex
  is the actual remedy, so every retry *delays the fix*.

Adapted from opencode's `packages/opencode/src/session/retry.ts:75` — *not retryable AND not 5xx →
stop*. Only that decision rule is adopted. Its header-driven timing and its 2s–30s
exponential backoff were rejected: the subprocess wrappers have no access to HTTP headers, and the
unit of work is a 5–25 minute CLI run, against which a 30-second cap is inert.

**A decision rule ports across architectures. Timing constants do not.**

## Public interface

    TERMINAL  = "TERMINAL"   # do not retry — fail over NOW
    RETRYABLE = "RETRYABLE"  # one more attempt is reasonable
    OK        = "OK"         # the artifact is good; nothing to do
    STOP      = "STOP"       # the leg refused; only with a stop reason or a text, see below

    @dataclass(frozen=True)
    class Verdict:
        outcome: str     # TERMINAL | RETRYABLE | OK | STOP
        reason: str      # human-readable, names the evidence that decided it
        signature: str   # short machine key, e.g. "quota-cap", "timeout", "short-artifact"

    def classify(*, rc: int, stdout_bytes: int, stderr_bytes: int,
                 artifact_bytes: int, elapsed_s: float, timeout_s: float,
                 min_artifact_bytes: int = 6000, stop_reason: Optional[str] = None,
                 text: Optional[str] = None, text_unread: Optional[str] = None) -> Verdict

    def main(argv=None) -> int   # CLI for the bash caller

Pure: no I/O, no clock, no network. `classify` takes measurements, returns a verdict.

This file describes the answers from the sizes. The last three parameters add STOP for a leg that refused;
[SPEC_leg_refusal.md](SPEC_leg_refusal.md) describes them. Without them nothing here changes.

## The rules, in evaluation order

1. **OK** — `artifact_bytes >= min_artifact_bytes`. A good artifact ends the question regardless of
   rc. *Judge the artifact, never the exit code* — see [research-team protocol, failure handling](../../specs/research-team-protocol.md#failure-handling);
   the observed instance here was grok exiting `rc=2` on healthy runs.
   signature `"ok"`. The size cannot show whether the end is missing. If the leg also used at least 95 % of
   its time limit, the reason says that the end may be cut; the outcome stays OK.

2. **TERMINAL / `"quota-cap"`** — `rc != 0` AND `stdout_bytes == 0` AND `stderr_bytes == 0` AND
   `elapsed_s < 60`. The observed Allegretto signature: fails fast and silent. Nothing to retry into.

3. **TERMINAL / `"timeout"`** — `elapsed_s >= timeout_s * 0.95`. A brief that exhausted its window
   will almost certainly exhaust it again; a second attempt costs another full timeout before the
   failover that actually fixes it. The 0.95 margin absorbs measurement slop.

4. **TERMINAL / `"no-such-command"`** — `rc == 127`. A missing binary never fixes itself.

5. **RETRYABLE / `"short-artifact"`** — the artifact exists but is under the minimum
   (`0 < artifact_bytes < min_artifact_bytes`). A genuine truncation/partial write; a retry can help.

6. **RETRYABLE / `"empty-with-output"`** — no artifact, but the leg produced stdout or stderr. It ran
   and said something; the failure may be transient.

7. **RETRYABLE / `"unclassified"`** — anything left. **Default to RETRYABLE, not TERMINAL.** Wrongly
   retrying costs one attempt; wrongly failing over abandons a leg that might have succeeded. The
   cheaper error is the retry, so unknown states retry once. Say `unclassified` in the reason so the
   gap is visible rather than silently absorbed.

**Where the third lane lives, and why it is two lanes.** The sizes cannot show the third lane: byte
counts and timings hold no word of the provider, so a refusal falls out of these rules as
`empty-with-output` or `short-artifact` and would be retried. Only the caller holds the stop reason and the
text. It can pass both, and a refusal is then STOP; an account restriction that is not the silent
quota-cap signature is still the caller's to read. It is two lanes, not one, because two different things
arrive looking identical and demand opposite handling:

- **Account or capability restriction** — quota cap, plan limit, model not enabled for this account.
  This is TERMINAL for the lane that hit it, and the request MAY be rerouted to another lane at once.
  Retrying in place burns the very window a reroute would have used.
- **SAFETY or CONTENT refusal** — the provider declined the request itself. This is STOP, not TERMINAL:
  it is never retried and never rerouted. Re-sending the same request to a different provider to get a different answer is
  circumvention, not failover. Stop, surface the refusal, and escalate to a human, who may decide the
  request itself was wrong.

Two misreadings are what this rule exists to stop. A green vendor status page is entirely consistent
with one's own account being capped; the status page reports the fleet, not the account. And a cap can
mimic a capability failure — empty output in seconds, or a budget message — and be misread as the model
being bad at the task, sending the caller chasing a quality fix for a billing fact. Keep failover a
multi-hop chain for exactly this reason: the failover target can be capped too.

`reason` must always name the evidence, e.g.
`"rc=1, no stdout, no stderr, failed in 4.2s — the quota-cap signature; retrying cannot help"`.

## CLI (for the bash dispatch loop)

    leg_failure_class.py --rc N --stdout-bytes N --stderr-bytes N --artifact-bytes N \
                         --elapsed 12.5 --timeout 1500 [--min-artifact-bytes 6000] \
                         [--stop-reason VALUE] [--leg-text-file PATH]

Prints one line: `<OUTCOME> <signature> <reason>`.
Exit codes so bash can branch with `if`: **0 = OK · 1 = RETRYABLE · 2 = TERMINAL**, and
**3 = STOP**, which only a caller that passes one of the last two options can get.

An exception inside the classifier prints one line, `CRASHED <exception type> <message> - no verdict
was reached; exit 1 keeps the retry`, and exits 1. `CRASHED` is not an outcome: `classify` never
returns it. It separates "a retry may help" from "the classifier broke", which the exit status alone
does not. The line is ASCII only, so that every standard output can encode it.

A character of a reason that the standard output cannot encode, for example the `—` where the output is
ASCII, is printed escaped (`\u2014`). It changes neither the outcome nor the exit status. Nor does the escape for a
CI log, which reads `##[error]` or `##vso[...]` as a command: a stop reason that holds one is shown with `\x5b` for the
bracket.

## Hard rules

- Pure, deterministic, never raises on odd input (negative or absurd values still return a Verdict).
- Missing/unparseable CLI args → a clear message and exit 1 (RETRYABLE), never a traceback: a broken
  classifier must degrade to the existing retry behaviour, not abandon the leg. The same holds for an
  exception anywhere else in the CLI, which says `CRASHED`.

## Verification

Gate: `../guard/tests/test_leg_failure_class.py` — do NOT edit it.

    cd .. && python3 -m pytest guard/tests/test_leg_failure_class.py -q

The bounds (6000 bytes, 60 seconds, 95% of the timeout), the printed words and the crash line are in
`../guard/tests/test_leg_failure_class_bounds.py`, which `mutation_harness.py` runs against the LF
mutations.

Must be fully green. Do not finish on red.
