<p align="center">
  <img src="docs/banner.png" alt="Agent-FleetOps — a harness for multi-agent fleets: operational tooling and verification" width="100%">
</p>

# Agent-FleetOps

Agent-FleetOps is a harness for people who run several AI agents at once. A harness is the tooling around a model, not the model itself. This one has a hook that blocks an agent's turn when it says a job is running or done and has not checked that in the same turn, guards that test what the agents hand in, templates for giving them work, and a terminal monitor for the whole fleet. You bring the agents: they run in the programs you already use, such as Claude Code or Codex. The hook needs a program that calls Stop hooks and lets them block a turn; it is written for the way Claude Code does that.

>**So you wanna run an AI Fleet without it turning into a hallucination circus? I've put together a generalized version of my collection of skills and tools, please use as you see fit. This is not prompt engineering, more like automatic babysitting. I hope it helps, if you like what I've put together, throw me a star and I'll keep updating as I improve on the design, thanks!**

## See it work

Three commands. They need Git and Python (tested with 3.11 and 3.12), install nothing, and need no model, no graphics card and no account:

```bash
git clone https://github.com/sherifican/Agent-FleetOps.git &&
cd Agent-FleetOps &&
python3 examples/demo_contract_verdicts.py
```

The demo makes four temporary copies of four files that must share one vocabulary, damages three of the copies on purpose, and runs the real [contract guard](guard/contract_agreement.py) on each one:

| What the demo did | What the guard says | Exit status |
|---|---|---|
| Left the copy alone | all surfaces agree | `0` clean |
| Added a word to one file that the others do not know | `addendum has SHELVE not in validator` | `1` violation |
| Deleted one of the files | `UNMEASURED: rollup` | `2` no verdict |
| Did both | both messages | `2` no verdict |

The third row is the point of this project. A check that could not look is not a pass, so it gets its own answer. The fourth row shows which answer wins when both happen: the guard still names the violation, and the exit status says that not everything was read.

> **A report that cannot fail is indistinguishable from a report that passed.**
> Bind every guard, test, count, path and status to a live target, and run the case that turns it red.
>
>Every model is a genie with a parser. FleetOps exists because “technically correct” is not the same thing as “what I actually wanted.”

## Where to go from here

| You want to | Start here |
|---|---|
| see your own agents on one screen | [Try the monitor](#try-the-monitor) |
| stop an agent from saying "it's running" when it has not looked | [the honesty stop gate](docs/guard-ladder.md#the-honesty-stop-gate--a-guard-that-watches-the-agents-words) |
| adopt one piece, or a few | the [minimum viable slice](adopt/README.md#minimum-viable-slice), then `eval-integrity`, `generate-review-fix-loop` and `model-routing-table` |
| let your AI do the setup | [Set it up with your own AI](#set-it-up-with-your-own-ai); the agent records missing GPUs and CLIs as `ABSENT` |
| compare local models on real hardware | [Measured on two boxes](#measured-on-two-boxes) |
| know why it is built this way | [docs/why.md](docs/why.md) |

You do not need two workstations. It works on one box; the two-workstation setup that produced it is provenance, not a requirement. You also don't have to use every pattern here, only the ones that make sense for you.

## If you are looking at this as a sample of my work

I designed this harness and run it every day with several AI agents, among other things to build [ParaKit](https://github.com/sherifican/ParaKit-Open_Source), my open-source tool that turns songs into drum charts. These four places show the most in the least time:

- **Tests that are tested.** The [teeth-prover](guard/teeth_prover.py) damages good input ten times and reports whether the checks notice. **15327 tests collected in `guard/tests/`**, none of them needing a live fleet, a network or a credential; [guard/README.md](guard/README.md) explains which arms skip and why.
- **A real program.** [fleet-tui](#fleet-tui-running) is a terminal monitor with its own test suite, which runs on every push to `main`.
- **Numbers with their conditions.** The [model measurements](bench/README.md) carry device labels and sample sizes, and the runs that went badly are in there too.
- **Limits, written down.** [What's runnable vs contract-only](#whats-runnable-vs-contract-only) says which parts are programs and which are only written agreements. The mutation harness needs a private measurement corpus that a fresh clone does not have. Without it, it stops with "not measured" instead of passing.

## Try the monitor

The monitor runs on Python 3.11 or newer (the range `tui/pyproject.toml` states). On Debian and
Ubuntu, `python3 -m venv` also needs the `python3-venv` package. Clone, install into an environment
inside the clone, and start it in a terminal:

```bash
git clone https://github.com/sherifican/Agent-FleetOps.git
cd Agent-FleetOps
python3 -m venv tui/.venv
./tui/.venv/bin/python -m pip install -e 'tui[dev]'
./tui/run.sh
```

Press `q` twice to quit. A fresh clone knows nothing about your fleet, so many panels start out empty or say
`not configured: <key>`; [Point the TUI at your fleet](tui/README.md#point-the-tui-at-your-fleet)
lists what each key reads, and [the adoption guide](adopt/10_tui.md) has the same setup with a check
after every step.

## How the pieces fit

![How the pieces fit: the dots on the left are waiting writers. The driver lock admits one writer at a time into fleet activity while the next waits. Three lanes lead on from there. fleet-tui observes: its refresh loop is read-only, its controls are owner-triggered, nothing is autonomous. guard/ verifies: teeth_prover shows that each of the 10 judging checks in research_properties can fail, and the verdict is 0 clean, 1 violation or 2 UNMEASURED, where 2 dominates 1. The curation loop evolves the rules: a review panel with a verifier first and then a vote of independent models, a deterministic apply that matches exactly or refuses, a second-model diff audit, then a git commit that can be reverted.](docs/anim/how-the-pieces-fit.gif)

*In this diagram, "teeth_prover" checks the 10 judging checks in `research_properties`, not every guard; see [guard/README.md](guard/README.md).*

<details><summary>diagram source (mermaid)</summary>

```mermaid
flowchart TD
    W["Fleet activity <br/>local + cloud model legs"] --> T["fleet-tui <br/>OBSERVE - refresh loop is read-only <br/>owner-triggered controls, nothing autonomous"]
    L["driver lock <br/>SERIALIZE - one writer per tree <br/>(specs/driver-lock-protocol)"] -->|gates writes| W
    W --> G["guard/ <br/>VERIFY - drift guards"]
    TP["teeth_prover <br/>can the 10 judging checks fail?"] -->|proves| G
    G -->|"0 clean / 1 violation / 2 UNMEASURED <br/>(2 dominates 1)"| V{verdict}
    W --> C["curation loop <br/>EVOLVE - propose rule changes"]
    C --> H["review panel <br/>verifier first, then independent-model vote"]
    H --> A["deterministic apply <br/>exact-match or refuse"] --> D["second-model diff audit"] --> R["(git - tracked edits revertible)"]
    style TP fill:#1a3a2a,stroke:#39d36f,color:#ffffff
    style H fill:#3a2a1a,stroke:#ffb347,color:#ffffff
```

</details>

Observation never mutates, writers that take the driver lock work one at a time, verification must be able to fail, and
evolution of the rules themselves passes a review panel (verifier first, then independent-model vote). The three loops share one substrate: recorded artifacts and rule changes are file-backed and
diffable. Git-tracked edits are revertible; model calls, live fleet activity, and external actions
(services, cron, shell hooks) need their own rollback.

That rule is enforced on this repository itself: the export pipeline's secret scanner and
never-publish wall-checker each carry planted-mutation self-tests, and both caught real defects in
their own first hour (a JSON-style key pattern gap; a hardcoded test that could never fail on
another machine). The commit history tells that story.

## Measured on two boxes

I run local models on two machines: Box A with two RTX 5060 Ti of 16 GB each, and Box B with one Radeon AI PRO R9700 of
32 GB and a large pool of shared memory. Before a model gets work here I measure what fits, how fast it is and what it
can do beside the alternatives.

![Bar chart of the best recorded writing speed of each model shown, with the size of the model file and the memory pool in each bar. The figures behind it are in docs/measurements.md and bench/README.md.](bench/01_peak_throughput.png)

What I took from the numbers:

- **What fits decides more than the card's name.** In [ten paired runs on Box A](docs/measurements.md#one-card-or-two), a
  second 16 GB card added little speed to the five models that fit on one, 1.03 to 1.14 times for writing. For the five that
  did not fit on one card it was 1.7 to 3.3 times.
- **A new model has to win a place.** In December 2026 I tried several. Qwen4 got the reading work and the code drafts that a
  test decides. Others were turned down against rules that I had written before the run.
- **Corrections stay on the page.** Where I had labelled a run with the wrong device or described a comparison wrongly, the text
  says so, with the date.

**What you'd actually need to reproduce this.** For the harness: no graphics card at all. For the model numbers: graphics
memory decides, and a model either fits or it doesn't. Box A is deliberately mismatched, mainstream hardware, so that you
can size your own against it:

| | Box A | Box B |
|---|---|---|
| **Graphics** | two RTX 5060 Ti, 16 GB each | one Radeon AI PRO R9700, 32 GB, and the processor's own Radeon 8060S |
| **Motherboard** | MSI MAG B550 TOMAHAWK MAX WIFI; one card at PCIe 4.0 x8, the other at PCIe 3.0 x4 | GMKtec EVO-X3 mini-PC |
| **Memory** | 64 GB DDR4 at 3200 MT/s; before 2026-09-06 a mixed 32 GB kit at 2933 MT/s | 122 GiB LPDDR5-8000, shared with the processor's graphics |

[Both boxes in full](docs/measurements.md#the-boxes), with drivers, power limits and which runs used which memory.

[All measurements, with their conditions](docs/measurements.md): what fits, one card or two, power, Qwen4, drafting, the
two boxes and the models that I tried. The data files are in [`bench/`](bench/README.md).

## What's here

The harness, by directory:

| Dir | Contents |
|---|---|
| `tui/` | **fleet-tui** — a Textual terminal monitor for a local/cloud model fleet. 27 headless source modules (excluding `__init__.py`) behind a 4134-test hermetic suite; strict one-way pipeline (pure readers → pure formatters → app), frozen dataclass contracts, safe-default degradation. CI runs the full suite on pushes to `main` and on pull requests targeting it. |
| `skills/` | **Generalized agent-discipline procedures** — evaluation integrity, model routing (the living-table method), the local-lane build loop, multi-agent code workflow, research dispatch/verification, memory ops, brain bookkeeping, protected-function guards, blocked-page retrieval, the [should-we](skills/should-we/SKILL.md) directive check (interrogate the premise before executing an imperative), and more. Each encodes failure stories from real operation. The portable start-list is in [`adopt/20_skills.md`](adopt/20_skills.md); you are not expected to install them all. |
| `templates/` | Copyable dispatch, honesty, pinned-environment, and research-artifact patterns. Templates are adoption patterns, not automatic enforcement. |
| `_tools/` | The export pipeline's own gates — provenance wall-checker, secrets/personal-data scanner, and a **ref gate**, all mutation-proven (`--self-test`). The first two ask "is this tree safe to publish?"; the third asks the question they structurally cannot: **"what would a push actually publish?"** A history rewrite is only true of the branch you rewrote — this repo's own rewrite left a clean `main` beside two leftover refs that still carried the trailers and build artifacts the rewrite removed, the backup branch one `push --all` and both one `push --mirror` away from being republished. That is history, not current state; what the gate reports today is what it finds on the clone it is pointed at: refs outside the publishable allow-list, never-publish paths still reachable, and AI co-author trailers. Content gates scan a worktree; pushes carry refs. |
| `guard/` + pipeline surfaces | **The drift-guard core** — teeth-prover (each of the 10 judging checks in `research_properties` proven able to fail), contract-agreement across four vocabulary surfaces, 15327 tests collected in `guard/tests/`, and a sandboxing mutation harness that fail-closes without its measurement corpus, and the [honesty stop hook](specs/honesty-stop-gate.md) in `guard/` that blocks a turn asserting unmeasured live state. In the contract guard `2 = UNMEASURED` wins over `1 = violation`. |
| `specs/` | The multi-agent **driver-lock protocol**, the **curation-loop architecture**, the verified-system-map pattern, and the [research-team](specs/research-team-protocol.md), [rigor-spectrum](specs/rigor-spectrum.md), and [honesty-stop-gate](specs/honesty-stop-gate.md) guides. |
| `bench/` | **The two-box throughput operating log** — 197 measurements over 27 model tags, with sample sizes and device labels attached, the records of the [Qwen4 runs](docs/measurements.md#qwen4-on-the-two-boxes): speed by quant, prediction, memory and task counts against other local and cloud models, and the speed of [two models with drafting](docs/measurements.md#drafting-on-the-r9700). |

### fleet-tui, running

![fleet-tui v5.58 on December 9, 2026: a local Qwen4 in flight on the main box beside six cloud runs of grok, codex, agy and Claude, in a dark theme with orange frames](docs/screenshots/fleet_tui_v5.58_2026-12-09.png)

>*Captured live from my personal box, shows active models, session state, and more. critical for monitoring your fleet and verifying that what your model asserts about the current state is true.*

**December 9, 2026, 4:10 pm, version 5.58: a local Qwen4 beside six cloud runs.** The MODELS panel counts seven in
flight. The local one is `qwen4-iq4xs` on the main box, holding 14.1 GB of video memory; `gpu0`
has 15.0 of its 15.9 GB in use. The second box, on the right, has no model loaded. Each cloud row names the provider,
the task and the running time, and the model where it is known: a grok session (1 minute), codex on GPT-6.2 Sol
(25 seconds), agy on Gemini 4 Carbon (3 minutes), a Claude agent that builds tasks and scorers (57 minutes), and two
grok dispatches (1 minute and 25 seconds).

A local server counts as in flight while a client has a connection open to it. That does not say that the GPU is
computing, and the GPU line shows the difference: `gpu0` is at 1%, 56°C and 77.0 W, so the picture caught a moment with
hardly any computing. The receipts below tell what came just before: six files from `qwen4-iq4xs`, written between 4:07
and 4:09 pm. The `openai/` before its name there is a display fault that was fixed a day later; none of those files came
from OpenAI.

![fleet-tui v5.59 on December 11, 2026, monitoring two boxes: five cloud runs of grok, codex and Claude in flight, a table of local models with their runs and failures, and panels for health, jobs, backups, inbox and downloads](docs/screenshots/fleet_tui_v5.59_2026-12-11.png)

**December 11, 2026, 4:11 pm, version 5.59: the whole screen, panel by panel.** Newer and older pictures, with their
dates and what changed between them, are in [docs/screenshots](docs/screenshots/README.md).

Two boxes on one screen, in resizable collapsible cards. The left column is this box: services and stability beside
CPU, memory, disk and per-GPU readings; the models, split into in-flight, loaded and idle; and the governance panel.
That panel has the live, admitted, shadow, refused and stale counts of each provider lane, and beside them a LOCAL block
with the runs, the failures and the last run of each local model on each box. Under both stand the receipts that
dispatches write, and at the bottom past requests for advice. The right column starts with the second box over the LAN:
its own CPU, memory and disk, both of its GPUs read separately, its temperatures, its ollama version and the models it
has on disk.

Some panels mix the boxes on purpose. Receipts give each box its own column, and the jobs panel lists the scheduled
jobs of both side by side, so a job that exists on only one of them is visible without comparing anything. The header
shows the running version, so a look after a relaunch shows which version is on the screen.

What the monitor is *for* is in the cloud rows. **Five runs are in flight, through three providers**: a grok session and
codex on GPT-6.2 Sol, both 2 minutes old and both checking the same brief of that day; codex on GPT-6
Astra (1 minute); a Claude agent on Fable 5.2 that drafts alert triage (8 minutes); and a grok dispatch (39 seconds).
Each row names the work it was given, so an agent that says it is still working can be checked against the row. The lane
table keeps the boxes apart, too: codex has 659 admits from this box and 4 from the second, because a single pooled
number hides which machine did the work.

The local models have no run in flight at that moment, and the screen still tells what they did. The LOCAL block counts
65 runs of `qwen3.8:27b-r9700` on the second box without a failure, and 10 runs of `qwen4-q6k` there, 4 of them failed.
That is `qwen3.8:27b`, set up for the graphics card of that box. Seven receipts in the right-hand column are its work in
the night of December 10, each for `format.py` or `governance.py`. The screen does not say what those files are: in my
own build they read the receipts and draw this very block.

Nothing here is painted green. The CPU is at 75°C and the main disk is 88% full. On the second box 27.28 of 31.9 GB of
video memory are in use although its ollama has no model loaded: something else holds that memory, and this screen does
not say what. One grok run is marked stale. The posture panel reports a `PARTIAL` backup and names the dependencies that
are behind upstream; which and how many is replaced here. The inbox holds six items, the first of them four failed
automations. The number in `JOBS (52)` counts the scheduled jobs of this box only; the panel has room for eight of them
and does not say that it cut the rest, which a later version does. Two DOWNLOADS rows carry pieces of a shell command.
Two past requests for advice are listed with `correct=?`, because nobody has recorded yet whether the advice was right.
A monitor that only ever showed green would be the one worth distrusting.

*The LAN address is a documentation placeholder. Some private titles and questions are replaced by neutral text, and so
are the lines that describe the security state of my machines: which dependencies are behind, how many, and a second
count beside that number; the version of ollama; a line about the backup; the names of failed automations and of an
outside project; and a detail of a supply-chain alert. The [page of screenshots](docs/screenshots/README.md) lists what
was replaced. Everything else, all speeds, memory, temperatures and counts of runs, is real and unchanged. As of
December 23, 2026, both headers show a newer in-house build than the `tui/` sources exported here.*

### The same fleet from a phone

The monitor also runs in a phone browser, and there is a small web page that mirrors its panels. `tui/serve.sh` has no
sign-in and listens only on the machine itself unless you change that. Read
[how I run it from a phone](docs/phone.md) before you open it to a network.

## Research team

Research is a chain of inspectable artifacts, not an answer a model says confidently. The roles,
independence rule, receipt fields, failure handling, and security boundaries are canonical in
[`specs/research-team-protocol.md`](specs/research-team-protocol.md).

| Role | Responsibility | Boundary |
|---|---|---|
| Orchestrator | Frames the question and keeps the second brief blind. | Judgment remains the user's, and accountable. |
| Independent research legs | Retrieve evidence and retain separately named RESULT artifacts. | Agreement is not source verification. |
| Reconciler + verifier | Preserves dissent, then checks claims against the evidence pack. | The verifier is not the producing leg. |
| Actionability pass | Maps findings to the project's closed vocabulary. | It does not turn a finding into truth. |

### Video research

A video or talk backlog becomes dispatched multi-leg research briefs; legs return contract-checked RESULTs, a reconcile produces one FINAL, and per-project actionability is rated against a closed vocabulary. Findings render as cards on one self-contained hub page, because research you cannot re-find or audit is research you do not have.

**Conceptual — see the status table:** `backlog diff -> stage briefs -> dispatch >=2 legs -> reconcile -> actionability ratings -> hub cards -> (rarely) a Solo-Rich Report`

<!-- HUB SCREENSHOT: owner-provided, pending -->

### Solo-Rich Reports — why they exist

Most findings belong on a card. A finding earns a standalone richly-presented page only by clearing a measurable 2-of-3 gate: cross-leg convergence, actionable density, or real captured media. “Seems interesting” as a trigger produces exactly the bloat this tier exists to avoid; see [`guard/specs/SPEC_solo_rich_report.md`](guard/specs/SPEC_solo_rich_report.md) and [`templates/solo-rich-report.md.template`](templates/solo-rich-report.md.template).

### What's runnable vs contract-only

| Surface | Status |
|---|---|
| Overview + hub template | Template/reference |
| `ACTIONABLE_ADDENDUM.md` | Contract |
| `SPEC_solo_rich_report.md` + solo-rich template | Contract + template |
| `SPEC_odyssey_hub.md` | Design guidance for a DIFFERENT hub (its RAW/RECONCILED data model is NOT the video hub) |
| `stage_video_research.py` + `video_backlog_diff.py` | Runnable, adapter-config required (EDIT ME markers + VIDEO_ROOT) |
| `check_leg_contract.py` + `actionable_rollup.py` | Runnable — RESULT-contract check and per-project actionability rollup |
| `vision_ingest.py` / `vision_motion.py` / `vision_semantic.py` | Root pipeline modules addressed by fixed path from `guard/` and `guard/mutation_harness.py`; exercised by the guard layer, not standalone entry points |
| Deterministic hub/solo-rich renderers | Not supplied yet (follow-up) |

### Security and delivery integrity

| Defense | Component | Adopter proof it can fail | Invocation boundary |
|---|---|---|---|
| Retain worker output | [`dispatch-wrapper`](templates/dispatch-wrapper.sh.template) | empty output or nonzero exit with an artifact | The template marks artifacts; it does not invoke transaction or contract checks. |
| Check result vocabulary | [`check_leg_contract.py`](check_leg_contract.py) | missing relevance line or invented verb | Run after a RESULT is produced. |
| Atomic replacement | [`artifact_txn.py`](guard/artifact_txn.py) | validator or commit failure | Separate component, not wrapper wiring. |
| Detect contract drift | [`contract_agreement.py`](guard/contract_agreement.py) | one of four vocabulary surfaces diverges | Pre-dispatch/release guard, not evidence verification. |
| Treat a leg as adversarial | [research protocol](specs/research-team-protocol.md) | retained artifact contradicts a report | Operating pattern, not an enforced guard. |

The research skills describe failure modes—premise leakage, consensus laundering, skipped verification,
and invalid evaluation signals—not capabilities automatically granted by copying a directory.

**If you only take one thing:** retain independent artifacts and make a different worker verify claims before actionability.

## Set it up with your own AI

To put this harness around your own agents, clone this repository and point your orchestrator at `adopt/README.md`. The agent will inventory the host, propose a local configuration from those observations, show the user the plan and diffs before any service, cron entry, or shell hook, and run the available verification steps. The adoption path degrades to a single box with no GPU or cloud CLI; absent capabilities are recorded rather than guessed. The `adopt/` documents are written for an agent with shell access.

```text
Read adopt/README.md and follow it in order. Inventory this host before prescribing configuration. Show me the plan and diffs before installing any cron entry, service, or shell hook, then retain the literal verification output.
```

### Disk space, if you run it the way I do

If you take pieces of this repo, they stay small. If you run many agent jobs and keep every receipt and log, as I do,
the working disk fills up over time. [What grows, how much I measured and what I do about it](docs/disk.md).

### Activate the publication hook

Cloning this repository installs no Git hook, and running pytest does not install one either. `guard/hooks/pre-push` is tracked source; Git does not track its hooks directory, so a fresh clone has no publication gate until one is installed on purpose. Two policy inputs have to be provisioned first, and neither travels with a clone: the scanner's identity terms in `_tools/identity_terms.txt` (gitignored — copy `_tools/identity_terms.example.txt` and fill it with your own terms, one per line) and the approved commit identities in this repository's local Git config (`git config --local --add fleetops.approvedIdentity '<owner-email>'` — a GitHub handle such as `<owner-gh>` is not automatically the right e-mail). With both in place, install into Git's effective hook path, confirm the installed bytes match the tracked hook, and rehearse a clean acceptance and a planted refusal in an isolated repository before relying on it:

```bash
if [ -e _tools/identity_terms.txt ] || [ -L _tools/identity_terms.txt ]; then
    echo "_tools/identity_terms.txt exists; not overwriting" >&2
else
    cp _tools/identity_terms.example.txt _tools/identity_terms.txt
fi
```

**Fill in two values before you go on.** The copied file holds only comments: open
`_tools/identity_terms.txt` and add your own terms below them, one per line. Then replace
`<owner-email>` in the next command with the e-mail your commits carry:

```bash
git config --local --add fleetops.approvedIdentity '<owner-email>'
```

With both filled in, install and check:

```bash
bash guard/hooks/install.sh --pre-push-config          # preflight, install pre-push only, verify byte parity
bash guard/hooks/install.sh --check-pre-push-config    # read-only: preflight + byte parity; rerun before a push
```

The parity check covers the current working tree. It reports how many other registered working trees were not checked.

The installer refuses, installing nothing, when either input is missing, when the terms file has no term yet, when the identity is still the placeholder, when an approved-identity file or `FLEETOPS_APPROVED_IDENTITIES` would shadow the config route, or when a different hook already occupies the destination. The detailed sequence — prerequisites, precedence between the identity sources, handling an existing hook, the isolated rehearsal with its expected accepted and refused outputs, and rollback — is [Activating the publication hook](guard/README.md#activating-the-publication-hook) in `guard/README.md`. Once active, the hook scans each selected outgoing commit's tree and full message and checks the author, committer and `Co-authored-by`/`Signed-off-by` trailer e-mails against the approved list. It is a local hook, not a server-side gate: it does not stop anyone who deliberately bypasses local hooks, and it refuses to run from a shallow clone — clone without `--depth`, or run `git fetch --unshallow` first.

## The guard ladder

`guard/run_guards.sh` runs eight guards in order, and always all eight. The first one damages good input on purpose and
checks that the ten judging checks in `research_properties` notice, because a check that has never been seen to fail proves nothing. Two more guards work on the
agent itself: one refuses a job whose result would have nowhere to land, and the
[honesty stop gate](docs/guard-ladder.md#the-honesty-stop-gate--a-guard-that-watches-the-agents-words) refuses to end a
turn that claims a state nobody measured.

[The ladder rung by rung, with screenshots of both guards refusing](docs/guard-ladder.md). How many rungs you need
depends on what a silent failure would cost you: start with the five practices in the
[rigor guide](specs/rigor-spectrum.md).

## Two critical skill patterns

- **A report is not an artifact.** When a job finishes, read what it made, whatever its report says. It goes both ways: a
  success report can be wrong, and so can a failure report about work that landed.
- **Send routine work to the cheapest worker that can do it**, and write down why a job earned a more expensive one.

[Both patterns with diagrams and the routing table](docs/skill-patterns.md). The procedures are in
[`skills/`](skills/).

## Provenance & sanitization

Everything here was exported one-way from a private working system through a gated pipeline:
mechanical sanitization → provenance wall-check → zero-hit secret/personal-data scan → user review
per batch. Paths are genericized; network examples use RFC5737 documentation addresses; measured
numbers are labeled as measured on the reference setup.

Related: ParaKit — the desktop application whose
multi-agent development workflow drove most of these disciplines into existence.

## Prior art & adaptations

Not everything here was invented from scratch. Much of this repo's value is in **assembling, hardening,
and generalizing** techniques — and several components are adapted from, or build on, existing
open-source work. Each is credited inline where it lives; consolidated here:

- **Odyssey Hub** (the proposed `odyssey_crawl_hub.py`, not shipped;
  [design specification](guard/specs/SPEC_odyssey_hub.md) and its editorial presentation) — the deterministic "the model
  emits markdown, a renderer styles it" design and its visual treatment are **adapted from Odysseus**,
  PewDiePie's multi-agent workspace tool (specifically its `visual_report.py`). The name deliberately
  stays in that family; the data model and the fleet pipeline around it are this repo's.
- **Solo-Rich Report** — the long-form writer scaffold is adapted from **Tongyi WebWeaver**.
- **Leg-failure classification** — adapted from **opencode**'s retry classifier (`session/retry.ts`).
- **`guard/` verification stack** — adapted from the `_breaker/` layer of the desktop application this
  project was exported from. (ParaKit)

### Related work: what a passing check proves

Others have written about results that pass without proving what they seem to prove. Each source below describes a
different case and a procedure of its own, and none of them describes this repository. Read on December 26, 2026.

- **Erik Perttu**, in the note of December 8, 2026 at the head of
  [this article](https://dontcodethisathome.com/proving-a-generated-test-can-fail-mutation-testing-as-a-sufficiency-gate-for-an-ai-coding-agent):
  in the pipeline Perttu describes, a generated test must fail on the unfixed code before the change itself is written,
  and that failing test is then committed as the "red baseline".
- **Yuyao Ge**, in a [post](https://geyuyao.com/post/doc2harness-devlog-02-en/) of October 29, 2026 about
  [Doc2Harness](https://arxiv.org/abs/2610.20344), a paper by Ge and ten co-authors: an assertion that something must
  not happen also passes if the feature never ran. Ge's rule is to pair it with a check that requires an effect to appear. If
  that cannot be written in the same scenario, it goes into a neighboring one that differs in a single variable, and
  Ge calls that a positive control.
- **Jagan Yetukuri**, [Completion without evidence](https://raizenai.com/blog/papers/completion-without-evidence.pdf)
  (August 22, 2026): "vacuous green" means that a verification command reports success while it runs no tests or
  otherwise establishes no relevant behavior. Such a result is not valid evidence that a task is complete.
- **Shreshth Rajan**, [Auditing Reward Hackability in Code RL Training Environments](https://arxiv.org/abs/2606.16062v4)
  (version 4, December 9, 2026): here the tests do run, but they accept a patch that behaves differently from the
  reference ("gold") patch. A test added to repair such a suite counts only if it passes on the gold patch and fails on
  that other patch, the exploit.

If I've adapted your work and the credit here is wrong or missing, open an issue — I'd rather correct
it than leave it implicit.

## License

MIT — see LICENSE.

The TUI count above was collected on Python 3.12. CI's python-floor job
runs the TUI suite on Python 3.11, except `tui/tests/test_home_isolation.py`, which it only collects.
Python 3.12 execution at this revision: 4133 passed, 1 skipped. I did not record a count for Python 3.11, 3.13 or 3.14 on the release host.
Python 3.11/3.12 skip the unavailable Unicode array typecode w case.
Baseline Python 3.13 skips the unwritten Unicode 15.1.0 census.
Collection on Python 3.14 was not measured on the release host.
