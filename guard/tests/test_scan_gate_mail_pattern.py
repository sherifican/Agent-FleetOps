"""The scanner's pattern for private mail addresses: linear time, and the same findings as before.

The pattern had no left boundary, so a long run of allowed characters without an "@" was read again from each
of its characters. Every address here is put together at run time, because the repository test scans this file.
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

MAIL = dict(scan_gate.PERSONAL_SHAPES)["email"]
OLD = re.compile(r"[a-zA-Z0-9._%+-]+@(gmail|proton|outlook|yahoo)\.[a-z]{2,}")
HOST = "@gmail.com"


@pytest.mark.parametrize("unit", ["a", "a.", "9", "+-", "_%"])
def test_the_time_for_a_run_without_an_at_sign_grows_with_the_run(unit):
    """Growth, not speed: for eight times the text a linear pass needs about 8 times the time, a quadratic one 64."""
    def best(size):
        times, text = [], unit * (size // len(unit))
        for _ in range(5):
            started = time.perf_counter()
            assert MAIL.search(text) is None
            times.append(time.perf_counter() - started)
        return min(times)
    grown = best(40000) / best(5000)
    assert grown < 25


def _first(pattern, line):
    found = pattern.search(line)
    return found and (found.span(), found.group())


def test_control_the_first_match_in_a_line_is_the_one_the_old_pattern_found():
    """The scanner asks for the first match only. All short lines of these parts, and longer ones at random."""
    parts = ["a", "Z", ".", "@", HOST, " ", "\u00e9"]
    lines = ["".join(t) for k in range(6) for t in itertools.product(parts, repeat=k)]
    rng = random.Random(4)
    more = parts + ["%", "+", "-", "_", "9", "@yahoo.co", "@proton.", "@outlook.x", "@Gmail.com", "\u212a", "\t", "<", "mailto:"]
    lines += ["".join(rng.choices(more, k=rng.randint(5, 12))) for _ in range(40000)]
    hits = 0
    for line in lines:
        assert _first(MAIL, line) == _first(OLD, line), ascii(line)
        hits += MAIL.search(line) is not None
    assert hits > 5000


def test_control_a_scan_reports_the_same_lines_with_either_pattern(tmp_path, monkeypatch):
    """One finding for each line and one for the name, also with two addresses in a line."""
    monkeypatch.setattr(scan_gate, "_load_identity_terms", lambda: ["synthetic" + "fixture" + "person"])
    lines = ["a" + HOST, "clean", "a" * 3000 + HOST, "\u00e9a.b" + HOST + "X" + HOST, "<a" + HOST + ">, b" + HOST,
             "@" + HOST, HOST, "a@" + "example.com", "a" + HOST.upper()]
    (tmp_path / ("a" + HOST + ".md")).write_text("\n".join(lines), encoding="utf-8")
    new = scan_gate.scan(str(tmp_path))
    assert [(line, name, surface) for _, line, _, name, surface in new] == [
        (0, "email", "name"), (1, "email", "content"), (3, "email", "content"), (4, "email", "content"),
        (5, "email", "content")]
    monkeypatch.setattr(scan_gate, "PERSONAL_SHAPES",
                        [(name, OLD if name == "email" else p) for name, p in scan_gate.PERSONAL_SHAPES])
    assert scan_gate.scan(str(tmp_path)) == new
