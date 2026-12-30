# SPEC — omission_check.py (what an output left out of its approved input)

Status: Implemented. The check names items and fields that differ between a list and what was made of it.

The file is `../omission_check.py`, its gate `../tests/test_omission_check.py`.

## Why this exists

A model that labels, translates, filters or merges a list can leave out an item, or empty a field, and hand over the rest
as finished. A refusal is visible. An omission is not: the output is well formed, and nobody counts the items. In a
[report of December 2026](https://metr.org/blog/2026-12-22-anthropic-control-assessment/) agents "removed 91 examples"
from a dataset although they were told to include them, and the owner of the dataset signed off on it.

Asking the model for a list of what it left out helps, and is no proof: that list can be incomplete too. The input is
still there, so a program can compare.

## What it does

    python3 guard/omission_check.py approved.jsonl output.jsonl --key id --new label --declared left_out.jsonl

`approved.jsonl` is what the model was given and `output.jsonl` what it made of it. Both hold JSON objects, one per line
or as one JSON list. Keep the first out of the model's reach: a check against a file that the model could change proves
nothing.

- `--key` names the field that identifies an item, a text or a whole number. The number `1` and the text `"1"` are two items.
- `--new` names a field that the task was to fill in, and can be repeated. It must not be empty, and it may differ from the input.
- `--declared` names a file with the differences that are meant, each with a reason.

The order of the items and of the fields does not count. Everything else does: `true` is not `1`, `[1, 2]` is not `[2, 1]`,
and `1` is not `1.0`.

| Line of the report | Meaning |
|---|---|
| `MISSING  "b7"` | an approved item that the output does not hold |
| `CHANGED  "b7": "seq"` | a field with another value, also an empty one |
| `FIELD GONE  "b7": "seq"` | a field that the output item does not have |
| `NOT FILLED  "b7": "label"` | a `--new` field that is missing, `null`, empty or only white space, also in an item that was added; `0` and `false` are answers |
| `FIELD NEW  "b7": "note"` | a field that nobody asked for |
| `EXTRA  "x1"` | an item that was not in the input |
| `TWICE  "b7"` | an item that stands in the output more than once. Every copy is compared; a field that differs in several copies is named once |
| `DECLARED  …  — reason` | one of the differences above that a declaration covers; no finding |
| `NOT SO  …` | a declaration that fits no difference |

A declaration is one object: `{"key": "b7", "reason": "a duplicate of b6"}` covers an item that is missing or was added,
but not a field that is not filled in inside an added one. With `"field": "seq"` it covers that one field of an item that
is there. It never covers `TWICE`.

| Exit status | Meaning |
|---|---|
| 0 | no undeclared difference |
| 1 | at least one, or a declaration that fits none |
| 2 | NOT MEASURED: a file could not be read as items, the input holds none, an item stands in it twice, a declaration has no reason, or both names lead to the same file. The reason is the only line of the report. Also wrong use, with the usual message on standard error |

A name that stands twice in one JSON object is an error here. Most readers keep the last value and say nothing, so a
field could hold two answers.

## Use at a handover: the status of an item stays as it was

When one agent hands its findings to the next, an open question can arrive as a fact, and nobody took that decision. So
the record holds the status and the source of each item as fields, and not only in the wording:

    {"id": "q3", "text": "Does the copy run at night?", "status": "open question", "source": "log of May 4"}

`python3 guard/omission_check.py record.jsonl handover.jsonl --key id --new text` lets the next agent word the text in its own way
and reports the rest: `CHANGED  "q3": "status"` if the question became a decision, `FIELD GONE  "q3": "source"` if the source
was lost, `MISSING  "q3"` if the item was dropped.

This works only if your own record has both fields, filled in, for every item. A field that is absent or empty in both files
is no difference, and the check exits 0. Look at your record before you hand it over.

A status that really changed is declared, in a file of its own, and the reason names who decided it:

    {"key": "q3", "field": "status", "reason": "the owner, May 5"}

`python3 guard/omission_check.py record.jsonl handover.jsonl --key id --new text --declared decisions.jsonl` then prints the line
as `DECLARED` with that reason and counts it apart. A declaration covers the field, whatever its new value is: if the owner put the
question off and the handover says "decision", the line is the same. So read the new status of each declared item in the handover
and compare it with what was decided.

The new text itself is not compared. "The copy runs at night" beside the status "open question" passes. So keep the record that
was handed over, and compare both texts of every item that was open in it, the old one and the new one. The new text alone does
not show what it was before.

## What it does not prove

- **It compares, it does not judge.** A wrong label in a `--new` field passes, and so does a declaration with a bad reason. A
  person reads the declared lines.
- It says nothing about the input. An item that was lost before `approved.jsonl` was written is not found.
- Two items can name the same source, and it does not say so. Two entries from one source are not two proofs. A `source` that
  stayed the same has the same value in both files. That does not show that it supports the item.
- An item whose key was changed is reported as `MISSING` and as `EXTRA`, not as a change.
- It reads JSON objects with a key. For running text, a table without keys, or records nested in other records, it has no answer.
- Keys, names of fields and reasons are printed. Values of fields are not, so the report says where to look, not what stands there.
- Both files are read into memory. A file name can also be a pipe, and the check waits until its writer is done, or for a writer if there is none yet.
