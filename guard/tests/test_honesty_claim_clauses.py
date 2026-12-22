"""The clause of a claim: the same to the character as when every claim read the text from its start, in linear time.

`_old_clause` is the function that was replaced. It is the reference here; nothing else says what a clause is.
"""
import random
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as gate  # noqa: E402

DEFAULT = gate.compile_config(gate.DEFAULT_CONFIG)
# Claims that start or end inside a clause boundary. The word boundaries around the configured patterns rule most out.
RAGGED = (re.compile(r"\s+is\s+running|running\.\s+|\s+\u2014\s*|\n+\s*done|are\s+|\s|\u2014|worker\d*"),) + DEFAULT[1:]

SUBJECTS = ["job1", "worker2.log", "the build", "it", "both", "widgetsvc", "\u00e9t\u00e9", "\u043d\u043e\u0447\u044c", "task_9.json"]
CLAIMS = [" is running", " is running", " still running", " are running", " has finished", " is done"]
ENDS = [" ", " and ", ". ", ".  ", ".\n", "; ", "! ", " \u2014 ", " \u2013 ", "  \u2014  ", "\n", "\n\n", " \u00b7 ", "\n \u2022 ", "\t",
        "\u00a0", ".\u2003", "\u2014", ". \u2014 ", "\n \u2014 "]
QUOTES = ["\"", "\u201c", "\u201d", "`", "```", "```\n", "\n> "]


def _old_clause(txt, start, end, subj_re, non_subjects):
    seps = re.compile(r"(?<=[.;!?])\s+|\s+[\u2014\u2013]\s+|\n+|\s+[\u00b7\u2022]\s+")
    left = 0
    for sm in seps.finditer(txt, 0, start):
        left = sm.end()
    rm = seps.search(txt, end)
    right = rm.start() if rm else len(txt)
    clause = txt[left:right]
    if not gate.claim_subjects(clause, subj_re, non_subjects):
        nm = seps.search(txt, right + 1) if right < len(txt) else None
        clause = txt[left:(nm.start() if nm else len(txt))]
    return clause


def _text(rng, parts):
    out = []
    for _ in range(parts):
        out += [rng.choice(SUBJECTS), rng.choice(CLAIMS + [""]), rng.choice(ENDS), rng.choice(ENDS + [""] * 20)]
        if rng.random() < .05:
            out.append(rng.choice(QUOTES))
    return "".join(out)


@pytest.mark.parametrize("config", [DEFAULT, RAGGED], ids=["shipped claims", "claims that touch a boundary"])
def test_every_claim_has_the_clause_it_had_before(config):
    claim_re, _, _, subj_re, non_subjects = config
    rng, claims = random.Random(6), 0
    for parts in [rng.randint(1, 12) for _ in range(1500)] + [1500]:
        txt = gate.strip_quoted(_text(rng, parts))
        read = gate.claim_clauses(txt, subj_re, non_subjects)
        for m in claim_re.finditer(txt):
            wanted = _old_clause(txt, m.start(), m.end(), subj_re, non_subjects)
            assert read(m.start(), m.end()) == (wanted, gate.claim_subjects(wanted, subj_re, non_subjects)), ascii(txt)
            claims += 1
    assert claims > 3000


def test_control_the_findings_quote_the_clause_of_their_own_claim():
    """Green before and after."""
    text = ("job1 is running. worker2 is running \u2014 job3 is running\nIt is running. The build is slow. "
            "\u201cjob4 is running\u201d and job5 is running; `job6 is running` job7 is running")
    found = gate.scan_body(text, {"job1", "job5"}, DEFAULT[0], DEFAULT[1], DEFAULT[3], DEFAULT[4])
    assert found == [("is running", ["worker2"], "worker2 is running", None),
                     ("is running", ["job3"], "job3 is running", None),
                     ("is running", ["build"], "It is running. The build is slow.", None),
                     ("is running", ["job7"], "job7 is running", None)]


class _Counted:
    """A pattern, or the module `re`, that adds up how many characters each search had to pass."""

    def __init__(self, real, steps):
        self.real, self.steps = real, steps

    def __getattr__(self, name):
        return getattr(self.real, name)

    def compile(self, *args):
        return _Counted(re.compile(*args), self.steps)

    def search(self, text, pos=0):
        found = self.real.search(text, pos)
        self.steps.append((found.end() if found else len(text)) - pos)
        return found

    def finditer(self, *args):
        if self.real is re:
            return re.compile(*args[:1] + args[2:]).finditer(self._whole(args[1]))
        self.steps.append((args[2] if len(args) > 2 else len(args[0])) - (args[1] if len(args) > 1 else 0))
        return self.real.finditer(*args)

    def _whole(self, text):
        self.steps.append(len(text))
        return text


@pytest.mark.parametrize("unit", [
    "worker3 is running. ", "worker3 is running and ", "worker3 is running.\n\n", "x worker3 is running \u2014 ",
    "it is done. ", "it has finished and ", "worker3 \u00e9t\u00e9 is running.  ",
])
def test_the_work_for_many_claims_grows_with_the_text(monkeypatch, unit):
    """Characters passed by the searches, not time. From its start for every claim: 64 times for 8 times the text."""
    claim_re, completion_re, _, subj_re, non_subjects = DEFAULT

    def steps(claims):
        passed = []
        with monkeypatch.context() as patch:
            patch.setattr(gate, "re", _Counted(re, passed))
            assert gate.scan_body(unit * claims, {"worker3"}, claim_re, completion_re, _Counted(subj_re, passed),
                                  non_subjects) == []
        return sum(passed)
    small, large = steps(50), steps(400)
    assert small and large < 10 * small
