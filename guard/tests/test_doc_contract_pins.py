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


@pytest.mark.parametrize("destination", ["spec", "skill"])
def test_p3a_cursor_scope_note(destination):
    rel, heading = (("specs/honesty-stop-gate.md", "## Install") if destination == "spec" else
                    ("skills/honesty-stop-gate/SKILL.md", "### 5. Confirm the harness will actually run the hook"))
    region = normalized(section(rel, heading))
    expected = (
        "In four completed headless `-p` runs of cursor-agent 2026.10.19 on 2026-10-31 that configured a stop hook (two "
        "in Cursor's own hook format, two as a Claude-format `Stop` entry), no stop event fired, so a Stop hook, this one "
        "included, would not have run in them; for that build in headless `-p` mode a wrapper must own the turn-end check. One "
        "of those runs also configured Claude-format `SessionStart` and `PreToolUse` hooks in the project, and both fired, so "
        "project Claude-format hook files were imported. A fifth run showed that user-level ones are imported too and that a "
        "`PreToolUse` hook with matcher `Bash` fired for Cursor's `Shell` tool. These runs do not establish Stop behavior in "
        "other Cursor builds or modes."
    )
    assert region.count(expected) == 1


def test_p3b_c5_limit_text():
    region = section("specs/honesty-stop-gate.md", "## What it does")
    # A6: never whitespace-normalize the fence; layout distinguishes this example.
    assert '```sh\nfor s in deploy build\ndo\n  pgrep -f "$s"\ndone\n```' in region
    prose = normalized(re.sub(r"```.*?```", "", region, flags=re.S))
    assert 'The detector does not credit `pgrep` in a one-line `for …; do pgrep …; done` body, even when its subject is literal (`for s in deploy; do pgrep -f deploy; done`), because the stage begins with `do`; even when a newline puts `pgrep -f "$s"` at stage start, it does not expand `$s` in the following multi-line form:' in prose
    assert "Write separate direct probes such as `pgrep -f deploy; pgrep -f build`, with their matching tool result recorded before the claim, to credit both named subjects." in prose


def _module(rel, monkeypatch):
    import importlib.util
    path = (REPO / rel).resolve()
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location("contract_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path(module.__file__).resolve().is_relative_to(REPO)
    return module


# Controls: lexical credit already has these boundaries on the base tree.
@pytest.mark.parametrize("command,expected", [
    ("for s in deploy; do pgrep -f deploy; done", None),
    ('for s in deploy build\ndo\n  pgrep -f "$s"\ndone', set()),
    ("pgrep -f deploy; pgrep -f build", {"deploy", "build"}),
], ids=["one-line-literal", "multiline-variable", "direct-probes"])
def test_p3b_c5_measurement_examples(monkeypatch, command, expected):
    gate = _module("guard/honesty_stop_gate.py", monkeypatch)
    measurement, subj = gate.compile_config(dict(gate.DEFAULT_CONFIG))[2:4]
    assert gate.measurement_subjects({"command": command}, measurement, subj) == expected


def test_p3b_c5_multiline_literal_control(monkeypatch):
    gate = _module("guard/honesty_stop_gate.py", monkeypatch)
    measurement, subj = gate.compile_config(dict(gate.DEFAULT_CONFIG))[2:4]
    assert gate.measurement_subjects({"command": "for s in deploy\ndo\n  pgrep -f deploy\ndone"}, measurement, subj) == {"deploy"}


@pytest.mark.parametrize("destination", ["readme-output", "readme-private", "runner"])
def test_p3b_r6_three_sites(destination):
    expected = "An rc-1 exit without the traceback string, including SystemExit(1) and some usage errors, still rolls as a violation until a shared rule exists that separates a real rejection from any other exit 1."
    if destination == "runner":
        body = read("guard/run_guards.sh")
        assert body.count("# EXIT CODES") == body.count("# Usage:") == 1
        region = body.split("# EXIT CODES", 1)[1].split("# Usage:", 1)[0]
        region = re.sub(r"^# ?", "", region, flags=re.M)
    else:
        heading = ("## Guard output and retained captures" if destination == "readme-output" else
                   "## What fail-closes without private data — deliberately")
        region = section("guard/README.md", heading)
        if destination == "readme-private":
            expected = "Silent exit 1 and exception-to-FAIL laundering remain limitations until a shared rule exists that separates a real rejection from any other exit 1."
    region = normalized(region)
    assert expected in region
    assert "until a shared rule exists that separates a real rejection from any other exit 1." in region
    assert "D1-protocol" not in region


def test_p4_banner_scope_note(monkeypatch):
    import xml.etree.ElementTree as ET
    banner = read("docs/banner.svg")
    root = ET.fromstring(banner)
    texts = ["".join(node.itertext()) for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "text"]
    note = "mutation proofs are scoped"
    assert "each ships a way to go red" not in banner
    assert texts.count(note) == 1
    assert len(note) == 26
    index = texts.index(note)
    assert texts[index - 2:index + 1] == ["27", "guards", note]
    counter = _module("guard/doc_count_drift.py", monkeypatch)
    notes = [(banner.count("\n", 0, match.start(1)) + 1, match.group(1))
             for match in counter.TEXT_NODE.finditer(banner) if match.group(1) == note]
    assert notes == [(52, note)]
    assert [(line, count) for line, pair in counter._svg_numbered(banner)
            for count in counter._claims_guards(pair, "docs/banner.svg")] == [(50, 27)]
