# SPEC — research_properties.py (the property extractor)

Status: Implemented. The extractor reads report properties from text or a file.

Write the file COMPLETELY at `../guard/research_properties.py`.

## Why this exists

The research pipeline emits nondeterministic text (LLM reports). A prose diff is not a stable gate.
Do NOT store a golden baseline. Instead extract **deterministic properties** — functions of
the text whose answers are stable even though the text is not — and monitor THOSE.

This module is the foundation. A teeth-prover, a stage-closure checker and a regression differ all
consume its output. It must be PURE: no network, no clock, no randomness, no writes. Same input bytes
must always give the same output.

See the [extraction exception contract](#extraction-exception-contract).

## Public interface (exact — other modules compile against this)

    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Property:
        name: str        # stable machine key, e.g. "relevance_lines_present"
        ok: bool         # True = the artifact satisfies this property
        value: object    # the measured value (bool, int, or tuple of str) - for reporting
        detail: str      # human-readable; "" when ok is True

    def extract(text: str, *, id_registry: frozenset[str] | None = None, kind: str = "leg") -> dict[str, Property]

`extract` takes the artifact TEXT (not a path) so it is trivially testable and replayable.
It returns a dict keyed by `Property.name`. It must NEVER raise on malformed input — a property that
cannot be evaluated returns `ok=False` with a detail explaining why. Garbage in must give a verdict,
not a traceback.

Also provide:

    def load_id_registry(paths: list[str]) -> frozenset[str]

Reads the given files and returns every distinct 11-char YouTube id found in them. Missing/unreadable
file is skipped silently (it is a registry, not an assertion). Ids are matched as a run of exactly 11
chars from `[A-Za-z0-9_-]` that is bounded by a non-id char on both sides.

    def extract_file(path: str, *, id_registry=None, kind: str = "leg") -> dict[str, Property]

Thin convenience wrapper: read the file (utf-8, errors=replace) and call `extract`. On OSError return
a single-entry dict `{"readable": Property("readable", False, None, str(err))}`.

## The vocabularies (import them, do NOT re-declare)

`check_leg_contract.py` in the parent directory is the EXISTING owner of these sets. Import them so
there is exactly one definition:

    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from check_leg_contract import BUCKETS, ACTIONS, BANNED, PRIOS, PROJECTS, RATINGS
    from check_leg_contract import banned_verbs, declares_none, find_tables, is_blank
    from check_leg_contract import relevance_lines, report_lines, section5_lines

The last two lines import the rules for finding §5, its tables and its NONE line, for the same reason: the
contract checker and this module must judge the same tables. `actionable_rollup.py` uses `find_tables` too, on
the whole text. `banned_verbs` decides for both which rejected synonyms a cell holds, and
`relevance_lines` which lines are a RELEVANCE entry.

If that import fails, raise ImportError at module import time. Do NOT fall back to a local copy — a
silently-duplicated vocabulary is the exact drift bug this whole subsystem exists to prevent.

## The properties to extract

Every one of these is a named key in the returned dict. All must be present in EVERY result, even when
the section they describe is absent (then `ok=False`).

1. `relevance_lines_present` — all six `RELEVANCE: <Project> = <RATING>` lines found, one per entry in
   PROJECTS. value = tuple of the project names actually found, sorted. detail names the missing ones.
   An entry is one line; blanks around its parts are allowed, and the rating is one word. Parts on several lines
   are no entry, so a rating that is missing is not taken from the line below. The contract checker names such a line.

2. `relevance_values_valid` — every rating found is in RATINGS (compare uppercased), and every line that starts
   with `RELEVANCE:` is an entry. value = tuple of the offending "Project=Rating" strings and of the lines that are
   no entry, whole and without the blanks around them. ok=True when none offend. An unfinished line beside a good
   one for the same project is seen here only.

3. `relevance_calibrated` — NOT every rating is the same non-NONE value. Concretely: ok=False when at
   least one rating was found AND the set of distinct ratings has no intersection with {"NONE","LOW"}.
   (Mirrors the existing "everything HIGH is uncalibrated" rule.) value = the sorted distinct ratings.

4. `table_present` — a §5 actionable table was found, OR §5 contains an explicit `NONE —` /
   `NONE -` no-items declaration with a reason, at the start of a line (`declares_none`). A table or
   declaration in another section does not count, and a report with no §5 heading has neither.
   value = True/False.

5. `row_count` — number of data rows parsed from all §5 tables. value = int. **ok is True whenever the
   count could be determined at all**, including zero — this property REPORTS, it does not judge.
   (A count is evidence; only the closure checks turn a count into a verdict.)
   The detail gives the numbers of the rows without an item. That is a violation in the contract checker; no property
   judges it.

6. `actions_in_vocab` — every action cell is one of ACTIONS, as a whole: `GET.` is not (the contract
   checker says the same), and neither is an empty cell. value = tuple of offending raw cells.

7. `no_banned_verbs` — no action cell holds a BANNED key as a whole word, in any case: `GET the latest` does not
   hold TEST (`banned_verbs`, on the raw cell). value = tuple of (row_label, banned_verb).
   Kept SEPARATE from `actions_in_vocab` deliberately: a banned verb is a known-synonym error with a
   prescribed fix, an unknown action is something else. The teeth-prover needs to fire them apart.

8. `buckets_in_vocab` — every non-empty bucket cell is in BUCKETS. value = tuple of offending cells.

9. `priorities_in_vocab` — each row in a table with a priority column needs a value that normalises to a member of PRIOS.
   Ignore case, surrounding spaces, and surrounding asterisks and backticks. An empty cell, `P1 now`, `high` or a
   dash fails the check.
   The value is a tuple of offending cells. The detail shows an empty cell as `(empty)`.

10. `video_ids_resolve` — **THE FABRICATION GUARD.** Every 11-char YouTube id appearing anywhere in the
    text must be a member of `id_registry`. value = tuple of the unresolved ids, sorted.
    When `id_registry` is None the property is NOT evaluated: return ok=True, value=None,
    detail="not evaluated (no registry supplied)". Skipping must be visible in the detail string, never
    silent — an unevaluated check that looks identical to a passing check is how a guard goes vacuous.
    Match ids from these contexts only, so ordinary prose cannot false-positive:
      - after `youtu.be/`
      - after `watch?v=`
      - after `youtube.com/embed/`
      - a trailing `_<11 chars>` at the end of a slug-like token (the pipeline's RESULT_/FINAL_ filenames)
    An id is "11 chars from [A-Za-z0-9_-]". Note ids legitimately contain `_` and `-`; do NOT split a
    slug on underscore to find them (that bug truncated `NgAglRc_ccs` to `ccs`).

11. `word_count` — whitespace-split token count of the whole text. value = int, ok always True.
    Reports, does not judge.

12. `has_source_link` — the text contains at least one `youtu.be/` or `youtube.com/watch` URL.
    **Judged only when `kind == "final"`.** For any other kind it returns `ok=True` with a detail
    saying it was not judged, because the contract never asks a leg to echo the source URL back —
    the brief gives it to them. Measured 2026-07-31, judging it everywhere fired on 36.7% of the
    leg corpus: the "always fires" defect, as useless as one that never fires and worse for trust.

## Parsing notes (learned the hard way — follow these)

- Table parsing must tolerate `**bold**`, backticks and stray spaces in cells: strip `*`, backtick and
  whitespace from every cell before comparing.
- Split the text with `report_lines` (LF, CRLF, CR), never `str.splitlines()`, which also breaks on characters
  that can sit inside a cell. It takes byte order marks off the start of each line. Properties 4 to 9 read only the lines `section5_lines` returns; the others read
  the whole text.
- Locate the tables with `find_tables`, never with a second copy of its test. It takes a header row (a line
  starting with `|`) in which one cell STARTS with "item" and a different one with "action" or
  "suggested"; "Line item" does not count. `**Item**` counts, and `**Item cache**` only above a
  separator outside a qualifying table, because it can also be an item. Data rows start below the
  header and its `|:---|` separator. Stop at the first line that neither starts with `|` nor is a separator: a
  separator (only `|`, `:`, `-`, spaces and tabs, with a `|` and a `-`) may lack the leading `|`, and is never data.
- Only a row whose cells are all empty, or consist of dashes, `:` and spaces, is not data. A row without an
  item but with anything else in it is judged like any other. So is a row directly below a header that has no
  separator.
- Use every table in §5 that qualifies, each with its own columns. Lines of `|` without a blank line between them
  are one table in Markdown. So a separator inside a qualifying table only divides its rows, unless the line above it
  is a header with the action in another column, or it has two hyphens in a row somewhere and the line above it is a
  header with both columns, or not a row. A row is a line with a priority in PRIOS, or with an action cell that is
  empty or holds a word of ACTIONS or BANNED. A header with both columns that is not a row starts its own table above
  two hyphens in a row. Three lines cannot be told from a broken row or the head of another table: above two hyphens
  in a row, a line that is neither, or that is both with the action in different columns; above single hyphens, a
  header with the action in another column. `find_tables` returns such a line and the lines below it as `(None, rows)`.
  They are not judged by the columns above and not counted. The contract checker reports that line, and here its
  action cell makes `actions_in_vocab` fail, whatever it holds.
- A table without an item or an action column is not read. The docstring of `find_tables` says which headers end
  it, and which need no separator. A section is read the same alone and inside its report.
- Never assume a column exists; a missing optional column means that property has nothing to judge for
  that row, not a violation.

## Hard rules

- Pure. No I/O except in `load_id_registry` and `extract_file`.
- No property may raise. Wrap each property's own computation so one bad property cannot take out the
  other eleven; on an internal error return ok=False with the exception text in detail.
- Deterministic ordering: every tuple value is sorted before being returned, so two runs over the same
  input produce byte-identical output.

## Verification

The gate is `../guard/tests/test_properties.py`, which you must NOT edit.
Run it with:

    cd .. && python3 -m pytest guard/tests/test_properties.py -q

It must be fully green. Do not finish on red.

## Extraction exception contract

Extraction exceptions carry provenance in trailing defaulted `Property.error: str | None = None`,
while preserving non-raising extraction, diagnostic `detail` and four-argument construction.
The teeth prover checks every baseline/mutant property's error metadata before semantic verdicts;
any extraction error is UNMEASURED, including errors in non-target properties. `coverage()`
returns a sorted tuple for measured paths (including the empty tuple), and `None` for raised
or recorded extraction errors. The CLI checks that sentinel before iteration, prints
`coverage UNMEASURED` and exits 2. Proof and coverage are independent: successful coverage
may still be reported when proof failed; any unmeasured proof or coverage takes exit-2 precedence.
