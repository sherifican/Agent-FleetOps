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
With several files a violation in one of them keeps 1 when another cannot be read: the violation is certain. The
output names every file that was not checked.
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


def report_lines(text):
    """The lines of a report. Byte order marks at the start of a line, one or several, are no part of it: left on, the
    line was no entry, no heading and no table row, and nothing said so. A mark after its first character stays."""
    return [line.lstrip("\ufeff") for line in LINE_END.split(text)]


def relevance_lines(text):
    """The RELEVANCE lines as (entries, unread): [(project, rating), ...], and the lines that are no entry.

    An entry is one line, `RELEVANCE: <Project> = <RATING>`; blanks around its parts are allowed, and the rating is one
    word. Parts on several lines are no entry. Which projects and ratings are valid is for the caller to say.
    Plain splits, because a pattern with several `\\s*` takes quadratic time on blanks.
    """
    entries, unread = [], []
    for line in report_lines(text):
        key, found, entry = line.strip().partition("RELEVANCE:")
        project, _, rating = entry.partition("=")
        if found and not key:
            if project.strip() and len(rating.split()) == 1:
                entries.append((project.strip(), rating.strip()))
            else:
                unread.append(line.strip())
    return entries, unread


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

    A header cell counts when it STARTS with the column's name. In emphasis or brackets, a longer cell
    counts only above a separator outside such a table: `**Item cache**` can also be an item. `columns` maps
    item, what, bucket, action, priority, why and time to an index, or None for a column the table lacks. `rows`
    holds the raw cells of each data row. A row with something in any cell is data, also without an item; only
    a row whose cells are all empty or dashes is not. Known limit: an escaped pipe (`\\|`) still ends a cell.

    Lines of `|` without a blank line between them are one table in Markdown. A separator is a line of `|`, `:`,
    `-`, spaces and tabs; it is never data. Inside a table with both columns it only divides the rows, unless the line
    above it is a header with the action in another column, or it has two hyphens in a row somewhere and the line
    above it is a header with both columns, or not a row. A row has P0, P1 or P2 as its priority, or an action cell
    that is empty or holds one of ACTIONS, or one of BANNED in capitals ("Test" can be a name).
    - A header that is not a row starts its own table; so does, as a known limit, a broken row with both
      names, such as `| Item cache | SKIP | Action trace |`. A header that is a row too is read as a row.
    - Neither of the two, or both with the action in different columns, or a header with the action in another
      column above single dashes: that cannot be told. The line and those below it are returned as (None, rows),
      right after the table above, for the caller to report.
    Below such a line, and in a table without an item or an action column, only a header with both columns above a
    separator starts a table. Single dashes will do when its cells are just Item and Action, or for the first table.
    Outside any table, a header needs no separator on the first line of a block of `|` lines, or for the first
    table. If the block ends there, the next line is skipped, and the rows may follow; above a heading it is no table.
    Blank lines between a header, or its separator, and the first row do not end the table, unless the line below them is
    a header or, above a separator, does not look like a row. There a line with both names is a row if its action cell
    holds one of the words and nothing else, or if it has a priority. Known limit: another table there is read as rows if
    its header holds one of ACTIONS in that cell, such as `| Field | GET |`. Known limit: blank lines below the first row
    do end the table; a block of rows after them that has no header is not read, and nothing says so.
    "First" counts from the last heading, so a section is read the same alone and inside its report.
    Known limit: a second header is read as a row of the table above it when single dashes divide it from its
    rows and its action is in the same column, or when its names are in emphasis. In emphasis, an action in another
    column is not judged.
    Known limit: with longer names, single dashes and no blank line above, a later table directly below one that is
    not ours is taken for rows of that one, and nothing says so. It cannot be told from a legend: `| Item | Action to
    take |` above `| - | - |`.
    Known limit: a table in a code fence is read like any other.
    """
    def separator(i, hyphens="-"):
        line = "".join(lines[i:i + 1])
        return "|" in line and hyphens in line and set(line) <= set("|:- \t")

    def piped(i):
        return 0 <= i < len(lines) and (lines[i].lstrip().startswith("|") or separator(i))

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

    def exact(cells, columns):           # no row of a legend or of a table of items has just these words
        names = [re.sub(r"[*`_\[\]]", "", cells[columns[n]]).strip().lower() for n in ("item", "action")]
        return names[0] == "item" and names[1] in ("action", "suggested action")

    def marked(cells, columns):          # in emphasis: "**Item cache**" can be an item
        return any(cells[columns[n]].strip()[:1] in set("*`_[") for n in ("item", "action"))

    def is_row(cells, columns):          # by the columns of the table above
        action, prio = columns["action"], columns["priority"]
        if prio is not None and prio < len(cells) and priority_token(cells[prio]):
            return True
        words = re.findall(r"[^\W\d_]+", cells[action]) if action < len(cells) else ["?"]
        return not words or any(w in BANNED or w.upper() in ACTIONS for w in words)

    def sure_row(cells, columns):        # nothing but one of the words in its action cell, or P0, P1 or P2
        action, prio = "".join(cells[columns["action"]:][:1]), columns["priority"]
        return bool(action_token(action) or clean_cell(action).strip() in BANNED
                    or prio is not None and prio < len(cells) and priority_token(cells[prio]))

    # table: (columns, rows) being read; columns None: not ours. first: none of ours yet below the last heading
    tables, table, first, i = [], None, True, 0
    while i < len(lines):
        if not lines[i].strip() and table and table[0] and not table[1]:
            below = next((k for k in range(i, len(lines)) if lines[k].strip()), i)
            cells, columns = split(lines[below]), header(split(lines[below]))
            ruled = separator(below + 1)
            names = columns and (ruled or not marked(cells, columns) or exact(cells, columns))
            if piped(below) and (sure_row(cells, table[0]) or not names and (not ruled or is_row(cells, table[0]))):
                i = below                  # the first rows of the table above
                continue
        if not piped(i):
            table, first, i = None, first or bool(HEADING.match(lines[i])), i + 1
            continue
        cells, columns, above = split(lines[i]), header(split(lines[i])), table[0] if table else None
        ruled, long = separator(i + 1), separator(i + 1, "--")
        if columns and marked(cells, columns) and not exact(cells, columns) and (above or not ruled):
            columns = None
        row = above and (not long or is_row(cells, above))
        moved = ruled and columns and above and columns["action"] != above["action"]
        if separator(i) or all(is_blank(c) for c in cells):
            pass
        elif row and not moved:
            table[1].append(cells)
        elif above and (row or not columns):
            table = (None, [cells])
            tables.append(table)
        elif columns and (above or ruled and (long or not table or first or exact(cells, columns))
                          or not table and (first or not piped(i - 1))
                          and not HEADING.match("".join(lines[i + 1:i + 2]))):
            table, first = (columns, []), False
            tables.append(table)
            if not piped(i + 1) and "".join(lines[i + 1:i + 2]).strip():
                i += 1
        elif table:                      # an unclear line's block, which is in tables, or a table that is not ours
            table[1].append(cells)
        elif ruled:
            table = (None, [])
        i += 1
    return tables


def clean_cell(cell):
    return cell.strip().strip("*` ")


def action_token(cell):
    token = cell.replace("*", "").replace("`", "").strip().upper()
    return token if token in ACTIONS else ""


def priority_token(cell):
    token = clean_cell(cell).strip().upper()
    return token if token in PRIOS else ""


def banned_verbs(cell):
    """The words of BANNED in the action cell, in any case. As in find_tables, "LATEST" does not hold TEST."""
    words = re.findall(r"[^\W\d_]+", cell.upper())
    return [b for b in BANNED if b in words]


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
    entries, unread = relevance_lines(t)
    found = {}
    for proj, rat in entries:
        rat = rat.upper() if rat.isascii() else rat     # a dotless i must not become the I of HIGH
        if proj in PROJECTS:
            found[proj] = rat
        if rat not in RATINGS:
            v.append(f"RELEVANCE {proj}: '{rat}' is not one of HIGH/MED/LOW/NONE")
    # Named, or an unfinished line would go unseen beside a good one for the same project.
    v += [f"line '{line[:60]}' is no entry — expected `RELEVANCE: <Project> = <RATING>`, alone on one line"
          for line in unread]
    missing = [p for p in PROJECTS if p not in found]
    if not entries and not unread:
        v.append("NO `RELEVANCE:` verdict lines at all — §3b omitted entirely")
    elif missing:
        v.append(f"RELEVANCE lines missing for: {', '.join(missing)}")
    if found and not (set(found.values()) & {"NONE", "LOW"}):
        v.append(f"every project rated {'/'.join(sorted(set(found.values())))} — uncalibrated "
                 f"(most videos are NONE/LOW for most projects)")

    # --- §5 tables -----------------------------------------------------------------------------------
    lines = section5_lines(report_lines(t))
    tables = find_tables(lines)
    rows = [(columns, cells) for columns, table_rows in tables if columns for cells in table_rows]
    for number, (columns, cells) in enumerate(rows, 1):
        def cell(name):
            k = columns[name]
            return cells[k] if k is not None and k < len(cells) else ""

        def g(name):
            return clean_cell(cell(name))
        lbl = g("item")[:38]
        if is_blank(g("item")):
            lbl = f"{number} of §5"
            v.append(f"row '{lbl}': no item")
        a = g("action").upper().strip()
        a_clean = re.sub(r"[^A-Z/]", "", a)
        # The whole cell counts, without its emphasis: "GET." is not one of the words.
        if not action_token(cell("action")):
            hit = next(iter(banned_verbs(a)), None)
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
            p = g("priority")
            if not p.strip():
                v.append(f"row '{lbl}': no priority")
            elif not priority_token(cell("priority")):
                v.append(f"row '{lbl}': priority '{p}' is not P0/P1/P2")
    for columns, table_rows in tables:
        if columns is None:
            v.append(f"line '|{'|'.join(table_rows[0])[:60]}|' directly below the table, above a separator: a broken "
                     f"row, or another table, which needs a blank line above it — {len(table_rows)} line(s) not judged")
    if not lines:
        v.append("NO §5 heading found — expected `## §5 — ACTIONABLE ITEMS` or `## ACTIONABLE ITEMS`")
    elif not tables and not declares_none(lines):
        v.append("NO §5 actionable table found (and no explicit 'NONE — <why>')")
    return len(rows), v


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


def no_command(text):
    """`text` as printed: a CI log reads `##[error]` or `##vso[...]` as a command, wherever it stands."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    bad = 0
    for p in sys.argv[1:]:
        rows, v = check(p)
        name = display_value(os.path.basename(p))
        if rows is None:
            bad = bad or 2
            print(no_command(f"? {name}  — NOT CHECKED, {v[0]}"))
        elif v:
            bad = 1
            print(f"⚠ {name}  ({rows} §5 rows) — {len(v)} violation(s)")
            for x in v:
                print(no_command(f"    · {x}"))
        else:
            print(f"✓ {name}  ({rows} §5 rows) — contract clean")
    sys.exit(bad)


if __name__ == "__main__":
    main()
