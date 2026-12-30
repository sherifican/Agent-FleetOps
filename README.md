<p align="center">
  <img src="docs/banner.png" alt="Agent-FleetOps — a harness for multi-agent fleets: operational tooling and verification" width="100%">
</p>

# Agent-FleetOps

Agent-FleetOps is a harness for people who run several AI agents at once. A harness is the tooling around a model, not the model itself. This one has a hook that blocks an agent's turn when it says a job is running or done and has not checked that in the same turn, guards that test what the agents hand in, templates for giving them work, and a terminal monitor for the whole fleet. You bring the agents: they run in the programs you already use, such as Claude Code or Codex. The hook needs a program that calls Stop hooks and lets them block a turn; it is written for the way Claude Code does that.

This is custom multi-agent orchestration, built from scratch (no CrewAI, LangGraph, or any framework). Counters off-the-shelf failure modes — error cascades, argument loops, unverified agent trust — with mutation-proven drift guards, deterministic apply, driver-lock serialization, and verifier-first review panels. Routing decisions are made against real measured throughput per hardware tier, via a multi-box telemetry pipeline whose data is in the repo — not vendor benchmarks. The [teeth-prover](guard/teeth_prover.py) proves the research-property guards can fail. **15342 tests collected in `guard/tests/`**, none of them needing a live fleet, a network or a credential; [guard/README.md](guard/README.md) explains which arms skip and why. It is validated in production via [ParaKit](https://github.com/sherifican/ParaKit-Open_Source).

---
>**So you wanna run an AI Fleet without it turning into a hallucination circus? I've put together a generalized version of my collection of skills and tools, please use as you see fit. This is not prompt engineering, more like automatic babysitting. I hope it helps, if you like what I've put together, throw me a star and I'll keep updating as I improve on the design, thanks!**
---
Pattern library for agent fleets: bind every check, count, and claim to a live target that can go red (fail).
It works on one box; the two-workstation setup that produced it is provenance, not a requirement.

The organizing idea, applied everywhere here:

> **A report that cannot fail is indistinguishable from a report that passed.**
> Bind every guard, test, count, path and status to a live target, and run the case that turns it red.
>
>Every model is a genie with a parser. FleetOps exists because “technically correct” is not the same thing as “what I actually wanted.”

This repo is a pattern library. You do not need two workstations.
**Hand it to your AI:** clone it, then paste the block under **Set it up with your own AI**; the agent records missing GPUs and CLIs as `ABSENT`.
**Read it yourself:** read the specs for the operating contracts; run the guards for checks that can go red.
Start with `eval-integrity`, `generate-review-fix-loop`, and `model-routing-table`; the [minimum viable slice](adopt/README.md#minimum-viable-slice) explains the rest.

**If this looks like overengineering, that's the point.** You don't have to use every pattern here, only the ones that make sense for you. I find it easier to start from something fuller, with lots of options, and strip away what I don't need. It's always nice to have the *option*.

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

Observation never mutates, writes serialize behind a lock, verification must be able to fail, and
evolution of the rules themselves passes a review panel (verifier first, then independent-model vote). The three loops share one substrate: recorded artifacts and rule changes are file-backed and
diffable. Git-tracked edits are revertible; model calls, live fleet activity, and external actions
(services, cron, shell hooks) need their own rollback.

That rule is enforced on this repository itself: the export pipeline's secret scanner and
never-publish wall-checker each carry planted-mutation self-tests, and both caught real defects in
their own first hour (a JSON-style key pattern gap; a hardcoded test that could never fail on
another machine). The commit history tells that story.

## What's here

The harness, by directory:

| Dir | Contents |
|---|---|
| `tui/` | **fleet-tui** — a Textual terminal monitor for a local/cloud model fleet. 27 headless source modules (excluding `__init__.py`) behind a 4134-test hermetic suite; strict one-way pipeline (pure readers → pure formatters → app), frozen dataclass contracts, safe-default degradation. CI runs the full suite on pushes to `main` and on pull requests targeting it. |
| `skills/` | **Generalized agent-discipline procedures** — evaluation integrity, model routing (the living-table method), the local-lane build loop, multi-agent code workflow, research dispatch/verification, memory ops, brain bookkeeping, protected-function guards, blocked-page retrieval, the [should-we](skills/should-we/SKILL.md) directive check (interrogate the premise before executing an imperative), and more. Each encodes failure stories from real operation. The portable start-list is in [`adopt/20_skills.md`](adopt/20_skills.md); you are not expected to install them all. |
| `templates/` | Copyable dispatch, honesty, pinned-environment, and research-artifact patterns. Templates are adoption patterns, not automatic enforcement. |
| `_tools/` | The export pipeline's own gates — provenance wall-checker, secrets/personal-data scanner, and a **ref gate**, all mutation-proven (`--self-test`). The first two ask "is this tree safe to publish?"; the third asks the question they structurally cannot: **"what would a push actually publish?"** A history rewrite is only true of the branch you rewrote — this repo's own rewrite left a clean `main` beside two leftover refs that still carried the trailers and build artifacts the rewrite removed, the backup branch one `push --all` and both one `push --mirror` away from being republished. That is history, not current state; what the gate reports today is what it finds on the clone it is pointed at: refs outside the publishable allow-list, never-publish paths still reachable, and AI co-author trailers. Content gates scan a worktree; pushes carry refs. |
| `guard/` + pipeline surfaces | **The drift-guard core** — teeth-prover (each of the 10 judging checks in `research_properties` proven able to fail), contract-agreement across four vocabulary surfaces, 15342 tests collected in `guard/tests/`, and a sandboxing mutation harness that fail-closes without its measurement corpus, and the [honesty stop hook](specs/honesty-stop-gate.md) in `guard/` that blocks a turn asserting unmeasured live state. `2 = UNMEASURED` dominates `1 = violation` throughout. |
| `specs/` | The multi-agent **driver-lock protocol**, the **curation-loop architecture**, the verified-system-map pattern, and the [research-team](specs/research-team-protocol.md), [rigor-spectrum](specs/rigor-spectrum.md), and [honesty-stop-gate](specs/honesty-stop-gate.md) guides. |
| `bench/` | **The two-box throughput operating log** — 197 measurements over 27 model tags, with sample sizes and device labels attached, the records of the [Qwen4 runs](#qwen4-on-the-two-boxes): speed by quant, prediction, memory and task counts against other local and cloud models, and the speed of [two models with drafting](#drafting-on-the-r9700). See below. |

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
shows the running version, which is how a relaunch proves it picked up fresh code rather than a cached build.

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

The shipped `tui/serve.sh` wrapper has no authentication and binds `127.0.0.1`
(loopback only) by default. Install the TUI dependencies before running it. Set
`FLEET_TUI_SERVE_HOST=0.0.0.0` explicitly to bind all interfaces, and configure a
host firewall to admit only trusted clients. Add authenticated access before
allowing untrusted clients; this package does not install or verify those controls.
The phone captures below show my separate layout. It is the same data the
terminal shows, re-laid-out for a narrow screen: cards stack, the model kanban becomes sections, and
the wide tables scroll rather than truncate.

**Local and cloud legs in one view.** Twenty-three local model tags across two boxes, four cloud legs
in session, and the best measured rate per model per box — the same `box-a` / `box-b` split the
throughput log above uses.

<img src="docs/mobile/mirror-models-local-and-cloud.png" width="380" alt="Phone view: MODELS panel showing in-flight, loaded and idle local tags, four cloud legs in session, and best tok/s per box">

**A remote box, in full.** The second box reported over the LAN: uptime, kernel, CPU and memory,
runtime service state, sidecars, and both of its GPUs with their separate thermal and power readings.

<img src="docs/mobile/mirror-host-panel.png" width="380" alt="Phone view: the second box's host panel with link, system, runtime, sidecar and dual-GPU sections">

<details>
<summary><b>More panels from the same session — click to expand</b></summary>

<br>

These are the remaining views from the same capture session: governance and lane tables, downloads,
receipts, inbox and alerts, and the per-box job and device panels. They are included for completeness
rather than because each needs commentary.

<p>
<img src="docs/mobile/mirror-panel-01.png" width="300">
<img src="docs/mobile/mirror-panel-02.png" width="300">
<img src="docs/mobile/mirror-panel-03.png" width="300">
<img src="docs/mobile/mirror-panel-04.png" width="300">
<img src="docs/mobile/mirror-panel-05.png" width="300">
<img src="docs/mobile/mirror-panel-06.png" width="300">
<img src="docs/mobile/mirror-panel-07.png" width="300">
<img src="docs/mobile/mirror-panel-08.png" width="300">
<img src="docs/mobile/mirror-panel-09.png" width="300">
<img src="docs/mobile/mirror-panel-10.png" width="300">
<img src="docs/mobile/mirror-panel-11.png" width="300">
<img src="docs/mobile/mirror-panel-12.png" width="300">
</p>

</details>

*Host names, LAN addresses and box nicknames are substituted, not masked: the address bar reads
`box-a.lan` and remote addresses use the RFC 5737 documentation range, which is the same replacement
this repository's own publish scanner treats as sanctioned. What is substituted is the VALUE.
Field and key NAMES stay intact, because a key name is the interface a delegate codes against:
aliasing the name instead of the value produces code that compiles against a schema that does
not exist, which is a second failure bought for nothing. Every reading is real. As with the
terminal screenshots above, this is a newer in-house build than the `tui/` sources exported here — the
exported `tui/fleet_tui/serve.py` wraps `textual-serve` and gives an adopter the same
serve-to-the-LAN capability, not this exact layout.*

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

Most people take pieces of this repo, and those pieces stay small. Running many agent jobs,
frequent full test suites, and keeping every receipt and log grows the working disk over time.
The growth comes from running it and retaining the results.

- **The test suite.** Before the footprint repair, a measured full `tui/` run left about 10 GB
  of temporary data at suite exit, before harness cleanup. Passing startup scenarios now release
  their scratch after validation. On an earlier internal runtime/test freeze,
  the passing Python 3.14.4 gate sampled 532,606,976 bytes and left
  569,344 bytes at suite exit, including the deliberately retained storage-error
  test evidence. The total-footprint sampler runs every five seconds; a separate
  one-second observer recorded the dominant `structural-cells.json` at 409,190,559
  logical bytes (409,194,496 allocated). Earlier passing samples ranged from
  142,360,576 bytes to 532,303,872 bytes on earlier internal builds; the smaller sample
  missed the brief large structural file.
  These are sampled observations, never continuous maxima; the structural
  coverage test was preserved. Exact results are also in
  [the TUI adoption guide](adopt/10_tui.md). The footprint check in [Verify all](adopt/90_verify_all.md) checks a passing run against
  2 GiB sampled peak and 512 MiB residue limits. The `tui/` pytest config sets retention to
  `failed`, count 1: a passing default run removes its own base directory; with normal cleanup,
  the most recent failing run's whole base directory (including `tmp_path_factory` directories)
  remains across passing runs until a later failing run replaces it. These settings apply only
  to the TUI suite; `python3 -m pytest guard/tests/ -q` finds no ini file and uses pytest's
  defaults (`all`, count 3), retaining passing runs' base directories and rotating the last three.
  Cleanup is best effort; a failed or explicitly kept run can use much more space. An explicit
  `--basetemp` leaves its base directory after the run and empties it when a later run reuses
  that path; under `failed`, passing tests' `tmp_path` directories are still removed.
- **Receipts, agent outputs and logs.** Kept evidence accumulates over time. Choose and review a retention
  and archive policy for your team.

Keep agent working directories and test scratch on a disk with room to spare, watch free space
before it runs out, and review old outputs on a schedule. Archive or summarise evidence before
considering deletion, and review any automatic cleanup policy before enabling it.

A second drive is one way to keep that growth off the system disk. Pytest's temporary directories
can go there: pass `--basetemp` with a path on that drive, or set `TMPDIR` for the run. The TUI
suite still creates its isolated home under `/tmp` on purpose, so an inherited `TMPDIR` cannot
place it inside your real home directory. Agent working directories, receipts and logs can live on
that drive too; point each tool's output path at a directory there. If you copy existing files
over, check that each copy's size and sha256 hash match the original before deleting anything
from the system disk. A drive that has shown read or write errors should not hold the only copy of
evidence you cannot regenerate; keep a second copy elsewhere. In my own setup the second drive has
shown errors during large copies, so I keep many small files on it and keep very large files
off it.

Some explicit operations remove or replace files: `vision_ingest.py extract` clears temporary
JPEGs, `gc` deletes recorded `_temp` frames that are neither selected nor reserve, but leaves
those for which the first model call failed, was cut off or gave nothing readable, and
`reprune` removes kept frames that no longer qualify, but leaves those for which the model gave no usable answer. `archive`
replaces same-named files at the backup destination and removes source frames after read-back hash checks. The TUI's acknowledge action clears alert files or updates pending flags;
its dispatch cleanup moves finished files into an archive and can replace same-named entries.
Artifact transactions replace live files and their `.prev` snapshots, and the scanner replaces
reports in its report directory; after a successful report publication it also removes older
reports at its [reserved filenames](STAGING_README.md#reserved-filenames-in-_reports).
The TUI test suite removes earlier runs' `/tmp/fleet-tui-tests-*` directories when their
nine-field owner record names a dead PID incarnation in the same namespace and boot,
with a verified local procfs PID view and one-use permission from its original helper.
Initialization and later storage errors revoke that helper without a filesystem
marker write; consumed/lost helpers cannot authorize another cleanup. Later sweeps
name and retain those trees until a person removes them. Legacy three/five-field
records remain. An ordinary crash can leave a helper awaiting the next sweep.
Raw startup evidence uses unnumbered directories outside pytest rotation and this sweeper.
Legacy, foreign-namespace and ambiguous records remain. The TUI resets
malformed JSON in `presets.json` to defaults without a backup; keep a copy of a hand-edited
file. A `presets.json` that cannot be read, or that holds a list or another value instead of an object, is left
as it is, and the built-in presets are offered. Inbox hand-off rewrites the action-request queue: it drops blank lines and prior
entries with the same source and title, and keeps a line it cannot read. The dispatch wrapper template truncates its output
file before the worker runs. The hook installer's legacy route refuses differing existing
hooks; `--pre-push-config --replace` backs up a differing pre-push hook before replacing it, and `--replace-all`
does so for every hook of this package.
Review the operation and destination before invoking a file-changing command.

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

## Measured on two boxes

**What you'd actually need to reproduce this.** The tier that matters is VRAM, and it is a cliff
rather than a slope — a model either fits or it doesn't:

- **One 16 GB card is not sized from weight files.** On Box A, named models in this band have weight
  files of 5.2–15.6 GB: LFM2.5-8B (5.2), Ornith-9B (5.6), gemma4:12b (7.6), deepseek-r1:14b (9.0),
  LFM2.5-24B (14.5), gemma4:26b-a4b-it-qat (15.6). Do not infer 16 GiB fit or KV-cache headroom from those sizes — the
  third chart is the evidence: a 9 GB file (`deepseek-r1:14b`) occupies **17.0 GiB** loaded. Use the
  CSV's measured loaded footprint at the intended context length. `gemma4:26b-a4b-it-qat` is the
  largest model that I have measured whole on one of these cards: on 2026-12-29 llama-bench held all of
  it there and wrote 117.48 tok/s, with 15,529 MiB of the card in use (the memory is from my run notes,
  not in these files). ollama 0.40.12 put a part of the experts of 5 layers on the CPU there and wrote 76.09 tok/s. The one-card
  label of the August rows was written by hand, and I have no record of the placement behind it. The review leg is re-derived as hardware and roster change (best model
  on the fastest capable GPU, never pinned to one tag). This export does not establish a general
  minimum configuration.
- **The second 16 GB card** is what this dual-5060-Ti box needed for the ~18–23 GB-weight MoEs.
  `qwen3.6:35b-a3b` is 23 GB of weights and occupies **25.1 GiB** loaded (CSV split 13675 / 12025
  MiB). That measured footprint exceeds one 16 GiB card; the third chart plots it. Same two-card
  pattern, different totals: Ornith-35B 11839 / 11323 MiB; GLM-4.7-Flash 11447 / 10789 MiB.
  `qwen3-coder:30b` (18.56 GB), `gemma4:31b-it-qat` (18.85) and `qwen3.8:27b` (17.11) do not fit one
  card either. A single 32 GB card is a different layout. On decode the two-card rows of the sparse
  models land at ~96–157 tok/s, those of the two dense models at ~21–23. With a part on the CPU each of
  them also runs on one card, more slowly ([one card or two](#one-card-or-two)). The other Box A rows of
  the two dense models, at 18–21, have no recorded placement.
- **Correction, 2026-12-29: this page said that `qwen3-coder:30b` and `gemma4:31b-it-qat` ran on one
  card.** They cannot have: a card reports 16,311 MiB, and their files are larger. Nine rows of the log had
  the label `dgpu-a` wrongly. Three now say `both-dgpu`, because their notes record both cards. The
  other six have no device any more: four of `gemma4:31b-it-qat`, one of `qwen3.8:27b` and
  `qwen3-coder:30b` at 35.6 tok/s. Nobody recorded where those runs were placed: on both cards, or with
  a part on the CPU. No speed has changed.
- **Runtime overhead does not scale with weight size.** The third chart's three rows add about 2.2, 8.6
  and 2.8 GiB on top of files of 7.6, 9.0 and 23.94 GB respectively (decimal GB, converted before the
  subtraction; ollama cuts the last one to 23) — the largest file there carries less than half the
  overhead of the 9 GB one. Budget it per model from the log; it is not a percentage.
- **CPU is not the bottleneck** for GPU-resident inference; it matters for loading and for the
  orchestration around the models. System RAM matters more than core count. The throughput runs of
  August were measured with 32 GB, which was adequate but not generous once several services and a browser
  were running alongside; this box now has 64 GB, and everything measured from 2026-09-06 on was taken on that.
- Model weights are large. Hundreds of GB of models and working state on the internal NVMe here (not inventoried in this export).
- **Box A is an AM4 board (MSI B550 Tomahawk Max)** feeding one card at **PCIe 4.0 x8** and the
  other at **PCIe 3.0 x4**. Every **box-a** number in the charts was measured through exactly those
  links. The memory behind them is not one configuration: the Box A numbers of August in charts 01–05 come
  from the mismatched 32 GB kit at 2933 MT/s. The power study with chart 06, the Qwen4 runs with charts 07 and 08, and
  the runs of 2026-12-29 and 2026-12-30 (in charts 01, 04, 07, 08 and 11) ran on the matched 64 GB kit at 3200 MT/s (the hardware table gives both, with the 2026-09-06 boundary); the cross-box and
  device-split panels also carry box-b values, which run on that machine's own unified-memory path.
  This log has no x16 or different-platform control, so it cannot say what the links do or do not
  slow, and it cannot call the VRAM cliff the only gate. VRAM is the hard fit/no-fit cliff on this
  log. RAM, serving stack (CUDA vs Vulkan/RADV), and which device the run landed on also move the
  rates.

This operating log now records `box-a` and `box-b`: different vendors, serving stacks, and device
paths. Every CSV row has `box`, `device`, `quant`, `serving_stack`, `quality_score`, `verdict` columns —
many values are blank, because a blank is more honest than a value reconstructed after the fact —
and `n_runs_for_model` so the sample size stays attached to the number. Some rows are single-run.
This is not a controlled cross-vendor benchmark; it is a transparent record for operating decisions,
with its limits visible.

**Best recorded row per model** — each row names **the GPU that measurement actually ran on**,
then quantisation and run count. The text in or beside a bar gives the size of the model file and the memory of the
card or cards of that run, 16 GB, 32 GB or, on the integrated GPU of Box B, the 122 GiB that it shares with the CPU. Where a
part of the file stays in the RAM of the host, the bar says so. For two of the tags I recorded no size. The sizes are in
[`model_file_sizes.csv`](bench/model_file_sizes.csv). Placement is a property of the run rather than of the model:
ollama packs by free VRAM at load time, so a model small enough for one card may still be split
across two. Measured 2026-08-22 on Box A: `ornith:9b` is 5.6 GB and fits one card comfortably, yet
loaded as 5435 / 5315 MiB across both, while `lfm:8b` at 5.2 GB stayed on a single card.

The bars are 25 of the 27 tags in the operating log, each with its own prompt, serving stack and
run count, so the order of the bars is no ranking of models. The bar of `qwen3.8:27b`, 86.05 tok/s, is a run
with drafting; without it the same file gives about 31 on that card ([why](#drafting-on-the-r9700)). Three bars are
trials of December 2026: `Agent-Venus-35BA3B` and `IteraCoder-27B-v3`, which I did not adopt, and
`Muse-Glimmer-1.5-30B`, which I keep in reserve. The bar of `Qwen4-35B-A3B` is its
fastest run without multi-token prediction: 93.7 tok/s with the UD-IQ2_XXS quant on both RTX 5060 Ti (n=2).
On the R9700 the best is 89.5 with UD-IQ4_XS (n=3). A yellow line under a
name gives a run of that model on both RTX 5060 Ti and one on a single card, with the same quant and program, where I have
such a pair. The pairs are of 2026-12-29, that of LFM2.5-24B is of 2026-12-30, and the one-card run of Qwen4 is older, of 2026-12-06.
Eight bars are runs of these two days too. A white line under seven of them gives the best result from before 2026-12-29, so nothing
older is lost: 230 for LFM2.5-8B, 135.5 for `qwen3-coder:30b` and 115 for Ornith-35B, for example. LFM2.5-24B has no older run.
The runs of Qwen4 with prediction are faster and stand in chart 08, and its speeds on real tasks stand in
[their own table](#qwen4-on-the-two-boxes), because each has a condition of its own.

![Bar chart of the best recorded decode speed of 25 local models, each with its GPU, quant, run count, file size and the memory of its cards: LFM2.5-8B leads at 307.2 tokens per second on the R9700, LFM2.5-24B follows at 207.8, Qwen4-35B-A3B stands at 93.7, qwen3.8:27b with drafting at 86.05, the bf16 gemma4 31b ends at 3.6; a line under twelve of the names gives a run on both RTX 5060 Ti of Box A and one on a single card, and a line under seven gives the best result from before 2026-12-29](bench/01_peak_throughput.png)

### One card or two

I ran ten models on one RTX 5060 Ti and on both, nine on 2026-12-29 and LFM2.5-24B on 2026-12-30, with the same file and the same
workload in each pair (128 tokens out, a prompt of 4,096 tokens; llama-bench, llama.cpp b10456, two repetitions). Five of them fit one card. For those the
second card adds little to the writing speed, 1.03 to 1.14 times, and more to reading the prompt, 1.65 to 1.71 times. The other
five do not fit. On one card a part of them ran on the CPU, the smallest part that loaded of those I tried. There both
cards write 1.7 to 3.3 times as fast and read 3.7 to 12.1 times as fast. A desktop was open on the card of the one-card runs.
Charts 07 and 08 compare Qwen4 on one card and on both too, but their runs on one card are older (2026-12-06 and
2026-12-09), and chart 08 has another workload: a code and a prose prompt, 256 tokens out. The log also has five models on one card and on both with ollama 0.40.12.
One of them, `qwen3.6:35b-a3b`, is not in this chart: this build of llama.cpp did not load ollama's file of it.
This chart (llama.cpp b10456) and charts 07 and 08 (b12997) come from two builds, so do not compare a speed of one with a speed of the other.
The two cards have unequal links, PCIe 4.0 x8 and 3.0 x4, and the runs on one card used the one with 3.0 x4. I have not measured what that costs a model that is split over both.

![Ten models on one RTX 5060 Ti and on both, writing and prompt speed: gemma4 12b, gemma4 26b, LFM2.5-8B, LFM2.5-24B and Ornith-9B fit one card and write at nearly the same speed on two; qwen3-coder 30b goes from 75.7 to 156.6 tokens per second, qwen3.8 27b from 9.8 to 22.6 and gemma4 31b from 6.4 to 21.1](bench/11_one_card_or_two.png)

**Before / after.** Seven A/B pairs, grouped by what actually changed between the two runs: the model, a flag on one
model, or the device it landed on. The deltas below are the ones the chart already shows. The first two groups hold the
rest constant as far as the log says; where the `gemma4:31b-it-qat` runs were placed is not recorded. The device row does
not, and I say below what else changed. The pairs of Qwen4 with prediction off and on are not among them; they have
chart 08 to themselves.

Model-swap (30.7B dense → 25.2B MoE): **+376.2%** / **+373.7%** / **+295.1%** tok/s on 18-issue
corroborate (21 → 100), the 9.3K-tok artifact (19 → 90), and the 5-seeded-bug review (20.4 → 80.6).
Group mean **+348.3%**. Seeded-bug recall on the two sets the chart labels: 18/18 vs 16/18 and 5/5 vs
4/5; the long-artifact row is quality parity. Auditor wall-clock on the 5-bug set: 41.2s → 20.5s.

Same-model tuning, three rows: **+13.1%** speculative decoding on qwen3-coder:30b (95.6 → 108.1
tok/s, n=2, same prompt), and **−1.4%** and **−5.6%** on llama.cpp `pp2048` prefill (stock vs
MoE-offload accelerator, -ngl 8 and 24). The first is a decode row and the other two are prompt
processing, so the group has no mean. The claimed offload win did not reproduce. The two red rows
stay red.

The device row is its own group: the same prompt and the same tag on another box. `qwen3.8:27b` runs
21.8 → 74.6 tok/s (**+242.2%**) from two 16 GB cards over PCIe to a single 32 GB card.

**Correction, 2026-12-29.** Until this date I wrote here that nothing about the model or its flags had changed. That was
wrong. The two boxes hold two different files under the tag `qwen3.8:27b`, and the model definition on Box B tells
ollama to draft up to 4 tokens with the MTP head of the file; the definition on Box A does not. I have no log of the
August run. That it drafted is my inference from its speed: AMD gives 640 GB/s as the peak memory bandwidth of this
card, the file has 16.8 GB, and a dense model reads nearly all of it for each token, so I estimate at most about 40
tok/s without drafting. Measured in December without drafting, the same file gave 30.8 tok/s ([chart
09](#drafting-on-the-r9700); other prompts, another server). So the +242% compares a card, a file and very probably
drafting at once, and I cannot say how much each of them gave. The same holds for **every** comparison of this tag
between the boxes on this page: chart 04, and the dense rows of the power study.

The model-swap group's mean tok/s lift (~4.5×) is larger than that spec-decode lift (~1.13×) by about
4×. The two interventions did not share a task set; that comparison is the chart's group split.

The lane has since been re-derived on newer hardware under the standing rule: the best model on the fastest capable GPU,
thinking on for audit passes. The current pick is a different dense model from the 30.7B replaced above — a dense 27B.
On the same review prompt, same discrete card, measured 2026-08-29 20:31: 58.8 tok/s (dense 27B) vs 62.2 tok/s (25.2B
MoE tagged `26b`), within ~6%, timed with the serving runtime's per-run stats (e.g. `ollama run <tag> --verbose`). The
run count on those CSV rows is blank because it was not recorded. That ~6% is this audit prompt only. The
best decode rows of the log on the same card have the MoE at 109.0 tok/s and the dense model at 86.05 — a different
condition, 1.27×. With reasoning enabled, seeded-bug review on this pair scored 5/5 and the run surfaced seven further
real bugs, at 1.8–4.6× wall time. The 86.05 of the dense model is with drafting, and judging by its speed so is the
58.8: I estimate at most about 40 tok/s without it (see the correction above). The dense model is the slower of the two
on the audit prompt and is the audit pick on that quality result, not on speed. The 31b→26b A/B rows above are the
evidence the routing-swap first rested on; they are a different dense model.

A record that only keeps its wins is not a record.

![Seven before and after pairs in tokens per second: three model swaps gained 295 to 376 percent, a move to one 32 GB card, with another file and drafting switched on, 242 percent, speculative decoding 13 percent, and two offload builds lost 1.4 and 5.6 percent](bench/02_before_after.png)

**Weights vs VRAM actually occupied.** Runtime footprint does not scale with weight size —
`deepseek-r1:14b` occupies **2.0×** its 9 GB of weights once loaded, while `qwen3.6:35b-a3b`
occupies **1.1× to 1.2×** its 23 GB. Sizing VRAM from model size alone goes badly wrong on the small model.
The file sizes are decimal GB as ollama lists them, the memory is GiB, and the ratios compare the two in
one unit. The larger file has a range because ollama cuts a size from 10 GB on to whole GB.
This panel is box-a-only and holds the three models of one ollama bake-off. Qwen4 is not in it: it
runs on llama.cpp and leaves a part of its file in host RAM on purpose, so its file size and its GPU
memory do not answer this panel's question. Its memory is in the
[context table](#qwen4-on-the-two-boxes) instead.

![Weights on disk against VRAM occupied for three models on Box A: qwen3.6:35b-a3b 23 GB against 25.1 GiB, deepseek-r1:14b 9 GB against 17 GiB, gemma4:12b 7.6 GB against 9.3 GiB](bench/03_weights_vs_vram.png)

**Cross-box.** The headline comparison places identical model tags on Box A and Box B. The bars do not turn differing
stacks into a controlled benchmark. Box A has three bars for each model. The yellow bar is a run on both cards of
2026-12-29, with ollama 0.40.12 and all layers on the two GPUs. The green bar is the same requests on one card that day,
where a part of each of the four models was on the CPU. The grey bar is a run of August 2026. Of the grey ones only `gemma4:26b-a4b-it-qat` has a device in the log, one card. The files of
the other three do not fit one card, and the placement of these runs was not recorded. The 35.6 of `qwen3-coder:30b` is
one run. One day earlier the same tag gave 128.1 there on both cards, also with ollama, so this pair does not show that
Box B is faster. Against both cards of Box A, Box B is behind on the two sparse models, 105.2 to 109.48 and 111.7 to
135.4, and ahead on the two dense ones, 28.25 to 21.4 and 46.0 to 22.48. The runs of Box B are four months older, with
an older ollama and other prompts. The tag `qwen3.8:27b` stands for two different files, and only
the one on Box B is set to draft (see the correction above), so its pair says little about the cards. I have not
compared the files of the other three pairs. `Muse-Glimmer-1.5-30B` also ran on both boxes, 34.61 tok/s on Box B and
11.53 on Box A. It is not in the chart, because a part of the model was on the CPU on Box A. Qwen4 has no pair here. The
one quant that I ran on both boxes, UD-IQ4_XS, had the experts of 12 or more layers on the CPU on one card of Box A and none on both
cards or on Box B; chart 07 shows all three and says so. The pair of `gemma4:26b-a4b-it-qat` in this chart is about ollama, not about the card:
ollama put a part of the model on the CPU on one card. With llama-bench it fits one card, and the second card adds 6% ([chart 11](#one-card-or-two)).

The lower part of the picture has the two LFM2.5 models, the same two files on one RTX 5060 Ti, on both and on the R9700
(llama-bench, 2026-12-29 and 2026-12-30, two repetitions). The R9700 writes fastest: 307.2 tok/s with the 8B model and 207.8 with
the 24B one, against 286.6 and 185.8 on both cards of Box A and 250.5 and 174.9 on one. Both cards of Box A read a prompt
fastest: 13,654 and 6,038 tok/s, against 8,895 and 4,534 on the R9700 and 8,261 and 3,606 on one card. Box A ran llama.cpp
b10456 over CUDA and Box B b10656 over Vulkan, so these are speeds of the two setups and not of the cards alone.

![Generation speed of four model tags on Box A and on Box B, with run counts: both cards of Box A lead on the two sparse models, 109.48 against 105.2 for gemma4 26b and 135.4 against 111.7 for qwen3-coder, and Box B leads on the two dense ones; one card of Box A with a part of the model on the CPU gives 76.09, 5.19, 66.92 and 9.88; of the August runs on Box A the log names a device for gemma4 26b only; the 46.0 against 21.2 of qwen3.8 27b is two different files, one of them set to draft. Below, the two LFM2.5 models, Box A on llama.cpp b10456 with CUDA, Box B on b10656 with Vulkan: the R9700 writes fastest, 307 and 208 tokens per second against 287 and 186 on both cards of Box A, and both cards read a prompt fastest, 13,654 and 6,038 against 8,895 and 4,534](bench/04_cross_box.png)

**Box-b device split.** Four models, each measured on both of Box B's GPUs in one sitting by the same harness — same
prompt, context pinned on both devices, model unloaded in between so the second reading cannot silently reuse the first
device. Each bar states its sample size. Both bars of `qwen3.8:27b` are the same file with the same settings. Qwen4 was
measured on the same two GPUs months later with another tool, so its split is in chart 07.

![Decode speed of four models on the discrete and on the integrated GPU of Box B, two repetitions each: the two sparse models are 1.63 times as fast on the discrete GPU, the two dense ones 2.30 and 2.36 times](bench/05_device_split.png)

`bench/device_split_bench.py` is the written-down method for those eight cells — the originals came from an ad-hoc command on the second box, and this file is that protocol recorded so the comparison can be re-run rather than taken on trust. It drives one model onto each GPU through `options.main_gpu`, discards a warm-up so model-load time is not counted as decode rate, and **asks the runtime to unload between devices** — without that, the second request quietly reuses the copy already resident on the first device and the run reports that device twice, which is the exact failure the benchmark exists to detect. ⚠ **That unload is requested, not verified:** `unload()` runs `ollama stop` with `capture_output=True` and never inspects its return code, and `one_rep()` asks for `options.main_gpu` without observing where the model actually ended up. If a stop fails silently, both bars can measure the same device — the failure this method is meant to prevent. Check the unload, or confirm residency per device, before trusting a fresh run.

`bench/make_charts.py` regenerates all eleven images from the CSVs in `bench/`, and **fails closed** before rendering:
exit 1 on chart/data disagreement or invalid power-study, Qwen4, drafting or model-trial data, exit 2 when a source CSV
is absent — unverifiable is not the same as clean. Panel 10, the [model trials](#models-tried-in-december-2026), comes
from `bench/model_trials.csv` alone. Panel 11 needs four rows for each of its models, from one card and from both, with the
same program, quant, run count and workload, and each of them has to say where the model was. The same holds for the pairs in
chart 01.

### Power before tuning: stock measurements, undervolt pending

I wanted to know whether undervolting could make inference faster, cooler and quieter than stock or overclocking, and whether MoE and dense models would respond differently. I measured stock first. **I have not applied an undervolt, and I have neither tried nor planned an overclock.**

I used [`gpu_bench.py`](bench/gpu_bench.py), stdlib Python against ollama's generate API, with `think:false`, temperature 0 and seed 0. Each short test has **n=5 after one discarded warm-up**; throughput is the median. The retained runs report 65 prompt tokens for decode and 8796–8799 for the nominal 8k prefill. A per-run nonce was added after a repeated prompt was served from cache at 109k tok/s. That run was discarded before the retained set, so it is not among the published records; the fix it forced is. I sampled telemetry at 1 Hz; median power and clock statistics use active samples only (GPU utilization ≥10%), while maximum power and temperature use the entire request window. Hashes cover thinking plus response. Nonced prefill has no hash comparison, not a passing correctness check.

I ran `gemma4:26b-a4b-it-qat` (MoE, 25.2B total / 4B active, QAT) and `qwen3.8:27b` (dense, Q4-class) on both boxes using ollama 0.33.2. Both Box A cards carried each model over CUDA. Box B used discrete-card-pinned aliases over Vulkan (RADV GFX1201), not ROCm, not CUDA: discrete R9700 on PCIe x4 Gen4 (oculink — the cable is limited to four lanes), not the iGPU unified-memory path. Its integrated GPU was excluded. These are operating measurements from different devices and stacks, not a controlled vendor comparison.

Box A's memory changed before this study: it now carries 4 × 16 GB at 3200 MT/s (64 GB) where the
throughput charts above were measured on a mismatched 4 × 8 GB kit running at 2933 MT/s (32 GB). Every Box A
measurement dated 2026-09-06 or later, this study included, is on the 64 GB configuration. On 2026-12-29 I
ran nine of the older models again on the new memory (chart 11), but not the rest of the older log, so do not read a difference between this section and
chart 01 as an effect of anything I changed on the GPUs.

The dense model of this study is not one file. `qwen3.8:27b` on Box A and on Box B are two different files, and only the
one on Box B is set to draft with its MTP head (found on 2026-12-29). I have no server log of that day, but 53.5 tok/s
is above the 40 or so that I estimate for this card without drafting. So the dense decode rates of the two boxes, 23.0
and 53.5 tok/s, do not compare the cards, and the watts of the dense decode on Box B are very probably watts with
drafting. Each box against itself, which is what the study is for, is not affected.

**Box A: 2 × RTX 5060 Ti 16 GB, stock, 2026-09-06.** Watts below are the **sum of both cards**, each capped at 180 W. Rates are tok/s; clock is MHz; temperature is the maximum reported GPU temperature.

| Configuration / requested generation cap | n | Prompt median | Generation median | W median / max | Max °C | Clock median / min | Hashes |
|---|---:|---:|---:|---:|---:|---:|---|
| MoE decode / 256 | 5 | 2114 | 106.4 | 146 / 149 | 53 | 2790 / 2752 | 5/5 identical |
| Dense decode / 256 | 5 | 350 | 23.0 | 190 / 196 | 69 | 2782 / 2745 | 5/5 identical |
| Dense prefill 8k / 32 | 5 | 1294 | 22.2 | 307 / 328 | 84 | 2745 / 2677 | n/a: nonce |
| MoE prefill 8k / 32 | 5 | 4214 | 87.2 | 187 / 250 | 76 | 2767 / 2700 | n/a: nonce |

I recorded `clocks_event_reasons=0x0` in every Box A sample across these configurations. Dense 8k prefill was the nearest to its limits: maximum per-card draw 165 W against 180 W, maximum temperature 84 °C and fans reaching 100% (n=5). I saw no reported throttle reason in this sweep; that is not a claim about every possible workload. **I will leave Box A unchanged.**

**Box B: Radeon AI PRO R9700 32 GB, stock, 2026-09-06, Vulkan (RADV GFX1201), not ROCm.** Watts are discrete-board power against a 300 W cap. Temperatures are **junction** readings, not directly comparable to Box A's GPU temperature. Rates are tok/s; clock is MHz.

| Configuration / requested generation cap | n | Prompt median | Generation median | W median / max | Max junction °C | Clock median / min | Hashes |
|---|---:|---:|---:|---:|---:|---:|---|
| MoE decode / 256 | 5 | 1921 | 110.0 | 227 / 231 | 52 | 3394 / 3259 | 5/5 identical |
| Dense decode / 256 | 5 | 466 | 53.5 | 300 / 304 | 73 | 2751 / 2541 | 5/5 identical |
| Dense prefill 8k / 32 | 5 | 880 | 70.7 | 299 / 303 | 87 | 2655 / 2154 | n/a: nonce |
| MoE prefill 8k / 32 | 5 | 3385 | 101.1 | 287 / 300 | 82 | 2850 / 1603 | n/a: nonce |
| Dense decode, 15-minute sustain / 512 | 107 | 426 | 48.5 | 299 / 316 | 87 | 2656 / 519 | 107/107 identical |

In that Box B sustain run (n=107 requests), first-minute decode was 48.61 tok/s at 2684 MHz and last-minute decode 48.49 tok/s at 2656 MHz. Junction temperature peaked at 87 °C; memory temperature reached 88 °C, and the recorded maximum fan speed was 3273 rpm. The original summary took the maximum over all sensors and called it 88 °C; I keep the junction and memory readings separate here. I saw essentially flat first-to-last-minute throughput over those 15 minutes. The sustain requested up to 512 generated tokens and returned 398 in each retained request, versus 256 in each short decode request. It used longer generations than the short decode test, so I do not call their different medians thermal droop. Repeated hashes establish output repeatability for this prompt, not general model accuracy.

On the evening of 2026-09-06 I rebooted Box B with `amdgpu.ppfeaturemask=0xfff7ffff`, adding only the overdrive bit `0x4000` to the previous `0xfff7bfff`. This exposed `pp_od_clk_voltage`: `OD_VDDGFX_OFFSET` stayed at **0 mV** (available range −200..0), and `OD_SCLK_OFFSET` stayed at **0 MHz** (−500..+1000). The reported maximum cap rose from 300 to 330 W; the applied cap stayed **300 W**. The kernel logged “Overdrive is enabled.” I changed access to the controls, not voltage, clocks or the applied power cap.

My Box B dense-decode parity check after that reboot (n=3, 256 generated tokens per run) recorded **54.1 tok/s (53.9–54.1)**, prompt median 444 tok/s, 299 W median / 308 W maximum and clock 2790 MHz median / 2496 minimum, with maximum junction temperature **63 °C**. All 3/3 golden hashes were identical to stock. That is consistent with retained stock behavior in this check; it is not an undervolt gain or a statistical equivalence test.

**My reading, not a tuning result:** batch-1 decode is expected to be memory-bandwidth-bound, while long-prompt prefill is more compute-bound. MoE decode touches fewer active bytes per token, so I expect less sensitivity to core voltage and clock than dense. The stock data makes dense work on Box B the useful candidate: dense decode sat at 300 W median versus MoE decode at 227 W (n=5 each), and its long prefills approached the cap. MoE prefill's 287 W median / 300 W maximum (n=5) does not establish that it was continuously cap-bound. The sustained dense run reached 87 °C junction and 88 °C memory, with essentially flat first-to-last-minute throughput.

**My expectation, without undervolt samples:** I expect little or no speed change on Box A. On Box B, a voltage offset at the same 300 W cap might retain speed with less heat and fan demand, or help a workload constrained by that cap. No acoustic measurements were taken. A speed benefit needs a binding limit; even an efficiency benefit needs power draw to reduce. This is not evidence for a fleet speed upgrade.

My planned Box B ladder is −60/−80/−100/−120 mV at 300 W, with greedy golden-output checks, kernel-log monitoring, a junction-temperature abort rule and a long hot run before accepting a setting. Silent output corruption matters even when nothing crashes. A lower power-cap arm is only a possibility; neither arm has run. Box A stays stock.

![Stock decode and prefill speeds of a sparse and a dense model on both boxes, eight bars with n=5 each; undervolt not yet measured](bench/06_undervolt_vs_stock.png)

Chart 06 reads `bench/power_undervolt.csv`: one panel per box, with separate decode and prefill facets and sample sizes on every bar. Today it shows eight stock bars and “undervolt: not yet measured”; Box A is marked “stock only; no tuning planned.” I keep the sustain and post-reboot parity rows in the CSV, outside the plot. Actual comparison bars require measured ladder rows with setting-specific correctness and hot-run acceptance evidence.

I list the six instrument defects exposed by running the harness in [bench/README.md](bench/README.md#power-and-undervolt).

### Qwen4 on the two boxes

In December 2026 I put `Qwen4-35B-A3B`, a sparse model with about 3B active parameters, through the
questions I ask before a model gets work here: how fast it is, what fits, what it can do beside my
other local models and beside cloud models, and what I then use it for. **These are operating
measurements, not a benchmark.** Every task below ran once unless the text gives a count, the two boxes
differ in vendor, memory and backend, and the serving stack differs even inside one box.

Three terms: a **quant** is one compressed version of the model's weights. The **iGPU** is the graphics unit
inside the processor of Box B, which shares the system memory. **Layers on the CPU** means that the expert parts
of that many layers stay in system memory and are computed by the processor, because the graphics card is full.

**Why Box A has rows for one card and for both.** Box A has two RTX 5060 Ti. One of them dropped off the bus four times
in September while models ran, so I kept it out of use from 2026-09-23 to 2026-12-29. The Qwen4 runs of early December
are therefore from one card with 16 GB, with part of the model on the CPU for all but the smallest quant. On 2026-12-29
I ran the same program with the same settings on both cards and put the results beside the old ones. No card failed in
these runs. I have not found the cause of the drops, and one afternoon does not show that they are over.

**Speed by quant and device.** The file grows from 32.0 GB to 51.0 GB between UD-IQ4_XS and UD-Q6_K, and
decode falls by 9% on the R9700 and by 11% on the iGPU. The settings with experts on the CPU read their
prompt far more slowly: Q8_0 with the experts of 8 layers on the CPU reads a prompt at 449 tok/s on the R9700,
where the quants that fit read at 3,385 to 3,690. The iGPU holds Q8_0 whole and reads it at 1,272. On one
16 GB card UD-IQ4_XS needs the experts of at least 12 layers on the CPU: of the numbers I tried, 12 was the
lowest that ran (57.8 tok/s decode, 382 tok/s prompt). With 14, 16 and 20 it ran too, slower on both counts;
with 8 or 10 it runs out of memory. Each of these is one llama-bench run of three repetitions
on Box B and two on Box A. Box B was idle before the runs, and for UD-Q4_K_M I have no record of that.
Box A was quiet for UD-IQ4_XS, except in the failed try with 8 layers (that one is from my run notes, not in
these files); for UD-IQ2_XXS no quiet box is recorded. In the runs of 2026-12-29 a desktop session was on one of the cards.

**What the second card brings.** Both cards of Box A together hold all layers of UD-IQ4_XS; its n-gram table stays in the
host's RAM, as it does on one card. It decodes at 93.07 tok/s and reads a prompt of 4,096 tokens at 3,026 (2026-12-29),
against 57.8 and 382 on one card with the experts of 12 layers on the CPU (2026-12-06). UD-IQ2_XXS fits on one card, and
there the second one changes little: 93.67 against 86.59 tok/s decode, 2,805 against 2,598 prompt. I also repeated the runs on one card that day, and the picture is the same: 63.64 and 393 for UD-IQ4_XS, 89.13 and 2,612 for
UD-IQ2_XXS (from my run notes, not in these files). So with this workload the second card helped much for the quant
that does not fit one card, and little for the one that does.

![Two panels of Qwen4 speed against file size in four places. Decode: the R9700 stays between 81.5 and 89.5 tokens per second from IQ4_XS to Q6_K, the iGPU between 48.3 and 54.3, one RTX 5060 Ti reaches 86.6 with IQ2_XXS and 57.8 with IQ4_XS, both RTX 5060 Ti together 93.7 and 93.1. Prompt processing: about 3,400 to 3,700 on the R9700, about 1,200 to 1,300 on the iGPU, 2,805 and 3,026 on both RTX 5060 Ti, and only 382 and 449 where experts run on the CPU](bench/07_qwen4_variants.png)

**Multi-token prediction (MTP)**, where the model drafts its next tokens itself. On the R9700 it makes the code prompt
1.39× to 1.42× as fast and the prose prompt 1.14× to 1.25×; on the iGPU the factors are 1.42× and 1.18×. On the R9700
the model kept 71% to 72% of its drafts on code and 46% to 57% on prose; two prompts do not show whether that is why
prose gains less. On one card of Box A, MTP ran only with the experts of 15 or 16 layers on the CPU, and without it 13 were enough.
Against the best setting without it, the gain there is 26% on code and 6% on prose. That card was not quiet: a desktop
session held about 1.1 GB of it, and 12 layers on the CPU, which fit on a quiet card, did not fit. On both cards all layers of UD-IQ4_XS fit with MTP: 137.1 tok/s
against 90.8 on code and 121.2 against 92.2 on prose, 1.51× and 1.31×, with 72% and 56% of the drafts kept. **MTP changes the
text of the answer, at temperature 0 too, and I have not measured whether it changes the quality.** I leave it off for
work. One code prompt and one prose prompt are the whole sample. A newer file for the prediction, on four prompts, is
under [drafting](#drafting-on-the-r9700).

![Bar chart of Qwen4 with multi-token prediction off and on, for a code prompt and a prose prompt. R9700: about 86 off, 120 to 121 on for code and 99 to 108 on for prose. iGPU: 46 off, 65.4 and 54.4 on. One RTX 5060 Ti: 56.7 and 56.6 off with 13 layers on the CPU, where prediction does not fit; best with prediction 71.2 and 60.1. Both RTX 5060 Ti: 90.8 and 92.2 off, 137.1 and 121.2 on](bench/08_qwen4_mtp.png)

**Context that fits.** One request per row with a filler prompt, 2026-12-06, 2026-12-09 for the longest on Box B, and
2026-12-29 for both cards of Box A. In the longest on Box B the model also recalled 3 of 3 planted facts. The memory of
both cards is their sum, with the desktop session in it. With a prompt of only 6 tokens the R9700
decoded at 64.9 tok/s at a context of 65,536 and at 66.5 at 131,072. I have no such run at a smaller context, so
these two do not show what a large context costs.

| Where and quant | Layers with experts on the CPU | Context | Prompt tokens | Prompt tok/s | Decode tok/s | GPU memory |
|---|---:|---:|---:|---:|---:|---|
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 12 | 16,384 | 14,011 | 1,013.6 | 56.2 | 15.17 GiB |
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 12 | 32,768 | out of memory | | | |
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 14 | 32,768 | 30,011 | 923.2 | 52.4 | 14.76 GiB |
| Box A, one RTX 5060 Ti, UD-IQ4_XS | 12 | 65,536 | out of memory | | | |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 32,768 | 14,011 | 3,638.2 | 86.1 | not recorded |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 32,768 | 30,011 | 3,641.6 | 86.3 | 20.79 GiB |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 65,536 | 60,011 | 3,580.1 | 78.6 | 21.86 GiB |
| Box A, both RTX 5060 Ti, UD-IQ4_XS | 0 | 131,072 | 125,011 | 3,332.4 | 71.2 | 24.01 GiB |
| Box B, R9700, UD-Q6_K | 0 | 16,384 | 14,011 | 3,538.3 | 77.2 | not recorded |
| Box B, R9700, UD-Q6_K | 0 | 32,768 | 30,011 | 3,407.2 | 75.6 | 29.29 GB |
| Box B, R9700, UD-Q6_K | 0 | 65,536 | 60,011 | 3,076.4 | 62.6 | 30.33 GB |
| Box B, R9700, UD-Q6_K | 0 | 131,072 | 125,756 | 1,965.7 | 61.1 | 32.33 GB when loaded |
| Box B, iGPU, Q8_0 | 0 | 32,768 | 30,011 | 1,117.2 | 42.0 | not recorded |
| Box B, iGPU, Q8_0 | 0 | 65,536 | 60,011 | 948.5 | 38.9 | not recorded |

**What it can do: eight small tasks, one pass each** (2026-12-09, no tools; the local models with thinking off and at
temperature 0, the cloud models through their own command-line tools, where the temperature is not recorded). The
local quants were q4_K_M for qwen3.8 and qwen3.6 and q4_0 for gemma4, on ollama; Qwen4 ran on llama-server. GPT-6.2
Sol and Grok 4.7 ran at high effort, Claude Fable 5.2 at low. This is a table and not a chart, because most
columns are too small or too full to compare models on. The order of the rows is no ranking, and there is no total.

The rules below the table turn some of the counts into a word. **Such a word is what my scoring rule gives for one
scenario, and no verdict on a model.**

| Model | Code from a spec | Fix a reported fault | Check claims | Action items to JSON | Find seeded bugs | Long document | Word problems | Format rules |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen4-35B-A3B UD-Q6_K, Box B | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 5/6 | 6/8 |
| Qwen4-35B-A3B UD-IQ4_XS, Box A | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 6/6 | 6/8 |
| qwen3.8:27b, Box B | 91/91 | 29/29 | 23/23 | 65/72 | 5/6 | 9/10 | 6/6 | 7/8 |
| qwen3.6:35b-a3b, Box A | 91/91 | 29/29 | 23/23 | 64/72 | 4/6 | 10/10 | 6/6 | 6/8 |
| gemma4:26b-a4b-it-qat, Box A | 91/91 | 29/29 | 22/23 | 62/72 | 5/6 | 10/10 | 6/6 | 6/8 |
| GPT-6.2 Sol, cloud | 91/91 | 29/29 | 23/23 | 36 counted in the 1 valid session of 2; 72 planned | 6/6 | 10/10 | 6/6 | 8/8 |
| Grok 4.7, cloud | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 6/6 | 7/8 |
| Claude Fable 5.2 (low effort), cloud | 91/91 | 29/29 | 23/23 | 72/72 | 6/6 | 10/10 | 6/6 | 8/8 |

**Where Qwen4 lost in this table.** Format rules: both quants kept 6 of 8, as did qwen3.6:35b-a3b and
gemma4:26b-a4b-it-qat; qwen3.8:27b and Grok 4.7 kept 7, GPT-6.2 Sol and Claude Fable 5.2 all 8. Word problems:
UD-Q6_K solved 5 of 6 and every other row 6.

I fixed the rules for a word before the runs. The last four columns carry counts only, and so does
"check claims", whose 23 items are one below the floor of 24. For the other three the rules give these words:

- **Action items to JSON** is the only task where the rule gives better or worse. Qwen4 has 8 items of 72 more
  than qwen3.6:35b-a3b and 10 more than gemma4:26b-a4b-it-qat, which the rule calls "better"; 7 more than
  qwen3.8:27b, "close to equivalent (ahead)"; and as many as Grok 4.7 and Claude Fable 5.2, "equivalent (within
  two items)". The two sessions of the task read the same message, so this is one scenario scored twice.
- **Code from a spec** is "equivalent (within two items)" for every pair, and **fix a reported fault** is
  "inconclusive" for every pair. Every model in the table is at the maximum of both, so that says something about the
  tasks and not that the models are equal.
- **GPT-6.2 Sol has no word for the action items.** One of its two sessions called a tool, which the rules
  did not allow, so its 36 come from the other session alone and cannot be read against the 72 of the others.
- **Gemini 4 Carbon is left out.** It ran the same tasks, but 10 of its 13 sessions left no trace that shows
  whether it used a tool, so I withhold every comparison with it.

**Where it lost outside this table.** Editing a small repository through an agent, six edits with hidden tests: both
Qwen4 quants got 3 of 6 edits through, qwen3.8:27b got 4 of 6. Of the 95 hidden cases UD-Q6_K passed 85, UD-IQ4_XS 75
and qwen3.8:27b 92. (2026-12-09, through aider, thinking off, temperature 0; Qwen4 on llama-server, qwen3.8:27b as
q4_K_M on ollama.) With parallel tool calls allowed, UD-Q6_K finished 6 of 7 tool-call chains, because it made two
calls where the task allows one; with them off in a rerun of that one chain, it finished 7 of 7. qwen3.8:27b
finished 7 of 7 without that switch.

**One hard function, with and without a tool to test it.** The task is a matcher for version ranges with
48 hidden cases. The one-shot column ran at temperature 0 and the seeds at 0.7, all with thinking off. Qwen4 and
qwen3.8:27b (q4_K_M) ran on llama-server, qwen3.6:35b-a3b (q4_K_M) on ollama. The seeds show how far one run can
be from the next, which is the best warning about every single-pass count above.

| Model | One shot, no tool | Test tool, seed 1 | Seed 2 | Seed 3 |
|---|---:|---:|---:|---:|
| Qwen4-35B-A3B UD-Q6_K, Box B | 30 | 39 | 48 | 47 |
| Qwen4-35B-A3B UD-IQ4_XS, Box A | 47 | 47 | 48 | 43 |
| qwen3.8:27b, Box B | 30 | 48 | 19 | 0 |
| qwen3.6:35b-a3b, Box A | not recorded | 14 | 45 | 28 |

The 0 is a run that printed a tool call where the code was due. GPT-6.2 Sol and Grok 4.7, both at high effort,
got 48 of 48 in one session each, but they could run their code, so they belong beside the tool
columns and not beside the first one. A second function, a text splitter with 50 cases, separated nobody
with the tool: every local run got 50. Without it qwen3.6:35b-a3b got 38 and the others 50.

**Speed on those eight tasks**, pooled over the 13 sessions of each model. Decode counts only the time
in which tokens come out; whole request also counts the prompt and the runner. The runtime differs inside
each box, so neither column isolates the model, and the records of 2026-12-09 on Box A name the server and not the card. Quants
and settings are those of the eight tasks. The rows with both cards are from 2026-12-30, the others from 2026-12-09.
On Box A the model was loaded before the first question in all of them.

| Where | Model | Runtime | Decode tok/s | Whole request tok/s |
|---|---|---|---:|---:|
| Box B, R9700 | Qwen4-35B-A3B UD-Q6_K | llama-server | 76.2 | 65.2 |
| Box B, R9700 | qwen3.8:27b | ollama | 79.9 | 58.8 |
| Box A | Qwen4-35B-A3B UD-IQ4_XS, 13 layers on the CPU | llama-server | 53.1 | 30.1 |
| Box A, both RTX 5060 Ti | Qwen4-35B-A3B UD-IQ4_XS, all layers on the GPUs | llama-server | 84.3 | 71.0 |
| Box A | qwen3.6:35b-a3b | ollama | 50.2 | 24.5 |
| Box A, both RTX 5060 Ti | qwen3.6:35b-a3b | ollama | 108.2 | 89.3 |
| Box A | gemma4:26b-a4b-it-qat | ollama | 68.3 | 47.8 |
| Box A, both RTX 5060 Ti | gemma4:26b-a4b-it-qat | ollama | 101.9 | 87.1 |

On both cards the whole request ran at 71.0 tok/s against 30.1 for Qwen4, 89.3 against 24.5 for qwen3.6:35b-a3b
and 87.1 against 47.8 for gemma4:26b-a4b-it-qat. Three weeks lie between the two sets of runs, the older records name no
card, and Qwen4 had the experts of 13 layers on the CPU then, so the difference is that of the two setups and not of the
second card alone. The answers are not the same texts either: read these as speeds only.

On the R9700, Qwen4 decodes at 76.2 tok/s against 79.9 for the dense qwen3.8:27b, and its whole request runs at 65.2
against 58.8: behind on one count, ahead on the other, on two different runtimes. ollama drafted for the dense model
there and Qwen4 ran without prediction. In another test, without drafting on either side and with many turns, seven
tool-call chains took 125.9 s with UD-Q6_K and 300.9 s with qwen3.8:27b, on the same card and the same llama.cpp build,
though with a different quant (q4_K_M; sums of mean times, 3 repeats, 2026-12-07). The UD-Q6_K sum takes the chain that
did not finish from its rerun with parallel calls off. UD-IQ4_XS on Box A took 287.0 s, with parallel calls off and the
experts of 12 layers on the CPU.

**What I use it for.** Thinking off, MTP off, no tools:

- **UD-Q6_K on the R9700** is my first choice for reading supplied text: extraction, questions about a
  document, checking claims against a source. It also drafts code in batches where a test decides.
- **UD-IQ4_XS on one 16 GB card** takes the overflow of the same work. Its server starts with the
  experts of 14 layers on the CPU, because 12 leaves no room beside a desktop session (from my notes on the
  server, not in these files).
- **One short code job goes to qwen3.8:27b** unless Qwen4 is already loaded. From an empty card it took 15.3 s
  with qwen3.8:27b on ollama and 20.6 s with Qwen4 on llama-server, both with the files not cached, one run
  each. Loading is most of that: 9.9 s and 13.6 s.
- **Repository edits and everything with tools stay with other models.** qwen3.8:27b was ahead at the
  edits, and I have no production runner that repairs a tool call which was cut off.

No local answer is final here, whichever model wrote it: a cloud model or a test checks it. The counts, speeds
and conditions are in `bench/qwen4_variants.csv`, `bench/qwen4_mtp.csv`, `bench/qwen4_tasks.csv` and
`bench/qwen4_timings.csv`; [bench/README.md](bench/README.md#qwen4) says how to read them.

### Drafting on the R9700

Drafting means that something fast guesses the next tokens and the model checks the guesses in one step. The guess comes
from the model's own multi-token head (MTP) or from a separate draft model. Chart 09 has two models on one card, the
R9700, each without drafting and with several drafters, on four prompts. One request ran at a time, at temperature 0 and
with thinking off. A cell is the median of six runs or of three; `bench/draft_models.csv` has the lowest and the highest
run as well.

![Decode speed of two models on the R9700 without drafting and with each drafter, on four prompts. Qwen4-35B-A3B: 84.1 to 84.9 tokens per second without, up to 145.4 on code, 112.4 on prose, 164.0 on an edit and 168.4 on JSON with the newer MTP file. qwen3.8:27b: 30.7 to 30.8 without, 87.1 on code with its own head at 4 tokens and 109.0 with DFlash2 at 7](bench/09_draft_models.png)

**Qwen4-35B-A3B, UD-Q6_K.** The publisher has a separate MTP file of 2026-12-07. Used with up to 3 drafted tokens it is
the fastest setting on all four prompts: 1.22× the built-in head at 2 tokens on code, 1.08× on prose, 1.20× on the edit
and 1.31× on JSON. The built-in head gets slower at 3 tokens, the separate file faster. The file costs about 1.5 GB more
memory on the card than the built-in head. With a context of 32,768 and a prompt of about 27,900 tokens it fits and the
model recalled 3 of 3 planted facts. With a context of 131,072 neither fits beside the model: a part went to system
memory, and a prompt of about 122,000 tokens was not read within the time that I gave it, 15 minutes with the head and
11 to 12 with the file. Without drafting the same prompt was read at about 1,950 tok/s and the answer came at 64 to 68.
I tested no context between these two (memory and long prompts are from my run notes, not in these files).

**qwen3.8:27b, q4_K_M.** The model has an MTP head in its file, and ollama on Box B uses it with up to 4 tokens. All
speeds here are from llama-server and not from ollama. There the head at 4 tokens has 1.59× to 3.20× the speed without
drafting. The separate DFlash2 drafter is only 1.02× to 1.05× as fast as the head at the same 3 tokens. At 7 tokens it
beats the head at 4 on code, table and math, by 1.19× to 1.36×, and loses on prose, 0.91×; these two ran on different
days. I first compared DFlash2 with no drafting at all, which made it look far better than it is against what the server
did already. I keep the head.

**Limits.** Drafting can change the text at temperature 0. With Qwen4 the edit and the JSON came out the same as without
drafting, and the code and the prose did not, with every drafter. With qwen3.8:27b all four texts were the same at 3
tokens; at 4 and at 7 some were not. I did not score the answers. Four prompts and one card are the whole sample, the
two models had different prompts and contexts, and a server with several requests at once is not measured.

### The boxes

Published so a reader can size their own hardware against the numbers. **Box A is deliberately
mismatched, mainstream, lane-starved hardware** — that is the point, not an apology.

#### Box A — where the original charts were measured

| | |
|---|---|
| **GPU** | 2 × NVIDIA RTX 5060 Ti, **16 GB GDDR7 each (32 GB total)**, one of them kept out of use from 2026-09-23 to 2026-12-29 · Blackwell, compute capability **12.0 (sm_120)** · driver 595.84 (stock power study, 2026-09-06; earlier charts recorded 595.71.05; the runs of 2026-12-29 and 2026-12-30 had 595.112.07), CUDA 13.2 toolkit (one llama.cpp binary in the log was built against 13.3) |
| **CPU** | AMD Ryzen 7 5800XT — 8 cores / 16 threads, rated boost 4.8 GHz (≈4.97 GHz observed under PBO) |
| **Motherboard** | MSI MAG B550 TOMAHAWK MAX WIFI — **AM4**, a mainstream 2020-era board. One GPU runs at **PCIe 4.0 x8**, the other at **PCIe 3.0 x4** (chipset slot). Neither gets a full x16 link. |
| **RAM** | **64 GB DDR4 (60.7 GiB usable) + 8 GB swap — 4 × 16 GB, all four DIMMs running at 3200 MT/s** (`MemTotal 63665876 kB`; `dmidecode` reports Speed and Configured Memory Speed 3200 for every slot, measured 2026-09-07). **This is the configuration for every measurement dated 2026-09-06 or later, which is the power study with chart 06, the Qwen4 runs with charts 07 and 08, one row of `Muse-Glimmer-1.5-30B`, the runs of eleven models on 2026-12-29 (in charts 01, 04, 07, 08 and 11), and those of LFM2.5-24B (charts 01, 04 and 11) and of the eight tasks on 2026-12-30.** Before that it was 32 GB (30 GB usable) as 4 × 8 GB settling at **2933 MT/s**, deliberately mismatched: 3 × DDR4-3200 CL16 single-rank + 1 × DDR4-3000 CL15 dual-rank, so the controller ran below both kits' ratings. **Every Box A row in `bench/local_model_throughput.csv` except those of `Qwen4-35B-A3B`, the one of `Muse-Glimmer-1.5-30B` (2026-12-25) and those dated 2026-12-29 or 2026-12-30, and with them the August share of Box A in charts 01–05, was measured on that older mismatched kit**; the older Box A source rows that carry a date fall between 2026-08-21 and 2026-08-23, all before the memory change; the rest of the older log is undated in the CSV itself. The Qwen4 rows of that file on this box are dated 2026-12-06 (one card) and 2026-12-29 (both cards), the runs of chart 08 2026-12-09 and 2026-12-29, and all ran on the 64 GB kit, which matters for them, and for Muse-Glimmer, because a part of the model runs from host RAM. Box B rows are a different machine and are unaffected by this box's memory. Both configurations are stated because the memory changed between the two sets of numbers. |
| **Storage** | 2 TB internal NVMe for models and working state; 1 TB USB-attached NVMe for backups |
| **OS** | Ubuntu 26.04 LTS, kernel 7.0.0-31-generic |
| **GPU power** | Applied stock limit 180 W per RTX 5060 Ti; both cards remain stock |
| **Serving stack** | ollama 0.33.2 over CUDA (stock power study, 2026-09-06); llama.cpp b12997 over CUDA (Qwen4, 2026-12); llama.cpp b13696 (Muse-Glimmer-1.5-30B, 2026-12-25); llama.cpp b10456 and ollama 0.40.12 (one card against both, 2026-12-29 and 2026-12-30) |

#### Box B — the second box (added 2026-08-22)

| | |
|---|---|
| **APU** | AMD Ryzen AI MAX+ 395 ("Strix Halo") — 32 threads, with integrated **Radeon 8060S** graphics |
| **Discrete GPU** | **AMD Radeon AI PRO R9700** (Navi 48, RDNA 4, `gfx1201`) — **~31.9 GiB** usable VRAM (32624 MiB measured; 32 GB SKU) |
| **iGPU** | Radeon 8060S on **unified memory** — the same pool as system RAM, so "VRAM" is an allocation, not a fixed partition |
| **Memory** | **122 GiB LPDDR5-8000**, shared between CPU and iGPU |
| **Chassis** | GMKtec EVO-X3 mini-PC |
| **Serving stack** | ollama 0.33.2 over **Vulkan (RADV GFX1201)** (previously documented 0.32.15) — *not* ROCm, *not* CUDA; a different kernel path from Box A entirely; llama.cpp b12997 over Vulkan for Qwen4, the drafting runs and two December trials, b13696 for Muse-Glimmer-1.5-30B, b10656 for the two LFM2.5 models (2026-12-30); ollama 0.40.12 (2026-12) |
| **dGPU link** | PCIe x4 Gen 4 (oculink)|
| **dGPU power** | Applied board cap **300 W** (default 300 W; minimum 210 W); exposed maximum 330 W after enabling overdrive, previously 300 W |
| **Kernel arg** | `amdgpu.ppfeaturemask=0xfff7ffff`; only overdrive bit `0x4000` added to the previous `0xfff7bfff`; voltage offset 0 mV (range −200..0), clock offset 0 MHz, cap 300 W |
| **OS** | Ubuntu 26.04 LTS, kernel 7.0.0-31-generic (Server Edition) |

Server Edition headless setup allows for the maximum amount of resources can be allocated to compute instead of a desktop. Box A controls Box B over ssh.

**Why the two boxes are not a controlled comparison.** They differ in vendor (NVIDIA/CUDA vs
AMD/Vulkan), memory architecture (discrete VRAM vs a unified pool), and serving stack. A row that is
faster on Box B is not evidence that AMD beats NVIDIA — it is evidence that *this model, at this
quantisation, on this stack* ran at that rate. The value of publishing both is the **shape**: which
models tolerate an iGPU, where the dGPU/iGPU gap actually lands, and which quantisations are worth
keeping. Read the `device` and `serving_stack` columns before comparing any two rows.

**The gap splits by architecture, not by size.** Across the four models measured on both devices,
the ratio lands in two tight groups — and they are not the groups you would guess from parameter
count:

| model | params | experts (GGUF metadata) | dGPU / iGPU |
|---|---|---|---|
| `qwen3-coder:30b` | 30.5B | 128, 8 used | **1.63×** |
| `gemma4:26b-a4b-it-qat` | 25.2B | 128, 8 used | **1.63×** |
| `qwen3.8:27b` | 27.3B | none — dense | **2.30×** |
| `gemma4:31b-it-qat` | 30.7B | none — dense | **2.36×** |

The expert counts are read from each model's GGUF metadata, not inferred from its name. The two sparse models carry the
*same* configuration — 128 experts, 8 used — from different vendors, and land on the same ratio to two decimal places;
both dense models sit near 2.3×. `qwen3.8:27b` is set to draft with its MTP head on both GPUs, so its ratio is very
probably one of drafted speeds.

The likely mechanism is that a sparse model does less arithmetic per token, so it is less punished
by the iGPU's weaker compute, while both architectures pay the same memory-bandwidth penalty — but
that is the explanation the numbers *suggest*, not something this benchmark isolates. Two models
per group is thin evidence for a rule. What it is good enough for is a routing default: **if a job
has to run on the iGPU, prefer the sparse model.** I measured a third sparse model later, in another tool and with
no dense model beside it: the four quants of Qwen4 that fit both GPUs whole decode 1.65× to 1.79× as fast on the
discrete GPU. The low end is UD-IQ4_XS, on a box that was idle before the runs. The high end is UD-Q4_K_M, for
which the state of the box is not recorded.

**The iGPU is the interesting result.** A 26B MoE at **67 tok/s on integrated graphics** — using a
slice of the same LPDDR5 the CPU is using — is the row most likely to change what someone buys, because
it needs no discrete card at all.

### Models tried in December 2026

| Model | Question | Points against the control's, seeds 1, 2, 3 | Decision |
|---|---|---|---|
| Muse-Glimmer-1.5-30B | Better than Qwen4 at version ranges? | 42, 48, 47 against 39, 48, 47 of 48 | reserve |
| Muse-Glimmer-1.5-30B | Better than Qwen4 at a module repair? | 15, 15, 15 against 15, 15, 15 of 16 | reserve |
| Agent-Venus-35BA3B | As good as Qwen4 at version ranges? | 44, 37, 46 against 39, 48, 47 of 48 | not adopted |
| Agent-Venus-35BA3B | As good as Qwen4 at a module repair? | 14, 14, 11 against 15, 15, 15 of 16 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at version ranges? | 0, 23, 32 against 46, 44, 43 of 48 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at a text splitter? | 50, 5, 31 against 50, 50, 50 of 50 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at a module repair? | 4, 7, 14 against 15, 15, 11 of 16 | not adopted |
| IteraCoder-27B-v3 | Better than qwen3.8 at small functions? | 8 against 9 of 12, one run each | not adopted |

![The points of three model trials, one mark for each run, as a share of the points of its task. The runs of
Muse-Glimmer lie beside those of Qwen4 on both tasks. Agent-Venus with thinking off lies lower than Qwen4 on the
module repair; at low effort both models have two runs in a column of their own for no answer, which counted as none
of the points. With thinking off the runs of IteraCoder spread from none of the points to all of them, and those of
qwen3.8 stay in the upper third. The small functions are one count for each model. The counted runs of IteraCoder and
qwen3.8 at low and default effort are not drawn; a table at the foot counts them and the other rows of the data file
that have no mark.](bench/10_model_trials.png)

All rows are from the R9700, and I wrote the rules for a decision before the runs. Qwen4 is Qwen4-35B-A3B UD-Q6_K, and
qwen3.8 is qwen3.8:27b. Thinking was off, except for Muse-Glimmer, which ran at low effort. The first two models could
run their code before they answered, IteraCoder had one reply. Muse-Glimmer has no more points than Qwen4 on the
repair, but each of its six runs was faster than every run of Qwen4, so it stays as a reserve. The 0 of IteraCoder is
a reply that opens its code block twice; without the second opening it gets 45, and the decision is the same.

Three seeds on a few small Python tasks answer these questions and no others, and they are no ranking. Runs that gave
no answer count too: at low effort Agent-Venus and Qwen4 each had two of six, and at higher effort Muse-Glimmer had
none that answered. Every run is in `bench/model_trials.csv`, with those of two other trials that are not in this
table; [bench/README.md](bench/README.md#model-trials) says how to read it.

## The guard ladder

![The guard ladder: run_guards.sh runs eight guards in order, and always all eight. A bad result is recorded and the next rung runs; there is one exit code, after rung 8. Pass 1, with --with-canary: rung 1 finds a guard not shown to fail (VACUOUS, NOT_APPLIED or BAD_FIXTURE). A violation is recorded, nothing below it is certified, the other seven rungs run, and the exit code is 1. Pass 2, with --with-canary: every rung holds, exit code 0, clean. Pass 3, the default run: rung 7 is a dry run that checks wiring and probes no leg. That is recorded as unmeasured, rung 8 runs, and the exit code is 2, which wins over 1.](docs/anim/guard-ladder.gif)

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

![A PreToolUse hook refusing an Agent launch: "FINDINGS DISPATCH WITH NO OUTPUT FILE refused (4298 chars, findings-type)". The message explains that a sub-agent's result arriving only as text leaves no durable artifact, cites a real loss (a box lost the citations behind two of its three strongest research claims that way), tells the caller to name a file the agent owns, lists what the check does NOT see and says its silence is not evidence, and names the override token, which is counted. Below it the agent adds an output file and relaunches.](docs/findings-dispatch-guard-refusal.png)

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
claims: a [**Stop hook**](specs/honesty-stop-gate.md) that refuses to end a turn asserting live state
("the job is running", "all three legs completed") the turn never measured. It reads the current turn,
finds configured live-state phrasings in the prose and verification commands in the tool calls, and
blocks when such a claim has no same-turn record naming its subject — because reporting an *intention* as an *observation* feels
identical from the inside and no advisory rule catches it. It carries its own teeth (`--self-test`
proves it still blocks an unbacked claim and passes a backed one), and adapting it to another stack is
a guided step, not a copy-paste: [`skills/honesty-stop-gate`](skills/honesty-stop-gate/SKILL.md) forces
the adopting AI to confirm every verification command actually exists on the target box — a check
pointed at a missing command is a stair to nowhere that reads as coverage and delivers none.

![The honesty stop gate refusing to end a turn: it names the unverified claim, quotes the clause that carried it, and lists the three ways out. Two lines of the block message are covered by a solid redaction bar.](docs/stop-gate-blocking-a-turn.png)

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

![The same gate firing on a later turn, catching a status line written before the command that would establish it, and a second claim with no same-turn probe of its subject](docs/stop-gate-second-firing.png)

The second is the more instructive one. `"Now running"` was a **preamble** — a status written on the
way *in* to the command that would establish it. `"Both legs confirmed"` rested on a measurement from
an earlier turn. Both were blocked; the closing lines are the restatement that followed, each fact
tied to a check run in the turn that asserted it.

And here it is doing the thing it was built for, on the turn that shipped its own fix:

![The gate blocking four claims in one turn — "still working", "Now running", "legs are running", "still running" — three of them tagged with the subject it could not verify. Below the block, the agent re-measures each leg by name and finds all three NOT RUNNING, then separates the three stale-state catches from one announcement false positive, and closes with a final-state list in which every line is tied to a commit or a file.](docs/stop-gate-four-claims-one-turn.png)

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
The [specification](specs/honesty-stop-gate.md#what-it-does) gives the limits of that rule.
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
[rigor spectrum](specs/rigor-spectrum.md) before importing a larger inventory.

| Pattern-library workflow | User-facing app, updater, or long-lived corpus |
|---|---|
| Prove a few guards can fail; add a guard after a named failure mode. | Keep the same base, then add release rehearsals and broader invariants for the actual blast radius. |
| Accept a narrowly scoped check that rejects its unknowns. | Rehearse cross-surface and rollback failures before release. |
| Stop after five copied practices when the project is reversible. | Fund more rungs when users, self-updates, or irreversible corpus changes justify them. |

**If you only take one thing:** copy the five baseline practices in the rigor guide, then add rungs only for a named risk.

## Two critical skill patterns

**A report is not an artifact** (from the dispatch/verification skills — both directions):

![A report is not an artifact: when a delegated leg finishes, the artifact is read whatever the report says. Success with a confirming artifact is trusted. Success with an absent or wrong artifact means the report lied: flag the leg, keep the evidence. Failure with work that landed is a false failure: keep it, correct the routing record. Failure with nothing there is a real failure: now retry.](docs/anim/report-is-not-an-artifact.gif)

<details><summary>diagram source (mermaid)</summary>

```mermaid
flowchart LR
    L[delegated leg finishes] --> R{"report says?"}
    R -->|"success, rc=0"| A1["read the ARTIFACT <br/>bytes, hashes, content"]
    R -->|"failure / error"| A2["read the ARTIFACT anyway <br/>false failures cost a full redo"]
    A1 -->|artifact confirms| OK([trust])
    A1 -->|artifact absent or wrong| BAD(["the report lied - flag the leg, keep the evidence"])
    A2 -->|work actually landed| SAVE(["false failure - keep it, <br/>correct the routing record"])
    A2 -->|nothing there| RETRY(["real failure - now retry"])
```

</details>

### Why the routing table looks like that

Routine bounded labor is local-first; decompose before escalation; choose the cheapest capable role;
use cloud as support; apply token thrift to metered cloud work, not free local generation; and gate
effort bumps with evidence. The canonical procedures remain [`model-routing-table`](skills/model-routing-table/SKILL.md)
and [`fleet-model-routing`](skills/fleet-model-routing/SKILL.md); use the [routing decision record](templates/routing-decision-record.md.template) to record a local choice.

| Posture | Route | Stop paying for |
|---|---|---|
| One subscription, no GPU | Standing-effort subscription; draft/review as roles | unattended high-effort loops and spare APIs |
| +1 16 GB GPU | Local routine work; cloud review or hard/long work | paid boilerplate generation |
| +2nd cloud subscription | Use only for independent or capacity-bound work | duplicate default labor |
| Two boxes | Local labor on both; cloud support/escalation | cloud orchestration plus routine cloud legwork |

**If you only take one thing:** record why a route earned escalation and what evidence would change it.

**Audit the test before trusting it** (from `skills/eval-integrity`):

![Audit the test before trusting it: an eval says PASS. Four scenes show where the audit can stop, ending with the case that earns trust. Could ground truth leak into input or scoring? If yes, the result counts as inflated: fix the leak first. If no, has the check been seen failing on a known-bad case, beside a clean control? If not, the check is decoration, not evidence. If yes, were the raw inputs and outputs eyeballed? If not, the PASS is still a claim: look at the raw data first. Trust the result only after all three.](docs/anim/audit-the-test.gif)

<details><summary>diagram source (mermaid)</summary>

```mermaid
flowchart TD
    E[an eval says PASS] --> Q1{"could ground truth <br/>leak into input or scoring?"}
    Q1 -->|yes| INF["INFLATED - fix the leak first"]
    Q1 -->|no| Q2{"has the CHECK been seen failing? <br/>known-bad case - clean control"}
    Q2 -->|no| DEC["a check nobody watched fail <br/>is decoration, not evidence"]
    Q2 -->|yes| Q3{"eyeballed raw inputs <br/>and outputs?"}
    Q3 -->|yes| T([trust the result])
    Q3 -->|no| NC["still a claim <br/>look at the raw data first"]
    style DEC fill:#3a1a1a,stroke:#e63946,color:#ffffff
    style INF fill:#3a1a1a,stroke:#e63946,color:#ffffff
```

</details>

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
Python 3.12 execution at this revision: 4133 passed, 1 skipped. Python 3.11, 3.13 and 3.14 execution at this revision is unmeasured.
Python 3.11/3.12 skip the unavailable Unicode array typecode w case.
Baseline Python 3.13 skips the unwritten Unicode 15.1.0 census.
Collection on Python 3.14 was not measured on the release host.
