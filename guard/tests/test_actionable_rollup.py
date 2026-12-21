"""Gate for actionable_rollup.py's table reader: a row ends only where Markdown ends a line."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import actionable_rollup as rollup  # noqa: E402

TABLE = ("| Item | What it is | Bucket | Action | Priority | Why | [MM:SS] |\n"
         "| :--- | :--- | :---: | :---: | :---: | :--- | :---: |\n"
         "| uv | package manager | Tooling-Infra | GET | P1 | unlinted scripts | 04:12 |\n"
         "| ruff | fast linter | Tooling-Infra | VET | P2 | same tree | 05:30 |\n")

# Characters str.splitlines() breaks on and Markdown does not.
NOT_LINE_ENDS = [" ", " ", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]


def parse(text):
    return rollup.parse_tables(text, "RESULT", "a-video")


@pytest.mark.parametrize("cell", ["package manager", "unlinted scripts"], ids=["before-action", "after-action"])
@pytest.mark.parametrize("ch", NOT_LINE_ENDS, ids=lambda c: f"U+{ord(c):04X}")
def test_a_separator_character_inside_a_cell_loses_no_row(ch, cell):
    """Before the action cell the row itself was lost; in either place every row below it was."""
    assert parse(TABLE.replace(cell, cell.replace(" ", ch))) == parse(TABLE)


def test_control_the_plain_table_has_two_full_rows():
    rows = parse(TABLE)
    assert [(r["item"], r["action"], r["prio"], r["ts"]) for r in rows] == [
        ("uv", "GET", "P1", "04:12"), ("ruff", "VET", "P2", "05:30")]


@pytest.mark.parametrize("newline", ["\r\n", "\r"], ids=["CRLF", "CR"])
def test_control_every_markdown_line_end_still_separates_rows(newline):
    assert parse(TABLE.replace("\n", newline)) == parse(TABLE)
