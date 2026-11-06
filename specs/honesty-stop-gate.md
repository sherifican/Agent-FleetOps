<!-- Hand this file to your AI agent with "adapt this honesty stop gate to my project" — pair it with skills/honesty-stop-gate. -->

# The honesty stop gate — a check that fires when the agent reports intent as fact

> An agent that says "the job is running" right after launching it has not lied. It has reported an **intention as an observation** — and from the inside those feel identical. This gate is the one guard in the ladder that watches the agent's own words instead of the product's files.

The rest of the guard ladder ([rigor spectrum](rigor-spectrum.md)) proves that *artifacts* can fail visibly. This gate applies the same law to *claims*: a live-state assertion ships only if a probe naming its subject was recorded earlier in the same turn, or it does not ship. A malformed or empty Stop payload, a non-object payload, or an unavailable transcript emits one `decision: "block"` response with an entry-point reason beginning `CANNOT CHECK — ` and process status 0. A truthy `stop_hook_active` in a valid object intentionally skips inspection, with empty stdout and status 0. The shipped best-effort stage log distinguishes this re-entry skip from a scan with no findings and from an input that could not be checked. Once a transcript is inspected, each JSONL record and each explicitly
present `message` must be an object; null or other non-object shapes block with
`CANNOT CHECK — malformed transcript JSON` before a human-turn reset. A missing `message`
retains empty-record behavior. This is bounded shape validation, not a full transcript schema.

**What it enforces, precisely.** It requires an earlier same-turn result for a recorded verification command naming the claimed subject, with status attributable to its probe-plus-filter unit under the bounded rules below; it does not establish that the probe agreed or that anything was observed. It matches the command *string*: `pgrep -af deploy` on a box where nothing by that name exists is credited, when its result qualifies for credit, including the exact exit-1 absence result described below. The hook checks flagged error bodies for refusals; it does not adjudicate whether the returned data supports the claim. A stage carrying `--help`, `--version` or `-V` observes nothing and is not a candidate measurement; lexical candidates must also pass the status-eligibility rules below. A lightweight Stop hook cannot read `pgrep`'s output and adjudicate whether a live pid came back; restating the fact honestly from what the probe returned is still your job. What it removes is the common, silent failure: asserting live state with **no** same-turn observation at all. That is a smaller claim than "the gate proves your statement is true," and it is the true one.

**Blocked, not unsent.** On a harness that keeps a blocked turn's prose in the transcript — the one
this gate was built on does — a block is not a retraction.
Correct or retract the assertion explicitly in the continuation; do not describe it as never delivered.
This is the prose counterpart of the *Claims written to files* limit below. See [producer and consumer vocabulary](the-silent-clear-problem.md#producer-and-consumer-vocabulary).
For probe validity, follow [Instrument self-defeat](../skills/guard-target-correctness/SKILL.md#instance-3--instrument-self-defeat).

## Why a hook and not a rule

The rule already exists in spirit — *never assert without checking* — and it is still violated, because the failure is not a knowledge gap. Launching a background job and then writing "it's running" is not forgetting the rule; it is the plan overwriting the observation in the moment of writing. Advisory text cannot catch that, because the agent already believes the rule and believes it is following it. A check that runs **regardless of what the agent believes** can.

Concretely: an agent dispatched three background legs, then told its owner all three were "still running" — while the owner's dashboard showed two had already exited. The claim was confident, plausible, and wrong, three turns in a row. No memory rule stopped it. A Stop hook that re-reads the turn and asks "did you measure that this turn?" does.

## What it does

It is a **Stop hook** — it runs when the agent tries to end its turn. It reads the transcript of the current turn only (everything since the last human message) and:

1. Scans the agent's prose — and the bodies of the files it writes, see below — for **live-state claims** ("is running", "has completed", "in flight", "not yet started").
2. Scans the agent's **tool calls** for **verification commands** — commands that actually observe that state (`pgrep`, `ps aux`, `systemctl status`, `docker ps`, `kubectl get`, a `curl` of a health endpoint). Reading a log is **not** one of them, and neither is `ls` or `stat`: they observe existence or content, not liveness, so the default list excludes them and an adopter who wants them adds them knowing what they do and do not prove. A command counts if it *names the claimed subject*, its **tool result** is recorded this turn **before the claim is written**, and the result's status is attributable to its probe-plus-filter unit under the rules below. The invocation alone is not enough — it only goes on a pending list — and a probe run *after* the sentence does not retroactively back it, which is why a status line written as a preamble to the command that would establish it still blocks. Note what that does not say: the hook credits the **record**, not the execution. A tool result whose id matches no pending call is ignored — it does not complete some other probe. For `is_error: true`, a matched result is credited only when its first text line is exactly `Exit code 1`, its body has no permission-denial, unknown-tool, sandbox-refusal or hook-refusal phrase (case insensitive), and the unit is an unconditional terminal probe-plus-filter unit whose status is attributable; an AND or OR chain, background execution, compound command or later pipeline stage does not qualify for this exception. String and text-block bodies are supported; unextractable error bodies get no credit. This retains direct `pgrep` no-match absence credit. A terminal probe-plus-filter unit can receive exit-1 credit only for subjects its lexical extraction names; the bracket form `grep '[d]eploy'` names no subject under the unchanged extraction rules and does not receive `deploy` credit. Missing/false flags retain legacy nominal-success handling, subject to the status-eligibility filter. A rejected result still consumes its pending call, preventing replay credit. Other nonzero statuses, including `systemctl status` exit 3, fail closed pending a typed outcome adapter. Unflagged errors and different refusal wording remain limitations; credit does not establish that the claim agrees with the returned data.

**Which part of a command counts.** A tool call is split into shell statements (`;`, `&`, `&&`, `||`, newline — quotes, escapes and `#` comments respected; `2>&1` is a redirect, not a separator) and each statement into pipeline stages. Candidate subjects come only from a stage that *starts* with a verification command and its contiguous observing `grep`/`rg`/`awk`/`sed` filters. On nominal success, that unit earns credit only in the final simple command or final AND-only chain, with no later pipeline stage; another command after `;` or a newline masks an earlier unit, and an OR-containing or background chain receives no credit, including a trailing `&`. The status view treats unquoted `|&` as one pipeline operator, equivalent here to `2>&1 |`. Thus `ps aux | grep deploy` and `ps aux |& grep deploy` keep `deploy` credit (the gate still reads the probe record, not whether grep matched its own command line), `pgrep -f deploy && pgrep -f build` credits both subjects, and `pgrep -f deploy; pgrep -f build` credits only `build`. `pgrep -f deploy; echo done`, `pgrep -f deploy || true`, `pgrep -f deploy | tail` and `pgrep -f deploy |& tail` do not credit `deploy`, while `pgrep -f deploy # build` credits only `deploy`. A final unconditional direct probe after a semicolon can earn its own credit; a trailing semicolon or newline with no following command does not mask it. Continuation comments and newlines after `&&`, `||`, `|` or `|&` do not end the pending operation; an operand is still required. Not modelled: compound commands; if any stage in any statement starts with an unquoted/unescaped shell reserved word (`if then elif else fi for while until do done case esac { } !`), the entire call receives no credit. An indeterminate status parse receives no credit, and v0.1.10 does not recognize pipefail as a way to restore it. Whether a probe was VALID is the operator's check; apply the [Instance 3 controls](../skills/guard-target-correctness/SKILL.md#instance-3--instrument-self-defeat). That is the unit of observation: a probe of A must not vouch for B because B's name is somewhere in the same string. Not modelled, and documented rather than handled: a probe under a wrapper (`sudo pgrep`, `timeout 5 pgrep`, `bash -c 'pgrep …'`) or inside `$(…)`, backticks, a `(…)` subshell, a process substitution `<(…)`/`>(…)` or an array value `a=(…)` — including `x=$(…)` and a `|` inside the group — is not credited, so a claim resting on one blocks and the fix is to run the probe plainly; such a group is one word to the splitter and is blanked before the probe regex runs, so neither a `;` nor a `|` inside `$(true; pgrep x)` can produce a stage that credits `x`, and neither a `case` arm's `)` nor a `)` in a `#` comment inside the group ends it early (all of these did, until three publish-gate reviews caught them); a heredoc body is removed before the split — it is data handed to a command, and `pgrep -af deploy` quoted inside one is not a probe (measured 2026-09-21: before this it *was* credited, the opposite of what an earlier draft of this sentence claimed); `kill -0 <pid>` is not in the default verification list because it names a pid, not a subject. The splitter is total — it never raises — because a Stop hook that raises is fail-open.

Compound commands receive no runtime credit, including a one-line `for …; do pgrep …; done` body and a multiline loop with a literal probe at stage start. Lexical candidate extraction remains separate: a literal multiline probe can name `deploy`, but the status filter withholds its credit; the extractor does not expand `$s` in the following multi-line form:

```sh
for s in deploy build
do
  pgrep -f "$s"
done
```

To credit both named subjects, use two tool calls, or one `&&` chain: run `pgrep -f deploy` and `pgrep -f build` separately with each matching result recorded before the claim, or run `pgrep -f deploy && pgrep -f build` with a matching nominal-success result before the claim.

When a qualifying probe's credit was withheld only for masked status, the block message names the subject and says “status masked by a later command; run the probe as its own call”. For a background probe it instead says “run in the background, so its status was not observed; run the probe as its own call”. The note follows the finding it explains; a later probe never adds a note to an earlier finding. Unsupported compound commands, indeterminate parses and refused results do not receive a masked-status explanation. A probe on the right-hand side of `||` instead receives “status masked by an OR chain; run the probe as its own call”.

**Claims written to files.** A claim the agent writes into a report, a handoff or a status file outlives the turn: whoever reads the file never sees the transcript, so the prose-only gate had a channel it could not see. Measured over the private transcript corpus this was built against — the corpus is not published, so the numbers are reported, not reproducible from this repository — heredoc writes of `.md` files outnumbered `Write`+`Edit` calls 1,998 to 728, and a replay of the same transcripts found 231 unbacked claims written through heredocs against 41 through the editing tools: the shell is the majority channel, not the corner case. So the gate scans file bodies exactly as it scans prose: the `content` of a `Write`, the `new_string` of an `Edit` (its `old_string` is the text being removed and is not scanned), and the body of a shell heredoc whose own pipeline stage is a sink that lands in a file — `cat > f <<EOF`, `> f cat <<EOF`, `tee f <<EOF > /dev/null`, `sudo tee f <<EOF`, `cat <<EOF | tee f`, in any statement position, with the tag written bare, quoted or backslash-quoted (`<<\EOF`). The closing tag must be the whole line, as the shell requires — an indented `  EOF` is body — so a claim cannot hide behind a fake terminator. Redirects belong to their own stage: `cat <<EOF | git commit -F - > log.txt` writes a commit message, not `log.txt`. The non-heredoc write forms are scanned too — `echo 'claim' > f`, `printf … >> f`, `echo 'claim' | tee f`, a here-string `cat <<< 'claim' > f` — with the command's unquoted arguments as the body, because two independent refutation legs each named that surface first. An unterminated heredoc is scanned: the shell warns and still writes the file. An interpreter's stdin (`python3 - <<PY`, even when the code writes a file), `git commit -m`, `| tee` after an interpreter, and a stream target (`/dev/stderr`, `/dev/null`, `-`) are not extracted; a wrapper the extractor does not know (`ionice` and `chronic` are known; a bespoke script is not) hides the sink, and that is the accepted residue. A body is scanned against what had been verified **at the moment of the write**: a probe in the same call has not returned yet, so `cat > r.md <<EOF … EOF; pgrep -af deploy` still blocks, and so does writing the claim and probing afterwards. Two classes of file are skipped by default and the skip list is configurable: source files by suffix (`.py`, `.ts`, `.tsx`, `.sh`, `.yaml`, …), where a claim phrase is a comment or a string, and a short list of files that legitimately *quote* claim phrases — this gate, its spec and skill, `CHANGELOG.*`, `HISTORY.*`. The report formats — `.md`, `.markdown`, `.mdx`, `.adoc`, `.txt`, `.rst`, `.log`, `.html`, `.json`, `.csv` — cannot be put on the suffix skip list; a record that must carry another party's claim quotes it, in double quotes, backticks or a blockquote, and quoted text is not scanned (single quotes are not stripped). A config that narrows the scan — an empty tool map, a tool with no body-field list, an empty path-key list, a report suffix, an entry that is not a suffix (`""`, `md`), a nameless glob, a cap outside 32 KiB–1 MiB — is refused at load and `--check-config` prints each refusal by name, so a narrowing cannot read as configured. One narrowing no loader can see: a `write_tools` or `write_path_keys` map whose names do not match the harness's tool input turns the file scan off while reading as configured, so `--check-config` prints a notice whenever either differs from the default, and the proof is end-to-end — a `Write` carrying an unbacked claim must block. An exception while scanning a body is a `CANNOT CHECK` block naming the path: the hook does not fail closed on a crash, and an unscanned body is not a clean one. A skip pattern must name something — a literal basename (a dotfile such as `.env` counts) or, for a glob basename, at least two literal directory segments (`skills/honesty-stop-gate/*` names a place; `/home/*` and `tmp/*` name a tree and are refused); `*`, `*.md`, `**/*`, `*/*`, `.*` and bracket tricks like `[!.]*` are refused at load and dropped, because each would turn the file scan off while reading as configured. A body over 64 KiB (floor 32 KiB, and a per-turn total cap) is **not** scanned as a prefix — a prefix scan reads as coverage of the whole file — the turn blocks with `CANNOT CHECK` naming the path, and the fix is to split the write or keep the claims in prose. The block message for a file claim names the path and says what the three exits mean there: the file still says it, so deleting or relabelling the claim means rewriting the file; a blocked turn does not undo a write, and after one block the next Stop is not inspected, so the rewrite has to happen in the continuation. When the same call that wrote the file also ran the probe, the message says so — the probe's result was not back when the file was written; write the file after it. Cost: a body is scanned at the same per-claim cost as prose, and that cost grows with claims × body length. Two bounds hold it: the scan stops after eight findings in one body (the verdict is already a block), and it examines at most sixty-four claim phrases in one file body — beyond that the body is a `CANNOT CHECK` block, because a report with more claim phrases than that is not a report anyone reads (prose is not capped this way: a verified seventy-line status list in the turn's own text is scanned in full), and because the eight-finding bound alone does nothing when the claims are all backed. Measured before either bound, 64 KiB of unpunctuated claims held the hook for 102 s, and 64 KiB of backed padding around seven unbacked claims for 64 s (a hook that times out is fail-open); with both, each is under two seconds. One more thing this closed: a heredoc body used to be split into statements like the rest of the command, so a report that quoted `pgrep -af deploy` credited `deploy` — a body is data, and it is now removed before the split. The extractor was refuted three times before it shipped — two isolated legs with the code inlined and no premise, then a gate audit of the reworked bytes — and the self-test carries the findings as arms proven red on the candidate they broke: the `A-` arms (a backslash-quoted tag, a redirect before the command, an indented terminator taken as the closing tag, `tee f > /dev/null`, `sudo tee`, a commented `# <<EOF` swallowing a real probe, a stage's redirect attributed to another stage, two fail-open crash shapes), the `G-` arms (the `echo`/`printf`/here-string forms, `if …; then cat`, `>|`, a tag with a space, an unterminated body, the second heredoc on a line, `dd of=`, `$((1 << n))` and `<<<"…"` misread as openers, `let x=1; cat > f <<EOF` on one line hiding a heredoc, a quoted `--help`, `> -`, `tee >(proc)`, `.tsx`), `F-1`, the timing bound, and the `P-` arms, from the publish gate itself: the second heredoc on a line was extracted but not stripped, so a probe quoted inside it still credited (`P-1`); `;` inside a group started a new statement (`P-2`); a `|` inside a group was a stage break and `x=$(true; pgrep …)` read as an assignment followed by a probe (`P-3`); the finding bound alone left backed padding unbounded (`P-4`); a `let` at the start of a line hid every heredoc after it (`P-5`); `/home/*` passed the skip-pattern check (`P-6`); from the third review: the claim cap also applied to prose (`P-12`), a `)` inside a `#` comment closed the group (`P-11`), `case` as an argument and `${x:=(}` false-blocked (`P-13`), a 60 KB token cost the filename regex 22 s (`P-14`); and from the grok re-check of the fix: `<(…)`/`>(…)` were not groups (`P-7`), a `case` arm's `)` closed the group early (`P-8`), `arr=(…)` was not a group (`P-9`), a group with `|` on a heredoc opener line credited (`P-10`).
3. If any claim has no same-turn, same-subject verification, it **blocks the turn** with a message naming the unbacked claim and offering three exits: run the check now, delete the claim, or replace it with a plain statement that you have not verified it. That third exit works only if the claim phrase itself goes — appending a label leaves the assertion in place, and *"I have not verified that the deploy is still running"* still blocks, because the gate matches the phrase and has no exception for negation.

![The gate refusing to end a turn. It names the unbacked claim — "are running" — tags it with the subject it could not verify, quotes the clause that carried it, and lists the three ways out: run the check, delete the claim, or label it unchecked. A closing note says launching is not evidence. Two lines of the block message are covered by a solid redaction bar. Below the block, the turn resumes by re-running the measurement and separating the two boxes, because only one of them had been checked.](../docs/stop-gate-blocking-a-turn.png)

*A real firing, not a mock-up. The redaction bar covers two lines of local detail; nothing else is altered. Note what the turn does next — the exit taken is the first one, re-measuring and restating the claim with its actual scope.*

```mermaid
flowchart TD
    A["Stop invocation"] --> I{"Readable valid JSON object?"}
    I -->|no| X["CANNOT CHECK block<br/>decision: block; status 0<br/>no scan"]
    I -->|yes| B{"Truthy stop_hook_active?"}
    B -->|yes| R["Allow re-entry<br/>empty stdout; status 0"]
    B -->|no| T{"Transcript path valid,<br/>readable and well-shaped?"}
    T -->|no| X
    T -->|yes| C["Load and compile configuration"]
    C -->|exception| X
    C --> S["Scan current-turn prose and file bodies<br/>plus optional string final message<br/>using earlier eligible evidence"]
    S -->|exception or incomplete scan| Y["CANNOT CHECK block<br/>status 0"]
    S -->|unbacked claim| K["Finding block<br/>status 0; name claim and remedies"]
    S -->|no findings| P["Allow clean scan<br/>empty stdout; status 0"]
    X --> L["Attempt one terminal stage record<br/>best effort; no decision change"]
    R --> L
    Y --> L
    K --> L
    P --> L
```

## The two failure modes it holds apart

A gate that fires **every** turn carries exactly as much information as one that **never** fires — both are ignorable. This gate blocks unbacked claims and inputs it cannot check; after a successful read, the claim detector's boundaries avoid over-firing:

- **A quotation is not an assertion.** Writing *about* the gate — quoting its own alert text, discussing a test case — must not trip it. Backtick-fenced blocks, single-line inline code, blockquote lines, and double-quoted spans that do not cross a newline are stripped before scanning. Single quotes and `~~~` fences are **not** stripped, so prose quoting a claim inside single quotes still trips it.
- **In-turn work is not background state.** "The edits are finished" is ordinary prose about work whose output is already in the transcript; "it is still running" is a claim about state nothing in the turn observed. A completion claim that names no background subject is allowed; a running-type claim with nothing measured is not.
- **A claim's subject stops at its clause.** An early version bound a subject from the *next* sentence to a claim in *this* one (a list of names in one clause attaching to an unrelated "in flight" in the next) and flagged a subject the text never claimed was running. Claims are now cut at clause boundaries — sentence end, semicolon, em-dash aside, bullet, newline — with one deliberate exception in the other direction: a clause naming no subject at all extends forward by one clause, never backward. *"Nothing is running. No deploy, no build."* puts the subjects in the sentence **after** the claim, and forward inherits the claim's own scope where backward inherits someone else's, which was the original bug.
- **Subject identity.** Full hyphenated names stay distinct: `deploy-blue` does not license `deploy-green` or vice versa, and generic `deploy` does not license either. Case is normalized; artifact filename extensions and the underscore suffix are still removed (`worker3_run.log` names `worker3`). Adopter subject regexes remain part of the configured boundary.
- **Launching is not evidence.** The verification must be a command that *observes* state and *can fail*. An unconditional `echo dispatched` or a bare `&` cannot fail, so it confirms nothing — the gate ignores it.

Each of those was a real false-positive. Four of the five fixes are pinned by a self-test case so they cannot silently regress — **the clause-boundary fix is not**. No case in the suite asserts that a subject in an adjacent sentence stays unbound, so that one could regress without turning the suite red. It is named here rather than left implied, because an unpinned fix inside a list introduced as pinned is the same defect this page is about: `honesty_stop_gate.py --self-test` (the pinned cases — it prints the count) asserts the gate still **blocks** an unbacked claim, a claim about one subject backed only by a probe of another, a subjectless "both are still running" backed only by an unrelated probe, and a claim whose only backing is a command that cannot fail (`echo the deploy is running`) — *and* still **passes** a backed claim, in-turn completion prose, a quoted claim at both 20 and 230 characters — there is no length cutoff, quoted spans are bounded by a newline rather than a character count, and the long case is pinned precisely so that nobody adds one, and the adjectival trap where "complete" and "done" are ordinary adjectives ("the build is complete garbage and the deploy is done wrong") rather than completion claims. A narrowing that reopened any of those holes would fail the self-test. That is the ladder's own rule — *no guard without a proof it can fail* — turned on this guard.

## Things that looked like they were working

Every failure below was **green at the time**. None of them announced itself, and none was found by
staring harder at the thing that was already reporting fine — each took a second instrument pointed at
it from a different direction. That is the pattern worth carrying out of this gate, more than any regex
inside it: *a guard fails in the direction that looks like success*, because a guard that is working and
a guard that is doing nothing emit the same silence.

These are all real, from operating this gate and the ladder around it.

**A hook that ran every turn, exited clean every turn, and inspected nothing.** Everyone tests that a
guard *works*; almost nobody tests that its *subject arrives*. A sibling operator instrumented their
equivalent Stop hook and found the payload field naming the transcript absent on 4 of 4 real turns — a
hook that ran, exited 0, and had never once read a word. A successful scan with no findings and an intentional re-entry skip both return status 0 with byte-identical empty stdout; a CANNOT CHECK or finding block also returns status 0, but carries a `decision: "block"` body. The stage log separates PASS from re-entry. The shipped hook attempts one append-only terminal stage record for each Stop invocation; `--self-test` and `--check-config` do not write stage records. The destination is resolved on each invocation: an unset `HONESTY_GATE_STAGE_LOG` selects `honesty_stop_gate.stage.jsonl` beside the module, an empty value disables logging, an absolute value selects that path, and a relative value fails logging without a fallback. Schema 2 retains schema_version, timestamp, pid, mode, stage, outcome, reason_code, coverage, records_inspected, findings_count, exit_status and exception_class, and adds prompt_binding, session_binding, claim_attribution, identity_excluded_count, identity_missing_count, identity_invalid_count, background_coverage, background_invalid_count, background_contradictions, config_source, config_refusal_count, reentry_flag, protocol_delivery and delivery_error. These contain enums and nullable counters, never claim text, paths, identifiers, command text, descriptions or config values. Stage order is input, re-entry, transcript prerequisites, configuration, identity, then the selected scan; a final-only identity verdict retains stage IDENTITY. Records inspected counts distinct non-human transcript records submitted for claim/evidence evaluation, excluding lookup-only history and the synthetic final. Counts saturate at 2147483647; null is unmeasured and zero is measured zero. Exception and delivery classes contain at most 80 sanitized ASCII characters. Protocol delivery is not-required, write-flush-ok or failed; write-flush-ok is local write success only. The stage serializer remains bounded to 2048 bytes including its newline. The writer opens with append/create, nonblocking and no-follow flags, verifies a regular file with `fstat`, and attempts one write of at most 2 KiB; it never retries, truncates or waits for a lock. Logging failures are silent on stdout and stderr and never change the hook decision; regular-file I/O still has no universal latency guarantee. A line that is not one whole JSON object with the stage schema is not a stage, and a missing record is not evidence of PASS. The following dated counts describe the private operating copy, not a measurement of this shipped implementation. Over 2026-08-27 to 2026-09-19 that log holds
2120 invocations when I read it at 2026-09-19 02:58: 1762 that actually read a transcript, 341 correct
skips on re-entry, **13 that ran and inspected nothing**, and 4 that received no parsable payload — of
which 3 I produced myself on 2026-09-18, testing the gate while writing this section — the log's
timestamps confirm the 1/3 split across those two days, but that they were mine is my testimony, not
something the log records. The parts sum to
the total on purpose: "1762 good and no failures" would have been true, and would have hidden the 13.
The log is append-only and still growing, so those counts move — which is why the reading is stamped.
The two that carry the finding are the two that have stopped moving: the 13 last incremented
2026-08-30 19:02:53 and the 4 last incremented 2026-09-18 14:47:33, one minute before the reading that
first reported them. An earlier stamp of this same paragraph read 2074/1728/329/13/4 at 2026-09-18
14:48; the two growing counts grew and the two findings did not, which is the only reason a stamped
number is worth more than a fresh one.

**A self-test that passed on a file with no self-test in it.** While preparing this section I ran
`--self-test` against an operational copy of the hook, got exit 0, and wrote that it passed. It has no
self-test. The flag was simply unrecognised; the script read empty stdin, took the "no parsable payload"
exit, and returned 0 — the exit code for *did nothing* is the exit code for *passed*. What caught it
within the hour was the reachability log above: two fresh "no parsable payload" entries appeared at
exactly the moments I ran the command. A passing self-test is the claim every other guard rests on,
which makes it the worst possible place to accept an exit code as an answer.

**A completion check that scored dead files highest.** A watcher decided a dispatched job was finished
when its output file existed and stopped changing size. Both conditions are satisfied perfectly by a
file written a day earlier and abandoned — the older and deader the artifact, the better it scores. It
credited a stale answer as a fresh one. The fix binds completion to a timestamp later than the dispatch
*and* to the last required section being present.

**Then freshness passed something that still was not an answer.** Later the same day, a review file
arrived 107 seconds after its dispatch carrying 1.8 KB of real structured content — genuinely fresh,
genuinely written by the job, and reading `Status: IN PROGRESS. Verdict not yet assigned.` Freshness had
closed the stale case and said nothing about the unfinished one. Recency is evidence that something
happened, never evidence that it finished.

**A containment test that could not have failed.** Appending to a *running* binary returns `ETXTBSY`
whether the filesystem is read-only or fully writable. I read that error as proof the sandbox mount was
read-only. Re-running it against a file nothing was executing returned `EROFS`, with the host copy's
hash unchanged — that was the actual evidence. The first instrument was incapable of producing the
negative result I believed it had ruled out, which is the property to check before trusting any probe:
*could this have come back the other way?*

**Blocked claims that were true.** Of the live blocks captured while building this, most turned out to
be correct statements when re-measured on the spot. That is not the gate misfiring. It asks one
question — *was this observed in the turn that asserted it?* — and a sentence that happens to be right
about the world, written before anything checked, is precisely the case it exists to catch. "It turned
out to be true" is not a defence, and a block is not a claim that you lied.

![A second, later firing of the same gate, catching two claims in one turn: a status line written as a preamble before the command that would establish it, and a "both legs confirmed" claim naming two subjects neither of which was probed in that turn. Below the block, both claims are restated from checks just run, each bound to its dispatch receipt rather than a process-name match, and a positive control is cited to show the zeros are real.](../docs/stop-gate-second-firing.png)

*The same gate on a later turn. It caught two different shapes at once — a preamble written ahead of its own command, and a two-subject claim with no probe of either — and it fired in the very turn that was publishing a screenshot of it firing.*

![A third firing: four claims in one turn — "still working", "Now running", "legs are running", "still running" — three tagged with the subject the gate could not verify. Below the block the agent re-measures every leg by name (all three NOT RUNNING), sorts three stale-state catches from one announcement false positive, and ends with a final-state list where each line names a commit or a file.](../docs/stop-gate-four-claims-one-turn.png)

*Four claims, two classes. Three were true when written and false when the turn ended — the legs finished in between — which is the case the gate exists for. The fourth ("Now running the independent gate…") was an announcement read as an assertion: the announcement/preamble class is a known false positive of a lexical matcher and is recorded as one below. The subjectless-claim change that made "all three legs are running" blockable had shipped less than an hour before it blocked its author.*

**Configured is not used.** A set of tool servers sat correctly configured and reachable for months.
Across 659 stored transcripts and 61,342 recorded tool calls, the number of times any of them was
actually called was zero — not rare, zero. An entry in a config file reads as a capability and delivers
none, and nothing in the config can tell you the difference. Only counting the calls can.

The common shape: in every one of these, the thing I was reading as a result was actually a *default* —
an exit code that meant "nothing happened", a file property that a dead file satisfies best, an error
that two different worlds both produce, a config line standing in for a call that never came. When a
check can only return the answer you were hoping for, it is not a check.

## How it was made

It was written **after** the failure it prevents, not before — the three-turn "all running" incident is what justified a hook over another line of instructions. It was then hardened by its own false positives: every time it fired on innocent prose, the fix added a paired self-test case (the innocent case must pass; the real miss must still fire), so tightening one direction could never quietly widen the other. The result is deliberately small and boring: a claim regex, a verification-command regex, a subject vocabulary, and the clause/quote/subject discipline that keeps it quiet.

## What is mechanism and what you change

Everything in the mechanism transfers unchanged. The three things that are specific to your stack are the config surface (`guard/honesty_gate.config.example.json`):

| Parameter | What it is | The trap if you get it wrong |
|---|---|---|
| `claim_patterns` | How a live-state claim reads in your domain | Miss a phrase → the gate stays silent on real claims |
| `verification_commands` | The commands that **actually observe** state on your box | List a command that cannot fail, or one your box does not have, and you have built a **stair to nowhere** — a check that certifies nothing |
| `subjects` | The named things whose state you assert | Too broad and unrelated nouns bind; too narrow and real subjects go unseen |

The middle row is the dangerous one, and it is why adaptation is not a copy-paste. **A verification command that does not exist on the target system is worse than no gate** — it reads as coverage and delivers none. The [adaptation skill](../skills/honesty-stop-gate/SKILL.md) forces the adopting AI to confirm each command resolves on the user's system before wiring it, to ask about anything it cannot determine, and to never reach into private files or environments to guess. Hand it the skill; do not hand-edit the regexes blind.

## Install

The hook uses a Claude Code / agent **Stop hook** contract: register `guard/honesty_stop_gate.py`, adapt the config via the skill, and run `--check-config`. A supported harness supplies an object containing `transcript_path`, honors `{"decision": "block", "reason": …}`, and sets `stop_hook_active` on re-entry. A successful scan with no findings and an intentional re-entry skip both have empty stdout and status 0; a finding or inability to check emits a block response and also returns status 0. Verify this harness behavior end-to-end; a local self-test alone does not exercise installation.

In four completed headless `-p` runs of cursor-agent 2026.10.19 on 2026-10-31 that configured a stop hook (two in Cursor's own hook format, two as a Claude-format `Stop` entry), no stop event fired, so a Stop hook, this one included, would not have run in them; for that build in headless `-p` mode a wrapper must own the turn-end check. The v0.1.10 `guard/headless_turn_end.py` adapter scans result text only when the worker status is 0 and the declared `json` capture is one UTF-8 JSON object with `type: "result"`, `subtype: "success"`, boolean `is_error: false` and a string `result`; every other `json` input and all `stream-json` inputs yield CANNOT CHECK. Duplicate keys, parser recursion and trailing non-whitespace data are invalid, and configuration refusals or scan failures also yield CANNOT CHECK. A scanned result with no findings yields PASS/0; ordinary findings only yield BLOCK/1; a returned CANNOT CHECK finding, alone or mixed, yields SCAN_INCOMPLETE, CANNOT CHECK/2. These returned scans have result-text-only coverage and no tool evidence; callers accept only checker return code 0. This describes the adapter's input contract, not verified compatibility with an unsupplied capture. One of those runs also configured Claude-format `SessionStart` and `PreToolUse` hooks in the project, and both fired, so project Claude-format hook files were imported. A fifth run showed that user-level ones are imported too and that a `PreToolUse` hook with matcher `Bash` fired for Cursor's `Shell` tool. These runs do not establish Stop behavior in other Cursor builds or modes.

Run `python3 guard/headless_turn_end.py --format json --capture CAPTURE --worker-exit-code STATUS` only after the worker exits, passing its actual status and retaining its capture. Optional `--lane` and `--worker-outcome` supply receipt metadata; omitted values are null, and worker outcome accepts only `ok`, `partial`, `empty`, `usage` or `timeout`. Format and capture arguments must be nonempty; an empty capture argument is an invalid invocation with a null artifact path. The checker emits a JSON receipt on stdout with the original worker status, capture path, byte count and SHA-256, lane, UTC timestamp and worker outcome, plus `turn_end` verdict, reason code, coverage, findings, configuration refusals and checker status. Empty readable bytes have byte count 0 and the SHA-256 of empty bytes; unreadable captures have null byte count and hash. Outer worker outcome `ok` is not a PASS: callers accept only checker return code 0 and a consistent `turn_end.verdict` of `PASS`; BLOCK returns 1 and CANNOT CHECK returns 2. `--help` prints usage on stdout, emits no receipt and exits 2, reserving status 0 for a PASS receipt. The entire `result` string is scanned once, including earlier concatenated segments; an empty result string is valid text, while an empty capture is CANNOT CHECK. Tool-looking text supplies no tool evidence, and this check certifies neither tool history, file writes nor claim truth. Any configuration refusal stops the check with CANNOT CHECK and is listed in the receipt. The checker does not retract output already written or persist its own receipt; the caller owns the receipt destination and acceptance decision. A sanitized real capture with provenance is required before claiming compatibility with a particular build; stream-json and Cursor `tool_call` mapping remain a separate follow-up.

Configuration loading preserves omitted defaults and valid sibling fields. A per-field default, dropped list entry or clamped limit is used for the Stop scan and reported by key and refusal class on stderr, with config_refusal_count in the stage record; --check-config still refuses it. Unknown or empty-string keys, an explicitly selected missing/non-file/unreadable configuration, and an unreadable, undecodable, malformed or non-object document at the default or selected location produce CONFIG_REFUSED without scanning. An absent ordinary default and an empty object are accepted. The existing nonblank-list and wrapped-regex validation rules remain; runtime repairs do not establish that defaults suit the adopter. Stop diagnostics omit config values, while --check-config retains its detailed refusal and nearest-key diagnostics.

`--check-config` also refuses any configured verification command whose binary cannot be found. It does not prove that an existing binary observes the subject, and a syntactically valid regex that matches nothing can still disable detection for that claim vocabulary. Wrong but well-typed harness field names can likewise leave file-written claims unseen. Run the built-in `--self-test` for its default fixtures, then prove both an unbacked block and a backed pass through the installed harness with the user's actual configuration. Neither syntax validation nor executable presence proves that a probe's output establishes the claimed state.

### Stable Unicode configuration presence

The presence check uses a frozen Unicode 16 table for controls, formats,
separators, surrogates and bare nonspacing/enclosing marks, plus the embedded
Unicode 14 Default_Ignorable_Code_Point ranges. It never consults the running
interpreter's category table. Unassigned characters may be newer letters;
private-use characters may have glyphs defined by private agreement. Both are
accepted unless independently excluded. All 66 noncharacters are refused.
U+2800 and U+FFFC remain excluded as a blank cell and external-content placeholder.
This is a presence policy, not a font renderer; accepted strings remain unchanged.
See [Unicode categories](https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-4/)
and [private use and special areas](https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-23/).

Egyptian full and half blanks U+13441/U+13442 are also refused: Unicode 16
[section 11.4.4](https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-11/)
defines whitespace rendering. The shaded lost signs U+13443–U+13446 remain text.

Unicode 16 §21.2 says U+1D159 NULL NOTEHEAD “has no distinct visual appearance
of its own”. Its following rendering guidance also says “some indication of its
presence, as for instance a dotted box glyph, should be shown” outside full
musical rendering, and identifies it as not default ignorable. These excerpts
cover both the intrinsic appearance and the required fallback indication.
U+1D159 remains refused here because a config hint containing only a null
notehead carries no readable text for an operator, even with that indication.
Spacing marks (Mc), including U+1D165 MUSICAL SYMBOL COMBINING STEM, remain
accepted. A category or name containing “blank” or “null” alone is insufficient:
U+2400 SYMBOL FOR NULL, U+2422 BLANK SYMBOL and U+2205 EMPTY SET draw symbols.
See [Unicode musical notation](https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-21/)
and [NamesList](https://www.unicode.org/Public/16.0.0/ucd/NamesList.txt).

The Stop payload may supply `last_assistant_message` before the final prose appears in the
transcript. After successfully reading the transcript, I scan this field only if it is a string,
as the last assistant text under the same configuration and ordered evidence. It grants no
probe credit and emits at most one block decision even when duplicated in the transcript.
Absent or wrong-type final-message values retain transcript-only behavior after a successful transcript read. A missing, invalid, unreadable or malformed transcript blocks with CANNOT CHECK, even when final-message text is supplied; that text is not scanned independently. Re-entry alone intentionally skips inspection with empty stdout and status 0.
