# The guard ladder

This page is a part of the [README](../README.md#the-guard-ladder), moved here in the same words. Only the links were adjusted.

![The guard ladder: run_guards.sh runs eight guards in order, and always all eight. A bad result is recorded and the next rung runs; there is one exit code, after rung 8. Pass 1, with --with-canary: rung 1 finds a guard not shown to fail (VACUOUS, NOT_APPLIED or BAD_FIXTURE). A violation is recorded, nothing below it is certified, the other seven rungs run, and the exit code is 1. Pass 2, with --with-canary: every rung holds, exit code 0, clean. Pass 3, the default run: rung 7 is a dry run that checks wiring and probes no leg. That is recorded as unmeasured, rung 8 runs, and the exit code is 2, which wins over 1.](anim/guard-ladder.gif)

<details><summary>diagram source (mermaid)</summary>

```mermaid
flowchart LR
    S([run_guards.sh]) --> T1["1 - teeth_prover <br/>plant defects, expect red"]
    T1 -->|"HAS_TEETH / OVERBROAD: pass"| T2["2 - contract agreement <br/>every surface states the same contract"]
    T1 -->|VACUOUS / NOT_APPLIED / BAD_FIXTURE| X1["VIOLATION recorded <br/>a guard not shown to fail <br/>nothing below it is certified"]
    X1 -->|the next rungs run| T2
    T1 -->|"UNMEASURED: recorded, the next rungs run"| T2
    T2 --> T3["3 - unit gates <br/>the guards' own tests"]
    T3 --> T4["4 - guard self-tests"]
    T4 --> T5["5 - negative control"]
    T5 --> T6["6 - public-byte scrub"]
    T6 --> T7["7 - leg liveness"]
    T7 -->|"default dry run: wiring only"| UM(["UNMEASURED recorded <br/>no leg was probed"])
    UM -->|the next rung runs| T8
    T7 -->|with --with-canary| T8["8 - repo shape"]
    T8 --> EX(["one exit code <br/>0 clean, 1 violation, 2 unmeasured <br/>2 wins over 1"])
    style X1 fill:#3a1a1a,stroke:#e63946,color:#ffffff
    style UM fill:#3a2a1a,stroke:#ffb347,color:#ffffff
```

</details>

Guards in this ladder run on artifacts after the fact. Two more run *inline*, on the agent itself: one
before a dispatch starts, one before a turn ends. Here is the first of them refusing to launch a
sub-agent:

![A PreToolUse hook refusing an Agent launch: "FINDINGS DISPATCH WITH NO OUTPUT FILE refused (4298 chars, findings-type)". The message explains that a sub-agent's result arriving only as text leaves no durable artifact, cites a real loss (a box lost the citations behind two of its three strongest research claims that way), tells the caller to name a file the agent owns, lists what the check does NOT see and says its silence is not evidence, and names the override token, which is counted. Below it the agent adds an output file and relaunches.](findings-dispatch-guard-refusal.png)

The brief asked a sub-agent for findings and named no file for them. The hook read the prompt, saw a
findings-shaped request over a size threshold with no owned output path, and refused the launch — a
result that arrives only as text in the caller's context is gone the moment that context is
summarised, and the message cites the time that happened. Three things in that block are the
point of this whole section. It says what it cannot see (a short request, a promised path never
written, findings asked for under a different verb), so its silence is not read as coverage. It has an
override, and the override is greppable and counted, so routing around it leaves a trace. And the
fix it demands is mechanical — name a file — so the cost of complying is lower than the cost of
arguing. The hook itself is part of my private harness and is not in this export; the pattern is
what travels: a guard on the agent's *inputs* that refuses work whose result would have nowhere to
land.

### The honesty stop gate — a guard that watches the agent's words

The ladder above proves *artifacts* can fail visibly. One guard turns the same law on the agent's own
claims: a [**Stop hook**](../specs/honesty-stop-gate.md) that refuses to end a turn asserting live state
("the job is running", "all three legs completed") the turn never measured. It reads the current turn,
finds configured live-state phrasings in the prose and verification commands in the tool calls, and
blocks when such a claim has no same-turn record naming its subject — because reporting an *intention* as an *observation* feels
identical from the inside and no advisory rule catches it. It carries its own teeth (`--self-test`
proves it still blocks an unbacked claim and passes a backed one), and adapting it to another stack is
a guided step, not a copy-paste: [`skills/honesty-stop-gate`](../skills/honesty-stop-gate/SKILL.md) forces
the adopting AI to confirm every verification command actually exists on the target box — a check
pointed at a missing command is a stair to nowhere that reads as coverage and delivers none.

![The honesty stop gate refusing to end a turn: it names the unverified claim, quotes the clause that carried it, and lists the three ways out. Two lines of the block message are covered by a solid redaction bar.](stop-gate-blocking-a-turn.png)

Above is the gate refusing to end a turn. Two lines of internal guidance were covered with a solid
bar after the capture; everything else is the blocking message as emitted. It names the claim, quotes
the clause that carried it, and gives three exits: measure it now, delete it, or replace the
sentence with a plain statement that I have not verified it. The live-state phrase itself has to go —
appending a label leaves the assertion standing and the gate still blocks. (The capture above predates
that wording: it shows the third exit as *"LABEL it plainly as unchecked"*, which read as though a
label were enough. It was not, and the shipped message now says the claim phrase must go.) The lines underneath are the agent taking the first exit — re-running the check,
then splitting a claim that held for one machine and had never been checked on the other.

It is not decoration, and it is not a single staged example. Here is the same gate firing again a
couple of turns later, on two different claims, during the very turn that was preparing the screenshot
above:

![The same gate firing on a later turn, catching a status line written before the command that would establish it, and a second claim with no same-turn probe of its subject](stop-gate-second-firing.png)

The second is the more instructive one. `"Now running"` was a **preamble** — a status written on the
way *in* to the command that would establish it. `"Both legs confirmed"` rested on a measurement from
an earlier turn. Both were blocked; the closing lines are the restatement that followed, each fact
tied to a check run in the turn that asserted it.

And here it is doing the thing it was built for, on the turn that shipped its own fix:

![The gate blocking four claims in one turn — "still working", "Now running", "legs are running", "still running" — three of them tagged with the subject it could not verify. Below the block, the agent re-measures each leg by name and finds all three NOT RUNNING, then separates the three stale-state catches from one announcement false positive, and closes with a final-state list in which every line is tied to a commit or a file.](stop-gate-four-claims-one-turn.png)

Four claims in one turn, and the split matters. Three were **stale state**: true when the sentences
were written, false by the time the turn ended, because the legs had finished in between. That is
exactly the failure the rule exists for — a present-tense "running" is a claim about *now*, and now
had moved. The fourth, *"Now running the independent gate…"*, was an announcement of a command about
to run, read as an assertion about one already running; that is a known limitation of a lexical
matcher and it is logged as one, not excused. The lines underneath are the recovery: every leg
re-measured by name, the four claims sorted into the two classes, and a final-state list where each
line names the commit or the file it rests on — that list is the turn's own closing report, a vendor
evaluation verdict included, left as captured so the recovery reads in its real context. One detail worth noticing: the change that made a
subjectless "all three legs are running" blockable had landed less than an hour before it blocked
the agent that wrote it.

**Read it for what it is.** This is a lexical first-stop check, not a proof. It matches configured
claim phrasings against earlier tool records in the same turn that name the subject.
Checks do not expire with time. A later stop or restart can cancel one. After `pgrep -af deploy`,
check again if you issue `pkill -f deploy` or `kill` with a process number from that result.
The [specification](../specs/honesty-stop-gate.md#what-it-does) gives the limits of that rule.
It does not judge what a check returned: a `pgrep` that found nothing still counts as a check.
A subject pattern can read two names as one, such as `deploy-blue` and `deploy-green`: a check of either
then counts for both, and a stop of either cancels it for both. The gate misses claims outside its patterns.
A pass means *no unbacked claim was recognised*. It never means
the sentence is true. What it removes is the common, silent case where no check was even
attempted — which, on the evidence of these two captures, keeps occurring.

That is the organizing idea applied to prose instead of artifacts, with a deliberately weaker binding.
A guard binds a *check* to a live target that can go red; this binds a *sentence* to the presence of a
same-turn record naming its subject. This hook does not adjudicate what `pgrep` printed. But both fail
the same way when they are not bound at all: silently, in the direction that looks like success.

Both screenshots are **this fleet's own configured instance**, not the shipped defaults. The gate is
config-driven: the claim patterns, the commands that count as verification, and the suggestion line
all come from a config file. The verification command the message offers in these captures
(`leg-status`) is my own wrapper; an adopter's line names theirs. `--check-config` flags any verification command whose binary does not resolve on the
box it is run on — so run it on the target box; it has no notion of a remote host. That is the
stair-to-nowhere check described above.

### Same teeth, different rung count

The laws are the same; consequence and reversibility decide the rung count. See the canonical
[rigor spectrum](../specs/rigor-spectrum.md) before importing a larger inventory.

| Pattern-library workflow | User-facing app, updater, or long-lived corpus |
|---|---|
| Prove a few guards can fail; add a guard after a named failure mode. | Keep the same base, then add release rehearsals and broader invariants for the actual blast radius. |
| Accept a narrowly scoped check that rejects its unknowns. | Rehearse cross-surface and rollback failures before release. |
| Stop after five copied practices when the project is reversible. | Fund more rungs when users, self-updates, or irreversible corpus changes justify them. |

**If you only take one thing:** copy the five baseline practices in the rigor guide, then add rungs only for a named risk.
