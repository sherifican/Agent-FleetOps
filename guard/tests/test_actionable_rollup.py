"""Gate for actionable_rollup.py's table reader: a row ends only where Markdown ends a line, and an empty
cell keeps its place."""
import html
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import actionable_rollup as rollup  # noqa: E402
from check_leg_contract import section5_lines  # noqa: E402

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


@pytest.mark.parametrize("check", ["action", "priority", "name", "bucket"])
def test_rollup_reports_invalid_cells_and_preserves_legacy_and_unusual_items(tmp_path, check):
    results = tmp_path / "research" / "results"
    results.mkdir(parents=True)
    (results / "RESULT_current.md").write_text(
        TABLE + "| Negated | x | Memory | DON'T ADOPT | P1 | r | 00:00 |\n"
        "| Qualified | x | Memory | ADOPT (now) | P1 | r | 00:00 |\n"
        "| ⚙ | x | Typo-Bucket | **Adopt** | P1/P2 | r | 00:00 |\n"
        "| agent | x | Memory | `GET` | P10 | r | 00:00 |\n"
        "| Current | x | | get | | r | 00:00 |\n"
        "| Known | x | Unsorted | GET | P0 | r | 00:00 |\n",
        encoding="utf-8")
    (results / "RESULT_older.md").write_text(
        "| Item | What | Action | Why | [MM:SS] |\n"
        "|---|---|---|---|---|\n"
        "| Legacy | cli | **GET** | r | 00:00 |\n",
        encoding="utf-8")
    out = tmp_path / "rollup.md"
    run = subprocess.run([sys.executable, "-B", rollup.__file__, "--out", str(out)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60,
                         env=dict(os.environ, VIDEO_ROOT=str(tmp_path), PYTHONIOENCODING="utf-8"))
    assert run.returncode == 0, run.stderr
    body = out.read_text(encoding="utf-8")
    rows, below, heading = {}, {}, ""
    for line in body.splitlines():
        heading = line[4:].split(" (")[0].strip() if line.startswith("### ") else heading
        if line.startswith("| **"):
            name = line.split("**")[1]
            rows[name], below[name] = line, heading
    if check == "action":
        assert "left out: 2 rows" in run.stdout, run.stdout
        assert "item 'Negated', action 'DON'T ADOPT' (not one of the seven actions)" in run.stdout
        assert "item 'Qualified', action 'ADOPT (now)' (not one of the seven actions)" in run.stdout
        assert "Negated" not in rows and "Qualified" not in rows
        assert "| ADOPT |" in rows["⚙"] and "| GET |" in rows["Legacy"]
    elif check == "priority":
        assert "Unprioritised" in body and "P1/P2" in body and "P10" in body, body
        assert "P1/P2" in rows["⚙"] and "P10" in rows["agent"]
        assert "empty Priority cell" in rows["Current"] and "no Priority column" in rows["Legacy"]
        assert below.pop("Known").startswith("P0 ") and below.pop("uv").startswith("P1 "), below
        assert below.pop("ruff").startswith("P2 "), below
        assert below == dict.fromkeys(["⚙", "agent", "Current", "Legacy"], "Unprioritised")
    elif check == "name":
        assert "⚙" in rows and "agent" in rows and "uv" in rows, rows
    else:
        assert "Typo-Bucket" in body and "no Bucket column" in rows["Legacy"], body
        assert "Typo-Bucket" in rows["⚙"] and "no Bucket column" not in rows["⚙"]
        assert "empty Bucket cell" in rows["Current"] and "empty Bucket cell" not in rows["Known"]
        assert "pre-2026-07-30" not in body


WIDE = "| Item | What | Bucket | Action | Priority | Why | [MM:SS] |\n|---|---|---|---|---|---|---|\n"


def _shown(*tables):
    """The rows of the rollup for (source, table) pairs, by the name of the item."""
    rows = [row for source, table in tables for row in rollup.parse_tables(table, source, "v")]
    lines = rollup.render(rollup.dedup(rows)).splitlines()
    return {line.split("**")[1]: line for line in lines if line.startswith("| **")}


@pytest.mark.parametrize("cell", ["![x](./x.png)", "**late** [plan](./plan)", "<b>q</b>", "https://a.example", "~~P1~~",
                                  "\\", "&lt;b&gt;", "_P1_"])
def test_an_unusable_cell_is_shown_as_text(cell):
    """It stood in the row as Markdown: a picture, a link or bold print from a cell that was refused."""
    row = _shown(("RESULT", WIDE + f"| a | x | Memory | GET | {cell} | r | 00:00 |\n"))["a"]
    shown = re.search(r"unusable Priority cell <code>(.*?)</code>", row)[1]
    assert re.fullmatch(r"(?:[A-Za-z0-9 /-]|&#\d+;)*", shown), shown
    assert html.unescape(shown) == rollup.display_value(cell)
    assert row.count("|") == 7


def test_a_tag_in_an_ordinary_field_is_shown_as_text():
    row = _shown(("RESULT", WIDE + "| a <img src=x> | <i>x | Memory | GET | P1 | <b>r | 00:00 |\n"))["a &lt;img src=x>"]
    assert "<" not in row


def test_a_tag_in_a_possible_duplicate_is_shown_as_text():
    rows = rollup.parse_tables(WIDE + "| toolkit alpha <em>note</em> | x | Memory | GET | P1 | r | 0 |\n"
                               "| toolkit alpha note | x | Memory | GET | P1 | r | 0 |\n", "RESULT", "v")
    page = rollup.render(rollup.dedup(rows))
    assert "| toolkit alpha &lt;em>note&lt;/em> |" in page.split("Possible duplicates")[1] and "<em>" not in page


def test_only_the_same_name_without_a_word_merges():
    tables = [("RESULT", "[]", "\u2014"), ("FINAL", "[]", "P0"), ("FINAL", "+", "P1")]
    rows = [row for source, name, prio in tables for row in
            rollup.parse_tables(WIDE + f"| {name} | x | Memory | GET | {prio} | r | 0 |\n", source, "v")]
    assert [(row["item"], row["prio"], row["sources"]) for row in rollup.dedup(rows)] == [
        ("[]", "P0", {"RESULT", "FINAL"}), ("+", "P1", {"FINAL"})]


def test_a_name_of_brackets_is_a_name():
    left_out = []
    rows = rollup.parse_tables(WIDE + "| [] | x | Memory | GET | P1 | r | 00:00 |\n| ** | x | Memory | GET | P1 | r | 0 |\n",
                               "RESULT", "v", left_out=left_out)
    assert [row["item"] for row in rows] == ["[]"] and [entry[4] for entry in left_out] == ["no item"]


@pytest.mark.parametrize("order", [1, -1], ids=["note first", "value first"])
def test_a_note_goes_when_another_source_gave_the_value(order):
    old = ("RESULT", "| Item | What | Action | Why | [MM:SS] |\n|---|---|---|---|---|\n| Foo | x | GET | r | 00:00 |\n")
    new = ("FINAL", WIDE + "| Foo | y | Memory | GET | P0 | s | 00:00 |\n")
    assert "column" not in _shown(*[old, new][::order])["Foo"]
    # Only what is still missing keeps its note, and each reason stands once.
    part = ("FINAL", WIDE + "| Foo | y | Memory | GET | P9 | s | 00:00 |\n")
    row = _shown(*[old, part, old][::order])["Foo"]
    assert "Bucket" not in row and row.count("no Priority column") == 1 and "unusable Priority cell" in row


def _verdict(action, name="Foo"):
    return WIDE + f"| {name} | x | Memory | {action} | P1 | r | 00:00 |\n"


@pytest.mark.parametrize("order", [1, -1], ids=["result first", "final first"])
def test_another_verdict_on_the_same_item_is_named(order):
    """One leg refused what the final report recommends, and the row showed the recommendation alone."""
    row = _shown(*[("RESULT", _verdict("REJECT")), ("FINAL", _verdict("VET"))][::order])["Foo"]
    assert "| VET |" in row and row.count("<br>also REJECT (RESULT)") == 1 and "also VET" not in row


def test_two_reports_of_one_kind_that_differ_are_named_too():
    row = _shown(("RESULT", _verdict("VET")), ("RESULT", _verdict("REJECT")), ("RESULT", _verdict("REJECT")))["Foo"]
    assert "| VET |" in row and row.count("also REJECT (RESULT)") == 1


def test_every_source_of_the_other_verdict_is_named():
    row = _shown(("FINAL", _verdict("VET")), ("RESULT", _verdict("REJECT")), ("SYNTHESIS", _verdict("REJECT")))["Foo"]
    assert "| VET |" in row and row.count("also REJECT (RESULT/SYNTHESIS)") == 1


def test_control_one_verdict_has_no_other():
    old = ("RESULT", "| Item | What | Bucket | Priority | Action | Why |\n|---|---|---|---|---|---|\n| Foo | x | Memory | P1 | \u2014 | r |\n")
    assert "also" not in _shown(old, ("RESULT", _verdict("VET")), ("FINAL", _verdict("VET")))["Foo"]
    assert "also" not in _shown(("FINAL", _verdict("VET")), ("RESULT", _verdict("REJECT", name="Bar")))["Foo"]


def run_on(folder, reports, out):
    """The rollup as a program, over `reports` (name: text) in `folder`."""
    results = folder / "research" / "results"
    results.mkdir(parents=True, exist_ok=True)
    for name, text in reports.items():
        (results / name).write_text(text, encoding="utf-8")
    return subprocess.run([sys.executable, "-B", rollup.__file__, "--out", str(out)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60,
                          env=dict(os.environ, VIDEO_ROOT=str(folder), PYTHONIOENCODING="utf-8"))


def test_a_folder_name_with_brackets_is_no_pattern(tmp_path):
    """The rollup of `run[1]` held the reports of its neighbour `run1`, and none of its own."""
    folder, sibling = tmp_path / "run[1]", tmp_path / "run1"
    row = WIDE + "| %s | x | Memory | GET | P1 | r | 00:00 |\n"
    assert run_on(sibling, {"RESULT_other.md": row % "other"}, tmp_path / "other.md").returncode == 0
    run = run_on(folder, {"RESULT_mine.md": row % "mine"}, tmp_path / "mine.md")
    assert run.returncode == 0, run.stderr
    body = (tmp_path / "mine.md").read_text(encoding="utf-8")
    assert "| **mine** |" in body and "other" not in body


def test_the_old_rollup_stays_when_the_new_one_cannot_be_made(tmp_path):
    out = tmp_path / "rollup.md"
    out.write_text("the list from before\n", encoding="utf-8")
    code = ("import runpy, sys, collections\n"
            "def broken(*a): raise RuntimeError('made up')\n"
            "collections.Counter = broken\n"                       # render() counts the buckets first
            "sys.argv = [%r, '--out', %r]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n" % (rollup.__file__, str(out)))
    run = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60,
                         cwd=Path(rollup.__file__).parent, env=dict(os.environ, VIDEO_ROOT=str(tmp_path)))
    assert run.returncode != 0 and "made up" in run.stderr, run.stderr
    assert out.read_text(encoding="utf-8") == "the list from before\n"


def test_the_instructions_ask_for_the_heading_that_the_checker_needs():
    text = (Path(rollup.__file__).parent / "ACTIONABLE_ADDENDUM.md").read_text(encoding="utf-8")
    heading = re.search(r"Write the heading `(.+?)` on a line of its own", text)[1]
    assert section5_lines([heading, "", "| x |"]) == [heading, "", "| x |"]
    assert section5_lines(["**ACTIONABLE ITEMS**", "", "| x |"]) == []


def test_the_staging_program_finds_a_transcript_in_a_folder_with_brackets(tmp_path):
    base = tmp_path / "batch[1]"
    (base / "_staging_transcripts").mkdir(parents=True)
    (base / "_staging_transcripts" / "abcdefghijk.en.vtt").write_text(
        "WEBVTT\n\n00:00.000 --> 00:01.000\nfour plain words here\n", encoding="utf-8")
    (tmp_path / "new.txt").write_text("abcdefghijk|A made-up video\n", encoding="utf-8")
    env = dict(os.environ, VIDEO_ROOT=str(base), VIDEO_NEWVIDS=str(tmp_path / "new.txt"))
    done = subprocess.run([sys.executable, str(Path(rollup.__file__).with_name("stage_video_research.py"))],
                          env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    transcript = base / "transcript_a-made-up-video_abcdefghijk.txt"
    assert transcript.read_text(encoding="utf-8") == "four plain words here"
