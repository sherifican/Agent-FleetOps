"""Gate for actionable_rollup.py's table reader: a row ends only where Markdown ends a line, and an empty
cell keeps its place."""
import os
import subprocess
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


NOTED = ("| Note | Item | What it is | Bucket | Action | Priority | Why | [MM:SS] |\n"
         "|---|---|---|---|---|---|---|---|\n")
UV = "uv | package manager | Tooling-Infra | GET | P1 | unlinted scripts | 04:12 |\n"
UV_ROW = parse(TABLE)[0]


@pytest.mark.parametrize("text", [
    NOTED + "|| " + UV,
    NOTED.replace("| Note |", "||") + "| 1 | " + UV,
], ids=["row", "header"])
def test_an_empty_first_cell_written_as_a_double_pipe_does_not_shift_the_columns(text):
    """Both pipes were dropped, so every cell was read one column too far left and the item was lost."""
    assert parse(text) == [UV_ROW]


def test_an_item_is_recorded_under_its_own_name_and_action():
    """The reason held a verb, so the description was recorded as the item and the reason as the action."""
    text = "| Note | Item | What | Action | Why |\n|---|---|---|---|---|\n|| uv | package manager | GET | we ADOPT it |\n"
    assert [(r["item"], r["what"], r["action"]) for r in parse(text)] == [("uv", "package manager", "GET")]


def test_a_row_whose_item_cell_is_a_double_pipe_is_not_an_item():
    assert parse(TABLE + "|| linter | Tooling-Infra | VET | VET | P2 | same | 05:30 |\n") == parse(TABLE)


def test_an_empty_last_cell_written_as_a_double_pipe_does_not_drop_a_short_row():
    """The row came out one cell short and was taken for something other than data."""
    rows = parse("| Item | Action | Why |\n|---|---|---|\n| uv | GET ||\n")
    assert [(r["item"], r["action"], r["why"]) for r in rows] == [("uv", "GET", "")]


def test_control_a_spaced_empty_first_cell_keeps_its_place():
    assert parse(NOTED + "|  | " + UV) == [UV_ROW]


def test_control_the_plain_table_has_two_full_rows():
    rows = parse(TABLE)
    assert [(r["item"], r["action"], r["prio"], r["ts"]) for r in rows] == [
        ("uv", "GET", "P1", "04:12"), ("ruff", "VET", "P2", "05:30")]


@pytest.mark.parametrize("newline", ["\r\n", "\r"], ids=["CRLF", "CR"])
def test_control_every_markdown_line_end_still_separates_rows(newline):
    assert parse(TABLE.replace("\n", newline)) == parse(TABLE)


@pytest.mark.parametrize("name, video", [
    (b"RESULT_vid\xffeo_2026-09-01.md", r"'vid\udcffeo'"), (b"RESULT_half\xe2\x82_kimi.md", r"'half\udce2\udc82'"),
    (b"RESULT_a\n::error::b.md", r"'a\n::error::b'"),
    ("RESULT_v\u00fcd eo.md".encode(), "v\u00fcd eo"), (b"RESULT_a-video.md", "a-video"),
], ids=["not UTF-8", "half a character", "line feed", "control UTF-8", "control ASCII"])
def test_a_report_of_any_file_name_is_in_the_rollup(tmp_path, name, video):
    """A name that is not UTF-8 ended the run in a traceback, and the rollup from before was gone. A line feed in a
    name broke the row of the table, and began a line of the output."""
    results = tmp_path / "research" / "results"
    results.mkdir(parents=True)
    (results / os.fsdecode(name)).write_text(TABLE + "| broken | a | Memory | TRY | P1 | b | 00:01 |\n", encoding="utf-8")
    out = tmp_path / os.fsdecode(b"out-" + name)
    run = subprocess.run([sys.executable, "-B", rollup.__file__, "--out", str(out)], capture_output=True, timeout=60,
                         env=dict(os.environ, VIDEO_ROOT=str(tmp_path), PYTHONIOENCODING="utf-8"))
    assert (run.returncode, run.stderr) == (0, b"")
    rows = [line for line in out.read_text(encoding="utf-8").splitlines() if line.startswith("| **")]
    assert len(rows) == 2 and all(line.endswith(f"| RESULT | {video} |") for line in rows), rows
    assert f"    RESULT {video}: item 'broken', action 'TRY'" in run.stdout.decode("utf-8")
