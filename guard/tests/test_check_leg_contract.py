"""Gate for check_leg_contract.py: which lines count as table rows, and which section is judged as §5.

Every arm writes a whole report to disk and calls `check()`, so the file read (which already turns CR and
CRLF into LF) is part of what is measured. Arms named `control_*` pin behaviour that must not change.
"""
import itertools
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import check_leg_contract as clc  # noqa: E402

RELEVANCE = "\n".join(f"RELEVANCE: {p} = {'LOW' if p == 'Memory' else 'NONE'}" for p in clc.PROJECTS) + "\n"
HEADER = ("| Item | What it is | Bucket | Action | Priority | Why | [MM:SS] |\n"
          "| :--- | :--- | :---: | :---: | :---: | :--- | :---: |\n")
GOOD = "| uv | package manager | Tooling-Infra | GET | P1 | unlinted scripts | 04:12 |\n"
BAD = "| ruff | linter | Tooling-Infra | TRY | P2 | same tree | 05:30 |\n"

# Characters str.splitlines() breaks on and Markdown does not.
NOT_LINE_ENDS = [" ", " ", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]


def check(tmp_path, body, newline="\n"):
    path = tmp_path / "RESULT_x.md"
    path.write_bytes(("# RESULT\n\n" + RELEVANCE + "\n" + body).replace("\n", newline).encode("utf-8"))
    return clc.check(str(path))


# --- line ends ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ch", NOT_LINE_ENDS, ids=lambda c: f"U+{ord(c):04X}")
def test_a_separator_character_inside_a_cell_does_not_hide_the_next_row(tmp_path, ch):
    """The character used to cut the first row in two; the second half ended the table, so the invented
    verb one row down was never read and the report came back clean."""
    row = GOOD.replace("unlinted scripts", f"unlinted{ch}scripts")
    rows, violations = check(tmp_path, "## §5 — ACTIONABLE ITEMS\n\n" + HEADER + row + BAD)
    assert rows == 2
    assert len(violations) == 1 and "'ruff'" in violations[0] and "INVENTED VERB 'TRY'" in violations[0]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"], ids=["LF", "CRLF", "CR"])
def test_control_every_markdown_line_end_still_separates_rows(tmp_path, newline):
    rows, violations = check(tmp_path, "## §5 — ACTIONABLE ITEMS\n\n" + HEADER + GOOD + BAD, newline)
    assert rows == 2
    assert len(violations) == 1 and "INVENTED VERB 'TRY'" in violations[0], \
        "the relevance lines must be found too: a missing one would add a violation"


# --- §5 is the section that is judged -------------------------------------------------------------------

FILLED_S4 = "## §4 — STANDOUT AND SKILLS\n\n" + HEADER + GOOD + "\n"


def test_a_filled_earlier_table_does_not_stand_in_for_a_missing_section(tmp_path):
    rows, violations = check(tmp_path, FILLED_S4)
    assert rows == 0
    assert len(violations) == 1 and "NO §5 heading" in violations[0]


def test_a_filled_earlier_table_does_not_stand_in_for_a_section_without_a_table(tmp_path):
    rows, violations = check(tmp_path, FILLED_S4 + "## §5 — ACTIONABLE ITEMS\n\nSee above.\n")
    assert rows == 0
    assert len(violations) == 1 and "NO §5 actionable table" in violations[0]


def test_a_filled_earlier_table_is_not_counted_for_an_empty_section_table(tmp_path):
    """The addendum calls an empty table a valid result, so this stays clean, with the true count."""
    assert check(tmp_path, FILLED_S4 + "## §5 — ACTIONABLE ITEMS\n\n" + HEADER) == (0, [])


def test_the_section_table_is_judged_when_an_earlier_table_is_clean(tmp_path):
    rows, violations = check(tmp_path, FILLED_S4 + "## §5 — ACTIONABLE ITEMS\n\n" + HEADER + GOOD + BAD)
    assert rows == 2
    assert len(violations) == 1 and "INVENTED VERB 'TRY'" in violations[0]


def test_a_later_section_does_not_stand_in_either(tmp_path):
    rows, violations = check(tmp_path, "## §5 — ACTIONABLE ITEMS\n\n## §6 — APPENDIX\n\n" + HEADER + GOOD)
    assert rows == 0
    assert len(violations) == 1 and "NO §5 actionable table" in violations[0]


@pytest.mark.parametrize("label", ["§4 — Standout", "Section 4: Standout"], ids=["sign", "word"])
def test_a_titled_subsection_of_another_numbered_section_is_not_section_five(tmp_path, label):
    rows, violations = check(tmp_path, f"## {label}\n\n### Actionable items\n\n" + HEADER + GOOD)
    assert rows == 0
    assert len(violations) == 1 and "NO §5 heading" in violations[0]


def test_a_numbered_section_wins_over_an_earlier_heading_with_only_the_title(tmp_path):
    rows, violations = check(tmp_path, "## Actionable items\n\n" + HEADER + GOOD + "\n## §5\n\nSee above.\n")
    assert rows == 0
    assert len(violations) == 1 and "NO §5 actionable table" in violations[0]


@pytest.mark.parametrize("tail, expected", [
    ("", "NO §5 heading"),
    ("## §5 — ACTIONABLE ITEMS\n\nSee above.\n", "NO §5 actionable table"),
], ids=["no-heading", "empty-section"])
def test_a_none_declaration_elsewhere_does_not_excuse_the_section(tmp_path, tail, expected):
    rows, violations = check(tmp_path, "## §4 — STANDOUT\n\nSkills: NONE — nothing installable.\n\n" + tail)
    assert rows == 0
    assert len(violations) == 1 and expected in violations[0]


@pytest.mark.parametrize("heading", [
    "## §5 — ACTIONABLE ITEMS",                                              # ACTIONABLE_ADDENDUM.md
    "## §5 — ACTIONABLE ITEMS (REQUIRED — the owner reads this section first)",
    "## ACTIONABLE ITEMS",                                                   # RESULT.md.template
    "## Surviving actionable items",                                         # FINAL.md.template
    "# §5 Actionable Items",
    "### **§5: Actionable items** ###",
    "## §5",
], ids=["addendum", "addendum-full", "result-template", "final-template", "level-one", "bold-closed", "bare-number"])
def test_control_the_headings_reports_use_are_recognised(tmp_path, heading):
    assert check(tmp_path, f"{heading}\n\n" + HEADER + GOOD) == (1, [])


def test_control_a_table_under_a_subheading_belongs_to_the_section(tmp_path):
    assert check(tmp_path, "## §5 — ACTIONABLE ITEMS\n\n### Table\n\n" + HEADER + GOOD) == (1, [])


def test_control_a_none_declaration_inside_the_section_is_accepted(tmp_path):
    assert check(tmp_path, "## §5 — ACTIONABLE ITEMS\n\nNONE — nothing in this video.\n") == (0, [])


def test_control_the_shipped_result_template_finds_its_table():
    rows, violations = clc.check(str(REPO / "templates" / "video-research" / "RESULT.md.template"))
    assert (rows, violations) == (1, [])


def test_control_the_shipped_addendum_heading_is_recognised(tmp_path):
    """If the brief ever renames the section, the checker has to follow."""
    lines = (REPO / "ACTIONABLE_ADDENDUM.md").read_text(encoding="utf-8").split("\n")
    table = next(i for i, line in enumerate(lines) if line.startswith("| Item |"))
    heading = next(line for line in reversed(lines[:table]) if line.startswith("#"))
    assert check(tmp_path, f"{heading}\n\n" + HEADER + GOOD) == (1, [])


# --- NONE lines, pipes, section numbers and titles that only look right ---------------------------------

S5 = "## §5 — ACTIONABLE ITEMS\n\n"
SMALL = "| Context | Item | Action |\n| --- | --- | --- |\n"
NO_TABLE = "NO §5 actionable table"
NO_HEADING = "NO §5 heading"


@pytest.mark.parametrize("line", [
    "Status is NOT_NONE — more review needed",
    "NOT NONE — more review needed",
    "This is not NONE — see the notes",
    "Skills: NONE — nothing installable",
    "~~NONE — nothing here~~",
    "NONE —",
    "NONE -   ",
    "**NONE —**",
    "NONE ---",
], ids=["glued-not", "not", "mid-sentence", "other-subject", "struck-out", "blank", "blank-hyphen", "blank-bold", "rule"])
def test_a_line_that_does_not_declare_none_does_not_excuse_the_table(tmp_path, line):
    rows, violations = check(tmp_path, S5 + line + "\n")
    assert rows == 0
    assert len(violations) == 1 and NO_TABLE in violations[0]


@pytest.mark.parametrize("line", [
    "NONE — nothing in this video.", "NONE - nothing in this video.", "- NONE — nothing in this video.",
    "  * NONE — nothing in this video.", "1. NONE — nothing in this video.", "> NONE — nothing in this video.",
    "**NONE — nothing in this video.**", "**NONE —** nothing in this video.", "- **NONE — nothing in this video.**",
    "`NONE — nothing in this video.`", "NONE — 0",
], ids=["plain", "hyphen", "list", "indented-list", "numbered-list", "quote", "bold", "bold-word", "bold-list", "code",
        "digit"])
def test_control_a_none_line_with_a_reason_is_accepted(tmp_path, line):
    assert check(tmp_path, S5 + line + "\n") == (0, [])


def test_a_double_pipe_is_an_empty_cell_and_does_not_shift_the_row(tmp_path):
    """Both pipes used to be dropped, so the verb landed one column to the left and was never read."""
    rows, violations = check(tmp_path, S5 + SMALL + "|| uv | TRY |\n")
    assert rows == 1
    assert len(violations) == 1 and "'uv'" in violations[0] and "INVENTED VERB 'TRY'" in violations[0]


def test_a_row_whose_item_cell_is_a_double_pipe_has_no_item(tmp_path):
    table = "| Item | Action |\n| --- | --- |\n"
    found = ["row '1 of §5': no item", "row '1 of §5': INVENTED VERB 'TRY' — use VET or EXPLORE"]
    assert check(tmp_path, S5 + table + "|| TRY |\n") == (1, found)
    assert check(tmp_path, S5 + table + "|| TRY |\n| uv | GET |\n") == (2, found)


def test_control_a_spaced_empty_cell_keeps_its_place(tmp_path):
    rows, violations = check(tmp_path, S5 + SMALL + "|  | uv | TRY |\n| x |  | TRY |\n| x | uv | GET |  |\n")
    assert rows == 3
    assert violations == ["row 'uv': INVENTED VERB 'TRY' — use VET or EXPLORE", "row '2 of §5': no item",
                          "row '2 of §5': INVENTED VERB 'TRY' — use VET or EXPLORE"]


def test_control_only_one_pipe_is_the_edge_on_the_right_too():
    """A lost last cell changes neither the item nor the action here, so the raw cells are compared."""
    [(_, rows)] = clc.find_tables(["| Item | Action |", "| --- | --- |", "| uv | GET ||", "|| uv | GET |"])
    assert rows == [[" uv ", " GET ", ""], ["", " uv ", " GET "]], "the second row has an empty item cell"
    [(_, rows)] = clc.find_tables(SMALL.splitlines() + ["|| uv | GET ||"])
    assert rows == [["", " uv ", " GET ", ""]]


def test_a_section_number_of_any_length_is_read(tmp_path):
    """Python refuses to turn more than 4,300 digits into an int, so one heading used to stop the check."""
    long_heading = "## §" + "9" * 4301 + "\n\n"
    assert check(tmp_path, long_heading + S5 + HEADER + GOOD) == (1, [])
    rows, violations = check(tmp_path, long_heading + HEADER + GOOD)
    assert rows == 0 and len(violations) == 1 and NO_HEADING in violations[0]


@pytest.mark.parametrize("number, is_five", [
    ("05", True), ("5.1", True), ("50", False), ("15", False), ("0", False),
    ("0" * 4301 + "5", True), ("0" * 4301 + "6", False), ("5" + "0" * 4301, False),
    ("\u0663", False), ("5\u0660", False), ("\u0665" "0", False), ("\u0661" "5", False), ("1\u0665", False),
], ids=["05", "5.1", "50", "15", "0", "long-five", "long-six", "five-then-zeros", "arabic-3", "5-arabic-0", "arabic-5-0",
        "arabic-1-5", "1-arabic-5"])
def test_control_other_spellings_of_a_section_number(tmp_path, number, is_five):
    rows, violations = check(tmp_path, f"## §{number}\n\n" + HEADER + GOOD)
    assert (rows, len(violations)) == ((1, 0) if is_five else (0, 1))


@pytest.mark.parametrize("number", [
    "\u0665", "\uff15", "0\u0665", "\u06605", "0\u06600\uff10\u0665", "0\u0660" * 2151 + "5",
], ids=["arabic", "full-width", "ascii-zero-arabic-5", "arabic-zero-ascii-5", "mixed-zeros", "long-mixed-zeros"])
def test_a_five_in_other_decimal_digits_is_section_five(tmp_path, number):
    """The digits were compared as characters, so the titled NONE below stood in for the numbered table."""
    body = f"## §{number} — ACTIONABLE ITEMS\n\n" + HEADER + BAD + "\n## ACTIONABLE ITEMS\n\nNONE — no items confirmed.\n"
    rows, violations = check(tmp_path, body)
    assert rows == 1
    assert len(violations) == 1 and "INVENTED VERB 'TRY'" in violations[0]


@pytest.mark.parametrize("title", [
    "Nonactionable items", "NONACTIONABLE ITEMS", "Notactionable items", "Unactionable items",
    "No actionable items", "Not actionable items", "Non actionable items", "Non-actionable items",
    "NON-ACTIONABLE ITEMS", "Non\u2011actionable items", "Non_actionable items", "No **actionable items**",
    "Not yet actionable items", "No further actionable items", "None of the actionable items",
    "Zero actionable items", "Without actionable items", "Items that aren't actionable items",
    "Actionable itemsets", "Hyperactionable items", "Un-actionable items", "Un\u2011actionable items",
    "Un\u2013actionable items", "Un-**actionable items**", "Un**actionable items**",
    "Unactionable items, formerly actionable items",
    "Neither actionable items nor follow-up tasks", "Neither of the actionable items", "Nothing actionable items",
    "Nothing in the actionable items", "No. Actionable items", "No 5 actionable items", "No. 5: no actionable items",
    "No. 5: Non-actionable items",
])
def test_a_title_that_negates_or_only_contains_the_words_is_not_the_section(tmp_path, title):
    rows, violations = check(tmp_path, f"## {title}\n\n" + HEADER + GOOD)
    assert rows == 0
    assert len(violations) == 1 and NO_HEADING in violations[0]


@pytest.mark.parametrize("title", [
    "ACTIONABLE ITEMS", "Actionable items", "Surviving actionable items", "_Actionable items_",
    "**Actionable items:**", "5. Actionable items", "Notable actionable items", "Actionable items (none rejected)",
    "Actionable items (nothing rejected, neither deferred)", "Unrelated actionable items",
])
def test_control_a_title_with_the_whole_words_is_the_section(tmp_path, title):
    assert check(tmp_path, f"## {title}\n\n" + HEADER + GOOD) == (1, [])


@pytest.mark.parametrize("title", [
    "No. 5: Actionable items", "NO. 5 — ACTIONABLE ITEMS", "No.5 Actionable items", "**No. 5: Actionable items**",
    "No.\u00a0\u0665: Actionable items", "Section No. 5: Actionable items",
    "See the UN actionable items", "UN _actionable items_", "The UN's actionable items", "UN-led actionable items",
    "UN: actionable items", "UN\u2014actionable items",
])
def test_a_number_abbreviation_or_the_name_un_does_not_negate_the_title(tmp_path, title):
    assert check(tmp_path, f"## {title}\n\n" + HEADER + GOOD) == (1, [])


# --- every actionable table of §5 is judged --------------------------------------------------------------

TWO = "| Item | Action |\n| --- | --- |\n"


@pytest.mark.parametrize("between", ["\nAnd also:\n\n", "\n### More items\n\n", "\n## §5 — ACTIONABLE ITEMS\n\n"],
                         ids=["text", "subheading", "repeated-section"])
def test_a_later_table_of_the_section_is_judged_too(tmp_path, between):
    """Only the first table was read, so an invented verb in a second one passed without a word."""
    rows, violations = check(tmp_path, S5 + HEADER + GOOD + between + HEADER + BAD)
    assert rows == 2
    assert violations == ["row 'ruff': INVENTED VERB 'TRY' — use VET or EXPLORE"]


def test_every_table_is_judged_by_its_own_columns(tmp_path):
    third = "| Action | Item | Priority |\n| --- | --- | --- |\n| GET | pip | P7 |\n| VET | tox | P1 |\n"
    rows, violations = check(tmp_path, S5 + HEADER + GOOD + "\n" + TWO + "| black | GET |\n\n" + third)
    assert rows == 4
    assert violations == ["row 'pip': priority 'P7' is not P0/P1/P2"]


@pytest.mark.parametrize("table", ["| Item | Action |\n| --- | --- |\n| pip | TRY |\n",
                                   "| Rejected |\n| Item | Action |\n| --- | --- |\n| pip | TRY |\n",
                                   "| Item | Action |\n\n| pip | TRY |\n"],
                         ids=["plain", "title-row-above", "blank-instead-of-separator"])
def test_a_later_header_is_found_as_the_first_one_would_be(tmp_path, table):
    alone, both = check(tmp_path, S5 + table), check(tmp_path, S5 + HEADER + GOOD + "\n" + table)
    assert alone == (1, ["row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"])
    assert both == (2, alone[1])


def test_control_a_row_of_another_table_is_not_taken_for_a_later_header(tmp_path):
    legend = "\n| Column | Meaning |\n| --- | --- |\n| Item | Action to take |\n| Why | the reason |\n| When | now |\n"
    assert check(tmp_path, S5 + HEADER + GOOD + legend) == (1, [])


def test_control_a_later_table_outside_the_section_or_without_an_action_is_not_judged(tmp_path):
    claims = "\n| Item | Verdict |\n| --- | --- |\n| uv | TRY |\n"
    assert check(tmp_path, S5 + HEADER + GOOD + claims + "\n## §6 — APPENDIX\n\n" + HEADER + BAD) == (1, [])


SWAPPED = "| Action | Item |\n| --- | --- |\n"


@pytest.mark.parametrize("second", [TWO + "| pip | TRY |\n", SWAPPED + "| TRY | pip |\n"], ids=["same-order", "swapped"])
def test_a_table_directly_below_another_starts_its_own(tmp_path, second):
    """Its header was read as a row of the table above, and its rows by the columns of that table."""
    assert check(tmp_path, S5 + TWO + "| uv | GET |\n" + second) == (
        2, ["row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"])


def test_a_header_with_a_separator_wins_over_a_line_above_that_looks_like_one(tmp_path):
    assert check(tmp_path, S5 + "| Item list | Action plan |\n" + SWAPPED + "| TRY | pip |\n") == (
        1, ["row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"])


LEGEND = "| Word | Meaning |\n| --- | --- |\n| Item | Action to take |\n"


@pytest.mark.parametrize("below", ["| - | - |\n", "| :-: | - |\n", "---\n", "| a -- b | c |\n"],
                         ids=["dashes", "colons", "rule", "two-hyphens-in-text"])
def test_a_legend_row_without_a_real_separator_below_is_not_a_header(tmp_path, below):
    """A dash means "nothing" in a cell. The row above it became a header and the next one a finding."""
    assert check(tmp_path, S5 + TWO + "| uv | GET |\n\n" + LEGEND + below + "| x | TRY y |\n") == (1, [])


def test_control_a_row_of_single_dashes_inside_a_table_is_not_data(tmp_path):
    rows, violations = check(tmp_path, S5 + TWO + "| uv | GET |\n| - | - |\n| pip | TRY |\n")
    assert rows == 2 and violations == ["row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"]


def test_control_single_dashes_below_the_first_line_of_a_block_are_its_separator(tmp_path):
    one = "| Item | Action |\n| - | - |\n"
    assert check(tmp_path, S5 + one + "| uv | GET |\n\n" + one + "| pip | VET |\n") == (2, [])


# --- the action cell is one of the words, as a whole -----------------------------------------------------

@pytest.mark.parametrize("cell", ["GET.", "GET!", "_GET_", "GET 1", "G\x0cET", "\u2705 GET"],
                         ids=["stop", "bang", "underscores", "digit", "form-feed", "sign"])
def test_an_action_with_anything_else_in_the_cell_is_not_in_the_vocabulary(tmp_path, cell):
    """Everything but letters was dropped before the comparison, so the properties refused what this accepted."""
    rows, violations = check(tmp_path, S5 + TWO + f"| uv | {cell} |\n")
    assert rows == 1 and violations == [f"row 'uv': action '{cell}' not in the closed vocabulary"]


@pytest.mark.parametrize("cell", ["GET", "get", "**GET**", "`GET`", "**`Get`**", " GET\t"])
def test_control_letter_case_and_emphasis_do_not_change_the_word(tmp_path, cell):
    assert check(tmp_path, S5 + TWO + f"| uv | {cell} |\n") == (1, [])


def test_the_exit_code_reports_a_missing_section(tmp_path, monkeypatch, capsys):
    path = tmp_path / "RESULT_x.md"
    path.write_text("# RESULT\n\n" + RELEVANCE + "\n" + FILLED_S4, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["check_leg_contract.py", os.fspath(path)])
    with pytest.raises(SystemExit) as stop:
        clc.main()
    assert stop.value.code == 1
    assert "(0 §5 rows)" in capsys.readouterr().out


# --- a banned verb is a whole word -----------------------------------------------------------------------

def _finding(tmp_path, cell):
    path = tmp_path / "RESULT_x.md"
    path.write_text("\n".join(f"RELEVANCE: {p} = LOW" for p in clc.PROJECTS) + "\n\n## §5 — ACTIONABLE ITEMS\n\n"
                    f"| Item | Action |\n|---|---|\n| uv | {cell} |\n", encoding="utf-8")
    rows, violations = clc.check(str(path))
    assert rows == 1
    return violations


@pytest.mark.parametrize("cell", ["GET the latest", "RETRY", "**GET** the `latest`", "ENTRY", "TESTING", "monitoring",
                                  "reconsider", "GET/LATEST"])
def test_a_banned_verb_inside_a_word_is_not_named(tmp_path, cell):
    """`GET the latest` was called an invented verb TEST. It is still a violation: the contract wants the bare word."""
    cleaned = clc.clean_cell(cell).upper()
    assert _finding(tmp_path, cell) == [f"row 'uv': action '{cleaned}' not in the closed vocabulary"]


def test_a_banned_verb_beside_a_word_that_holds_another_is_the_one_named(tmp_path):
    assert _finding(tmp_path, "RETRY, then MONITOR") == ["row 'uv': INVENTED VERB 'MONITOR' — use WATCH"]


@pytest.mark.parametrize("shape", ["%s", "%s.", "(%s)", "%s:", "%s, later", "GET/%s", "GET or %s", "%s-first", "**%s**",
                                   "`%s`", "_%s_", "**GET** or `%s`", "%s2", "\u201c%s\u201d", "<b>%s</b>"])
@pytest.mark.parametrize("verb", sorted(clc.BANNED))
def test_control_a_banned_verb_that_stands_alone_is_named(tmp_path, verb, shape):
    for word in (verb, verb.lower(), verb.capitalize()):
        assert _finding(tmp_path, shape % word) == [f"row 'uv': INVENTED VERB '{verb}' — use {clc.BANNED[verb]}"]


# --- the exit status, and a rating with something after it ----------------------------------------------

GOOD_REPORT = "# RESULT\n\n" + RELEVANCE + "\n## §5 — ACTIONABLE ITEMS\n\n" + HEADER


def test_cli_reports_a_missing_priority_like_a_missing_bucket(tmp_path):
    (tmp_path / "empty.md").write_text(GOOD_REPORT + GOOD.replace("| P1 |", "|  |"), encoding="utf-8")
    result = subprocess.run([sys.executable, str(REPO / "check_leg_contract.py"), "empty.md"], cwd=tmp_path,
                            capture_output=True, encoding="utf-8", timeout=60)
    assert (result.returncode, result.stdout, result.stderr) == (
        1, "⚠ empty.md  (1 §5 rows) — 1 violation(s)\n    · row 'uv': no priority\n", "")


def exit_status(tmp_path, *names):
    (tmp_path / "good.md").write_text(GOOD_REPORT + GOOD, encoding="utf-8")
    (tmp_path / "bad.md").write_text(GOOD_REPORT + BAD, encoding="utf-8")
    (tmp_path / "folder.md").mkdir()
    p = subprocess.run([sys.executable, str(REPO / "check_leg_contract.py"), *names], cwd=tmp_path,
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout


@pytest.mark.parametrize("names", [["gone.md"], ["folder.md"], ["good.md", "gone.md"], ["gone.md", "good.md"]])
def test_a_file_that_cannot_be_read_gives_2_and_is_no_violation(tmp_path, names):
    status, out = exit_status(tmp_path, *names)
    assert status == 2, out
    line = [ln for ln in out.splitlines() if "good.md" not in ln]
    assert len(line) == 1 and "NOT CHECKED, unreadable: " in line[0], out
    assert "violation" not in out


@pytest.mark.parametrize("names", [["bad.md", "gone.md"], ["gone.md", "bad.md"], ["gone.md", "bad.md", "good.md"]])
def test_a_violation_keeps_1_beside_a_file_that_cannot_be_read(tmp_path, names):
    status, out = exit_status(tmp_path, *names)
    assert status == 1, out
    assert "INVENTED VERB 'TRY'" in out and "gone.md  — NOT CHECKED" in out


@pytest.mark.parametrize("names,status", [(["good.md"], 0), (["bad.md"], 1), (["good.md", "bad.md"], 1)])
def test_control_files_that_can_be_read_keep_their_status(tmp_path, names, status):
    assert exit_status(tmp_path, *names)[0] == status


def test_the_document_says_what_the_check_does_with_text_after_a_rating(tmp_path):
    addendum = (REPO / "ACTIONABLE_ADDENDUM.md").read_text(encoding="utf-8")
    section = addendum[addendum.index("## §3b"):addendum.index("## §5")]
    assert "Nothing may follow the rating on its line" in section and "§3 prose" in section.split("Nothing may follow")[1]
    refused = "RELEVANCE: Memory = LOW — reason"
    assert "`%s` is a contract violation" % refused in section
    path = tmp_path / "RESULT.md"
    path.write_text((GOOD_REPORT + GOOD).replace("RELEVANCE: Memory = LOW", refused), encoding="utf-8")
    _rows, violations = clc.check(str(path))
    assert ["is no entry" in v for v in violations] == [True, False], violations
    assert violations[1] == "RELEVANCE lines missing for: Memory"                # "counts as not rated"


@pytest.mark.parametrize("gap", ["\n", "\n\n", "\n \n\t\n"])
@pytest.mark.parametrize("header", ["| Item | Action |", "| Item | Action |\n| --- | --- |", "| Item | Action |\n| - | - |"])
def test_blank_lines_before_the_first_row_do_not_end_the_table(header, gap):
    """Two proposals of a real report stood below a blank line. Nothing read them, and the report was clean."""
    lines = clc.report_lines(f"{header}\n{gap}| pip | TRY |\n| uv | GET |\n")
    (columns, rows), = clc.find_tables(lines)
    assert columns["item"] == 0 and columns["action"] == 1
    assert [[cell.strip() for cell in row] for row in rows] == [["pip", "TRY"], ["uv", "GET"]]


@pytest.mark.parametrize("dashes", ["---", "-"])
def test_a_second_header_below_an_empty_table_starts_its_own(dashes):
    empty = f"| Item | Action |\n| {dashes} | {dashes} |\n"
    second = f"| Action | Item name |\n| {dashes} | {dashes} |\n| GET | uv |\n"
    tables = clc.find_tables(clc.report_lines(empty + "\n\n" + second))
    assert [len(rows) for _, rows in tables] == [0, 1]
    assert tables[1][0]["action"] == 0 and tables[1][0]["item"] == 1


def test_text_below_an_empty_table_ends_it():
    lines = clc.report_lines("| Item | Action |\n| --- | --- |\n\nA legend:\n\n| word | meaning |\n| pip | tool |\n")
    assert [len(rows) for _, rows in clc.find_tables(lines)] == [0]


@pytest.mark.parametrize("dashes", ["---", "-"])
@pytest.mark.parametrize("header", ["| Item | Action |", "| Item | Action |\n| --- | --- |", "| Item | Action |\n| - | - |"])
def test_another_table_below_an_empty_one_is_not_read_as_its_rows(header, dashes):
    """Its rows would be proposals that nobody made. GET stands in the action column, as in a legend of HTTP words."""
    legend = f"| word | meaning |\n| {dashes} | {dashes} |\n| pip | GET |\n"
    (columns, rows), = clc.find_tables(clc.report_lines(f"{header}\n\n{legend}"))
    assert columns["action"] == 1 and rows == []


def test_a_row_with_a_line_below_it_still_belongs_to_the_table_above_the_gap():
    lines = clc.report_lines("| Item | Action |\n| --- | --- |\n\n| pip | TRY |\n| --- | --- |\n| uv | GET |\n")
    (_columns, rows), = clc.find_tables(lines)
    assert [row[0].strip() for row in rows] == ["pip", "uv"]


@pytest.mark.parametrize("gap", ["\n", "\n\n"])
def test_a_second_header_below_a_header_without_a_separator_starts_its_own(gap):
    lines = clc.report_lines(f"| Item | Action |\n{gap}| Item name | Action |\n| - | - |\n| uv | GET |\n")
    assert [[row[0].strip() for row in rows] for _, rows in clc.find_tables(lines)] == [[], ["uv"]]


@pytest.mark.parametrize("action", ["Action trace collector | GET", "note | **Action pending**"])
def test_a_first_row_that_reads_like_a_header_is_a_row_when_it_is_emphasised(action):
    """`**Item cache**` with "Action trace" beside it has both names, and it took the next proposal with it."""
    lines = clc.report_lines("| Item | What it is | Action |\n| --- | --- | --- |\n\n"
                             f"| **Item cache** | {action} |\n| uv | package manager | TRY |\n")
    (_columns, rows), = clc.find_tables(lines)
    assert [row[0].strip() for row in rows] == ["**Item cache**", "uv"]


@pytest.mark.parametrize("ruler", ["", "| --- | --- | --- | --- |\n"])
@pytest.mark.parametrize("cells", ["Item Cache | Action trace collector | GET |", "**Item** | Action | GET |",
                                   "Item Cache | Action trace collector | TRY |", "Item cache | Action trace | SKIP | P1"])
def test_a_first_row_with_an_action_in_the_action_cell_is_a_row_whatever_its_names_say(ruler, cells):
    """`| Item Cache | Action trace collector | GET |` was taken for a header, and lost."""
    lines = clc.report_lines(f"| Item | What it is | Action | Priority |\n{ruler}\n"
                             f"| {cells} |\n| uv | package manager | VET | P2 |\n")
    (columns, rows), = clc.find_tables(lines)
    assert columns["action"] == 2 and [row[0].strip() for row in rows] == [cells.split(" |")[0], "uv"]


@pytest.mark.parametrize("above", ["| Item | Action |\n| --- | --- |\n\n", "| Item | Action |\n\n\n"])
@pytest.mark.parametrize("dashes", ["---", "-"])
def test_a_second_header_in_emphasis_above_its_separator_starts_its_own(above, dashes):
    """The word "watch" in its second cell is no action, and `uv` had "package manager" as its action."""
    second = f"| **Item name** | What to watch | Action |\n| {dashes} | {dashes} | {dashes} |\n"
    tables = clc.find_tables(clc.report_lines(above + second + "| uv | package manager | GET |\n"))
    assert [(columns["action"], [row[0].strip() for row in rows]) for columns, rows in tables] == [(1, []), (2, ["uv"])]


def test_every_first_row_and_every_second_header_below_a_gap_is_read_as_it_was_made():
    """All combinations of cells that begin like a column's name or hold an action word."""
    def line(*cells):
        return "| " + " | ".join(cells) + " |\n"

    names = ["Item", "Item cache", "**Item**", "**Item name**", "tool"]
    texts = ["Action", "Action trace", "**Action**", "What to watch", "Suggested by TEST", "note"]
    wrong = []
    for dashes, ruled, gap, first, second in itertools.product(["-", "---"], [0, 1], [1, 2], names, texts):
        top = line("Item", "What it is", "Action") + line(dashes, dashes, dashes) * ruled + "\n" * gap
        made = [(line(first, second, action) + line("uv", "tool", "VET"), [(2, [first, "uv"])])
                for action in ["GET", "**WATCH**", "TRY"]]
        if first != "tool" and not second.strip("*").startswith("Action"):
            made += [(line(first, second, "Why", "Action") + line(*[below] * 4) + line("uv", "tool", "fast", "GET"),
                      [(2, []), (3, ["uv"])]) for below in ["-", "---"]]
        for text, want in made:
            tables = clc.find_tables(clc.report_lines(top + text))
            got = [(columns and columns["action"], [row[0].strip() for row in rows]) for columns, rows in tables]
            if got != want:
                wrong.append((top + text, got))
    assert not wrong
