# 40 — Stand up the operating protocols

This repository exports three complementary patterns: a driver lock for concurrent writers, a human-gated curation loop, and a verified system map. Start with local files and a manual human gate. Do not turn any pattern into a cron job, service, or shell hook without a reviewed plan and diff.

## Step 1 — establish a driver lock

Before an agent edits a shared file, it reads a repository-root `.driver_lock`. With no lock, it creates one, in a way that fails if another agent created it first, identifying the agent, UTC session start, task, claimed files, scope, and notes. Use `whole_file` when isolation is uncertain; use `regions` only after the strict isolation test. Before each write, check for a halt sentinel, re-read the lock, and re-hash claimed regions when applicable. Release or hand off the lock when the editing session ends, unless a write is still open (below).

The lock covers the files it claims. It does not cover a limit that several writers share, such as a budget or a maximum number of entries: two agents that each check first and then write can both use up the last of it. Hold one lock across the check and the write there too. In one simulated company database, budget caps shared by parallel writers still needed database locks, even with a commit gate in front of the database (arXiv 2612.01881).

If a write times out, it may have taken effect, or may still arrive. Read the state back where the receiver offers a way to. If the write took effect, do not repeat it. Otherwise repeat it only in one of two cases: it is confirmed that the first attempt failed and can no longer take effect, or the receiver recognises the repeat by the same operation ID and applies the write only once. In every other case report the write as open. While it is open, make no other write that touches or depends on the same state, and keep the lock, even when the session ends. If a write goes to a receiver whose answer can be lost, note it in the lock before you send it: the target, and the operation ID if there is one. Remove the note when the write is settled. If the holder does not come back, a person confirms that its session has ended and names another agent, which puts its own name in the lock and settles the noted writes before any other work.

**ADOPTER COMMAND:**

```bash
test ! -e .driver_lock && test ! -e .driver_halt && printf 'lock-path-clear\n'
```

**VERIFY — expected output:**

```text
lock-path-clear
```

If either file exists, stop and inspect it; do not overwrite a live or stale claim without the designated project authority's approval.

## Step 2 — create a curation proposal lane

Use a local, version-controlled rule directory for the active rule base and a separate proposal area. The scratch directories below are a planning scaffold; after the human selects the active rule directory, put approved rule changes under that directory's version control. A watcher may write a visible trigger, but it must never apply a change. An audit agent proposes exact edits with dedup evidence; a human approves, revises, or rejects; an applier performs only one exact-match replacement; an independent reviewer compares intent with the resulting diff; then commit the accepted change and rebaseline the watcher.

**ADOPTER COMMAND:**

```bash
mkdir -p adopt-scratch/curation/{triggers,proposals,rejects}
find adopt-scratch/curation -maxdepth 1 -type d -print | sort
```

**VERIFY — expected output:** the three named subdirectories. This is a local scaffold only; it installs no watcher and performs no edits to the active rule base.

## Step 3 — start a verified system map

Document only command output actually observed on the adopter's host. Each useful map claim gets a probe that could refute it and a dated verification stamp. Mark an unprobeable decision `UNVERIFIABLE-BY-PROBE`; do not label it verified. When infrastructure changes, update the claim and its probe in the same reviewed change.

**ADOPTER COMMAND:**

```bash
mkdir -p adopt-scratch/system-map
printf '# Host observations\n\nUNVERIFIABLE-BY-PROBE: no claims entered yet.\n' > adopt-scratch/system-map/00-host.md
test -s adopt-scratch/system-map/00-host.md && printf 'map-seed-present\n'
```

**VERIFY — expected output:**

```text
map-seed-present
```

## Step 4 — human gate automation

Before proposing a scheduler, service definition, or shell hook, show the human: the inventory, exact files to create or change, command line, rollback path, and diff. Only after explicit approval may an agent apply that specific change; re-run the relevant probe afterward.

**VERIFY — expected outcome:** `MANUAL: approval and the post-change probe must be recorded by the adopter; there is no safe generic command that can prove human approval.`
