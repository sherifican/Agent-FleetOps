"""A byte order mark at the start of a line of a document hides nothing in that line.

An editor writes one at the start of a file, and joining files leaves it before a later line. In a report the line
behind it was no entry, no heading and no table row, and a bad entry there passed when a good one for the same
project followed. In a tree the scrub arm scans, a rule of an own overlay that begins with `^` did not match behind
it. The lists that the guards read are in test_byte_order_marks_in_lists.py.
"""
import re
import sys

import pytest

from test_text_that_cannot_be_read import REPO, put, run, scrub

sys.path.insert(0, str(REPO))
from check_leg_contract import PROJECTS  # noqa: E402
from guard import teeth_prover  # noqa: E402
from guard.research_properties import extract  # noqa: E402

M = "﻿"
MARKS = pytest.mark.parametrize("mark", ["", M, M + M], ids=["no mark", "one mark", "two marks"])
GOOD = "".join("RELEVANCE: %s = LOW\n" % project for project in PROJECTS)
HEADING = "## §5 — ACTIONABLE ITEMS\n"
HEAD = "| Item | Action | Bucket |\n|---|---|---|\n"
TABLE = "\n" + HEADING + "\n" + HEAD + "| uv | GET | Memory |\n"


def contract(box, text):
    rc, out, err = run("check_leg_contract.py", put(box / "RESULT_a.md", text))
    assert err == ""
    return rc, out


# --- a report: the contract check, the properties and the rollup --------------------------------------------

@MARKS
@pytest.mark.parametrize("before", ["", GOOD, GOOD.replace("\n", "\r\n")], ids=["line 1", "a later line", "after CRLF"])
@pytest.mark.parametrize("line, said, value", [
    ("RELEVANCE: Memory = SUPER", "RELEVANCE Memory: 'SUPER' is not one of HIGH/MED/LOW/NONE", "Memory=SUPER"),
    ("RELEVANCE: Memory", "line 'RELEVANCE: Memory' is no entry", "RELEVANCE: Memory")], ids=["bad rating", "no rating"])
def test_a_bad_entry_behind_a_mark_is_a_violation(tmp_path, mark, before, line, said, value):
    text = before + mark + line + "\n" + GOOD + TABLE
    rc, out = contract(tmp_path, text)
    assert rc == 1 and "1 violation(s)" in out and said in out, out
    found = extract(text)["relevance_values_valid"]
    assert (found.ok, found.value) == (False, (value,))


@MARKS
def test_a_section_whose_heading_stands_behind_a_mark_is_read(tmp_path, mark):
    """Its heading in line 1 was none, and the second heading for §5 was the only one that was found."""
    text = mark + HEADING + "\n" + HEAD + "| uv | TRY | Memory |\n\n## §5 — more\n\n" + HEAD + "| ruff | GET | Memory |\n\n" + GOOD
    rc, out = contract(tmp_path, text)
    assert rc == 1 and "(2 §5 rows)" in out and "row 'uv': INVENTED VERB 'TRY'" in out, out
    assert extract(text)["no_banned_verbs"].value == (("uv", "TRY (use VET or EXPLORE)"),)


@MARKS
def test_a_row_behind_a_mark_is_a_row(tmp_path, mark):
    rc, out = contract(tmp_path, GOOD + TABLE + mark + "| ruff | TRY | Memory |\n")
    assert rc == 1 and "(2 §5 rows)" in out and "row 'ruff': INVENTED VERB 'TRY'" in out, out


@MARKS
def test_a_good_report_is_clean_and_not_said_to_lack_its_first_line(tmp_path, mark):
    """With the mark it was refused for a project whose entry stands in line 1."""
    rc, out = contract(tmp_path, mark + GOOD + TABLE)
    assert rc == 0 and "(1 §5 rows) — contract clean" in out, out


@pytest.mark.parametrize("line", ["REL" + M + "EVANCE: Memory = SUPER", " " + M + "RELEVANCE: Memory = SUPER"],
                         ids=["in the word", "after a blank"])
def test_control_a_mark_inside_a_line_stays(tmp_path, line):
    assert contract(tmp_path, line + "\n" + GOOD + TABLE)[0] == 0


def rollup(box, name, text):
    put(box / "root" / name, text)
    rc, out, err = run("actionable_rollup.py", "--out", box / "out.md", VIDEO_ROOT=box / "root")
    assert (rc, err) == (0, ""), out + err
    rows = [re.split(r" *\| *", line) for line in (box / "out.md").read_text(encoding="utf-8").splitlines() if line.startswith("| **")]
    return {row[1].strip("*"): (row[2], row[6]) for row in rows}, out


@MARKS
def test_a_table_behind_a_mark_is_in_the_rollup(tmp_path, mark):
    items, out = rollup(tmp_path, "research/results/RESULT_a.md", mark + HEAD + "| uv | GET | Memory |\n" + mark + "| ruff | VET | Memory |\n")
    assert items == {"uv": ("GET", "a"), "ruff": ("VET", "a")} and "left out" not in out, out


@MARKS
def test_the_first_video_of_a_ledger_keeps_its_name_behind_a_mark(tmp_path, mark):
    items, _out = rollup(tmp_path, "video/ACTIONABLE_ITEMS_LEDGER.md", mark + "# First video\n\n" + HEAD + "| uv | GET | Memory |\n")
    assert items == {"uv": ("GET", "First video")}


@MARKS
def test_the_prover_drops_an_entry_behind_a_mark(tmp_path, mark):
    """The entry is read now, so the mutation that takes it away has to find it as well."""
    fixture = put(tmp_path / "f.md", mark + "RELEVANCE: Memory = NONE\n" + GOOD.replace("RELEVANCE: Memory = LOW\n", "") + TABLE
                  + "\nhttps://youtu.be/dQw4w9WgXcQ\n")
    out = run("guard/teeth_prover.py", "--fixture", fixture)[1]
    assert re.search(r"HAS_TEETH +drop-one-relevance-line ", out), out


ROWS = pytest.mark.parametrize("row", ["| x\u2028" + M + "RELEVANCE: Memory = y | GET | Memory |\n",
                                       "| x | GET | Memory\x85RELEVANCE: Memory |\n"], ids=["a mark after U+2028", "U+0085"])


@ROWS
def test_the_prover_takes_no_piece_of_a_table_row_for_an_entry(tmp_path, row):
    """A report line ends at a line break, not at U+2028. The cut row was a second fault, and the verdict was OVERBROAD."""
    fixture = put(tmp_path / "f.md", GOOD + "\n" + HEADING + "\n" + HEAD + row + "\nhttps://youtu.be/dQw4w9WgXcQ\n")
    out = run("guard/teeth_prover.py", "--fixture", fixture)[1]
    assert re.search(r"HAS_TEETH +drop-one-relevance-line ", out), out


@ROWS
@pytest.mark.parametrize("end", ["\n", "\r", "\r\n"], ids=["LF", "CR", "CRLF"])
def test_the_prover_takes_the_entry_with_its_line_end_and_nothing_else(row, end):
    """Asked directly: the command reads its fixture with every line end as LF."""
    entry = "RELEVANCE: Memory = LOW\n"
    whole, rest = (text.replace("\n", end) for text in (GOOD + TABLE + row, GOOD.replace(entry, "") + TABLE + row))
    assert whole != rest and teeth_prover._drop_one_relevance_line(whole) == rest


# --- a document in a tree that the scrub arm scans -----------------------------------------------------------

ENCODINGS = {"utf-8": lambda text: text.encode("utf-8"), "utf-16-le": lambda text: text.encode("utf-16-le"),
             "utf-16-be": lambda text: text.encode("utf-16-be"), "a byte that is not utf-8": lambda text: text.encode("utf-8") + b"\xe9\n"}


@MARKS
@pytest.mark.parametrize("before", ["", "quagga\n"], ids=["line 1", "a later line"])
@pytest.mark.parametrize("encoding", ENCODINGS)
def test_a_rule_for_the_start_of_a_line_matches_behind_a_mark(tmp_path, encoding, before, mark):
    overlay = put(tmp_path / "o.txt", "^zebra\n")
    rc, out, err = scrub(tmp_path, ENCODINGS[encoding](before + mark + "zebra\n"), overlay)
    assert (rc, err) == (1, "") and "a.md:%d [private-material/overlay:1] " % (2 if before else 1) in out, out


@MARKS
def test_a_rule_for_the_start_matches_behind_a_mark_in_an_encoded_line_and_in_a_name(tmp_path, mark):
    overlay = put(tmp_path / "o.txt", "^zebra 7\n")
    put(tmp_path / "tree" / (mark + "zebra 7.txt"), "x\n")
    rc, out, err = scrub(tmp_path, mark + "zebra%207\n", overlay)
    assert (rc, err) == (1, "") and "a.md:1 [private-material/overlay:1] " in out, out
    assert ":0 [private-material/overlay:1] NAME-ARM" in out, out


@pytest.mark.parametrize("rule, text, status", [
    ("^zebra", " " + M + "zebra\n", 0), ("^zebra", "x" + M + "zebra\n", 0), ("^" + M + "zebra", M + "zebra\n", 1),
    ("^" + M + "zebra", "zebra\n", 0), ("^zebra", M + "a zebra\n", 0), ("zebra", "zeb" + M + "ra\n", 0),
    ("^zebra", M + "zeb" + M + "ra\n", 0)],
    ids=["after a blank", "before the word", "a rule with the mark", "that rule, no mark", "another first word", "inside the word",
         "in front and inside"])
def test_control_a_line_is_still_read_as_it_is_written(tmp_path, rule, text, status):
    assert scrub(tmp_path, text, put(tmp_path / "o.txt", rule + "\n"))[0] == status


SEEN = "\u00ef\u00bb\u00bf"                      # what a mark looks like when it is read as latin-1, here written as text


@pytest.mark.parametrize("rule, text, status", [
    ("^" + SEEN + "zebra", M + SEEN + "zebra\n", 1), ("^" + SEEN + "zebra", M + M + SEEN + "zebra\n", 1),
    ("^zebra", M + SEEN + "zebra\n", 0), ("^" + SEEN + "zebra", SEEN + "zebra\n", 1), ("^zebra", M + M + "zebra\n", 1)],
    ids=["a mark and the characters", "two marks and the characters", "the characters are text",
         "control, the characters alone", "control, marks alone"])
def test_a_mark_does_not_take_the_visible_characters_with_it(tmp_path, rule, text, status):
    rc, out, err = scrub(tmp_path, text, put(tmp_path / "o.txt", rule + "\n"))
    assert (rc, err, "a.md:1 [private-material/overlay:1] " in out) == (status, "", bool(status)), out


PLANTS = [line[len("PLANT: "):].partition("] ") for line in
          (REPO / "guard/tests/fixtures/scrub_plant.txt").read_text(encoding="utf-8").splitlines() if line.startswith("PLANT: ")]


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_control_the_shipped_rules_find_their_plants_behind_a_mark(tmp_path, encoding):
    """No shipped rule begins with `^`. Every plant in line 1 is found, before the change as well."""
    assert len(PLANTS) > 20
    for number, (_tag, _end, text) in enumerate(PLANTS):
        put(tmp_path / "tree" / ("%02d.md" % number), ENCODINGS[encoding](M + text + "\n"))
    rc, out, err = run("guard/scrub_arm.py", "--root", tmp_path / "tree")
    assert (rc, err) == (1, "")
    for number, (tag, _end, text) in enumerate(PLANTS):
        assert "%02d.md:1 %s] " % (number, tag) in out, (encoding, text)
