# SPEC — leg_canary.py (an unexercised component must be asserted alive)

Status: Implemented. The canary probes legs and reports missing or stale evidence.

Write the file COMPLETELY at `../guard/leg_canary.py`.

## Why this exists

The grok leg was **dead for 15 days**. A sandbox change made its prompt file unreachable, so a 3-leg
dispatch quietly became a 2-leg dispatch. Nothing noticed, because in that window nobody dispatched to
grok — and a component that is never exercised can hide its own death indefinitely.

The generalised rule:

> **A component that is not exercised must be independently asserted to exist and be reachable, on a
> schedule, regardless of whether work is flowing through it.**

A daily synthetic dispatch per leg converts "silently dead" into "loudly dead within 24h."

## The rule that shapes the whole module

> **Judge the artifact, never the exit code.**

This rule is owned by [research-team protocol, failure handling](../../specs/research-team-protocol.md#failure-handling).

A leg can exit 0 having written nothing, and can exit non-zero having produced a perfectly good answer.
Both have happened here: kimi's quota cap presents as rc=1 with empty stdout AND empty stderr, and a
queue reported rc=0 for all 25 items while processing 13. So `probe()` decides ALIVE **only** by finding
the expected token in the response text. The exit code may be recorded as evidence; it must never be the
verdict.

## Public interface

    @dataclass(frozen=True)
    class Leg:
        name: str
        argv: list          # the command; the prompt is appended as the final argument
        timeout: int = 120
        disabled: str = ""  # operator's reason; non-empty means the leg is NOT probed

    @dataclass(frozen=True)
    class Probe:
        leg: str
        outcome: str        # "ALIVE" | "DEAD" | "UNMEASURED" | "DISABLED"
        evidence: str       # trimmed response excerpt or the failure reason
        rc: object          # the exit code, recorded but NOT the verdict (None if never ran)

    CANARY_TOKEN = "CANARY-42"
    CANARY_PROMPT = (
        "Reply with exactly one token and nothing else: the word CANARY, then a hyphen, "
        "then the result of multiplying six by seven."
    )

    # The accepted token must not appear in the prompt. An earlier version both
    # requested and accepted CANARY-OK, so echoing the prompt, including from a
    # wrapper's error path, could pass as ALIVE. The prompt now requests a trivial
    # computation whose answer is absent from the prompt, preventing that echo-only
    # false positive.

    LEGS = [ Leg("kimi", ["kimi-cli"]), Leg("grok", [...]), Leg("codex", [...]),
             Leg("gemini36", [...]) ]

    def probe(leg: Leg, *, runner=None) -> Probe
    def probe_all(legs=None, *, runner=None) -> list
    def load_state(path) -> dict
    def read_state(path) -> tuple[dict, str]   # (state, "bootstrap" | "ok" | "corrupt")
    def save_state(path, state) -> None
    def unmeasured_stamps(state, legs, *, now) -> list   # [(leg name, why)]
    def stale(state, legs, *, now, max_age_hours=26) -> list
    def run_record_path(state_path) -> str
    def record_run(path, now) -> None
    def main(argv=None) -> int

`runner` is `Callable[[list, str, int], tuple[int, str]]` returning `(rc, stdout_text)`. Defaulting it to
None means "use the real subprocess runner". **Every test injects a fake runner**, so the module must be
fully exercisable with no network and no cloud spend. A guard you cannot test offline will not be tested.

## probe() semantics

    ALIVE       CANARY_TOKEN appears in the response text (case-insensitive, whitespace-tolerant)
    DEAD        the runner returned, but the token is absent — INCLUDING when rc == 0
    UNMEASURED  the runner raised, timed out, or the command does not exist
    DISABLED    the roster carries an operator's reason for this leg; the runner is never invoked

`DEAD` and `UNMEASURED` are different: DEAD means a probe ran and got a wrong answer (the leg is broken);
UNMEASURED means the probe could not run (the probe is broken). Conflating them sends you debugging the
wrong system — a sibling team burned a day on three false reds that were all broken measurements.

`DISABLED` is a fourth outcome and it is decided by the OBSERVER, never by the leg: a non-empty
`Leg.disabled` (the operator's reason, e.g. `"parked 2026-09-04: rate cap; grok covers"`) is checked
before any command runs, `evidence` is that reason, `rc` is `None`, and the leg's last-alive history
is frozen, not refreshed. A wrapper that prints `LANE DISABLED` or exits with a special code while the
roster says enabled has answered wrongly — that is `DEAD`, exactly as any other wrong answer. A guard
whose job is to be believed cannot let the thing it watches write its own exemption: the ALIVE token
is the only thing a leg's output can prove, and only in the positive direction.

A third distinction sits one level below those two, on the state file rather than on the probe:
ABSENT and CORRUPT are not the same either. A missing state file on a first run is BOOTSTRAP —
not a fault, not UNMEASURED, and it is written normally by the first ALIVE probe. A state file
that exists and will not parse is UNMEASURED for the state: the run says so in its own line,
preserves the unparseable bytes beside the original before doing anything else, and never writes
over them on a tick that measured nothing. Collapsing the two makes a destroyed accumulator
print the same staleness line as a fresh install, which is the one reading that stops anyone
looking.

A missing state file has two causes, and the state file cannot tell them apart, because only a live
leg writes it: the canary never ran, or it ran and no leg was alive. Every real run with a selection,
even if all selected legs are disabled, writes `{"last_run_seq": <int>}` to `<state path>.last-run`. It writes a new
file and renames it over the old record, so a run that dies while writing leaves the old record whole,
and a record linked to the state file cannot change that file. A dry run
writes nothing there either. With no state file and no run record the run says BOOTSTRAP. With a run
record it says `NOT THE FIRST RUN` instead. A run record that cannot be read, or cannot be written,
is UNMEASURED for the run (exit 2); a readable state file does not need the record, so it is not
read then. With an empty roster and no `--legs`, a real run says no leg is configured, exits 2 and
writes no record.

`evidence` for a DEAD leg must include the first ~200 chars of what came back instead, so a human can
tell a quota message from a crash from an empty string without re-running anything.

The default runner returns stdout as the artifact. When stdout is empty or whitespace it returns stderr
instead, prefixed `<stderr> ` so the reader knows which stream it was — a refusal written to stderr (a
quota cap, an auth refusal, an operator's disable notice) reaches `evidence` instead of collapsing to
`<empty response>` while the cause sits on the stream that was thrown away. Fake runners in tests are
unaffected; the substitution lives in the one function that touches a subprocess. For the wrappers that
answer through a response file, the same rule applies to the file: a file with content is the artifact; an
absent, empty, or whitespace-only file falls through to the streams, so a wrapper that touches its file and
then refuses on stderr is not read as `<empty response>`.

## Staleness

State file is JSON: `{ "<leg>": {"last_alive_seq": <int>} }`. The run record is a separate file
(above), so the form of the state file has not changed.

Use an INJECTED integer clock, not a wall clock: `stale(state, legs, *, now, max_age_hours=26)` where
`now` is an integer hour counter supplied by the caller. `main` derives it from the real clock exactly
once and passes it down. This keeps every other function deterministic and testable — the same reason
`stage_ledger` forbids a clock in its core.

`stale()` returns the sorted list of leg names whose `last_alive_seq` is missing or older than
`max_age_hours`. A leg that has NEVER been alive is stale — absence of evidence is not evidence of
health, and a fresh state file must not read as a clean bill of health.

A stamp later than `now` is no age. Compared as one it is negative, so the leg would count as fresh
until the clock caught up, however long it had been dead. `unmeasured_stamps()` returns each enabled
leg whose stamp lies more than one hour (`CLOCK_TOLERANCE_HOURS`) after `now`, and each whose entry
holds something other than a whole number (`true` and `false` are none); `stale()` leaves both out, and `main` prints
`UNMEASURED: the last-alive stamp of <leg> ...` and exits 2. The tolerance is the smallest step of
the counter: a clock set back by seconds can cross an hour boundary, and a stamp written moments ago
then reads one hour ahead. A stamp within it counts as fresh and is shown as `0h ago` at most, never
as a negative age. `main` judges the stamp it loaded, before a live probe replaces it, so a leg that
is alive again reports the bad stamp once, and a leg that is not keeps reporting it.

A leg the roster has disabled is never stale: its history is frozen, not judged. Re-enable it and
the ordinary rule applies again from its last recorded alive tick.

Default 26 hours (not 24) so a daily cron does not false-alarm on ordinary jitter.

## main / CLI

    leg_canary.py [--state PATH] [--legs a,b] [--max-age-hours N] [--dry-run]

`--dry-run` uses a built-in fake runner that always returns the token — it exercises the wiring without
spending a cloud call, and must be clearly labelled as such in the output so a dry run can never be
mistaken for a real probe. A dry run writes nothing, no run record either: it reports a corrupt state file and leaves the
copy beside it to a real run.

Print one line per leg: `<outcome padded> <leg>  rc=<rc>  <evidence excerpt>`.
Then a `STALE: <leg> (last alive <n>h ago | never)` line per stale leg.

Exit codes:

    0 = every probed leg ALIVE and nothing stale
    1 = any DEAD or any stale leg
    2 = any UNMEASURED (a probe, the state file, a last-alive stamp, the run record), or every
        selected leg DISABLED (nothing was probed; printed as
        `DISABLED ONLY: no active leg was probed -> UNMEASURED`)

Exit 2 dominates: if a leg could not be measured, it is unknown whether the others' results are
meaningful.

Update state only for legs that probed ALIVE. Never write a "last alive" for a DEAD or UNMEASURED
probe — that would launder a failure into the health record, which is the same laundering problem a
stored baseline has. A corrupt state file is rebuilt only from a successful acquisition, and only
with the unparseable bytes kept beside it; an UNMEASURED or DEAD tick freezes the state file
exactly as it freezes a value. A state file that is there and cannot be read (its mode, or a directory
of that name) leaves no bytes to keep, so the run says so, writes nothing in its place and ends with 2.

## Hard rules

- No network in any function except the default real runner.
- `probe()` must never raise; every failure becomes UNMEASURED.
- A leg's own output or exit code never disables it. Only the roster can, and the roster is the
  operator's, read before any command runs.
- The canary prompt must stay trivially cheap — no tools, no extra context — and the accepted
  token must not appear in it.

## Verification

Gate: `../guard/tests/test_leg_canary.py` — do NOT edit it.

    cd .. && python3 -m pytest guard/tests/test_leg_canary.py -q

Must be fully green. Do not finish on red.
