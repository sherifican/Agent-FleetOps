"""Pins on seven sentences that state what the honesty stop gate does and does not prove.

Each pin is a whole sentence, or a whole clause up to a semicolon. It must occur exactly once in its file, starting a
paragraph or following a full stop or semicolon. Runs of whitespace inside a paragraph count as one space, so moving
a line break between words changes nothing; changing, adding or removing a word fails the pin that names the sentence.
These are documentation checks: they do not run the gate, and they do not see a contradicting sentence added elsewhere.

All pins sit in one test so the collected-test totals written into the documentation stay correct. The failure message
lists the pins that failed by name.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = "guard/honesty_stop_gate.py"          # its module docstring only
SPEC = "specs/honesty-stop-gate.md"
SKILL = "skills/honesty-stop-gate/SKILL.md"
README = "guard/README.md"

CLAIM_TRUTH = ("The gate checks recorded probe credit within the declared identity and claim-scan envelope; it does "
               "not establish claim truth.")
PINS = [
    ("gate-only-json-true-skips", GATE,
     "Only JSON boolean `stop_hook_active: true` is never blocked: the scan runs for the stage record alone, with empty stdout and status 0."),
    ("gate-does-not-establish-truth", GATE, CLAIM_TRUTH),
    ("gate-exit-0-is-not-receipt", GATE,
     "neither exit 0 nor a selected block proves the harness received or honored the response;"),
    ("spec-does-not-establish-truth", SPEC, CLAIM_TRUTH),
    ("spec-install-json-true-on-reentry", SPEC,
     'A supported harness supplies an object containing `transcript_path`, honors `{"decision": "block", "reason": …}'
     "`, and sets JSON boolean stop_hook_active: true on re-entry."),
    ("spec-only-exact-true-skips", SPEC,
     "Only an exact-true re-entry is let through; if a continuation keeps a blocking claim and sends a non-true flag, the gate "
     "blocks again, so validate both the first invocation and continuation on the adopting harness."),
    ("skill-json-true-on-reentry", SKILL,
     "The hook's contract is Claude-Code-shaped: the harness must invoke Stop, supply a JSON object with "
     "transcript_path, honor a delivered decision:block response, and set JSON boolean stop_hook_active: true on "
     "re-entry."),
]


def _paragraphs(relative):
    text = (ROOT / relative).read_text(encoding="utf-8")
    if relative.endswith(".py"):
        text = ast.get_docstring(ast.parse(text)) or ""
    # A blank line or a Markdown heading line ends a paragraph.
    return [" ".join(block.split()) for block in re.split(r"\n[ \t]*\n|^#+ .*$", text, flags=re.MULTILINE)]


def _occurrences(sentence, paragraphs):
    pattern = re.compile(r"(?:^|(?<=[.;] ))" + re.escape(sentence) + r"(?= |$)")
    return sum(len(pattern.findall(paragraph)) for paragraph in paragraphs)


def test_red_contract_sentences_and_public_measurement_label():
    failed = [f"{name}: found {count} times in {relative}, expected once" for name, relative, sentence in PINS
              if (count := _occurrences(sentence, _paragraphs(relative))) != 1]

    # The measurement in the observation table is described in public words, not by an internal run label (spelled in
    # two parts here so that a search for the label finds nothing in this tree).
    rows = [line for line in (ROOT / README).read_text(encoding="utf-8").splitlines()
            if line.startswith("| guard/honesty_stop_gate.py | Stop | Claude Code 2.1.310 |")]
    if len(rows) != 1 or "four Stop payloads reached a probe hook" not in rows[0]:
        failed.append(f"measurement-row: expected one row describing the payload measurement in {README}, got {rows}")
    failed += [f"measurement-label: internal label in {README}" for row in rows if "HOST" "CHECK" in row]
    assert failed == [], "\n".join(failed)
