#!/usr/bin/env python3
"""check_leg_contract.py <result-file> [...] — validate a research leg against the output contract.

WHY. Contract drift was being caught by the ORCHESTRATOR at reconcile time, one video at a time, by
noticing a field was missing. That is an automation gap (see feedback-automation-does-its-own-job): a human
catch is a detector that should exist. Observed violations that motivated this, all from real runs:
  · invented action verbs — `TRY` (two different cloud legs, independently), `MONITOR`
  · §3 relevance ratings omitted ENTIRELY (one leg wrote prose subsections with no HIGH/MED/LOW)
  · `ADOPT` used for things the leg never ran — 6 videos running, one leg
  · project relevance over-rated (everything HIGH) — uncalibrated, not thorough

Exit codes:  0 = clean · 1 = violations found · 2 = file unreadable
Run standalone, or let templates/dispatch-wrapper.sh.template call it after the legs return.
"""
import re, sys, os

# ⚠ SIX buckets — must stay in lockstep with PROJECTS below and with §3b in ACTIONABLE_ADDENDUM.md.
# "Memory" was missing here while §3b asked legs to RATE Memory, so legs that used it as a bucket were
# flagged for being consistent. When a vocabulary lives in two places it drifts; this is the second time
# (see the TRY/MONITOR case). (fix 2026-07-30, caught by the watchdog.)
BUCKETS = {"Flagship-App", "Local-Models", "Fleet-Ops", "Tooling-Infra", "Research-Pipeline", "Memory"}
ACTIONS = {"GET", "ADOPT", "ADAPT", "VET", "EXPLORE", "WATCH", "REJECT"}
BANNED = {"TRY": "VET or EXPLORE", "MONITOR": "WATCH", "CONSIDER": "EXPLORE",
          "INVESTIGATE": "VET", "TBD": "pick one of the seven", "TEST": "VET"}
PRIOS = {"P0", "P1", "P2"}
PROJECTS = ["Local-Models", "Flagship-App", "Fleet-Ops", "Tooling-Infra", "Research-Pipeline", "Memory"]
RATINGS = {"HIGH", "MED", "LOW", "NONE"}

# The line ends Markdown knows. str.splitlines() also breaks on U+2028, U+0085, form feed and others, which
# are ordinary characters inside a table cell: it cut such a row in two and hid every row below it.
LINE_END = re.compile(r"\r\n|\r|\n")
HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*))?$")
SECTION_NUMBER = re.compile(r"[\W_]*(?:§|section\b)\s*(\d+)", re.I)   # "§5 — …", "**§4: …**", "Section 4 …"
SECTION_TITLE = re.compile(r"(?<![^\W_])actionable\s+items(?![^\W_])", re.I)      # whole words, "_" is emphasis
# "No …", "Not yet …", "Non-…", "aren't …" or a glued "Nonactionable" in front of the title: not the section.
# "No. 5" is a number, not a negation, and "un" negates only as a prefix of "actionable": "the UN …" is a name.
# Searched in the text before the title, so \Z is where the title starts.
NEGATION = re.compile(r"(?<![^\W_])(?:(?:no(?!\.\s*\d)|not|non)(?:actionable|(?![^\W_]))|"
                      r"un[-\xad\u2010-\u2013*_`]*(?:actionable|\Z)|"
                      r"(?:none|nothing|neither|never|nor|without|zero|cannot)(?![^\W_]))|n['’]t(?![^\W_])", re.I)
# List and quote marks, then emphasis, then the declaration. The reason has to hold a letter or a digit.
NONE_LINE = re.compile(r"[ \t]*(?:(?:>|(?:[-*+]|\d{1,9}[.)])(?=[ \t]))[ \t]*)*[*_`]*NONE [—-].*[^\W_]")


def section5_lines(lines):
    """The lines of §5, headings included; [] when no heading marks it.

    ACTIONABLE_ADDENDUM.md asks for `## §5 — ACTIONABLE ITEMS`; RESULT.md.template writes `## ACTIONABLE
    ITEMS`. So a heading numbered §5 marks the section, and only a report with no such heading falls back to
    the title. A heading without a number belongs to the numbered section around it: "Actionable items"
    under §4 is part of §4. Only `#` headings count, and a `#` line inside a code fence is read as one.
    A title with a negation (the words in NEGATION) anywhere before it does not mark the section: "No further
    actionable items", "Neither of the actionable items".
    Known limit: a combined heading such as `## §3b / §5 — …` is read as §3, so its table is not found.
    Known limit: a subheading with another number, such as `### Section 6` inside §5, leaves §5. A table there
    is not read, and is reported as missing only when §5 has no table of its own.
    Known limit: a title that rejects its items without a negation word, such as "Rejected actionable items",
    still marks the section.
    """
    def is_five(digits):                     # in any decimal digits; int() of a long run raises, so one at a time
        return int(digits[-1]) == 5 and all(int(d) == 0 for d in digits[:-1])

    kinds, enclosing, kind = [], [], None      # enclosing: (level, kind) of the open headings, outermost first
    for line in lines:
        h = HEADING.match(line)
        if h:
            level, title = len(h.group(1)), h.group(2) or ""
            while enclosing and enclosing[-1][0] >= level:
                enclosing.pop()
            kind = enclosing[-1][1] if enclosing else None
            number = SECTION_NUMBER.match(title)
            if number:
                kind = "numbered" if is_five(number.group(1)) else "other"
            elif kind is None:
                named = SECTION_TITLE.search(title)
                if named and not NEGATION.search(title[:named.start()]):
                    kind = "titled"
            enclosing.append((level, kind))
        kinds.append(kind)
    wanted = "numbered" if "numbered" in kinds else "titled"
    return [line for line, k in zip(lines, kinds) if k == wanted]


def find_tables(lines):
    """Every table with an item and an action column, as [(columns, rows), ...] in order.

    A header cell counts when it STARTS with the column's name, after its emphasis and brackets. `columns` maps
    item, what, bucket, action, priority, why and time to an index, or None for a column the table lacks. `rows`
    holds the raw cells of each data row. A row with something in any cell is data, also without an item; only
    a row whose cells are all empty or dashes is not. Known limit: an escaped pipe (`\\|`) still ends a cell.
    A line with a separator below it is a header. It ends the table above it and starts its own, also without a
    blank line between them; the rows of a table without an item or an action column are left alone.
    A separator is a line of `|`, `:`, `-` and spaces. Below a table's header it needs two hyphens in a row
    somewhere, because a row of single dashes can stand inside a table.
    A separator only divides the rows of a table when the line above it is a row: its priority is P0, P1 or P2,
    or its action cell is empty or holds one of ACTIONS, or one of BANNED in capitals ("Test" can be a column's
    name). Known limit: a row with neither, such as `| x | SKIP |`, is read there as the header of another
    table, and it and the rows below it are not judged.
    The first line of a block of `|` lines is a header without a separator too, when it has both columns. If
    the block ends there, the next line is skipped, whatever it is, and the rows may follow below it.
    Known limit: a table in a code fence is read like any other.
    """
    def piped(i):
        return 0 <= i < len(lines) and lines[i].lstrip().startswith("|")

    def split(line):
        line = line.strip()
        if line.startswith("|"):         # one pipe at each end is the table's edge; a second is an empty cell
            line = line[1:]
        if line.endswith("|"):
            line = line[:-1]
        return line.split("|")

    def header(cells):                   # the columns, or None for a line without an item and an action column
        hdr = [re.sub(r"[*`_\[\]]", "", c).strip().lower() for c in cells]

        def col(*names):
            for n in names:
                for k, c in enumerate(hdr):
                    if c.startswith(n):
                        return k
            return None
        columns = {"item": col("item"), "what": col("what"), "bucket": col("bucket"),
                   "action": col("action", "suggested"), "priority": col("prior"), "why": col("why"),
                   "time": col("mm:ss", "ts", "time")}
        return None if columns["item"] is None or columns["action"] is None else columns

    def separator(i, hyphens):
        line = "".join(lines[i:i + 1])
        return "|" in line and hyphens in line and set(line) <= set("|:- \t")

    def is_row(cells):                   # by the columns of the table above
        if not table or not table[0] or table[0]["action"] >= len(cells):
            return False
        words, prio = re.findall(r"[^\W\d_]+", cells[table[0]["action"]]), table[0]["priority"]
        if prio is not None and prio < len(cells) and clean_cell(cells[prio]).upper() in PRIOS:
            return True
        return not words or any(w in BANNED or w.upper() in ACTIONS for w in words)

    tables, table, i = [], None, 0       # table: (columns, rows) of the one being read; columns None: not ours
    while i < len(lines):
        if not piped(i):
            table, i = None, i + 1
            continue
        cells, top = split(lines[i]), not piped(i - 1)
        columns = header(cells)
        ruled = separator(i + 1, "-" if top or table is None else "--") and (columns is not None or not is_row(cells))
        if ruled or (top and columns):
            table = (columns, [])
            if columns:
                tables.append(table)
            i += 1 if piped(i + 1) and not ruled else 2
            continue
        if table and table[0] and not all(is_blank(c) for c in cells):
            table[1].append(cells)
        i += 1
    return tables


def clean_cell(cell):
    return cell.strip().strip("*` ")


def is_blank(cell):
    """Nothing in the cell, or only dashes, which mean nothing."""
    return set(clean_cell(cell)) <= set(":- \u2013\u2014")


def declares_none(lines):
    """True when a line declares `NONE — <why>`, which can replace the table.

    The line must begin with it, after list or `>` marks and emphasis, and give a reason on the same line.
    Known limits, each a visible failure: `**NONE** — why`, `None — why`, `NONE: why`, `NONE – why` (en dash)
    and `Result: NONE — why` are not declarations. Not caught: whether the reason is true or only the copied
    `<why>`, and a declaration quoted in a code fence or an HTML comment.
    """
    return any(NONE_LINE.match(line) for line in lines)


def check(path):
    try:
        t = open(path, encoding="utf-8", errors="replace").read()
    except OSError as e:
        return None, [f"unreadable: {e}"]
    v = []

    # --- §3b RELEVANCE lines -------------------------------------------------------------------------
    found = {}
    for m in re.finditer(r"^\s*RELEVANCE:\s*([A-Za-z-]+)\s*=\s*([A-Za-z]+)", t, re.M):
        proj, rat = m.group(1), m.group(2).upper()
        found[proj] = rat
        if rat not in RATINGS:
            v.append(f"RELEVANCE {proj}: '{rat}' is not one of HIGH/MED/LOW/NONE")
    missing = [p for p in PROJECTS if p not in found]
    if len(found) == 0:
        v.append("NO `RELEVANCE:` verdict lines at all — §3b omitted entirely")
    elif missing:
        v.append(f"RELEVANCE lines missing for: {', '.join(missing)}")
    if found and not (set(found.values()) & {"NONE", "LOW"}):
        v.append(f"every project rated {'/'.join(sorted(set(found.values())))} — uncalibrated "
                 f"(most videos are NONE/LOW for most projects)")

    # --- §5 tables -----------------------------------------------------------------------------------
    lines = section5_lines(LINE_END.split(t))
    tables = find_tables(lines)
    rows = [(columns, cells) for columns, table_rows in tables for cells in table_rows]
    for number, (columns, cells) in enumerate(rows, 1):
        c = [clean_cell(x) for x in cells]

        def g(name):
            k = columns[name]
            return c[k] if k is not None and k < len(c) else ""
        lbl = g("item")[:38]
        if is_blank(lbl):
            lbl = f"{number} of §5"
            v.append(f"row '{lbl}': no item")
        a = g("action").upper().strip()
        a_clean = re.sub(r"[^A-Z/]", "", a)
        # The whole cell counts, without its emphasis: "GET." is not one of the words.
        if a.replace("*", "").replace("`", "").strip() not in ACTIONS:
            hit = next((b for b in BANNED if b in a_clean), None)
            if hit:
                v.append(f"row '{lbl}': INVENTED VERB '{hit}' — use {BANNED[hit]}")
            elif a_clean:
                v.append(f"row '{lbl}': action '{a}' not in the closed vocabulary")
            else:
                v.append(f"row '{lbl}': no action")
        if columns["bucket"] is not None:
            b = g("bucket").strip()
            if b and b not in BUCKETS:
                v.append(f"row '{lbl}': bucket '{b}' is not one of the six exact strings")
            elif not b:
                v.append(f"row '{lbl}': no bucket")
        if columns["priority"] is not None:
            p = re.sub(r"[^P012]", "", g("priority").upper())
            if g("priority") and p not in PRIOS:
                v.append(f"row '{lbl}': priority '{g('priority')}' is not P0/P1/P2")
    if not lines:
        v.append("NO §5 heading found — expected `## §5 — ACTIONABLE ITEMS` or `## ACTIONABLE ITEMS`")
    elif not tables and not declares_none(lines):
        v.append("NO §5 actionable table found (and no explicit 'NONE — <why>')")
    return len(rows), v


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    bad = 0
    for p in sys.argv[1:]:
        rows, v = check(p)
        name = os.path.basename(p)
        if v:
            bad = 1
            print(f"⚠ {name}  ({rows if rows is not None else '?'} §5 rows) — {len(v)} violation(s)")
            for x in v:
                print(f"    · {x}")
        else:
            print(f"✓ {name}  ({rows} §5 rows) — contract clean")
    sys.exit(bad)


if __name__ == "__main__":
    main()
