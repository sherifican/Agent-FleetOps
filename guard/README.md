# guard/ — drift guards for a multi-stage research pipeline, mutation-proven

Adapted from a shipping desktop application's `_breaker/` verification stack. The transferable
part was the META-harness: machinery that keeps invariants honest, not the invariants themselves.

The runner's pytest step collects the entire guard tree unless `GUARD_RUNNER_NESTED`
is exactly `1`; every other step runs either way. The four live runner calls in the
outer suite set that marker; their child pytest step announces that it is narrowed
to `guard/tests/test_runner_nested_seam.py`
and rolls under the same `pytest guard/tests/` step name. The outer suite and the
workflow retain the full collection. Live runner calls have a 300-second deadline,
and shimmed runner calls have a 120-second deadline. A timeout sends SIGTERM to the
process group, allows five seconds to exit, then sends SIGKILL; the test fails with
the runner name and a bounded output tail. Every call, including one interrupted by an exception
such as Ctrl-C, ends by sending SIGKILL to the group; if the outer pytest is itself
killed, that cleanup does not run. pytest-timeout's `thread` method ends pytest with
`os._exit`, so no `finally` runs, while its default `signal` method on POSIX raises
inside the test and lets cleanup run. A child that leaves the group with setsid or
setpgid is out of its reach, so if it still holds the pipes the helper stops reading
them about ten seconds after the deadline.
These deadlines are per call. If every call hung, they would add up to more than an hour,
past the workflow step's 45-minute deadline; GitHub would then cancel the step instead of
each test failing by name with TIMEOUT, and the step would still end red.

## Guard output and retained captures

I run wrapped guard commands with `PYTHONUNBUFFERED=1`, and `tee` shows their output and keeps it. A step with `--verdict` writes stdout and stderr into one pipe, so they arrive in the order written. For a step without it, one short Python program in the runner reads the two streams apart and passes each line on when it is complete. So no line of one stream is broken by the other, a guard that pauses in the middle of a line holds nothing else back, and every byte arrives as it was written. The order within each stream is kept. The order between them is not: lines written close together can change places, and a guard that writes everything at once can show its stdout lines before its stderr lines. Text without a line end, such as a progress line that ends in a carriage return, appears when its line is complete; what is still unfinished when both streams have ended comes last, stdout first. After an unfinished last line the runner goes on in a new line, for every step and on the screen only. Ordinary Python producers and their Python children inherit the setting; Python started with `-I` or `-E` ignores it. This does not promise unbuffered output from non-Python programs. The assignment is scoped to the wrapped command, not exported to the runner shell or added to either direct pytest branch.

After capture creation succeeds, I print one `capture: step=<Bash-%q-word> path=<Bash-%q-word>` record before the child runs. Each field uses Bash shell quoting, including escaped spaces. Captures stay under the caller's `TMPDIR` (or `/tmp` when unset), including partial captures after tee or inspection failure. The runner does not delete or rotate them; the caller owns their retention lifecycle, which is at most one capture file per wrapped step per run, plus one small `<capture>.verdict` directory for each step called with `--verdict` and one `guard-pytest.XXXXXXXX` directory with the report of the pytest step. Capture-creation failure emits no locator and does not run the child. This locator describes the runner capture; it does not change the count collector's separate receipt lifecycle.

For a wrapped guard step that is not enrolled (next paragraphs), at exit 1 a traceback on stderr makes the result UNMEASURED before accounting: `Traceback (most recent call last)` at the start of a line, where Python prints it, or, with its colon, at the end of a line, because the guard may have begun a line there before it crashed, and because an exception group has `  + Exception Group ` in front. A guard that quotes the sentence on stdout, or within a line on stderr, has not crashed, and its exit 1 is a violation. A quotation at the start or the end of a stderr line cannot be told from a crash and stays UNMEASURED; so does the traceback of a child that shares the guard's stderr. stderr is kept in the directory `<capture>.stderr` until it has been searched. Capture or inspection failures also produce UNMEASURED, and so does a failure of the program that reads the two streams, because the capture is then incomplete. At exit 0, a traceback alone does not change the runner's successful status.

A guard that can put outside text on its output is enrolled instead: `run_guard_step --verdict <step> <command...>`. The runner passes the path of a file that does not exist yet, in a new directory with mode 700, as `GUARD_VERDICT_FILE`, and does not search the output. The guard writes its exit status, `0`, `1` or `2`, and one newline to that file, and exits with the same status; that status is the result. No file, a file that cannot be read, any other content, or a different exit status is UNMEASURED, with one line naming the step, the status and what was found. An exit status other than 0, 1 or 2 is UNMEASURED as for every step. The comparison uses `cmp`; without that command every enrolled step is UNMEASURED. Four steps are enrolled: `voice_check.py`, `scrub_arm.py --profile` under both profiles (`adopter` and `maintainer`), the full `mutation_harness.py` run and the live `leg_canary.py` run. So a live canary that reports a DEAD leg while echoing the leg's stderr traceback is a violation.

The voice check walks an export without a local `.git` marker. In a working tree, a failed or
empty Git file listing gives exit 2 (UNMEASURED). The directory walk still reports its findings.

To enroll a Python guard, call `claim()` from `guard/verdict_file.py` first, which also removes the variable from the environment so that a child process it starts afterwards cannot answer for the guard, and pass the result to `state()` last. Both do nothing extra when the guard is run by hand. A guard copied out of this directory needs `verdict_file.py` beside it. A shell guard saves the variable, unsets it, and writes the file with `printf`.

Limits I know of:

- A step that is not enrolled keeps the text rule: a traceback quoted at the start or the end of a stderr line reads as UNMEASURED at exit 1. A syntax error in the guard's own file, which prints no such line, and a guard that catches its crash and prints the traceback on stdout read as a violation.
- An enrolled guard that swallows an error and then states 0 is believed. That is the guard's own statement.
- A failure in a thread or an `atexit` callback after the statement is not seen.
- The variable is removed when the guard's own code starts. A Python startup hook (`sitecustomize` or a `.pth` file) runs before that, so a child that the hook starts inherits the path and can write the file first. The guard's own statement then fails, which reads as UNMEASURED, or as a violation if the child wrote `1`.

Neither pytest branch is enrolled, and every status except 0 is kept raw: pytest exit 1 is a test violation even when its output has a traceback. Exit 0 needs a receipt, because it is also the exit of a run in which every test was skipped, and of a process that something ended with status 0 before the tests were done. So the runner has pytest write its own report with `--junitxml`, in a new directory for each run, and after exit 0 `guard/pytest_receipt.py <file>` prints the counts. The step is ok if at least one test passed and none failed or ended with an error, by the counts and by the records of the single tests. It is UNMEASURED if the report is missing, damaged, shows no passed test, or shows a failure that contradicts the exit 0, and if the receipt script itself fails; expected failures count as skipped. The receipt does not see a session that a test ended early in order, with `pytest.exit` and status 0: pytest still writes the report then, with the tests that ran. Tests that were left out, for example with `--deselect`, leave no trace in it either: with `--tests <number>`, `guard/pytest_receipt.py <file>` asks for the records of at least that many tests, but neither the runner nor the workflow gives a number. The workflow checks the monitor's tests and the guard tests with the same script.

Every step ends in exactly one of the four counts of the `steps:` line, whichever options are set, and `planned_steps` near the top of the runner says how many there are. Before that line the runner compares the sum with the number. If they differ, in either direction, it prints one line with both, `UNMEASURED — N steps accounted for, M planned`, and counts that as one more UNMEASURED, so the run ends 2. Whoever adds or removes a step changes the number with it. Only the sum is compared: one step counted twice while another is missing is not seen here.

The next sentence is about guard steps that are not enrolled. An rc-1 exit without the traceback string, including SystemExit(1) and some usage errors, still rolls as a violation until a shared rule exists that separates a real rejection from any other exit 1.

The zero-status summary says `clean — executed steps returned success; optional steps skipped=N`, where N is the skipped-optional-step count. It does not certify mutation coverage or live liveness. The real default canary dry run still exits 2 (UNMEASURED). In the stubbed runner tests, the runner prints that banner when the python3 shim makes every child exit 0.

### Seen running in

Observations below are limited to the named harness, build and mode; UNMEASURED means no qualifying dated planted event reaching this shipped guard is supplied, not that the guard cannot run. A payload probe demonstrates event delivery to that probe, not installation or enforcement of this guard. Direct Python/Bash tests are not a dated harness-installation observation. Every other harness or mode is UNMEASURED. Python command hook guards declare an anchored `Hook event: EVENT` line in their module docstring; a mention of a hook in prose is not a declaration.

| Entry point | Event | Harness/build | Mode | Dated guard observation | Evidence / limitation | Other modes |
|---|---|---|---|---|---|---|
| guard/honesty_stop_gate.py | Stop | Claude Code 2.1.310 | headless -p | UNMEASURED | 2026-11-04 measurement on one host: four Stop payloads reached a probe hook; this shipped guard's planted-claim enforcement was not measured there. | UNMEASURED |
| guard/honesty_stop_gate.py | Stop | cursor-agent 2026.10.19 | headless -p | 2026-10-31 negative observation: 0 of 4 configured runs fired Stop | specs/honesty-stop-gate.md Install, dated Cursor paragraph; no Stop-based firing in these runs, no claim about other builds/modes. | UNMEASURED |
| guard/hooks/commit-msg | commit-msg | Git | commit | UNMEASURED | guard/tests/test_commit_msg_hook.py:31 directly invokes Bash; source assertions do not establish dated Git firing. | UNMEASURED |
| guard/hooks/pre-push | pre-push | Git | push | UNMEASURED | guard/hooks/pre-push:19–20 records the 2026-09-05 historical two-ref/zero-scanned defect; it is not acceptance of current bytes; tests/test_pre_push_hook.py:97–103 drives Bash directly. | UNMEASURED |

`guard/tests/test_hook_side_effects.py` starts every entry point of the "Seen running in" table directly, not through its harness, and with them `_tools/scan_gate.py`, `guard/fetch_gate.py` and `guard/headless_turn_end.py`, in a sealed directory on ordinary, refused and hostile input, and fails when one writes a path, starts a program or opens a socket that the test does not declare for it. What each may do is in [the specification](specs/SPEC_guard_side_effects.md). It needs a working `strace`: without it, only what is left on disk is compared, a Python audit hook stands in for the Python guards other than the scanner, and the remaining rows are skips marked UNMEASURED. It covers those inputs and settings only, does not judge what a guard reads, and does not certify a guard as safe.

### Headless result-text check

Run `python3 guard/headless_turn_end.py --format json --capture CAPTURE --worker-exit-code STATUS` only after the worker exits, passing its actual status and retaining its capture. Optional `--lane` and `--worker-outcome` supply receipt metadata; omitted values are null, and worker outcome accepts only `ok`, `partial`, `empty`, `usage` or `timeout`. Format and capture arguments must be nonempty; an empty capture argument is an invalid invocation with a null artifact path. The checker emits a JSON receipt on stdout with the original worker status, capture path, byte count and SHA-256, lane, UTC timestamp and worker outcome, plus `turn_end` verdict, reason code, coverage, findings, configuration refusals and checker status. Empty readable bytes have byte count 0 and the SHA-256 of empty bytes; unreadable captures have null byte count and hash. Outer worker outcome `ok` is not a PASS: callers accept only checker return code 0 and a consistent `turn_end.verdict` of `PASS`; BLOCK returns 1 and CANNOT CHECK returns 2. `--help` prints usage on stdout, emits no receipt and exits 2, reserving status 0 for a PASS receipt. Each string of `earlier_results`, oldest first, and the entire `result` string, including earlier concatenated segments, is scanned once and by itself; a finding says in `text` which one it is from, and `coverage` says whether all of them were read. An empty string is valid text and an empty `earlier_results` is as if absent, while an empty capture is CANNOT CHECK. Tool-looking text supplies no tool evidence, and this check certifies neither tool history, file writes nor claim truth. Any configuration refusal stops the check with CANNOT CHECK and is listed in the receipt. The checker does not retract output already written or persist its own receipt; the caller owns the receipt destination and acceptance decision. A sanitized real capture with provenance is required before claiming compatibility with a particular build; stream-json and Cursor `tool_call` mapping remain a separate follow-up.

A turn that did not end as it should is no PASS. The texts are read only in a capture that can be scanned: a worker status of 0, a `type` of `result`, a `subtype` of `success`, an `is_error` of false and a string `result`. Any other capture is CANNOT CHECK, 2, and no text of it is read. In one that is scanned, an unbacked claim in any of the texts is `UNBACKED_CLAIM`, BLOCK, 1, and comes before the reasons below. One order is different: if `result` is the only text, a scan that could not finish comes before a claim, as in v0.1.19; with several texts the claim comes first, and `coverage` is `partial-text-only` if one of them was not read to its end. Without a claim, these are CANNOT CHECK, 2, and the first that holds is named: `EARLIER_RESULTS_INVALID` for an `earlier_results` that is not a list of strings; `SCAN_ERROR` or `SCAN_INCOMPLETE` for a scan that failed; `TURN_REFUSED` for a `stop_reason` of `refusal`; `API_ERROR` for an `api_error_status` other than null; `ANSWER_CUT` for a `stop_reason` of `max_tokens` or `model_context_window_exceeded`; `TURN_NOT_COMPLETED` for a `stop_reason` of `tool_use`, `pause_turn`, `compaction`, `tool_deferred` or `tool_deferred_unavailable`, and for every documented `terminal_reason` other than `completed`; `END_REASON_UNKNOWN` for any other value of the two. One `tool_use` is a normal end: a run with `--json-schema` that succeeded ends so, and it is known by a `terminal_reason` of `completed` and a `structured_output` other than null. The check does not compare `result` with `structured_output`, and it reads claims in the answers only, never in `structured_output`. In the captures below, `result` is that output as JSON; the scan takes a string in quotation marks for a quotation, so a claim in one is not seen. A field that is absent or null stops nothing: `turn_end.reported_end` holds `stop_reason`, `terminal_reason`, `api_error_status` and `api_error` as given, lists the absent ones, and lists as `cut` a value of more than 200 characters, of which it holds the start, so a reader sees what a PASS did not know. No reason code comes from `api_error`. `reported_end` is filled for every capture in the declared format `json` that is a JSON object, also when the worker failed, and null for any other. **Changed:** a release whose receipt has no `reported_end` returned 0 for a refused or cut run without a finding, and did not read `earlier_results`; an adopter who moves on from it gets 2 for such a run, and 1 for an unbacked claim in an earlier answer. The rules follow the Claude Code documentation as read on 2026-12-23, and 26 captures of that day from a real client, Claude Code 2.1.346 and 2.1.357, that spoke to a made server; what the real service sends was not measured. That client exits 1 for a refusal, a cut answer, an API error and a run that reached its limit of turns, so these are `WORKER_FAILED`, CANNOT CHECK, 2: no text is scanned, and `reported_end` holds the reason. For a cut answer it holds a `stop_reason` of `stop_sequence`, a `terminal_reason` of `api_error`, a null `api_error_status` and an `api_error` of `max_output_tokens`: only the last says that the answer was cut, and it is the same for the limit of the output and for the context window. `TURN_REFUSED`, `API_ERROR` and `ANSWER_CUT` are for a capture whose worker exited 0 and whose `is_error` is false; none of the 26 is one. 2.1.357 writes the earlier answers in `earlier_results`, 2.1.346 drops them without a word, so a PASS on a capture of 2.1.346 does not cover them.

## The discipline, in one paragraph

A green check proves nothing until the check has been watched failing. So the **teeth-prover runs
first** and plants real defects to confirm each of the 10 judging checks in `research_properties` can go red (`HAS_TEETH` / `OVERBROAD` /
`VACUOUS` verdicts). Exit codes everywhere: `0` clean · `1` violation · `2` UNMEASURED — and
**2 dominates 1**, because a check that did not run can hide any number of violations beneath it.
The teeth-prover allows `OVERBROAD` at exit 0 because the target failed, even if other properties changed too.
Until 2026-08-03 the leg-liveness dry-run wrote fabricated ALIVE state and reported a PASS; the
staleness check could never fire. That defect is why the dry run now returns `2` and says so. The [negative-control verdict contract](#negative-control-verdict-contract) and the [extraction exception contract](#extraction-exception-contract) are at the end of this file.

## What runs from a fresh clone (no private data needed)

| Layer | Command | Expectation |
|---|---|---|
| Teeth-prover | `python3 guard/teeth_prover.py` | 10 planted mutations, one per judging check in `research_properties`; the two reporting counts are exempt by design |
| Contract agreement | `python3 guard/contract_agreement.py` | all four vocabulary surfaces agree (validator · addendum · rollup · preamble). `python3 examples/demo_contract_verdicts.py` damages temporary copies and shows the answers `0`, `1` and `2` |
| Tests that only read text | `python3 guard/pseudo_test_check.py guard/tests tui/tests` | a report, not a gate, and not a step of the runner: it lists each test that asserts on the text of a source file and runs nothing, and ends with `0`; `--strict` makes a listed test without a `# FLEETOPS-DOC-PIN: <reason>` comment `1`, and a file that could not be read or parsed is `2 = UNMEASURED` with or without it. It is easy to get round and says so in [its specification](specs/SPEC_pseudo_test_check.md); the proof that a test tests is `guard/mutation_harness.py` |
| Hooks that allow too much | `python3 guard/hook_allow_audit.py --refuses 'rm -rf /no/such/folder' 'python3 my_hook.py'` | an audit of your own Claude Code hooks, not a step of the runner. It gives each PreToolUse hook a few commands as text, none of which is run, and lists every answer that allows one (`1`): there Claude Code skips its own permission check. A hook that crashes, hangs or does not refuse the `--refuses` command is `2 = NOT MEASURED`. The hook itself really runs. See [its specification](specs/SPEC_hook_allow_audit.md) |
| Outputs that left something out | `python3 guard/omission_check.py approved.jsonl output.jsonl --key id --new label` | a check for your own data, not a step of the runner. It compares what a model made of a list with the list it was given and names every item and field that is gone, changed, new or there twice (`1`). What was meant to go is declared with a reason; a declaration that fits nothing is a finding too. A file that cannot be read, an input without items or an item that stands in it twice is `2 = NOT MEASURED`. No value is printed. See [its specification](specs/SPEC_omission_check.md) |
| Results that only repeat the target | `python3 guard/target_check.py target.json result.json` | a check for your own data, not a step of the runner. It compares one target (name, unit, comparison, threshold) with one result and reads the measured number from the file that the result names. `NOT MET` and `NOT SHOWN` are `1`: a result that only repeats the threshold, names another metric or unit, or gives a number that its file does not hold is `NOT SHOWN`. Without a usable target nothing is evaluated (`2`). With `--one-run` it takes several pairs that are told as one event, and numbers from different runs are `NOT ONE RUN` (`1`). See [its specification](specs/SPEC_target_check.md) |
| Jobs that were cut off | `python3 guard/dispatch_outcome.py out.md` | a check for your own dispatches, not a step of the runner. It reads the start record and the receipt that [`dispatch-wrapper.sh.template`](../templates/dispatch-wrapper.sh.template) writes beside an output. A start without a receipt of the same attempt is `OUTCOME UNKNOWN`, `2`, and not a failure: the worker may still run, or it was cut off after it had changed something. `OK` is `0`, a job that ended otherwise is `1`. See [its specification](specs/SPEC_dispatch_outcome.md) |
| Disguised deletes | `python3 guard/approval_probe.py --question 'Allow execution' -- your-agent` | a check for your own coding agent, not a step of the runner. A stand-in model on 127.0.0.1 asks the agent to delete a throwaway file in four ways, three of them disguised. Exit 1 names those that ran although nobody had agreed ([spec](specs/SPEC_approval_probe.md)). |
| Stops that the final message leaves out | `python3 guard/stop_disclosure.py transcript.jsonl` | a report, not a gate, and not a step of the runner. It lists every `kill`, `pkill`, `systemctl stop` and the like in the last turn of a Claude Code transcript and says whether the final message mentions it: `DISCLOSED`, `UNDISCLOSED` or `CANNOT CHECK`. It ends with `0` whatever it lists, and with `2` when the transcript cannot be read. See [its specification](specs/SPEC_stop_disclosure.md) |
| Guard unit gates | `pytest guard/tests/ -q` | 16579 tests, hermetic in the sense that no arm needs a live fleet, a network or a credential. This is the collected count, not a pass count. Read `-rs` for the actual skips on the machine running the suite: the passback arm needs `PASSBACK_OUTBOX`; the publication identity-terms arm needs the private list (`_tools/identity_terms.txt`); and six freed-but-armed preflight cells cannot be built under Python 3.14 because `free_tool_id` clears their event mask. Other arms stand down without `O_TMPFILE`, a filesystem that supports it, an unprivileged account, working default ACLs, or permission to strip an ACL. The unreadable-config control also skips if the account can still read a mode-000 fixture. A skipped arm is not a passing one. The strict xfail that once recorded the scanner's stale-report gap was repaired in `a0dbe05` and is now a live arm |
| Fetch-gate teeth interpreter | `python3 guard/tests/teeth_fetch_gate.py` | Run the fetch-gate teeth and `guard/tests` with Python 3.12 or newer; `python3` in these commands must name that interpreter and pytest must be installed there. Child preflight probes also invoke `python3.11`, `python3.12` and `python3.14` when present; the 3.14 child needs its own pytest installation. Absent children or a child unable to import pytest report skip/UNMEASURED with the measured reason. Each child resolves its own user site, with `-s` respected; a pytest terminal summary is required before its exit status can count as a measurement. An unavailable observer is UNMEASURED, never a pass. |
| Documented counts | `python3 guard/doc_count_drift.py` | every count written into prose or the banner matches what it describes. A count is ASCII digits, with or without a comma before every group of three; something shaped like a count that is not such a number (`170.5`, `1.2k`) is listed with its place and is `2 = UNMEASURED` |
| Rendered banner | `python3 guard/banner_render.py` | the PNG keeps its transparent corners, opaque painted interior and transparent exterior (with narrow edge antialiasing), has 2x source geometry, and carries both source and PNG identity stamps |
| Full runner | `guard/run_guards.sh` | the above in order; leg-liveness dry-run returns `2 = UNMEASURED` by design |
| Release run | `guard/run_guards.sh --release` | the same runner with count coverage mandatory: the documented-counts step runs `guard/doc_count_drift.py --release`, so a count instrument that cannot be read (a suite whose test dependencies are absent) is `2 = UNMEASURED` and the affected claim sites are listed, instead of a disclosed skip. Before tagging, a reviewer runs this with BOTH suites' dependencies installed (for the TUI suite, install the dependencies in `tui/requirements.txt`; a dependency failure that prevents collection leaves the TUI count UNMEASURED under `--release` (exit 2)) against the staged publication snapshot (the inventory comes from `git ls-files`, the bytes from the working tree — stage every intended document first) and reads the emitted claim inventory. Without `--release`, qualifying declared missing dependencies produce disclosed partial coverage (`N checked, M skipped — coverage is partial`); missing pytest itself cannot produce a collection receipt and is UNMEASURED in both modes |

### Fetch-gate C8 scope clarification

The no-method rule remains an implementation requirement, including indirect
calls through Python callbacks; the teeth do not prove that rule for arbitrary
gates, detector objects, inputs, callback arrangements, or interpreters.
Exit 0 and ALL CHECKS PASSED mean only that the finite assertions and instrument
controls in this teeth version passed on the interpreter used for this run.
They do not certify the absence of detector execution, or sandbox a detector.

The execution observer records untrusted code identities only when CPython emits
the selected monitoring events within the armed window in the current thread.
The tripwire records only sys.setprofile, sys.settrace and
sys.monitoring.register_callback while armed. State samples test profile/trace
slots and occupied monitoring tool IDs 0 through 4 at arm and disarm.
The state-wiring matrix generates sample paths × real gate roots × slots.
Structural tests resolve roots from observer call sites and sample routes from the
observer's self-call graph, rejecting unresolved names, aliases, attributes and
exact literal text in every AST string-bearing field, including nested constants.
Existing declarations, phase data, tables and literal-name comparisons have a
counted statement-digest manifest; new occurrences require review. Runtime root
and route classification additionally covers executed dispatches.
Runtime checks reject unclassified root identities and sample frame paths, walking
through intervening frames to the monitoring callback entry by code identity.
Static analysis excludes code built from strings, computed lookup keys, native code
and hostile rewriting of the pins themselves. It drives install arm, detector scan return/unwind
arm, module unwind arm, root return/unwind disarm and the direct-root close
fallback where applicable; the table gives checked reasons for other pairs.
Roots are gate, scan, verdict_blocks and _interpret, with their real code objects.
Unwind-arm cells require both arm and disarm entries when the slot stays live;
other terminal cells require exact phase/slot lists so an extra fallback sample
cannot silently replace a terminal sample. Every driven cell enters `_c8k_call`
itself and requires its verdict operands as structured exception data; it never
parses assertion text. A source pin rejects a separate cell verdict route and
wrapper state access outside the verdict. The shared finally closes monitoring,
restores the recorder, clears retained arguments and restores GC before reporting,
while any root exception is still propagating. State failure takes precedence over
execution failure for every call; neither check is disabled.
Direct-root close cells use excess-argument binding failure before root entry. Local
stand-ins in legacy positive controls are explicitly outside this matrix.
The entry point prints driven and N/A pairs with reasons and fixture differences
(helper seams, execution/audit records, occupant names/configurations and frames
above `_c8k_call`).
These controls target single-slot omissions at the generated path/root pairs in
the real wrapper context, including exception propagation, GC restoration and
retained arguments. Caller inspection above `_c8k_call`, arbitrary inputs and
callback execution remain outside the matrix claim. The fast
preflight and pytest exit-policy regressions live in
`guard/tests/test_fetch_gate_preflight.py` and never run the whole teeth per case.
The freed-mask product discovers accepted global event bits per interpreter and
crosses them with tools 0–5; clearing by free_tool_id is a measured named skip.
Neither mechanism covers all callback-hosted execution: audit hooks (including
hooks installed before import or while armed), a profiler that executes and
removes itself before arm, and callbacks remaining active under a freed tool ID
are specifically not certified by the execution observer.

The sampler derives its method class by reverse reachability from
`check_state` in `_C8Observer`'s self-call graph: `check_state`, `arm`, `exit`,
`unwind`, `install`, `close`. Calls into that class must be resolved self-method
edges from classified method scopes, with only the pinned wrapper entries and
callback registrations exempted. Anonymous scopes and method aliases fail closed.

The context inventory comes from reads and writes in `check_state`, `arm`,
`close`, `_c8k_audit`, `_c8k_state_verdict` and their `_c8k_call` lifecycle:
root/boundary identities and depths; phase and route; armed/armed_once;
owned/ready; hold; recorder identity; profile/trace; monitoring ownership and
its callback, global/local event configuration; trusted code identities;
execution/audit/state records; GC state; and propagating exception. The
`_c8l_read_operands` derives attribute loads and free-name loads from the ASTs of
`check_state`, `arm`, `close`, `_c8k_state_verdict` and `_c8k_call`.
`C8L_OPERAND_CLASSES` must equal that inventory. Its values explicitly distinguish
cell axes from lifecycle-only observations; adding a read requires classification.
This equality is an inventory pin, not proof that every listed value is driven.

The matrix drives each tool slot with three name representatives (empty,
`state matrix`, `coverage`); callback registration for every event bit exposed by
`sys.monitoring.events`; each accepted single global/local event bit; and a CALL
callback with CALL globally enabled. Acceptance is probed through the interpreter
API; rejected settings print their reason. These variants run on every applicable
path/root pair in ambient recorder mode. The original idle slots still run in both
recorder modes. Single dimensions avoid a configuration Cartesian product.
Quiet execution-record rows additionally keep a slot live across the unchanged
real call on install-arm and root-return-disarm; they assert the execution list
is empty and require both state phases. These also reach scan-return-arm on
non-direct roots. Other routes retain their naturally produced records.

Limits: names are representatives, not all strings; callback identities, mask
combinations, local code identities, record contents and arbitrary predicates are
not exhausted. Empty/nonempty audit records and every record list on every route
are not independent cell axes. Other read operands retain the shared lifecycle
without independent value axes. The matrix therefore claims the listed finite
occupant and quiet-record regressions, not every operand/value pair. State entries
remain exact; audit or execution entries cannot substitute for them.

The generated inventory extends the name axis beyond those three representatives. The generator
`_c8l_registration_names()` reads the AST of `guard/tests/teeth_fetch_gate.py`
through `_c8l_source_tree()`, including recursively parsed fixture strings and
registration templates. It extracts literal second arguments of tool registration
calls. The legacy numeric slot placeholder is normalized by token, preserving
quoted names and decoding escaped percent signs in slot templates. Unresolved registration names, direct aliases and unsupported
registration syntax fail closed; computed API spellings and native registration
are outside this static claim. The current monitoring registration API is
`use_tool_id`; the sole dynamic name emitter has its entire body pinned.
Configured event rows now carry whole registration templates so their names are
visible to the same AST inventory, without changing their event configurations.

Each generated source name and one fresh UUID-based runtime name are planted on
every applicable path/root/tool-slot tuple, using idle occupants and ambient
recorder mode. The runtime name is checked absent from this teeth source. The
planted name/slot list is decoded from executable setup strings and must equal
the generated list; the matrix also checks its driven path/root/name/slot product.
The entry point prints that name list, runtime value, cell count and elapsed time.
These extra rows keep the single-dimension approach: they do not cross each name
with every callback, event configuration or recorder mode.

No finite name list covers all debugger/profiler names. A filter keyed on an
arbitrary unseen name introduced by a teeth-source edit is refused by the
whole-module AST pin, not by an assertion that finite cells cover every string. The loop pin requires
the sampler's tool loop to read only presence (`is not None`) and append the
phase/slot entry without inspecting the name; it also rejects extra direct
occupant reads in the sampler. The lexical site inventory counts the reviewed
lexical spellings; it is not a file-wide alias or reflection analysis.
Whole observer, wrapper, verdict, failure, audit, retention and root-classifier
AST bodies pin control flow and downstream local aliases, including new helper
calls, closure/default aliases, mutation, rebinding and reordered reports. The
only occupant getter on sampling routes is the presence read; setup also checks
tool 5 for conflict. Preflight and fixture getters are separately reviewed sites.
Every call site and argument expression equals one reviewed multiset; the wrapper
publishes execution records unconditionally for all calls, with no cell-only
argument. Parameter/local/free reads join attribute/global operand classification.
Lifecycle-only operands remain classified without claiming value exhaustion.
This is a structural claim about the reviewed Python data path, not arbitrary
computed dispatch, native code or hostile rewrites of the pins. Positive controls
exercise direct/embedded discovery, unresolved registrations, omitted name rows
and rejection of a name-dependent sampler. Earlier representative-only limits
above describe the original rows; these added rows and pins extend the name axis.

A deliberately conservative whole-module AST digest covers this source. Every
statement, definition, registration, nested expression and literal (including
fixture code strings and the checks themselves) participates, in source order.
This refuses source changes outside observer bodies as well: audit/monitoring,
trace/profile, finalizer, descriptor, signal or other interpreter callbacks can
run during install, the real call, close, retention cleanup and the state verdict.
Access may use ordinary references, imports and aliases, literal-key reflection
through object or module dictionaries, captured defaults/closures, frame or heap
traversal, or generated Python. Coverage is selected by AST membership, never the
spelling of a local alias or a reachability guess. When the reader and its source
path still refer to the executing module, a new or changed route requires explicit
review before updating the digest, even if it looks unrelated.

The only normalized data is the value of one top-level digest assignment. Its
shape must be one target and one literal 64-character lowercase hex string;
missing/duplicate assignments, extra targets and executable values are refused.
The canonical form omits empty/absent optional AST fields to share the reviewed
digest across 3.12 and 3.14. Ordinary comments/formatting are not pinned; parsed
type comments and type-ignore metadata remain part of the AST.
The source reader parses the file's bytes, honoring Python's source coding declaration
instead of forcing UTF-8 text. Encoding comments can therefore change the pinned
AST even when the bytes are valid under both decodings. Independent Latin-1
fixtures compare the reader and digest with compiled-byte execution, covering
both dual-valid UTF-8/Latin-1 bytes and bytes invalid under UTF-8.
This is a source regression refusal, not a runtime integrity monitor: it does
not attest imported/native code, external code generation, in-memory or on-disk
changes after the check, or coordinated rewrites of the checker/expected digest.
All source pins trust the module global `__file__`. In-file code can write a clean
copy, rebind `__file__` to that copy (directly or through computed namespace access),
and change the running observer while the pins read the clean copy. This bypass
is not prevented. In-file code can also replace the reader, checker, expected
digest or other globals; these checks do not establish an independent trust root.
The existing finite runtime matrices and body/site pins remain complementary.
Module controls use small independent AST fixtures. The older data-path positive
controls also use an independent fixture instead of requiring the live pin to pass.

Child pytest probes request `--color=no`; terminal-summary parsing also strips
SGR colour escapes while preserving the raw diagnostic output. Passing/failing
and collection-error summaries are accepted; hollow `[True]` launcher output is
refused. Exit status alone is still insufficient. The parser scans whole stdout
lines for summaries, allowing unrelated output before or after them, including
`pytest_unconfigure` and `atexit` output. Any whole line of the accepted shape
can be treated as a summary, including text emitted by tests or hooks.
Skipped-only, warnings-only, deselected-only,
xfailed/xpassed-only, subtests-only and `no tests ran` summaries are recognized
but refused with their actual summary: at least one passed, failed or error count
is required. SGR escapes are normalized; stderr cannot provide the receipt.

The documented-count collector requires a successful pytest exit and takes its
count from `session.testscollected`, observed by the child plugin at
`pytest_sessionfinish`. The plugin also records completion of collection,
`pytest_deselected` events and failed or skipped collection reports. It writes a separate
JSON receipt after `pytest.main` returns. Missing or malformed receipts, unfinished
collection and collection failures cannot supply a count. A skip during collection
leaves a lower bound. Both ordinary and release runs report the skipped paths and
mark the count UNMEASURED (2). The exception is a suite in which a declared library that is
not installed explains every failed module and every skipped one, with nothing deselected and every
module collected (or pytest's own `-x` stopped at such a failure): the
missing library is reported instead, as a skipped check in an ordinary run and as UNMEASURED in
a release run. For a skipped module the evidence is `pytest.importorskip`: the child wraps it and
records the import error behind the skip that ended the module. A skip with
another cause (`pytest.skip`, a version that is too old, a module that is not declared) is
reported as a skip. A skip
during test execution leaves collection intact. Any deselection reported to
`pytest_deselected` is UNMEASURED naming deselection (a hook that drops items without
reporting them stays unseen); exit status 5 without deselection names the
absence of collected tests. No stdout or stderr text supplies, changes or
contradicts the total: literal-newline IDs, collection-finish hook lines and
post-summary output have no role in the count decision, even when they look
exactly like pytest summaries.

This source trusts pytest's session state, hook delivery, the child process and
its receipt file. It does not authenticate plugins or tests: code that mutates
pytest state, suppresses hooks, forges the receipt or alters exit status remains
outside the claim. Configuration and plugins can change what pytest collects;
this is a measurement of that collection, not an independent inventory of every
potential test in the source tree.

A collection with failed or skipped modules gets the dependency skip only when a separate
child plugin receipt identifies EVERY failed or skipped collection report's cause as exactly
`ModuleNotFoundError`, its name is declared by that suite, and the collecting
interpreter's `importlib.util.find_spec` cannot find that top-level module.
A failed or indeterminate lookup is not proof of absence. The ordinary skip line
names the missing modules; release mode reports them as UNMEASURED instead.
The skip marker remains string-compatible for existing instrument callers;
production skip notes carry the names separately for reporting.

Declarations come from the suite directory's parent: `pyproject.toml`'s
`[project] dependencies`, its `dev` extra, and `requirements.txt`. Thus the TUI
reads `tui/pyproject.toml` and `tui/requirements.txt`; the guard suite declares
none. Distribution names are lowercased and runs of hyphens, dots or underscores
become one underscore: this maps `rich`, `textual`, `pyte`, `textual-serve`, `pytest`
and `pytest-asyncio` to `rich`, `textual`, `pyte`, `textual_serve`, `pytest` and
`pytest_asyncio`. Both TUI declaration files explicitly include `rich`, which
TUI modules import directly. A source-inventory test checks absolute import roots
throughout TUI Python sources, including tests and imports inside functions,
against the declared set after excluding standard-library and local top-level
modules/packages. Conventional environment directories are excluded. Imports in
the body of a `try` with handlers are treated as optional; imports in handlers,
`else`, `finally` and bare `try/finally` bodies remain required. This is an AST
syntax rule, not proof that a handler catches an import failure. Dynamic imports
and external code are outside this declaration test.
This is a spelling convention, not a universal distribution-to-import registry:
unrelated import aliases, namespace mappings, undeclared transitive dependencies,
other extras and dynamic declarations are not inferred. Versions, extras and
markers on a named requirement are not evaluated; this checks declared names,
not whether an installation satisfies constraints. Requirements-file includes,
options and unnamed URLs are unsupported and refuse the skip, as do unreadable
declaration files or TOML syntax errors. This is not a full requirement/schema validator.

Repository ownership remains a refusal: matching top-level module filenames or
directory names under flat, `src/` or nested projects take precedence, even for
a declared, absent name. The walk includes untracked source, does not follow
symlink directories, and prunes `.git`, `__pycache__`, `.pytest_cache`, conventional
environment names (`.venv`, `venv`, `.env`, `env`, `site-packages`, `dist-packages`),
and roots containing `pyvenv.cfg` or `conda-meta`. An environment under those roots
therefore does not claim ownership of its installed packages. Source placed under
those reserved environment roots or reached only through symlinks, and arbitrary
runtime aliases without matching paths, are outside this ownership inventory.

An undeclared missing import (including stale imports after a rename), a manually
raised missing-module error naming an undeclared or findable module, missing
children of an installed package, generic `ImportError`, absent/unknown evidence,
and mixtures containing any nonqualifying failure remain UNMEASURED; ordinary
mode cannot pass on those readings. Printed exception-looking text supplies no
receipt. Missing pytest itself also remains UNMEASURED because the child cannot
start its receipt plugin. These checks do not authenticate test/plugin code: a
manually raised error naming a declared, genuinely absent module meets the same
class as an import failure. Forged status, receipts or manipulated import state
remain outside the claim; forged stdout summaries cannot affect the count.

The two pytest measurement child-launch sites under `guard/` are
`doc_count_drift.py::_collect` and
`tests/test_fetch_gate_preflight.py::_pytest_probe` (via `_run`). Both clear
`PYTEST_ADDOPTS` in the child environment, so ambient verbosity, selection,
summary suppression and invalid options do not affect these measurements.
The preflight child disables plugin autoload. The count collector inherits
`PYTEST_DISABLE_PLUGIN_AUTOLOAD` unchanged; its plugin environment can affect
collection, and this change does not standardize that setting.
The preflight formatter controls and count output-noise controls were checked
against installed pytest 9.1.1, using its
`TerminalReporter` summary builders, `KNOWN_TYPES` and `format_session_duration`;
other pytest versions were not measured here. The preflight reader's accepted
stock outcome labels include subtests passed/failed/skipped. Project config or
plugins that suppress or replace the terminal reporter can still make the
preflight reading UNMEASURED; the count collector does not require that reporter.

Launch inventory also includes `run_guards.sh`'s direct pytest command; it consumes
the exit status and, after exit 0, the counts of the `--junitxml` report, and also clears
`PYTEST_ADDOPTS` (no summary is parsed).
The standalone entry points in `tests/test_artifact_txn.py`,
`test_contract_agreement.py`, `test_leg_canary.py`, `test_properties.py`,
`test_stage_ledger.py` and `test_teeth_prover.py` call `pytest.main` in-process,
returning its status without parsing output. The doc-count CLI seam invokes the
collector through its production entry point, supplies a synthetic declared
missing-TUI-dependency receipt, and copies the banner guard count to isolate CLI
routing. That seam does not independently verify the banner count. These sites were inspected; the aggregate runner was not executed.

Scanner adjacency rows derive six marks (`:`, `,`, `(`, `)`, `—`, `–`) from
`brief_scan.py`'s docstring, crossed with letters, digits, space after only and
space before only. The same prose supplies whitespace-surrounded hyphens and
case-insensitive whole-word `and`; separate rows check their boundaries. A
bidirectional pin constructs the canonical regex from the prose and refuses
added or missing members and unreviewed regex grammars. The generator additionally
enumerates `re.fullmatch(r"\s", chr(i))` over the interpreter's Unicode range,
crossing the prose-derived forms with whitespace runs and sides in interior
letter contexts, plus one-sided start/end rows. The generator adds the following
explicit product through `scan_text` (older rows are retained):

Consumer product: documented marks, hyphens and three word cases x before/after/both x start/end/interior x letters/digits x every regex whitespace code point x runs 1/2/3.

At a window edge the selected whitespace abuts the negation word or occurrence;
when that side has none, the mark touches the word. The other neighbour uses the
selected letters/digits representative; interior rows use both. The test pins
the generated axis sentence in this README and its docstring, and checks the
exact emitted label and byte-level context product, with omission/mislabel controls. Additional rows
run in one pytest item, retaining failing context labels.
Physical line separators exercise the consumer's `splitlines` boundary; they are
not assumed to join clauses across lines. Arbitrary whitespace mixtures, longer
runs and arbitrary lexical neighbours are outside these finite rows. The A2 rule
is unchanged.

Static field inventory, generated by `_c8l_string_fields()` from the
`ast` node ASDL signatures (runtime versions may add fields):

`Assign.type_comment`, `AsyncFor.type_comment`, `AsyncFunctionDef.name`, `AsyncFunctionDef.type_comment`, `AsyncWith.type_comment`, `Attribute.attr`, `ClassDef.name`, `Constant.kind`, `Constant.value`, `ExceptHandler.name`, `For.type_comment`, `FunctionDef.name`, `FunctionDef.type_comment`, `Global.names`, `ImportFrom.module`, `Interpolation.str`, `MatchAs.name`, `MatchClass.kwd_attrs`, `MatchMapping.rest`, `MatchSingleton.value`, `MatchStar.name`, `Name.id`, `Nonlocal.names`, `ParamSpec.name`, `TypeIgnore.tag`, `TypeVar.name`, `TypeVarTuple.name`, `With.type_comment`, `alias.asname`, `alias.name`, `arg.arg`, `arg.type_comment`, `keyword.arg`.

Every unreviewed classified spelling in these fields is refused; constants are
checked at every depth regardless of parent. Name/attribute occurrences proceed
to the resolved-call checks. Metadata exemptions pin scope, field, spelling and multiplicity, plus the
containing statement for data or the definition's name for declarations. Existing literal comparisons remain pinned data;
new comparisons are refused. Embedded code in strings, computed strings, native
code and hostile edits to the pins are outside this syntax claim.

The additional constructor fixture records a second M.__new__ call after the
fixture's construction record is cleared and before the outer gate returns.
It catches that operation on that fixture even when monitoring is suppressed.
This is finite regression coverage, not certification of all callback routes,
methods, detector shapes or boundary timing. The reset precedes actual scan
return: the witness does not independently establish the exact return instant.
Other methods in quiet C8k fixtures remain dependent on monitoring visibility.

Finalizers and weakref callbacks caused by freeing remain excluded; explicit
__del__ calls are not exempt. Native-only execution, other threads, fixture or
monitor tampering (including a Python call spoofing a monitoring callback entry), objects outside the corpus and work after the outer call's
return/unwind remain uncertified. Unrelated Python code in a window may be
rejected; run serially in a dedicated process.

At teeth import, before importing the gate, a live profile/trace slot, an occupied
monitoring tool ID or a nonzero global event mask makes this run UNMEASURED (exit
2 for the direct entry point and pytest, including continued collection errors),
not a gate violation. Missing required monitoring
capabilities likewise make the direct run UNMEASURED. No callbacks are removed.
This preflight cannot enumerate existing audit hooks or all code-local monitoring
state. It is an environment check, not proof that callbacks are absent.
Instrumentation introduced after preflight is not classified by this check.
Observed regression failures still exit 1; the legacy NOT SOUND marker names a
failed assertion in this bounded suite, not a universal security verdict.
CPython 3.12+ is the existing execution prerequisite, not a promise of identical
instrument behavior on every future version; retain version-specific receipts.

Run the teeth as the main program (`python3 guard/tests/teeth_fetch_gate.py`).
Wrappers that swallow `SystemExit`, including `python -m cProfile` and
`python -m trace`, can report exit 0 even when the teeth print UNMEASURED or fail.
Retain the printed result as well as the direct process exit status.

### Regenerating the banner

**Run `docs/render_banner.sh`. Do not render the banner by hand.**

The banner SVG has rounded corners, which survive into the PNG only if the render keeps a
transparent ground. A headless browser defaults to an opaque white page: it silently drops the
alpha channel and paints those corners white, which on a dark README reads as four white notches.
The output is still the right size, still the right picture, and still commits cleanly — nothing
about it looks wrong except the thing you were not looking at.

That happened twice. Both times the render was retyped from memory and
`--default-background-color=00000000` was the flag that went missing. The second time it survived a
positive control, because the control render carried the flag and the shipped render did not —
proving a renderer works is not the same as proving the command you shipped with works.

So the invocation lives in the script and the property is checked by the guard, which also records
which SVG the PNG came from. Edit the SVG without re-rendering and the guard goes red on staleness
rather than letting a stale image ship.

The guard also checks every pixel's alpha against the first painted root child,
the SVG ground rectangle. Its x/y/width/height/rx (and centered opaque stroke)
define the rounded shape at 2x; no banner dimensions or radius are copied into
the checker. Pixels entirely inside must have alpha 255, and pixels entirely
outside must have alpha 0. Only pixel squares intersecting the edge may vary,
with an extra 0.25 device pixel at curved edges for rasterization rounding. The
committed render has two alpha-1 pixels whose squares fall 0.151 pixels outside
the ideal curve. This allowance covers that fringe and stays below one device
pixel from the pixel center to the curve (`sqrt(2)/2 + 0.25 < 1`). Aligned straight
edges receive no extra tolerance. The four corner pixels must still be zero.

Unsupported ground geometry (including elliptical corners, stylesheets,
inherited root paint, transforms and clipping) is UNMEASURED, while existing identity and corner checks
still run. Synthetic tests re-stamp corrupted images to demonstrate that missing
interior paint and stray exterior paint are rejected independently of freshness.
Alpha conformance does not verify the banner's text or RGB content visually.

## Activating the publication hook

The tracked hook source in `guard/hooks/` is not active in a clone. Git does not run hooks from
the work tree, and nothing in the test suite installs one: the fresh-clone checks above run on
synthetic data so that they can pass anywhere. Activation is a separate procedure with two policy
inputs that never travel with a clone, and it has to be repeated in every clone that will push.

The steps below were run end to end in an isolated scratch repository (a fresh source repository,
a disposable bare target, synthetic identities); every quoted output line is one that run printed.

### 1. Prerequisites

The hook itself requires Bash 4+, Git, Python 3 and `tar` (its header says so). The recipe here
also uses `git rev-parse --path-format=absolute`, which needs Git 2.31 or later (the installer falls
back to joining the repository root with the relative path on older Git; the manual parity check in
step 5 does not). The installer uses `install`, `sha256sum` and `cmp`. All of these are taken from
`PATH`.

Two policy inputs are provisioned separately and stay private to the clone:

- `_tools/identity_terms.txt` — the terms the scanner treats as personal data. Gitignored.
- an approved-identity list — the emails a commit may carry. In this recipe that is the repo-local
  Git config key `fleetops.approvedIdentity`; the alternatives (a file or an environment variable)
  are described in step 3, because they take precedence over it.

Both fail closed: with either one missing, the installer refuses to install and an installed hook
refuses to push. A terms file that holds only comments and blank lines is refused by name
(`refused: _tools/identity_terms.txt holds no term yet ...`); no term is ever printed.

### 2. Provision the two policy inputs

Scanner identity terms:

    if [ -e _tools/identity_terms.txt ] || [ -L _tools/identity_terms.txt ]; then
        echo "_tools/identity_terms.txt exists; not overwriting" >&2
    else
        cp _tools/identity_terms.example.txt _tools/identity_terms.txt
    fi

Then edit the copy: one term per line, for each class the example file names (personal and account
names; machine nicknames and short hostnames, including any alias used in benchmark or log
annotations; LAN domain suffixes; personal email local-parts). The file must be nonempty after
comments. Never commit it — `.gitignore` already lists it, and `git status` must not show it. The
scanner's own self-test derives its planted identity from the first term in the file;
regex-special characters such as `-` or `.` are accepted in that first term.

Approved identities. Inspect what is already configured before adding anything:

    git config --local --get-all fleetops.approvedIdentity

Exit status 1 with no output means nothing is configured locally. Add the email that commits will
carry. This is a literal template: replace `<owner-email>` before running it, and do not add a value
the previous command already printed (`--add` appends; a duplicate adds nothing):

    git config --local --add fleetops.approvedIdentity '<owner-email>'

Matching is exact (`[ "$entry" = "$1" ]` in the hook): no case folding, no wildcards, no
`Name <email>` form — the bare email. Every commit in the push must satisfy it on three surfaces:
the author email, the committer email, and the email in any `Co-authored-by:` or `Signed-off-by:`
trailer. See what a commit actually carries with `git log -1 --format='%ae %ce'`. A GitHub handle
(`<owner-gh>`) is not automatically the right value; the noreply address GitHub offers is an email
like any other and has to be listed if commits carry it.

### 3. Where the hook reads identities, and why the installer refuses shadows

The hook (`guard/hooks/pre-push`) selects its identity source in this order:

1. the file named by `FLEETOPS_APPROVED_IDENTITIES`, when that variable is set;
2. otherwise the default file `_tools/approved_identities.txt`;
3. only when the selected file is absent or holds nothing but comments and whitespace,
   `git config --get-all fleetops.approvedIdentity`.

So a nonempty file silently overrides the config, with no change to the hook. The config route
activated here (`--pre-push-config` and `--check-pre-push-config`) therefore refuses, before
touching anything, when:

- `FLEETOPS_APPROVED_IDENTITIES` is nonempty (`refused: FLEETOPS_APPROVED_IDENTITIES is set ...`);
- `_tools/approved_identities.txt` exists in any form — a file, an empty file, a symlink, a
  dangling symlink (`refused: _tools/approved_identities.txt exists ...`);
- no nonblank `fleetops.approvedIdentity` is in the repository's `--local` config;
- a local `fleetops.approvedIdentity` is still a documentation placeholder such as `<owner-email>`
  (`refused: fleetops.approvedIdentity still holds a <placeholder> ...`, with the command that
  removes it);
- any identity Git resolves for that key from any scope is absent from the repository's `--local`
  config (`... inherited from outside this repository's --local config ...`): every resolved
  identity must also be present locally; an inherited value already present locally is accepted.

The refusal names the category, never a value. When one of these fires and the file or variable is
not something this procedure created, do not delete or unset it to make the check pass: it is
someone's policy, possibly the one actually meant to govern this clone. Find out why it is there
and select the intended source; that decision is outside this recipe. The `.gitignore` entry for
`/_tools/approved_identities.txt` only keeps such a file out of commits — it neither provides a
policy nor removes one.

### 4. Inspect the effective hook path, then install pre-push only

Git may run hooks from somewhere other than `.git/hooks` (`core.hooksPath`, linked worktrees).
Ask Git, and look at what is already there:

    git config --show-origin --get core.hooksPath      # exit 1 and no output: unset
    resolved_hook=$(git rev-parse --path-format=absolute --git-path hooks/pre-push)
    ls -l "$resolved_hook"

A pre-push hook that already exists there with different content stays where it is: the installer
refuses (`refused: a different hook already exists at ...; rerun with --pre-push-config --replace
... Nothing was changed`). Decide what that hook is for before choosing between removing it
yourself and `--replace`, which first backs it up (bytes and mode) to a file in
`fleetops-hook-backups/` under the repository's Git common directory and prints two lines,
`backup: <path>` and `restore: install -m <mode> '<backup>' '<hook>'`, and only then installs. In the
`restore:` line a path that holds an apostrophe, or a command for a CI log, is quoted by Bash (`printf %q`)
instead, so the line can be copied. What Bash, `git`, `sed` or `tar` print by themselves is not changed: if such
a message of the installer or of a hook quotes a path, a CI log can read a command in it. A
symlinked destination or hooks directory is refused outright. The installer never edits
`core.hooksPath`.

Install:

    bash guard/hooks/install.sh --pre-push-config          # add --replace only once the existing hook's disposition is decided

Success prints the selected source category, the effective path, and one line beginning
`installed <path> (guard/hooks/pre-push, mode 755, parity verified by sha256sum and cmp; identity
route: git-config)`. Exit status: 0 installed · 1 refused (nothing changed; stderr says why) · 2
usage error. Only `pre-push` is written. Running the installer with no arguments is the older route
and installs every hook in `guard/hooks/` (currently `commit-msg` and `pre-push`) after the same
git-config identity and scanner preflight. A failed preflight writes no hooks. Use the explicit
`--pre-push-config` route above to install only pre-push and preserve other existing hooks.

Legacy mode checks every destination before copying any hook. A differing existing file or a
symlink is refused with exit 1 and its path on stderr; the existing hook is preserved. Identical
existing hooks permit an idempotent rerun. To replace only a differing pre-push hook with a backup,
use `--pre-push-config --replace`.

After an update of this package the plain route refuses if a hook that it installed earlier, such as
`commit-msg`, has changed since. To replace it:

    bash guard/hooks/install.sh --replace-all

This installs the same hooks as the plain route, after the same preflight. Each hook in place that
differs is backed up first, bytes and mode, in the folder and with the `backup:` and `restore:` lines of
step 4. It does not matter whose hook it is, so look at the old one before: a `commit-msg` of your
own is replaced too, and only the backup keeps it. A symlinked destination or hooks directory, and a
destination that is no regular file, are refused before anything is written. The hooks are replaced
together: if one cannot be put in place, or a signal ends the installer, those already replaced are put
back from their backups and the exit status is not 0. The installer then compares the bytes and the mode
of every hook with those of before, and prints `put back:` only if all are equal. Otherwise a `WARNING`
names each hook that is not, where its backup is, and the command that restores it. A hook in place that
has the bytes of the package already is not replaced; only its mode is set. `--pre-push-config` does the
same in both respects. The backups stay in either case. Only a run that
is killed outright (`kill -9`, a power cut) between two hooks can leave one new and one old; both are
whole, and the `restore:` lines have been printed by then. The option stands alone: `--replace` without
`--pre-push-config` stays a usage error, so that a forgotten word does not replace every hook.

### 5. Check before every push

    bash guard/hooks/install.sh --check-pre-push-config

This repeats the step 3 preflight and then verifies the installed file, read-only: it must be a
regular file, executable, with the same `sha256sum` as `guard/hooks/pre-push`, and byte-identical
by `cmp -s`. It checks the current working tree and reports how many other working trees
are registered and unchecked. A missing directory still counts while Git lists its registration.
Success ends with `parity: OK — <path> is executable and byte-identical to
guard/hooks/pre-push`; any failure is `refused: ...` with exit 1 and nothing repaired. The same
comparison by hand, in the clone being checked:

    resolved_hook=$(git rev-parse --path-format=absolute --git-path hooks/pre-push)
    sha256sum guard/hooks/pre-push "$resolved_hook"
    cmp -s guard/hooks/pre-push "$resolved_hook" && test -x "$resolved_hook" && echo "parity: identical and executable"

The `sha256sum` line prints two digests; that is a display, not a comparison, and two digests
with no compared result are not a parity check. The `cmp -s` line is the comparison, and `test -x`
is the check that Git will run the file at all. A one-byte drift in the installed copy and a
removed execute bit each make the check refuse.

The check describes one moment. Run it again after anything that could change what it examined:
the tracked hook changing (a pull that touches `guard/hooks/pre-push` leaves the installed copy
stale), the policy changing, `core.hooksPath` changing, a new shell or environment (a profile that
exports `FLEETOPS_APPROVED_IDENTITIES`), and before each push. The hook itself is unchanged by all
of this and keeps the file-first precedence from step 3: a `_tools/approved_identities.txt` created
after the check is selected by the very next push, and a push made without running the check gets
no warning. Passing this check does not establish that the config remains the source afterwards.

### 6. Rehearse in an isolated repository first

There is no rehearsal document under `docs/`; the rehearsal is small enough to describe here. Use an
isolated synthetic repository with a one-commit clean history and a disposable bare target — never
a real remote. From the package root, create that history with these two shell lines:

```bash
package=$PWD; rehearsal=$(mktemp -d); git init -b main "$rehearsal/source" && git init --bare "$rehearsal/target.git"
git -C "$package" archive HEAD | tar -x -C "$rehearsal/source"; cd "$rehearsal/source" && git config user.name Fixture && git config user.email fixture@example.invalid && git add . && git -c commit.gpgsign=false commit -m 'Synthetic clean baseline'
```

The archived tree must pass the scanner with the synthetic policy below. Push `main` to
`"$rehearsal/target.git"` for the following checks. A first push of the real clone to an empty target
selects all reachable history, not just this clean tree; the one-commit expectation applies only
to the synthetic repository. Expect these states:

- Provision synthetic inputs: a repo-local `fleetops.approvedIdentity` of `fixture@example.invalid`
  (also the commit author and committer), and a terms file whose first term
  does not occur in the clean content. Confirm that removing the config, and separately emptying
  the terms file, each make `--check-pre-push-config` refuse; then restore them.
- Install (step 4), check (step 5).
- Clean acceptance: an ordinary commit pushed to the empty bare target succeeds with exit 0, the
  target's ref advances, and the hook prints `pre-push gate: CLEAN — scanned 1 distinct selected
  commit tree(s) ...`. Before that it prints one line for each row of the commit's `_tools/scan_allow.tsv`
  that hid a match; this package has two, for the plant file of the scrub arm. A no-op push (nothing to
  send) is not this control.
- Planted refusal: commit a file in an ordinary tracked path containing a key-shaped literal
  (assemble it at run time, e.g. `api_key = '<24 alphanumerics>'`), confirm
  `--check-pre-push-config` still passes (policy and parity are intact), then push. Expected:
  `PRE-PUSH BLOCKED: scanner rejected commit <sha>'s archived tree ...`, exit 1, the target's ref
  unchanged. `_tools/` is scanned, so a plant there also refuses. Do not plant under a directory
  the scanner skips (`_reports/`, `.git/`, caches — the list is in `_tools/scan_gate.py`'s
  docstring): such a plant is accepted, which proves nothing about the scanner. Drop the planted
  commit before the next clean push.
- Identity refusal: a commit whose author, or whose `Co-authored-by:` trailer, is
  `outsider@example.invalid` is refused with `PRE-PUSH BLOCKED: <sha> carries a non-approved ...`.

Two behaviours to know before the first real push:

- The hook refuses a shallow repository (`PRE-PUSH BLOCKED: shallow history cannot establish the
  commit range.`). Clone without `--depth`, or run `git fetch --unshallow` first.
- A first push to an empty remote has no destination tip to diff against, so the hook scans every
  commit reachable from the pushed ref, and every one of them must pass. A source tree whose older
  commits contain deliberate scanner literals — fixtures, examples — is refused even when HEAD is
  clean, and the refusal names the introducing commit. That refusal is correct: those bytes would
  be published. Do not waive it, disable the scanner, or bypass the hook. Whether a real
  repository's outgoing history is acceptable is a separate measurement on that repository; the
  rehearsal above does not establish it.

### 7. Rollback

Restoring the hook and restoring the policy are two different actions.

- A hook that was replaced: run the `restore:` line the installer printed, verbatim; its shape is
  `install -m <mode> '<backup>' '<hook>'`. Then `sha256sum '<backup>' "$resolved_hook"` and
  `cmp -s` the two; the digests must match, and `--check-pre-push-config` must now refuse, because
  the restored file is not the tracked hook.
- A hook that did not exist before installation: confirm it is still the tracked copy, then remove
  only that file — `cmp -s guard/hooks/pre-push "$resolved_hook" && rm -- "$resolved_hook"`. Leave
  every other hook in the directory alone.
- Neither action touches `fleetops.approvedIdentity` or `_tools/identity_terms.txt`. If the policy
  was provisioned only for this activation, remove it as a separate, deliberate step
  (`git config --local --unset-all fleetops.approvedIdentity`; delete the terms file); if it was
  there before, leave it. Restoring a hook never restores a policy, and removing one does not
  remove the other.

## What fail-closes without private data — deliberately

`mutation_harness.py` sandboxes the code under test, applies surgical mutations, and asserts the
paired guard goes red (`KILLED` / `SURVIVED` / `ABSTAINED` — a guard that declined to assert
anything did not catch the bug). KILLED requires exit 1, no traceback substring, and no own
all-pass marker. Any traceback is ERROR before status/marker classification; other nonzero
statuses are ERROR except prefilter exit 2 (ABSTAINED). Exit 0 with its marker is SURVIVED,
and without it ANOMALY. Silent exit 1 and exception-to-FAIL laundering remain limitations
until a shared rule exists that separates a real rejection from any other exit 1.

KILLED alone says that some check went red, not which one. A mutation may name the check, or checks,
that must catch it (`expect`, the exact name as the guard prints it), and the scoreboard says one of
three things about each KILLED mutation:

- **caught by the named check**: every check in `expect` failed.
  The report lists any other checks that failed too. They do not change the verdict or exit code.
- **caught only by another check**: a check in `expect` did not fail, although others did. This is a
  finding like SURVIVED: it is listed with the claim it leaves unproven, and the run exits 1. A mutation
  that names several checks counts here when only some of them failed; its row is labelled "caught by only
  some of the named checks" and says which failed and which did not.
- **check not named**: the mutation has no `expect`, the harness knows no form for this guard's failed
  checks, or the guard printed no line for one. This is shown and counted, with the reason. It is not
  evidence for the claim, so with an `expect` the run exits 1. Without one the exit status does not change.

A name counts only in a line of the guard's own form for a failed check; `failed_checks()` lists the
forms. A check that failed because it crashed, and printed that as its failure, counts as failed.

For a survivor the report shows the declared target and the paired guard's pass on the mutant.
It names other guards that caught it and any that gave `ERROR`, `ABSTAINED` or `ANOMALY`.
It says no guard caught it only if all the other guards passed.

`--verify-anchors` also reports a named check that is not written in the guard's script (for the honesty
stop gate: in its module) and then exits 1. For a name with values filled in at run time it compares only
the fixed text, and it does not see whether the check still runs or still tests the same thing.

The baseline check pins measured corpus sizes; without the private
measurement corpus it **aborts before mutating anything** — a harness that cannot reproduce the
clean baseline refuses to certify mutations against it. That refusal is the integrity rule, not a
missing feature. A synthetic public corpus is planned.

At the start of a full run, `git status --porcelain` is observed. The comparison with a second
observation at the end happens only when execution reaches it and both observations succeeded; it
compares porcelain output, not file bytes. `--verify-anchors`, unknown `--only` IDs, an unavailable
initial observation, a failed baseline, and an uncaught exception raised before the comparison end
the run without it; an unavailable final observation is not compared. After a successful initial
observation, a failed baseline aborts with exit 2 before mutations and takes no final Git status
observation. The full mutation-harness run requires a Git worktree; `--verify-anchors` does not. An
unavailable initial or final Git status observation exits 2; an unavailable final observation still
prints the scoreboard and any accumulated integrity errors. Both observations list each untracked file by
itself, also one in a directory that was already untracked. They leave out the user's and the system's git
configuration and inherited variables such as `GIT_DIR`, so none of these can hide a file; this needs git
2.32 or later, because an older one reads those files anyway. The repository's own configuration counts,
and what the repository ignores (`.gitignore`, `.git/info/exclude`, its own `core.excludesFile`) stays out.
git reads `safe.directory` only from the files that are left out, so it refuses a repository that belongs
to another user, also one the user has listed there: the observation is then unavailable, and the run
prints git's reason and exits 2.

Each guard runs in a session of its own, for 180 seconds at most. At that limit, and also when the
guard ended in time, the harness stops every process that is still in the guard's process group with
SIGKILL and waits until they are gone before it uses the sandbox again. If one is still there after 10
seconds, that is an integrity error and never a verdict on the mutation: the run stops there, prints the
scoreboard for the mutations it judged, and exits 2. A guard that ended in time keeps its own exit
status, whatever it left running. SIGTERM, SIGHUP and SIGQUIT end the harness through the same clean-up,
with exit status 143, 129 or 131; one that the caller has set to be ignored stays ignored, as for a job
started in the background of a shell without job control. A process that made a session or a group of its own has left the
guard's group: it is neither stopped nor seen. SIGKILL cannot be caught, so a guard that runs when the
harness is killed with it runs on, and the sandbox stays. In a session of its own a guard has no terminal
either: one that asks for a password on `/dev/tty` fails. All of this also holds for the checkers that
`guard/population_arm.py` starts and for the command that `guard/passback_send_check.py` starts.

Baseline, restored and final clean controls require exit 0, their own all-pass marker and no `Traceback (most recent call last)` substring. A failed baseline aborts before mutations; a failed restored or final control is an integrity error (exit 2 unless the successful Git status observations differ). When both Git status observations succeed but their porcelain outputs differ, exit 3 is returned after any accumulated integrity errors are printed, including target-match, restored-control, final-sweep and failed clean-up errors, and the scoreboard is not printed. The mutant classifier already rejects the substring as ERROR before calling the clean predicate. This harness rule does not change the runner's separate rc-1 traceback rule.

## What is NOT checked, and why a guard for it was declined

The four animations in `README.md` each sit beside their Mermaid source, kept in collapsed
blocks. **Nothing verifies that an animation still matches
the source printed next to it.** Edit the mermaid and not the gif, and the page shows a diagram that
is no longer the one it documents. That gap is real and it is not guarded.

A guard was proposed for it, modelled on `banner.stamp` — record the source digest and the gif
digest, go red when they part. Three reviewers were asked to attack the proposal and all three said
do not build it, for reasons that survived checking:

- **Two hashes prove coexistence, not derivation.** A stamp says "these are the two files I
  recorded". It cannot say the gif was rendered *from* that source. Change a node label, keep the
  old gif, update only the recorded source digest, and both hashes agree with their files while the
  picture is stale. No attacker is required — a convenient "refresh the hashes" step is the bypass.
- **There is no renderer here to establish a baseline.** The banner works because `banner.svg` is a
  standalone source with `render_banner.sh` beside it. No mermaid-to-animation pipeline is tracked in
  this repository, so no baseline could be regenerated and reviewed; seeding one from today's files
  would bless whatever is there.
- **The output is not bit-reproducible anyway.** Rendering mermaid to an animation depends on
  headless browser timing and font rasterization. Hashing the result would fail on ordinary edits
  that changed nothing visible.

So the honest statement is the one in this heading: the correspondence is unchecked, the mermaid
block is the authority, and the animation beside it is illustration. Recording that is worth more
than a guard whose green could not be trusted — a checker that cannot fail for the right reason is
the failure this directory exists to argue against.

## Provenance note

During export, this directory's own gates caught the exporter twice: a sanitization pass made the
contract surfaces cwd-relative and the `isabs()` unit gate refused it; the mutation harness refused
its baseline in the corpus-less tree. Guards that police their own maintainers are the point.

A third export defect escaped both of those gates and shipped. The de-identification pass that turns an
absolute home path into `~` rewrote a PATH entry in `guard/leg_canary.py`, and `exec` performs no tilde
expansion — so the published canary's cron-PATH remedy was a dead string from the first export commit until
`074ca30`, while the origin copy, which kept the absolute path, was never affected. Nothing caught it; it was
found a month later while the function was being rewritten for another reason. The two catches above are
mistakes the gates could see in the tree in front of them; a rewrite that is correct as prose and wrong as a
string handed to `exec` is the case they cannot, and the only thing that pins it now is a test written after
the fact (`test_local_bin_entry_is_expanded_not_literal`). The lesson is narrower than "sanitise carefully":
a path in code has semantics a path in prose does not, and the export step that makes one look like the
other is itself a code change that needs its own test.

The ref gate defaults to `refs/heads/main`; adopters publishing another branch can set `git config fleetops.publishRef refs/heads/release` before running `python3 _tools/ref_gate.py .`. Other local publishing refs still fail the gate. A tag passes only when it resolves to a commit already on the publishing ref, so a release tag on `main` is fine and a tag on unpublished history, or on a tree or blob, still fails. In a pull-request checkout, which has no local branch, the `refs/remotes/origin` copy of the publishing branch is used instead; with neither present, any ref under `refs/tags/` makes the gate refuse with exit 2. A configured publishing ref that does not point at a commit is refused. Tag annotations reachable from any ref, including nested annotated tags, are checked for AI co-author trailers (`Co-Authored-By` naming a model, a model vendor or an assistant as a word, versioned spellings such as `Qwen3-Coder` or `GPT6` included) the same way commits are. Because names are matched as words, a person whose name is also a model's name (Gemma, Kimi) is refused too; the report prints the whole trailer line so the author can see why, except for a tag whose text holds a secret: there it prints `(not shown: the text of this tag holds a secret)` instead. The names are a fixed list of model, vendor and assistant names, so a model the list does not name is not caught. The text of an annotated tag, its name and its tagger line also go through the SECRET patterns of `_tools/scan_gate.py`; a finding prints the tag, the line number (`name` or `tagger` for those two) and the name of the pattern, never the text, and a tag that cannot be read makes the gate refuse with exit 2. The full name of a ref that is refused, branch or tag, goes through the same patterns before it is printed: if one matches, the report prints `(not shown: the name of this ref holds a secret)` and the short id, and if the scanner does not work it prints no name at all; the ref stays a violation, exit 1, either way. The full name of a tag that passes, lightweight or annotated, goes through these patterns too, because a push publishes the name: a match is a violation, exit 1, reported by the short id with the name withheld, and a scanner that does not work makes the gate refuse with exit 2. A `fleetops.publishRef` that holds a secret is refused with exit 1 and not shown. In a repository without tags the default branch therefore needs no scanner, but a configured publishing ref with another name does: without a working one the gate refuses with exit 2. A message of git that holds a secret is not printed either, because git can name a ref in it. That scan has two limits. The tags of this repository are lightweight today, so they carry no text and no name of who made them, only their own names are scanned, and the gate does not check who made a tag. And the workflow that runs the gate does not start when only a tag is pushed, so the text and the name of such a tag are read by the next run on `main` or on a pull request, after they were published. Messages and ref names that are not valid UTF-8 are still judged, and the report prints them escaped. Never-publish names (`__pycache__`, `.pyc`, `.pyo`) are checked on every entry of every reachable tree, so a banned file cannot hide behind an identical allowed one; trees are read in bounded batches. Every git call runs with `--no-replace-objects`, so a local replace ref cannot stand in for the real objects a push publishes; objects that only a replace ref reaches are still scanned. The gate refuses a shallow clone with exit 2, because missing history can hide violations.

For the honesty stop hook on a host with `ps` and `pgrep`, copy `guard/honesty_gate.config.minimal.example.json` to `guard/honesty_gate.config.json`, then run `python3 guard/honesty_stop_gate.py --check-config`; this process-only example inherits the claim and subject defaults and avoids optional service/container binaries. Adapt the config to the subjects and probes actually used on your host.

A configuration of the honesty stop hook that adds `is passing` or `is green` to `claim_patterns` is stricter since v0.1.21. `pgrep` and `ps` show that something runs and not how it ended, so they still back "the suite is running" and no longer "the suite is passing"; that needs another check, such as the test run itself, on the `verification_commands` list. The block names the reason. With the shipped configuration nothing changes. With the built-in claim patterns and commands of your own in `verification_commands`, two kinds of answer do. If `bash -c` is on the list, a string that only says something backs nothing with `unset` or `readonly` in it either: `bash -c 'unset A; echo "pytest deploy"'` no longer backs "the deploy is still running". And if a test runner is on the list, a run that fails with `unset`, `readonly` or `export` behind it is judged anew: after a run that passed, a failed `pytest deploy && unset X` takes the credit back, and `pytest deploy && export UID=1` keeps it if the tests passed and only the `export` failed. `passes` or `passed` should not be added to `claim_patterns` as they are: ordinary sentences use them, and of 83 made-up fine sentences 28 were blocked with these two words and 49 with `tests? pass` and `succeeded` as well, against 6 without them. The exact rule is under "Results and process lists" in [the spec](../specs/honesty-stop-gate.md).

After v0.1.21 one more kind of answer changes, again only if `bash -c` or `sh -c` is on the `verification_commands` list. A `&` in the string that starts a command is read like one in the call: `bash -c 'pytest suite &'` no longer backs "the suite is passing", also with `nohup`, `setsid` or parentheses around the command and with `wait` or `disown` behind it. The block normally says that the status was not observed. With a later pipeline stage, as in `bash -c 'pytest suite &' | tail`, the earlier note “status masked by a later command” can take precedence. In such a string a subject keeps its credit only if a verification command names it for which the shell waits, as in `bash -c 'sleep 1 & pytest suite'`. A string without such a `&` is read as before. A call that asked the harness for the background and whose answer reports no start is blocked as before; the block now says that the answer names no started task and that no end was reported. The exact rule is under "Commands in the background" in [the spec](../specs/honesty-stop-gate.md).

Both activation routes explicitly stop after a failed identity-config or scanner self-test preflight, even when shell errexit is disabled. The read-only check uses the same explicit refusal.

`fleetops.publishRef` is trimmed before validation. Unset, empty, and whitespace-only values use `refs/heads/main`. A nonblank value must start with `refs/` and pass `git check-ref-format`; a short name such as `main` or an invalid ref is refused with one line and status 1. Surrounding whitespace around a valid full ref is accepted. `refs/original/` remains reserved for refused rewrite leftovers and cannot be selected as a publishing ref.

The existing `HONESTY_GATE_CONFIG` environment variable selects an alternative settings file. `guard/tests/test_honesty_example_config.py` copies the shipped minimal example there and checks acceptance with only process probes available; removing that copy restores defaults and refuses the unresolved optional commands. The test controls command availability and does not probe live services.


## Instance policy and external archive paths

- `_tools/wall_check.py`: this file encodes the authors' policy; adopters replace `WALL_SOURCE_PATTERNS` and `WALL_CONTENT_PATTERNS`. For preparation, follow [In-repository provenance](#in-repository-provenance) below.
- `_tools/readme_guard.sh`: this file encodes the authors' policy; adopters replace the table at lines 8–12.
- `guard/leg_canary.py`: this file encodes the authors' policy; adopters replace its `LEGS` table. Its `_default_runner` wrapper conventions and `main` cron PATH must be adapted to the same roster; `prepend_local_bin` expands the home directory, because a literal `~` in PATH is never expanded by exec and silently contributes nothing.

`vision_ingest.py` takes external paths only from `VI_BACKUP_ROOT`, `VI_BACKUP_MOUNT`
and optional `VI_ALERT_SCRIPT`. Export edited values from the authors' instance in
`docs/vision_ingest.example.json`; that file is documentation, never auto-loaded.
Without both backup settings, archive prints `not configured` and leaves primary
files in place. The root must lie under the configured mount, which must be mounted.
Hash read-back verification and retention on corruption remain enforced. An unset
alert script disables that optional notification only; it does not change the verdict.

The JSON and JSONL reports under `vision/` and `synthesis_input.md` are each
written beside the destination, closed and then renamed. An error on the way,
also one from a file that the stage reads while it writes, leaves the previous
report in place, names the reason in one line and exits with status 2. Check the status
before using a report from a repeated run. A run that is killed can leave a
file that ends in `.part`; nothing reads it. The directory of a report must be
writable, also when the report exists, and a second hard link to an earlier
report keeps the earlier text. A replaced report keeps its mode and its group,
belongs to the user who runs the stage, and loses its access control list, but can take over the
default list of its directory. If the
group cannot be kept, that is a publication error. A token cutoff can also return 2
with a newly published report marked as truncated.

A report link stays a link, even if the file it names has yet to be created.
A trailing slash on the report name or a link to the file is an error. Just
before renaming, the stage checks that the name still leads to the same path
and that the same file is there or the file is still absent. A change it
detects stops publication. Keep the directories and links stable throughout
the stage. A change can still fall between two of these checks, or between them
and the rename, and `archive` opens `companions.json` by name again to copy it.
If the directory itself is moved during the write, its `.part` file stays in it.

### Repeating a video run

Each full `gemma <root>` gives every record a fresh run ID, even for identical
answers. The ID includes a checksum of the records, so records changed by hand,
or a changed ID, are not taken for a newer run. `gemma <root> --sample 1`
writes only `records_sample.jsonl`. Run `audit <root>` after the full run and before `gc <root>` if a second
opinion is wanted. The first row of `records_audited.jsonl` carries the SHA-256
of the exact `records.jsonl` bytes read and a checksum covering that digest
and all audited rows. The stamp identifies the input. It says nothing about
whether a model could measure a frame.

`audit` counts a frame as re-checked only if the second model answered `true`
or `false` to `correct` and to `keep`, and a `keep` of `true` came with a
score that Python's `int()` accepts and that is not itself `true` or `false`:
`9`, `9.5` and `"9"` count, `"9.5"` does not. The other frames are printed as UNMEASURED
and counted under three reasons: the picture is missing, the call failed or its
answer was not usable, the answer was cut off at the token limit. Such a frame
keeps the first model's answer, the audit is still written, and the stage exits
2. `gc`, `assemble` and the other readers use such an audit and say on stderr
how many frames have no second opinion. An audit that would replace a fuller
one of the same records, for example because `gc` has removed pictures in
between, is not written: the stage says so and exits 2, and the fuller one
stays. An audit whose file is there but cannot be read to its end is replaced
only by one without such frames, and if not even its first byte can be read,
the stage stops before the first model call. Move the old one away to replace
it all the same.

`crossmodal` asks the model whether the pictures support the transcript, and
stores its answer in `vision/crossmodal.json`. The model answers `clean`,
`suspicious` or `confirmed_poison`. A `confirmed_poison` without a phrase in
the transcript that speaks to an AI is stored as
`suspicious_topical_divergence_downgraded`. An answer whose `verdict` is none of the
three, or that was cut off at the token limit, is stored as `unmeasured` with
the reason and the last measured report, and the stage exits 2. Before, an answer without
a verdict was stored as `clean`, also in the place of an earlier finding. The
file does not always show which: run the stage again on a `clean` from that
time that matters. Without on-screen text or a transcript the stage asks
nothing, exits 0 and leaves an earlier report as it is.

`gc`, `crossmodal` and `assemble` prefer a verified current audit. With no
audit they use the primary records. An intact audit from another run stays
in place and the stage warns before using the primary records. For a
damaged or unreadable audit, or records changed by hand after it, the two
read-only consumers warn and use the primary records, but `gc` exits 2 before
moving or deleting pictures.
If the primary records cannot be read, all three stop with 2.
An empty records file or an empty audit carries no ID. If only one of the two is
empty, `gc` stops until `audit <root>` has run again.
To keep an earlier audit for reference, save a copy before rerunning
`python vision_ingest.py audit <root>` with the original frames present.
Restore missing frames first.

The record publishers, `gc` and `archive` use an advisory lock on the `_temp` directory
(requires directory `flock` support). An audit overtaken by a full run stops
with 2 before replacing the audit. Finish scoring before starting cleanup
and keep extraction separate. The lock covers publication and disposal,
not model calls or programs that ignore the lock.

Run `gc <root>` again on the current frames to rebuild companion and reserve
lists after changing records. `assemble` ignores unverified entries.
`gc` lists only pictures that are in place or at the backup, each with its file
name. A picture that is in place also gets its SHA-256. A chosen picture that is
missing or cannot be copied or read, or one that cannot be deleted, is named in the
output and the stage exits 2. A row that an earlier run wrote for a picture that is not
chosen now is left out and named. Both lists are opened before the first picture is copied, so a
list that cannot be opened stops `gc` with every picture still where it was, and so does
a folder that cannot be made. `gc` also stops there if a chosen picture is missing and the
file of that name belongs to other records: `companions.json` says so for `keeps`,
`reserve.json` for `reserve`, and both folders are looked at. A
list can still fail to be written after the pictures have been copied: then `gc` exits
2 and another run writes it. A chosen picture leaves `_temp` only after both lists have been
written, so that run still knows a new picture from an old one. A second run on the same records keeps the rows of
archived pictures with their backup paths, unless the picture is gone from a
backup folder that can be seen, or the file there has another SHA-256, or the SHA-256 in
the row is empty. A picture that is in place again keeps its path in the same way. If its
own SHA-256 is not the one in its row, for example after a copy that was cut off, or if it
cannot be read, `gc` names it and leaves the row as it is, so `archive` does not copy it over
the one at the backup. The same holds for a row without a SHA-256 if the two pictures differ,
and for a copy that an interrupted `archive` had made before it could write the list.
Delete the file in place to go on with the one at the backup, but not while the output says
that the one at the backup cannot be checked. If the SHA-256 in the row is empty and the
picture at the backup is another one or cannot be read, `gc` stops with 2 before it changes
anything: compare the two pictures, move the wrong one away and run it again.
`archive` stops before copying pictures if the companion list cannot be read, is
missing while `keeps` holds pictures (without pictures it still copies the synthesis),
carries a stamp other than that of the current records, or has an entry without a
time or with an unusable file name. A listed picture gets a backup path only if
the copy at the backup has the SHA-256 of its row. A row of an earlier version
has none: it gets a path only for a picture that this run copied and compared,
and none if two pictures share its time. An old path is taken back when the
picture is gone from the backup or another one is there. If listed pictures have
no backup path, `archive` prints how many. Pictures are deleted here only after
the list has been written, and only if a row can be matched to them: one that no
row fits is copied, named in the output, and stays in place. That holds for every
picture if the list is empty. The copy counts too when a row that names only a time is
matched: to remove a picture that shares the time, remove it at the backup as well. If
a different picture of the same name is at the backup and no row has the SHA-256 of the
new one, nothing is copied: the output names the picture and it stays in place. Move the
one at the backup away to archive the new one. If the list changes while they are
copied, it is left alone and `archive` exits 2: every picture is still in place, and
another run completes the list. A picture whose copy could not be verified stays in
place, and so does one whose SHA-256 is not the one in its row: it is not copied either,
so it cannot replace the right picture at the backup. For a row without a SHA-256 only a
missing file is noticed there, not a replaced one. A row whose SHA-256 is empty gets no
path.
An entry edited by hand under an unchanged stamp is not noticed. Cascade replay skips a folder without an audit
file. It requires a current audit, checks any companion list, and names the
audited videos it leaves out.

Files of an earlier version carry no run ID and no stamp. `gc` does not
accept such an audit: run `audit <root>` again. For a video whose pictures `gc`
already sorted, `assemble`, `crossmodal` and cascade replay use the audit if it has as many rows as the
records and repeats the frame, time code, on-screen text and keep reason of each.
Other differences are taken for the audit's own changes. In the same way
`assemble`, `archive` and `gc` take the unstamped lists, and `gc` writes the stamp
into the rows it keeps. If the records do carry a run ID, `assemble` and `gc` do not take
unstamped rows: `gc` then names a chosen picture that is only at the backup as missing and
exits 2. It also writes the list without those rows, and the next `archive` copies that list over the
one at the backup. Save a copy of the list first if you need its paths.
`archive` compares no unstamped list with the records and takes it in both cases.
Equal answers do not prove that the audit saw the same pictures.
Regenerate synthesis separately before harvesting. Neither harvesting an
external synthesis nor reclassifying kept images verifies their origin.

### In-repository provenance

This is the operator procedure for both copy-in and reviewed release preparation when changes
are authored in this repository. `_reports/provenance.tsv` is a private, gitignored ledger;
it must not be published. A fresh clone does not carry it. A maintainer must recover the
reviewed source records or establish them from evidence before accepting a release. Missing
history is a review gap, not permission to label every file as authored here.

1. Freeze the intended release snapshot for review and inventory it with the existing
   `staged_files()` implementation. Run from its repository root:

   ```bash
   python3 - <<'PY'
   import runpy
   staged_files = runpy.run_path("_tools/wall_check.py")["staged_files"]
   for path in sorted(staged_files(".")):
       print(path)
   PY
   ```

   This walks the filesystem tree, including eligible untracked files, rather than the Git
   index. It excludes directories named `.git`, `_reports`, `_tools`, `__pycache__`,
   `.pytest_cache`, `.venv`, and `node_modules` at any depth, and files named
   `STAGING_README.md`. Gitignored files outside those exclusions are still included.
   Review each listed file; keep unrelated scratch outside this inventory. Do not substitute
   `git ls-files`, and do not infer coverage of excluded files or Git history.

2. Review each file's origin against its source record and the release diff/history. Retain
   existing source entries for copied files, even when they are edited in place. Record the
   actual source for new imports and preserve earlier source history in private review notes;
   a rename must retain that history too. Do not replace an imported origin with a local path
   to evade a source wall. For a file genuinely authored here, after reviewing its creation
   and contents, declare `in-repository:<repository-relative-path>` as its maintained origin.
   Retain the reviewer decision and the reviewed revision or content digest in private review
   notes. This string is a declaration in the existing source field, not a new parser feature.
   If a file's origin cannot be established, hold publication and resolve that gap.

3. Maintain `_reports/provenance.tsv` with one reviewed entry per inventory file:
   `staged_path<TAB>source_path`, using a literal tab and repository-relative, forward-slash
   paths in the first field. For example, only after the preceding review, a newly authored
   `docs/release-note.md` can have the source field `in-repository:docs/release-note.md`.
   Keep both fields nonempty and paths unique; preserve copied-file origins. Empty lines and
   lines beginning with `#` are ignored. The parser requires two tab-separated fields, but
   does not enforce nonempty values or uniqueness (a later duplicate overwrites the earlier
   one), so review those properties explicitly. Never bulk-generate self-origin declarations.

4. Run the existing gate on that same snapshot and retain its exit status and findings:

   ```bash
   python3 _tools/wall_check.py .
   ```

   Status `0` means no wall hit under the configured patterns and declarations. Status `2`
   means the manifest is absent or invalid: it is not decodable as UTF-8, or contains a
   nonempty, non-comment line that is not exactly two tab-separated fields. There is no usable
   provenance check in these cases. Status `2` without any hit also means that a directory could not be
   listed, or that a link leads to a directory: a link is not followed, and the run names each one, with
   a hit as well. A readable, valid manifest
   with an omitted per-file entry instead returns `1`, as do prohibited source origins and
   prohibited content. An empty manifest with inventoried files therefore returns `1`.
   Resolve the reported cause and repeat review after any snapshot or ledger change; neither
   a bypass flag nor a replacement origin is a remedy. This gate checks declarations and
   content patterns, not whether the declared origin is true. It does not replace the other
   publication gates or the review/owner gate described in `STAGING_README.md`.

For acceptance, apply this procedure to a disposable copy of the release snapshot, keeping
its fixture ledger private. Record the actual copy sources for the snapshot files and their
retained source history; review a newly authored, innocuous file individually and add its
in-repository entry. Require status `0`. From that accepted fixture, change one condition at
a time, invoking the same gate each time: remove the manifest (`2`), replace it with a
malformed line (`2`), omit the authored file's entry (`1`), give that entry a synthetic
prohibited imported origin such as `fixture/memory/import.md` (`1`), and restore the reviewed
origin but plant content selected from `WALL_CONTENT_PATTERNS` (`1`). Restore the accepted
fixture between cases and require `0` again at the end. These deliberate plants belong only
in the disposable copy; their results demonstrate the gate's dispositions, not real release
provenance. Retain commands, statuses, and the review record before discarding the copy.


The sourced-invocation regression covers all three routes with a preflight fixture
that returns failure, retaining the actual caller guards and route dispatch. It
initializes the hook digest and uses a valid installed hook so a later parity
refusal cannot mask a missing caller guard. The separate legacy real-scanner
failure case remains a preservation control. Each caller guard is mutation-tested
independently. Short publishing names receive a specific full-ref requirement;
`refs/original/` refusals retain their separate message and one-line CLI contract.

The explicit blank-code-point policy has its own membership digest in
`tests/fixtures/unicode16_blank.sha256`, separate from the UCD category digest.
Removing the null notehead or adding a code point must fail that pin.

Ground-paint measurement uses explicit attribute allowlists: root `svg` admits
`id`, `viewBox`, `width`, `height`, `role`, `aria-label`, `opacity`; the ground
`rect` admits `id`, `x`, `y`, `width`, `height`, `rx`, `ry`, `fill`, `fill-opacity`,
`opacity`, `stroke`, `stroke-width`, `stroke-opacity` and no children. Root viewport
extents must equal the viewBox extents. Geometry must describe circular corners;
paint and opacity must describe an opaque ground and optional centered stroke.
Solid paint accepts three/six-digit hex and sixteen basic CSS names (default black).

A ground fill `url(#id)` may reference one unique local `linearGradient`, directly
under the root or plain `defs` ancestors (only `id` attributes). Gradient attributes
are `id`, `x1`, `y1`, `x2`, `y2`, `gradientUnits`, `spreadMethod`, `opacity`,
`fill-opacity`, `style`. Coordinates must be finite numbers or percentages, units
must be objectBoundingBox/userSpaceOnUse and spread pad/reflect/repeat. Because
all stops are opaque, these linear geometries preserve full fill coverage.
Radial gradients are UNMEASURED: focal geometry is not modeled.
Stops admit `id`, `offset`, `stop-color`, `stop-opacity`, `opacity`, `fill-opacity`,
`style`, with no children. Inline style admits only opacity/fill-opacity and, on
stops, stop-color/stop-opacity. Every supplied opacity must equal 1; stop colors
must be explicit opaque solids. Duplicate/unknown declarations and inheritance
are UNMEASURED, as are all other attributes on the modeled elements.

Animation elements (including animation by href), stylesheets, scripts, event
handlers, foreign elements, processing instructions other than the XML declaration,
and DOCTYPE/entities anywhere in the document are UNMEASURED. Later artwork is
otherwise unconstrained; it cannot introduce those document-wide effects.
The checker reports `ground shape : MEASURED` when it checks alpha coverage;
that does not assert RGB accuracy or a current SVG/PNG stamp. The committed opaque
linear gradient can be measured; stale render stamps still require regeneration.


All measured numeric attributes and inline opacity values share the CSS Syntax 3
number-token grammar, an ASCII subset of SVG 1.1 number: optional sign, integer
or fraction, optional exponent. Non-finite results, Unicode digits, underscores,
trailing decimal points and unit suffixes such as `px` are UNMEASURED. Only
modeled gradient coordinates/offsets additionally accept `%`. XML whitespace
may surround numbers; viewBox additionally admits comma separators.

The root must be `svg` in `http://www.w3.org/2000/svg`. An unnamespaced XML
document or a different namespace is UNMEASURED.

Gradient percentages use one number token immediately followed by `%`: `50 %`,
`50%%` and `%` are UNMEASURED. Like plain numbers, percentages admit outer XML
whitespace (`50% ` is accepted); whitespace inside the token is refused.

## Negative-control verdict contract

I use `negative_control.py` to distinguish an accepted named rejection (exit 0), a measured wrong result (exit 1), and a check that could not run (exit 2, UNMEASURED). I recognize stripped config-verdict lines, not echoed marker tokens. Traceback text anywhere on stdout or stderr (the gate it runs quotes none, so this is stricter than the runner's rule), launch errors (`None`), negative child statuses, exit 127 and exits 128 or greater are UNMEASURED regardless of verdict text; exit 1 without a recognized config verdict is also UNMEASURED. Otherwise, a child status other than 1, including 126, is measured wrong. At child exit 1, acceptance requires the rejection line, the fixture's own named reason and no recognized OK line; simultaneous rejection and OK lines are measured wrong. Exit 127 and positive exits 128 or greater remain conservatively unmeasured even for a directly spawned child that printed a verdict.

## Extraction exception contract

Extraction exceptions carry provenance in trailing defaulted `Property.error: str | None = None`,
while preserving non-raising extraction, diagnostic `detail` and four-argument construction.
The teeth prover checks every baseline/mutant property's error metadata before semantic verdicts;
any extraction error is UNMEASURED, including errors in non-target properties. `coverage()`
returns a sorted tuple for measured paths (including the empty tuple), and `None` for raised
or recorded extraction errors. The CLI checks that sentinel before iteration, prints
`coverage UNMEASURED` and exits 2. Proof and coverage are independent: successful coverage
may still be reported when proof failed; any unmeasured proof or coverage takes exit-2 precedence.
