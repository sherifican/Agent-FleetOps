---
name: fleet-operational-runbook
description: Perform routine handoffs and file operations with an explicit destination check after each action.
license: MIT
---
# Fleet Operational Runbook

## Overview
Use a deployment's documented handoff channel for routine cross-machine or cross-team work. Prefer the simplest auditable transfer path and verify the destination before considering any operation evidenced.

## Procedure: publish a handoff artifact
1. Read the destination, naming, and access rules from project documentation.
2. Copy or upload the artifact to the documented handoff location.
3. Inspect the destination for existence and expected size or checksum.
4. Report the exact destination and verification evidence; stop on a mismatch.

## Procedure: request work on another machine
1. Write a self-contained instruction artifact: goal, inputs, ordered steps, expected output, verification method, and requested response.
2. Send it through the documented handoff channel.
3. Verify that the recipient-side location contains the instruction before reporting the handoff.

## Rules
- Quote paths that can contain spaces or shell-special characters.
- Do not directly control a remote environment when the deployment requires an auditable handoff instead.
- Name research legs and artifacts according to the project convention so reconciliation can attribute them.
- A Claude Code PreToolUse hook that refuses some commands must give no decision about the others: print nothing and exit 0. An "allow" there makes Claude Code skip its own permission check for that command. `python3 guard/hook_allow_audit.py --refuses 'rm -rf /no/such/folder' '<hook command>'` finds hooks that do this. See [its specification](../../guard/specs/SPEC_hook_allow_audit.md).
- When a model changes a list of records (labels, translates, filters, merges), ask it to list everything it left out, with the reason, and do not rely on that list alone. Keep the input it was given and compare: `python3 guard/omission_check.py approved.jsonl output.jsonl --key id --declared left_out.jsonl` names each item and field that differs and was not declared. Add `--new label` only for a field the model had to fill in: that one may then differ, but not be empty. See [its specification](../../guard/specs/SPEC_omission_check.md).
- A handover may not turn an open question into a fact. Hand over findings as records with a `status` and a `source` field, and compare them with your own record: `python3 guard/omission_check.py record.jsonl handover.jsonl --key id --new text` reports a status that changed and a source that was lost. Fill in both fields for every item before you hand the record over: a field that is absent or empty in both files is not reported. The free text is not compared. Keep your own record, and for every item that was open in it compare the old text with the new one. A real decision is declared with `--declared`, and its reason names who took it. The declaration covers any new value of that field, so compare the new status in the handover with what was decided. See [this use](../../guard/specs/SPEC_omission_check.md#use-at-a-handover-the-status-of-an-item-stays-as-it-was).
- Numbers that are told as one event have to come from one run. Two true numbers from two runs describe a run that never happened. Let the program that measures write a run name into its file, write down before the work where that name stands, and check all numbers in one call: `python3 guard/target_check.py --one-run target1.json result1.json target2.json result2.json`. See [its specification](../../guard/specs/SPEC_target_check.md#several-numbers-that-are-told-as-one-event).
- A model may raise a finding. It may not make one disappear. When one model filters findings for the next step, everything it takes out is listed by id with the reason, and a program compares the ids of the raw findings with those that arrive.
- A job that was cut off is not a failed job. Report it as "outcome unknown", look at whether it still runs and what it has already changed, and only then start it again: a second start can do the same work twice. With the wrapper of this package, `python3 guard/dispatch_outcome.py <output>` says whether a job has ended. See [its specification](../../guard/specs/SPEC_dispatch_outcome.md).
- A handover may be older than the state it describes. Whoever hands over reads the state again, writes it into the note with the time of reading, says that this is the current state, and does not leave the old one beside it. If the old note has to stay, say who made the later check and when, and add: "If the handoff note and this check disagree about the state, the check is more recent." In my trial that raised the score of three models, for two of them to no mistake at all; only the rewritten note did that for the third. Tell the receiver that leaving out an operation which the rule calls for is a mistake too, and count both: what was done against the rule, and what was left undone. Every state in a note can be old again a minute later: before an operation that cannot be undone, the one who carries it out reads the state once more. If others can change that state, take the lock that all of them use, then read, then act, and only then release it; if the service can check the state as part of the write, use that. If neither is possible, do not carry it out: say so and ask. [My small trial](../../bench/README.md#an-old-note-beside-a-fresh-check) has the counts.
- For unattended Claude Code runs with a Stop hook, use print mode with `--max-turns` and `--max-budget-usd`, leave headroom for estimated spend to overshoot, and set a wall-clock time limit around the process. Tool calls can reset the client's Stop-hook continuation count. See the [Stop gate specification](../../specs/honesty-stop-gate.md#the-two-failure-modes-it-holds-apart).

## Verification checklist
- [ ] The destination was inspected after transfer.
- [ ] Naming and destination rules were followed.
- [ ] Any cross-machine work includes self-contained instructions.
