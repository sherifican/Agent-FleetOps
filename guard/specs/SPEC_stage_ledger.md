# SPEC — stage_ledger.py (counts close, or it did not happen)

Status: Implemented. The ledger checks record shape and whether stage counts close.

Write the file COMPLETELY at `../guard/stage_ledger.py`.

## Why this exists

A queue processed **13 of 25** items, printed `DONE`, and reported `rc=0` for every item. A child had
eaten the loop's stdin. Nothing was wrong with any individual item; the only thing that betrayed it was
the COUNT. Separately, a 3-leg dispatch quietly became a 2-leg dispatch for 15 days.

The invariant that would have caught both:

> **items_in == items_out + dropped_with_reason**, per stage. A stage that cannot explain a missing
> item fails. And a stage that never ran at all is ABSENT — which must be loud, never silent.

## Public interface

    @dataclass(frozen=True)
    class StageRecord:
        stage: str
        items_in: int
        items_out: int
        dropped: dict          # reason -> count; reasons are free-form strings
        run_id: str

        @property
        def accounted(self) -> int      # items_out + sum(dropped.values())
        @property
        def closes(self) -> bool        # items_in == accounted

    class Ledger:
        def __init__(self, path: str, run_id: str, declared_stages: list[str]): ...
        def record(self, stage, items_in, items_out, dropped=None) -> StageRecord
        def records(self) -> list[StageRecord]        # this run only, readable ones, in write order
        def read(self) -> tuple                       # (records, errors, unread_stages)
        def check(self) -> tuple                      # (violations, unmeasured)

    def check_file(path: str, run_id: str, declared_stages: list[str]) -> tuple
    def main(argv=None) -> int

`declared_stages` is the pipeline's stage list, declared UP FRONT. It is what makes absence detectable:
without it, a stage that never ran is simply not in the file, and a missing row looks exactly like a
clean run.

`records()` is the first item of `read()`. A caller that uses the records without calling `check()` should
call `read()` and look at `errors`, because `records()` alone does not say that a line was left out. Both treat
a ledger that does not exist yet as one without records; any other failure to open or read it raises.

## Storage

Append-only JSONL at `path`, one object per record: stage, items_in, items_out, dropped, run_id, seq.
Append-only is deliberate — a ledger you can rewrite is a ledger that can launder a bad run.

`record()` appends immediately (flush + `os.fsync` not required, but the file must be readable by
another process right after the call returns). It is the only thing that creates the file: constructing a
`Ledger`, reading and checking never create or change one. Never rewrite or truncate an existing file. Opening an
existing ledger for a new `run_id` appends to it; records from other run_ids are ignored by
`records()` and `check()` but must be preserved on disk.

`seq` is a per-run monotonic counter starting at 0, assigned in `record()` — do NOT use a clock
(determinism, and the module must be testable without freezing time).

## check() — what it returns

Returns `(violations, unmeasured)`, both lists of strings.

**violations** — one per failure:

1. *Closure*: `items_in != items_out + sum(dropped)`. Message must name the stage, both totals, and the
   unexplained count, e.g.
   `dispatch: 25 in, 13 out + 0 dropped = 13 accounted — 12 items unexplained`
   Every record of the run whose counts do not close is reported once: of a declared stage or not, and also when
   its stage has another record. That a stage is not declared is not by itself a finding.
   It is computed for any numbers, a float included, but not when a count is a boolean, is not a number, or
   is too large to add to a float; violation 3 then reports that count. When the two totals can be compared
   but their difference cannot be computed, the failure says so in place of the number.

2. *Chain*: for consecutive DECLARED stages both of which recorded, `stage[n].items_out !=
   stage[n+1].items_in`. Message names both stages and both numbers. This is what catches an item
   vanishing BETWEEN stages, which per-stage closure alone cannot see. Compared only when both sides are
   numbers and not booleans.

3. *Negative or non-integer counts* — a count that is not a non-negative int is a violation, not a crash.
   JSON `true` and `false` are not counts, and neither is `5.0` or `"5"`.

4. *Duplicate record* for the same (run_id, stage) — the second write is a violation naming both sets of
   numbers. Silently keeping the last one would let a re-run overwrite a bad result.

5. *Unreadable line* — named by its 1-based line number, and processing continues with the next line. A line
   is unreadable when it is not UTF-8 JSON, is not a JSON object, lacks `stage`, `items_in`, `items_out`,
   `dropped` or `run_id`, has a `stage` or `run_id` that is not a string or a `dropped` that is not an
   object, or repeats a key inside one object at any depth. A repeated key is named, because JSON parsers keep
   only its last value: `"items_out": 13, "items_out": 25` would hide a loss. A line that parses to an object
   whose `run_id` is a string naming another run is ignored, whatever else is wrong with its fields; a repeated
   `run_id` names another run only when every one of its values does. A line that does not parse, or has no
   usable `run_id`, could belong to this run, so it is reported, even if its text seems to name another run.
   Lines end at `\n`, `\r\n` or `\r`; a line that Python's `str.strip()` empties is blank and is skipped.
   That is Unicode white space and the four control characters U+001C to U+001F.

6. *Empty run* — every record of the run has the integers 0 in and 0 out, and every dropped count, if there is
   one, is the integer 0: `EMPTY RUN: ...`, because a closure over nothing proves nothing. In any other run a
   stage at 0 in and 0 out with an empty drop map is named on its own. When every record is 0 in and 0 out but
   some dropped count is not the integer 0, each stage whose closure held is named on its own, so such a run is
   never clean.

Every value taken from the ledger is shown as bounded ASCII text in Python's `repr` form, so its type is
visible: `'5'` is a string, `5` a count. Stage and run names use the same form without the quotes. A value that
cannot be formatted (nested too deeply, or an integer over the digit limit) is shown by its type. `main` also
escapes any character that stdout cannot encode, and prints no line that a CI log reads as a command: `##[` and
`##vso[` are shown with `\x5b` for the bracket, and a `::` at the start of a line with `\x3a` for the first colon.
No value may stop a finding from being printed.

**unmeasured** — one per declared stage with NO record in this run:
`UNMEASURED: <stage> — declared but never recorded`, or, when the only lines naming the stage could not be
read, `UNMEASURED: <stage> — declared, but its record could not be read`. When the ledger itself cannot be opened or
read (no such file, a directory, no permission), the only unmeasured entry is
`UNMEASURED: the ledger cannot be read - <reason>`, whether or not any stage was declared. When reading fails after
some lines, the violations found in those lines are reported too; the run is then not called empty and no stage is
called never recorded, because the rest is not known.

An unmeasured stage is NOT a violation and NOT a pass. It is its own category with its own exit code,
because "it failed" and "no inspection ran" need different responses.

## Exit codes (main)

    0 = every declared stage recorded and every count closes
    1 = at least one violation
    2 = at least one unmeasured stage, or a ledger that cannot be read

If both are present, print both and **exit 2** — not knowing whether a stage ran is the more serious
condition, because it can hide any number of violations.

An unreadable line (a schema violation included) follows the same rule and has no code of its own. It is a
violation, so it exits 1 when every declared stage still has a readable record. When it was the only record
of a declared stage, that stage is also unmeasured, so it exits 2. It never exits 0.

A clean run must still print the per-stage numbers, so a green result is evidence rather than silence. They are
the numbers that were checked: the ledger is read once, so a file that changes meanwhile cannot make them differ.

    usage: stage_ledger.py <ledger.jsonl> --run-id ID --stages a,b,c

## Hard rules

- Never raise on a malformed ledger line: an unreadable line becomes a violation naming the line
  number, and processing continues. A guard that dies on bad input stops guarding at the first problem.
- Pure except for the append in `record()`, one read of the ledger per check, and what `main` prints.
- Deterministic: no clock, no randomness, sorted output where order is not semantically meaningful.

## Verification

Gate: `../guard/tests/test_stage_ledger.py` — do NOT edit it. Unreadable records are covered by
`../guard/tests/test_stage_ledger_unreadable.py`.

    cd .. && python3 -m pytest guard/tests/test_stage_ledger.py guard/tests/test_stage_ledger_unreadable.py -q

Must be fully green. Do not finish on red.
