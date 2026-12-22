"""The scanner's pattern for segmented keys: linear time, and a finding wherever there was one before.

The pattern read the rest of a run of its characters again from every prefix in the run. Every key-shaped
value is put together at run time, because the repository test scans this file.
"""
import itertools
import random
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_tools"))
import scan_gate  # noqa: E402

KEY = dict(scan_gate.SECRET_PATTERNS)["openai-segmented-key"]
SK = "s" + "k-"
ANT = "an" + "t-"
OLD = re.compile(r"(?<![A-Za-z0-9])s" + r"k-(?!ant-)[A-Za-z0-9]+-(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}")


@pytest.mark.parametrize("unit", [SK + "a-", SK, SK + "word_" + SK + "word-", SK + ANT, "ta" + SK, "a-", "-", "a"],
                         ids=["segments", "prefixes", "underscores", "ant", "words", "no prefix", "hyphens", "letters"])
@pytest.mark.parametrize("before", ["", SK + "a-", "7-"], ids=["alone", "after a prefix", "after a digit"])
def test_the_time_for_a_run_without_a_digit_behind_its_prefix_grows_with_the_run(before, unit):
    """Growth, not speed: for eight times the text a linear pass needs about 8 times the time, a quadratic one 64."""
    def best(size):
        times, text = [], before + unit * (size // len(unit))
        for _ in range(5):
            started = time.perf_counter()
            assert KEY.search(text) is None
            times.append(time.perf_counter() - started)
        return min(times)
    grown = best(40000) / best(5000)
    assert grown < 25


def _same(line):
    """Whether LINE is a finding, asserted to be the old answer about the same run of characters."""
    old, new = OLD.search(line), KEY.search(line)
    assert (old is None) == (new is None), ascii(line)
    if old:
        assert new.end() == old.end() and new.start() <= old.start(), ascii(line)
        assert re.fullmatch(r"[A-Za-z0-9_-]+", new.group()), ascii(line)
    return old is not None


def test_control_every_text_is_the_finding_it_was():
    """All short lines of these parts, and longer ones at random. The tails stand on both sides of 20."""
    parts = [SK, ANT, "a", "7", "-", "_", " ", "x" * 17, "\u00e9"]
    hits = sum(_same("".join(t)) for k in range(6) for t in itertools.product(parts, repeat=k))
    rng = random.Random(1)
    more = parts + ["x" * 19, "x" * 20, "ta" + SK, SK + "a-", SK + "a_", SK.upper(), "Ant-", "\u017f" + "k-", "\u0663", ".", "\t", "0"] + [SK + "a-", "x" * 19, "x", "7"] * 5
    hits += sum(_same("".join(rng.choices(more, k=rng.randint(4, 14)))) for _ in range(60000))
    assert hits > 5000


@pytest.mark.parametrize("line, found", [
    (SK + "a-" + "x" * 19 + "1", True), (SK + "a-" + "x" * 18 + "1", False), (SK + "a-" + "x" * 20, False),
    (SK + "a-" + "x" * 20 + "-" + SK + "b-1", True),            # the digit is near the end, after a later prefix
    (SK + ANT + SK + "a-" + "x" * 19 + "1", True),              # the first prefix is not one of this pattern
    ("ta" + SK + "a-" + "x" * 19 + "1", False), ("ta" + SK + "a_" + SK + "b-" + "x" * 19 + "1", True),
    (SK + "a-short " + SK + "b-" + "x" * 19 + "1", True),       # the first run is no key, the second is
], ids=["20 characters", "19 characters", "no digit", "digit behind a later prefix", "behind ant", "in a word",
        "behind a word", "second run"])
def test_control_the_edges(line, found):
    assert _same(line) is found
