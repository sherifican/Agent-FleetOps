"""Literal contract pins; runtime controls independently test the stated boundaries."""
import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def read(rel):
    path = (REPO / rel).resolve()
    assert path.is_relative_to(REPO)
    return path.read_text(encoding="utf-8")


def normalized(text):
    return " ".join(text.split())


def section(rel, heading):
    text = read(rel)
    assert text.count(heading + "\n") == 1
    tail = text.split(heading + "\n", 1)[1]
    level = len(heading.split(" ", 1)[0])
    return re.split(r"^#{1," + str(level) + r"} ", tail, maxsplit=1, flags=re.M)[0]


def p2_region(destination):
    if destination == "module":
        doc = ast.get_docstring(ast.parse(read("guard/mutation_harness.py")))
        assert doc
        return normalized(doc)
    return normalized(section("guard/README.md", "## What fail-closes without private data — deliberately"))


@pytest.mark.parametrize("destination", ["module", "readme"])
def test_p2_observation_contract_text(destination):
    region = p2_region(destination)
    expected = (
        "At the start of a full run, `git status --porcelain` is observed. The comparison with a second observation at the end "
        "happens only when execution reaches it and both observations succeeded; it compares porcelain output, not file bytes. "
        "`--verify-anchors`, unknown `--only` IDs, an unavailable initial observation, a failed baseline, and an uncaught exception "
        "raised before the comparison end the run without it; an unavailable final observation is not compared. After a "
        "successful initial observation, a failed baseline aborts with exit 2 before mutations and takes no final Git status observation."
    )
    assert region.count(expected) == 1
    assert region.count("An unavailable initial or final Git status observation exits 2; an unavailable final observation still prints the scoreboard and any accumulated integrity errors.") == 1
    if destination == "module":
        assert "asserted byte-identical" not in region


@pytest.mark.parametrize("destination", ["module", "readme"])
def test_p2_exit3_contract_text(destination):
    region = p2_region(destination)
    assert "When both Git status observations succeed but their porcelain outputs differ, exit 3 is returned before the scoreboard and before any accumulated integrity errors are printed, including target-match, restored-control, and final-sweep errors." in region
    if destination == "module":
        assert "Exit: 0 all killed · 1 at least one SURVIVED (or ABSTAINED/ANOMALY/ERROR) · 2 harness integrity failure or unavailable Git observation · 3 observed working-tree status changed" in region
        assert "working tree modified (should be impossible)" not in region
    else:
        assert "A failed baseline aborts before mutations; a failed restored or final control is an integrity error (exit 2 unless the successful Git status observations differ)." in region
        assert "is an integrity error (exit 2)." not in region


@pytest.mark.parametrize("destination", ["module", "readme"])
def test_p2_worktree_contract_text(destination):
    assert p2_region(destination).count("The full mutation-harness run requires a Git worktree; `--verify-anchors` does not.") == 1


def test_p2_ng2_cross_sweep_text():
    region = p2_region("module")
    assert 'Every SURVIVED mutation is additionally swept against every other guard in GUARDS, so the report can distinguish "vacuous here, caught elsewhere" from "no guard would have noticed".' in region
    assert "the other five guards" not in region
