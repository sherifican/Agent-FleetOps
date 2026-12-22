"""Gate for the table properties of guard/research_properties.py: they read §5, and whole rows of it.

The section, table and NONE rules are imported from check_leg_contract.py and tested in
test_check_leg_contract.py. This file pins that the properties use them, and that the properties about the whole document do not. Arms named
`control_*` pin behaviour that must not change.
"""
import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import check_leg_contract as clc  # noqa: E402
from guard.research_properties import extract  # noqa: E402

RELEVANCE = "\n".join(f"RELEVANCE: {p} = {'LOW' if p == 'Memory' else 'NONE'}" for p in clc.PROJECTS) + "\n"
HEADER = ("| Item | What it is | Bucket | Action | Priority | Why | [MM:SS] |\n"
          "| :--- | :--- | :---: | :---: | :---: | :--- | :---: |\n")
GOOD = "| uv | package manager | Tooling-Infra | GET | P1 | unlinted scripts | 04:12 |\n"
BAD = "| ruff | linter | Tooling-Infra | TRY | P2 | same tree | 05:30 |\n"
S4 = "## §4 — STANDOUT AND SKILLS\n\n"
S5 = "## §5 — ACTIONABLE ITEMS\n\n"
FILLED_S4 = S4 + HEADER + GOOD + "\n"

# Characters str.splitlines() breaks on and Markdown does not.
NOT_LINE_ENDS = [" ", " ", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]


def report(body):
    return "# RESULT\n\n" + RELEVANCE + "\n" + body


@pytest.mark.parametrize("ch", NOT_LINE_ENDS, ids=lambda c: f"U+{ord(c):04X}")
def test_a_separator_character_inside_a_cell_does_not_hide_the_next_row(ch):
    row = GOOD.replace("unlinted scripts", f"unlinted{ch}scripts")
    p = extract(report(S5 + HEADER + row + BAD))
    assert p["row_count"].value == 2
    assert not p["no_banned_verbs"].ok, "the invented verb one row down must be read"


NO_SECTION_TABLE = {
    "missing-section": FILLED_S4,
    "section-without-a-table": FILLED_S4 + S5 + "See above.\n",
    "table-in-a-later-section": S5 + "## §6 — APPENDIX\n\n" + HEADER + GOOD,
    "titled-subsection-of-another-section": S4 + "### Actionable items\n\n" + HEADER + GOOD,
    "none-declared-in-another-section": S4 + "Skills: NONE — nothing installable.\n\n" + S5 + "See above.\n",
    "none-ratings-above-a-rule": "RELEVANCE: Memory = NONE\n\n---\n\n" + S5 + "See above.\n",
}


@pytest.mark.parametrize("body", NO_SECTION_TABLE.values(), ids=NO_SECTION_TABLE.keys())
def test_nothing_outside_the_section_stands_in_for_its_table(body):
    p = extract(report(body))
    assert not p["table_present"].ok
    assert p["row_count"].value == 0


def test_an_empty_section_table_does_not_borrow_rows_from_an_earlier_one():
    p = extract(report(FILLED_S4 + S5 + HEADER))
    assert p["table_present"].ok, "an empty table is a valid result"
    assert p["row_count"].value == 0


@pytest.mark.parametrize("name, old, new", [
    ("actions_in_vocab", "| GET |", "| YOINK |"),
    ("no_banned_verbs", "| GET |", "| TRY |"),
    ("buckets_in_vocab", "| Tooling-Infra |", "| DevOps |"),
    ("priorities_in_vocab", "| P1 |", "| P3 |"),
])
def test_every_cell_property_judges_the_section_table(name, old, new):
    bad = GOOD.replace(old, new)
    assert not extract(report(FILLED_S4 + S5 + HEADER + bad))[name].ok, "a defect in §5 is seen past a clean table"
    assert extract(report(S4 + HEADER + bad + "\n" + S5 + HEADER + GOOD))[name].ok, "another table is not judged"


@pytest.mark.parametrize("name, old, new, found", [
    ("actions_in_vocab", "| GET |", "| YOINK |", ("YOINK",)),
    ("no_banned_verbs", "| GET |", "| TRY |", (("uv", "TRY (use VET or EXPLORE)"),)),
    ("buckets_in_vocab", "| Tooling-Infra |", "| DevOps |", ("DevOps",)),
    ("priorities_in_vocab", "| P1 |", "| P3 |", ("P3",)),
])
def test_every_cell_property_judges_a_later_table_of_the_section(name, old, new, found):
    p = extract(report(S5 + "| Item | Action |\n| --- | --- |\n| ruff | VET |\n\n### More\n\n"
                       + HEADER + GOOD.replace(old, new)))
    assert not p[name].ok and p[name].value == found
    assert p["row_count"].value == 2


def test_a_table_directly_below_another_is_read_by_its_own_columns():
    """The verb was looked for in the item column, so no_banned_verbs found nothing."""
    p = extract(report(S5 + "| Item | Action |\n| --- | --- |\n| uv | GET |\n"
                       "| Action | Item |\n| --- | --- |\n| TRY | pip |\n"))
    assert p["row_count"].value == 2
    assert p["actions_in_vocab"].value == ("TRY",)
    assert p["no_banned_verbs"].value == (("pip", "TRY (use VET or EXPLORE)"),)


def test_a_legend_row_above_single_dashes_is_not_a_header():
    p = extract(report(S5 + HEADER + GOOD + "\n| Word | Meaning |\n| --- | --- |\n| Item | Action to take |\n"
                       "| - | - |\n| x | TRY y |\n"))
    assert p["row_count"].value == 1 and p["no_banned_verbs"].ok and p["actions_in_vocab"].ok


@pytest.mark.parametrize("cell, accepted", [
    ("GET", True), ("get", True), ("**GET**", True), ("`GET`", True), ("G*ET", True), ("\x0cGET", True),
    ("GET.", False), ("_GET_", False), ("GET 1", False), ("G\x0cET", False), ("GET/VET", False), ("(GET)", False),
    ("PIP", False), ("\u2014", False),
])
def test_the_checker_and_the_properties_accept_the_same_action_cells(tmp_path, cell, accepted):
    body = report(S5 + "| Item | Action |\n| --- | --- |\n| uv | " + cell + " |\n")
    path = tmp_path / "RESULT_x.md"
    path.write_text(body, encoding="utf-8")
    assert (clc.check(str(path))[1] == [], extract(body)["actions_in_vocab"].ok) == (accepted, accepted)


NOT_A_TABLE_TO_THE_CHECKER = {
    "item-inside-a-longer-phrase": S5 + HEADER.replace("| Item |", "| Line item |") + GOOD,
    "action-inside-a-longer-phrase": S5 + HEADER.replace("| Action |", "| Recommended action |") + GOOD,
    "none-without-a-space": S5 + "NONE— nothing in this video.\n",
    "none-above-a-list": S5 + "NONE\n\n- nothing in this video\n",
}


@pytest.mark.parametrize("body", NOT_A_TABLE_TO_THE_CHECKER.values(), ids=NOT_A_TABLE_TO_THE_CHECKER.keys())
def test_what_the_checker_does_not_accept_the_properties_do_not_either(body):
    """The properties used to match headers and NONE with looser patterns of their own."""
    p = extract(report(body))
    assert not p["table_present"].ok
    assert p["row_count"].value == 0


SMALL = "| Context | Item | Action |\n| --- | --- | --- |\n"
LOOKS_RIGHT = {
    # name: (document, table_present, row_count, the properties that must fail)
    "negated-none": (S5 + "Status is NOT_NONE — more review needed\n", False, 0, {"table_present"}),
    "none-without-a-reason": (S5 + "NONE — \n", False, 0, {"table_present"}),
    "double-pipe-before-the-item": (S5 + SMALL + "|| uv | TRY |\n", True, 1,
                                    {"actions_in_vocab", "no_banned_verbs"}),
    "double-pipe-as-the-item": (S5 + "| Item | Action |\n| --- | --- |\n|| TRY |\n", True, 1,
                                {"actions_in_vocab", "no_banned_verbs"}),
    "very-long-section-number": ("## §" + "9" * 4301 + "\n\n" + S5 + HEADER + GOOD, True, 1, set()),
    "glued-negated-title": ("## Nonactionable items\n\n" + HEADER + GOOD, False, 0, {"table_present"}),
    "negated-title": ("## Non-actionable items\n\n" + HEADER + GOOD, False, 0, {"table_present"}),
    "neither-title": ("## Neither of the actionable items\n\n" + HEADER + GOOD, False, 0, {"table_present"}),
    "number-abbreviation": ("## No. 5: Actionable items\n\n" + HEADER + GOOD, True, 1, set()),
    "five-in-other-digits": ("## §\u0665\n\n" + HEADER + BAD + "\n## ACTIONABLE ITEMS\n\nNONE — no items.\n", True, 1,
                             {"actions_in_vocab", "no_banned_verbs"}),
}


@pytest.mark.parametrize("body, present, rows, failing", LOOKS_RIGHT.values(), ids=LOOKS_RIGHT.keys())
def test_a_document_that_only_looks_right_gets_the_right_answer(body, present, rows, failing):
    p = extract(report(body))
    assert (p["table_present"].value, p["row_count"].value) == (present, rows)
    assert {name for name, prop in p.items() if not prop.ok} == failing


def test_the_contract_checker_and_the_properties_agree(tmp_path):
    """Same documents, same answer on two questions: is there a §5 table (or NONE), and how many rows."""
    bodies = dict(NO_SECTION_TABLE, **NOT_A_TABLE_TO_THE_CHECKER, **{k: v[0] for k, v in LOOKS_RIGHT.items()}, **{
        "filled": S5 + HEADER + GOOD + BAD,
        "empty-table": FILLED_S4 + S5 + HEADER,
        "adjacent-tables": S5 + HEADER + GOOD + "| Action | Item |\n| --- | --- |\n| TRY | pip |\n",
        "two-tables": S5 + HEADER + GOOD + "\n### More\n\n" + HEADER + BAD,
        "none-inside": S5 + "NONE — nothing in this video.\n",
        "title-only": "## ACTIONABLE ITEMS\n\n" + HEADER + GOOD,
        "number-wins-over-title": "## Actionable items\n\n" + HEADER + GOOD + "\n## §5\n\nSee above.\n",
        "combined-heading": "## §3b / §5 — ACTIONABLE ITEMS\n\n" + HEADER + GOOD,
        "suggested-column": S5 + HEADER.replace("| Action |", "| Suggested action |") + GOOD,
        "row-with-an-empty-first-cell": S5 + HEADER + GOOD + "|| linter | Tooling-Infra | VET | P2 |\n",
        "separator-character": S5 + HEADER + GOOD.replace("unlinted ", "unlinted ") + BAD,
    })
    for name, body in bodies.items():
        path = tmp_path / "RESULT_x.md"
        path.write_text(report(body), encoding="utf-8")
        rows, violations = clc.check(str(path))
        p = extract(report(body))
        assert (p["table_present"].ok, p["row_count"].value) == (
            not any(v.startswith("NO §5") for v in violations), rows), name


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"], ids=["LF", "CRLF", "CR"])
def test_control_every_markdown_line_end_still_separates_rows(newline):
    p = extract((S5 + HEADER + GOOD + BAD).replace("\n", newline))
    assert p["row_count"].value == 2 and not p["no_banned_verbs"].ok


@pytest.mark.parametrize("heading", ["## §5 — ACTIONABLE ITEMS", "## ACTIONABLE ITEMS",
                                     "## Surviving actionable items"], ids=["addendum", "result", "final"])
def test_control_the_shipped_headings_are_recognised(heading):
    p = extract(report(heading + "\n\n" + HEADER + GOOD))
    assert p["table_present"].ok and p["row_count"].value == 1


def test_control_whole_document_properties_still_read_the_whole_document():
    text = report(S4 + "Source: https://youtu.be/dQw4w9WgXcQ\n\n" + S5 + HEADER + GOOD)
    p = extract(text, id_registry=frozenset(), kind="final")
    assert p["video_ids_resolve"].value == ("dQw4w9WgXcQ",), "an id outside §5 is still checked"
    assert p["has_source_link"].ok, "a link outside §5 still counts"
    assert p["relevance_lines_present"].ok, "the RELEVANCE lines sit outside §5"
    assert p["word_count"].value == len(text.split())


# --- a banned verb is a whole word, by the contract checker's rule ------------------------------------------

def _verbs(cell):
    p = extract(report(S5 + "| Item | Action |\n| --- | --- |\n| uv | " + cell + " |\n"))
    assert p["row_count"].value == 1 and not p["actions_in_vocab"].ok, "still a violation: the contract wants one word"
    return p["no_banned_verbs"]


@pytest.mark.parametrize("cell", ["GET the latest", "RETRY", "**GET** the `latest`", "ENTRY", "TESTING", "monitoring",
                                  "reconsider", "GET/LATEST"])
def test_a_banned_verb_inside_a_word_is_not_found(cell):
    """`GET the latest` was reported as TEST, with the advice to use VET."""
    p = _verbs(cell)
    assert (p.ok, p.value, p.detail) == (True, (), "")


@pytest.mark.parametrize("shape", ["%s", "%s.", "GET/%s", "GET or %s", "%s-first", "**%s**", "`%s`", "_%s_", "GET**%s**",
                                   "%s2", "RETRY, then %s"])
@pytest.mark.parametrize("verb", sorted(clc.BANNED))
def test_control_a_banned_verb_that_stands_alone_is_found(verb, shape):
    """Green before and after. In `GET**TRY**` the emphasis divides the words, so the cell is read before it is cleaned."""
    for word in (verb, verb.lower(), verb.capitalize()):
        p = _verbs(shape % word)
        assert ("uv", "%s (use %s)" % (verb, clc.BANNED[verb])) in p.value and not p.ok


def test_every_banned_verb_of_a_cell_is_named_and_a_row_without_an_item_too():
    """Control, green before and after."""
    p = extract(report(S5 + "| Item | Action |\n| --- | --- |\n| **uv** | TRY, then MONITOR |\n|  | TBD |\n"))
    assert p["no_banned_verbs"].value == (("(no item)", "TBD (use pick one of the seven)"),
                                          ("uv", "MONITOR (use WATCH)"), ("uv", "TRY (use VET or EXPLORE)"))


def test_the_checker_names_the_first_banned_verb_the_property_finds(tmp_path):
    """The two use one rule. Whatever joins or divides the words, they give the same answer for the cell."""
    path, found = tmp_path / "RESULT_x.md", set()
    for left, right in itertools.product(["GET", "TRY", "test", "Monitor"], ["", "TRY", "TEST", "LATEST", "watch"]):
        for glue in ("", " ", "*", "**", "`", "_", "/", "-", ".", "2", "\u00e9", "\u00a0", "\u200b"):
            cell = left + glue + right
            body = report(S5 + "| Item | Action |\n| --- | --- |\n| uv | " + cell + " |\n")
            path.write_text(body, encoding="utf-8")
            named = [v.split("'")[3] for v in clc.check(str(path))[1] if "INVENTED VERB" in v]
            verbs = [v.split(" ")[0] for _, v in extract(body)["no_banned_verbs"].value]
            assert named == [b for b in clc.BANNED if b in verbs][:1], cell
            found.add(tuple(named))
    assert found == {(), ("TRY",), ("TEST",), ("MONITOR",)}
