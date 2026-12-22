"""Gate for the RELEVANCE lines of guard/research_properties.py and check_leg_contract.py: one line, linear time."""
import random
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import check_leg_contract as clc  # noqa: E402
from guard.research_properties import _relevance_pairs, extract  # noqa: E402

RELEVANCE = "\n".join(f"RELEVANCE: {p} = {'LOW' if p == 'Memory' else 'NONE'}" for p in clc.PROJECTS) + "\n"


@pytest.mark.parametrize("text", [
    "RELEVANCE:\nMemory\n=\nHIGH\n", "RELEVANCE: Memory =\nHIGH\n", "RELEVANCE: Memory\n= HIGH\n",
    "RELEVANCE:\n\nMemory = HIGH\n", "RELEVANCE: Memory =\r\nHIGH\r\n", "RELEVANCE: Memory =\rHIGH\r",
])
def test_parts_on_several_lines_are_no_entry(text):
    """ACTIONABLE_ADDENDUM.md asks for each verdict "on its own line". The pattern joined these to Memory=HIGH."""
    p = extract(text)
    assert p["relevance_lines_present"].value == ()
    assert p["relevance_values_valid"].value == (re.split("[\r\n]", text)[0],)


def test_a_missing_rating_is_not_taken_from_the_line_below():
    """The prose below was reported as the rating."""
    p = extract(RELEVANCE.replace("Memory = LOW", "Memory =") + "\nUnclear.\n")
    assert p["relevance_values_valid"].value == ("RELEVANCE: Memory =",)
    assert p["relevance_lines_present"].detail == "missing RELEVANCE lines for: Memory"


def test_an_unfinished_line_does_not_hide_the_entry_below():
    assert _relevance_pairs("RELEVANCE:\nRELEVANCE: Memory = LOW\n") == [("Memory", "LOW")]


@pytest.mark.parametrize("end", ["\n", "\n\n\n", "\r\n", "\n \t\n"])
def test_control_entries_on_lines_of_their_own_are_read(end):
    """Green before and after."""
    assert _relevance_pairs("RELEVANCE: Memory = LOW" + end + " RELEVANCE:Fleet-Ops=high " + end) == [
        ("Memory", "LOW"), ("Fleet-Ops", "high")]


def test_entries_divided_by_a_lone_carriage_return_are_read():
    """A line end by LINE_END, like everywhere else in the module."""
    assert _relevance_pairs("RELEVANCE: Memory = LOW\rRELEVANCE: Fleet-Ops = HIGH\r") == [
        ("Memory", "LOW"), ("Fleet-Ops", "HIGH")]


def test_control_a_single_line_is_read_as_the_pattern_read_it():
    """Green before and after: the pattern that was replaced, over one line at a time."""
    old = re.compile(r"^\s*RELEVANCE:\s*(.+?)\s*=\s*(\S+)\s*$", re.MULTILINE)
    parts = ["RELEVANCE:", "RELEVANCE:", "RELEVANCE", " ", " ", "\t", "\u00a0", "\x85", "\u2028", "\x0c", "=", "=", "Memory",
             "Memory", "Fleet-Ops", "memory", "LOW", "HIGH", "HIGH.", "**", "\u00e9", "|"]
    rng, hits = random.Random(3), 0
    for _ in range(40000):
        line = "".join(rng.choices(["", "RELEVANCE: "], [1, 3]) + rng.choices(parts, k=rng.randint(0, 7)))
        wanted = [(m[1].strip(), m[2].strip()) for m in old.finditer(line) if m[1].strip() in clc.PROJECTS]
        assert _relevance_pairs(line) == wanted, ascii(line)
        hits += bool(wanted)
    assert hits > 200


@pytest.mark.parametrize("make, size", [
    (lambda n: "\n" * n, 8000), (lambda n: "RELEVANCE:" + " " * n, 100),
    (lambda n: "RELEVANCE: Memory" + " " * n + "x", 1000), (lambda n: "RELEVANCE: Memory" + "=x" * n + " y", 1000),
], ids=["blank lines", "blanks after the word", "blanks after the project", "equals signs"])
def test_the_time_for_relevance_lines_grows_with_the_text(make, size):
    """Growth, not speed: for eight times the text a linear pass needs about 8 times the time, a quadratic one 64."""
    def best(text):
        times = []
        for _ in range(5):
            started = time.perf_counter()
            _relevance_pairs(text)
            times.append(time.perf_counter() - started)
        return min(times)
    grown = best(make(8 * size)) / best(make(size))
    assert grown < 25


# --- the contract checker reads the same entries ------------------------------------------------------------

S5 = "\n## §5 — ACTIONABLE ITEMS\n\nNONE — nothing here.\n"


def _check(tmp_path, text):
    path = tmp_path / "RESULT_x.md"
    path.write_bytes((text + S5).encode("utf-8"))
    return clc.check(str(path))[1]


def _seen(tmp_path, text):
    """The entries for the six projects each reader saw. It names those with a rating outside the vocabulary in full,
    the checker in capitals."""
    named = [re.match(r"RELEVANCE (.*): '(.*)' is not one of", v) for v in _check(tmp_path, text)]
    checker = {"%s=%s" % m.groups() for m in named if m and m[1] in clc.PROJECTS}
    properties = [entry.partition("=") for entry in extract(text + S5)["relevance_values_valid"].value
                  if not entry.startswith("RELEVANCE:")]        # that is a line which is no entry
    return sorted(checker), sorted({"%s=%s" % (p, r.upper()) for p, _, r in properties})


@pytest.mark.parametrize("text, entries", [
    pytest.param("RELEVANCE: Memory = RA\nRELEVANCE: Fleet-Ops = RB\n", ["Fleet-Ops=RB", "Memory=RA"], id="ordinary"),
    pytest.param("RELEVANCE: Memory = RA\r\nRELEVANCE: Fleet-Ops = RB\r\n", ["Fleet-Ops=RB", "Memory=RA"], id="CRLF"),
    pytest.param("RELEVANCE: Memory = RA\rRELEVANCE: Fleet-Ops = RB\r", ["Fleet-Ops=RB", "Memory=RA"], id="lone CR"),
    pytest.param("\n \n\t\n" * 50 + "  RELEVANCE:Memory=RA  \n\n\n\nRELEVANCE: Fleet-Ops =\tRB", ["Fleet-Ops=RB", "Memory=RA"],
                 id="blank runs"),
    pytest.param("RELEVANCE:\nMemory\n=\nRA\n", [], id="several lines"),
    pytest.param("RELEVANCE:\r\nMemory = RA\r\n", [], id="several lines, CRLF"),
    pytest.param("RELEVANCE: Memory\r= RA\r", [], id="several lines, lone CR"),
    pytest.param("RELEVANCE: Memory =\nRELEVANCE: Fleet-Ops = RB\n", ["Fleet-Ops=RB"], id="unfinished above a good one"),
    pytest.param("RELEVANCE:\nRELEVANCE: Memory = RA\n", ["Memory=RA"], id="bare word above a good one"),
    pytest.param("RELEVANCE: Memory = RA because\nRELEVANCE: Memory = R.B\n", ["Memory=R.B"], id="more than a rating"),
])
def test_both_readers_see_the_same_entries(tmp_path, text, entries):
    assert _seen(tmp_path, text) == (entries, entries)


def test_both_readers_see_the_same_entries_in_generated_texts(tmp_path):
    parts = ["RELEVANCE:", "RELEVANCE: ", "Memory", "Fleet-Ops", " = ", "=", "RA", "RB.", " ", "\n", "\n", "\r\n", "\r", "\n\n",
             " ", " ", "RELEVANCE: Memory = RC", "**", "x"]
    rng, seen = random.Random(8), 0
    for _ in range(8000):
        text = "".join(rng.choices(parts, k=rng.randint(1, 12)))
        checker, properties = _seen(tmp_path, text)
        assert checker == properties, ascii(text)
        unread = [entry[:60] for entry in extract(text + S5)["relevance_values_valid"].value if entry[:10] == "RELEVANCE:"]
        named = {v[6:].rpartition("' is no entry")[0] for v in _check(tmp_path, text) if " is no entry " in v}
        assert named == set(unread), ascii(text)
        seen += bool(checker)
    assert seen > 500


GOOD = RELEVANCE.splitlines()


@pytest.mark.parametrize("line", ["RELEVANCE: Memory =\nHIGHER", "RELEVANCE: Memory\n= HIGHER", "RELEVANCE:\nMemory = HIGHER",
                                  "RELEVANCE: Memory = HIGHER than usual", "RELEVANCE: = LOW"])
def test_an_unfinished_line_beside_good_ones_stays_a_violation(tmp_path, line):
    """All six entries are there. Without a finding of its own such a line would turn this report clean."""
    first = line.split("\n")[0]
    assert _check(tmp_path, "\n".join([line] + GOOD)) == [
        "line '%s' is no entry — expected `RELEVANCE: <Project> = <RATING>`, alone on one line" % first]


@pytest.mark.parametrize("line", ["RELEVANCE: Memory =\nBAD", "RELEVANCE:\nMemory = BAD", "RELEVANCE: Memory = BAD idea",
                                  "RELEVANCE: = LOW"])
@pytest.mark.parametrize("place", [0, 3, 6])
def test_an_unfinished_line_beside_good_ones_is_not_valid_in_the_properties(line, place):
    """All six entries are there, and all three properties were satisfied. The checker names the line."""
    p = extract("\n".join(GOOD[:place] + [line] + GOOD[place:]) + S5)
    first = line.split("\n")[0]
    assert p["relevance_lines_present"].ok and p["relevance_calibrated"].ok
    assert (p["relevance_values_valid"].ok, p["relevance_values_valid"].value, p["relevance_values_valid"].detail) == (
        False, (first,), "RELEVANCE lines that are no entry: " + first)


def test_a_bad_rating_and_an_unfinished_line_are_both_named():
    p = extract(RELEVANCE + "RELEVANCE: Memory = BAD\n  RELEVANCE: Fleet-Ops =  \n")["relevance_values_valid"]
    assert (p.ok, p.value) == (False, ("Memory=BAD", "RELEVANCE: Fleet-Ops ="))
    assert p.detail == ("ratings outside the vocabulary: Memory=BAD; "
                        "RELEVANCE lines that are no entry: RELEVANCE: Fleet-Ops =")


def test_a_report_with_only_an_unfinished_line_is_not_told_that_it_has_none(tmp_path):
    found = _check(tmp_path, "RELEVANCE:\n")
    assert len(found) == 2 and found[0].startswith("line 'RELEVANCE:' is no entry")
    assert found[1] == "RELEVANCE lines missing for: " + ", ".join(clc.PROJECTS)


def test_only_the_six_projects_calibrate_a_report(tmp_path):
    high = RELEVANCE.replace("LOW", "HIGH").replace("NONE", "HIGH")
    for more in ("", "RELEVANCE: Some thing = LOW\n", "RELEVANCE: Other = LOW\n"):
        found = _check(tmp_path, high + more)
        assert len(found) == 1 and found[0].startswith("every project rated HIGH"), found


def test_control_the_checker_answers_as_before_for_ordinary_lines(tmp_path):
    """Green before and after. The dotless i has I as its capital, and is no letter of HIGH."""
    assert _check(tmp_path, RELEVANCE) == [] and _check(tmp_path, RELEVANCE.replace("NONE", "none")) == []
    assert _check(tmp_path, "") == ["NO `RELEVANCE:` verdict lines at all — §3b omitted entirely"]
    assert _check(tmp_path, RELEVANCE.replace("RELEVANCE: Memory = LOW\n", "")) == ["RELEVANCE lines missing for: Memory"]
    assert _check(tmp_path, RELEVANCE.replace("LOW", "BAD")) == [
        "RELEVANCE Memory: 'BAD' is not one of HIGH/MED/LOW/NONE"]
    assert _check(tmp_path, RELEVANCE + "RELEVANCE: Other = BAD\n") == [
        "RELEVANCE Other: 'BAD' is not one of HIGH/MED/LOW/NONE"]
    assert _check(tmp_path, RELEVANCE.replace("LOW", "hıgh")) != []


def test_the_time_of_the_checker_for_blank_lines_grows_with_the_text(tmp_path):
    """Growth, not speed, as above."""
    def best(size):
        times = []
        for _ in range(3):
            started = time.perf_counter()
            assert _check(tmp_path, RELEVANCE + "\n" * size) == []
            times.append(time.perf_counter() - started)
        return min(times)
    grown = best(64000) / best(8000)
    assert grown < 25
