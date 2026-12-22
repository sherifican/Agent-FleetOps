"""Gate for the RELEVANCE lines of guard/research_properties.py: an entry is one line, and reading them is linear."""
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
    assert p["relevance_lines_present"].value == () and p["relevance_values_valid"].value == ()


def test_a_missing_rating_is_not_taken_from_the_line_below():
    """The prose below was reported as the rating."""
    p = extract(RELEVANCE.replace("Memory = LOW", "Memory =") + "\nUnclear.\n")
    assert p["relevance_values_valid"].value == ()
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
