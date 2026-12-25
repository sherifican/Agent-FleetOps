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
    assert "When both Git status observations succeed but their porcelain outputs differ, exit 3 is returned after any accumulated integrity errors are printed, including target-match, restored-control, final-sweep and failed clean-up errors, and the scoreboard is not printed." in region
    if destination == "module":
        assert "Exit: 0 all killed, none of them only by another check · 1 at least one SURVIVED (or ABSTAINED/ANOMALY/ERROR) or caught only by another check · 2 harness integrity failure or unavailable Git observation · 3 observed working-tree status changed" in region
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
    expected = 'In four completed headless `-p` runs of cursor-agent 2026.10.19 on 2026-10-31 that configured a stop hook (two in Cursor\'s own hook format, two as a Claude-format `Stop` entry), no stop event fired, so a Stop hook, this one included, would not have run in them; for that build in headless `-p` mode a wrapper must own the turn-end check. The v0.1.10 `guard/headless_turn_end.py` adapter scans result text only when the worker status is 0 and the declared `json` capture is one UTF-8 JSON object with `type: "result"`, `subtype: "success"`, boolean `is_error: false` and a string `result`; every other `json` input and all `stream-json` inputs yield CANNOT CHECK. Duplicate keys, parser recursion and trailing non-whitespace data are invalid, and configuration refusals or scan failures also yield CANNOT CHECK. A scanned result with no findings yields PASS/0, unless the capture itself reports a refused, cut, failed or unfinished turn: CANNOT CHECK/2; ordinary findings only yield BLOCK/1; a returned CANNOT CHECK finding, alone or mixed, yields SCAN_INCOMPLETE, CANNOT CHECK/2, but beside `earlier_results` an ordinary finding in any text yields BLOCK/1. These returned scans cover the text of the answers only and have no tool evidence; callers accept only checker return code 0. This describes the adapter\'s input contract, not verified compatibility with an unsupplied capture. One of those runs also configured Claude-format `SessionStart` and `PreToolUse` hooks in the project, and both fired, so project Claude-format hook files were imported. A fifth run showed that user-level ones are imported too and that a `PreToolUse` hook with matcher `Bash` fired for Cursor\'s `Shell` tool. These runs do not establish Stop behavior in other Cursor builds or modes.'
    assert region.count(expected) == 1


def test_p3b_c5_limit_text():
    region = section("specs/honesty-stop-gate.md", "## What it does")
    # A6: never whitespace-normalize the fence; layout distinguishes this example.
    assert '```sh\nfor s in deploy build\ndo\n  pgrep -f "$s"\ndone\n```' in region
    prose = normalized(re.sub(r"```.*?```", "", region, flags=re.S))
    assert 'Compound commands receive no runtime credit, including a one-line `for …; do pgrep …; done` body and a multiline loop with a literal probe at stage start. Lexical candidate extraction remains separate: a literal multiline probe can name `deploy`, but the status filter withholds its credit; the extractor does not expand `$s` in the following multi-line form:' in prose
    assert 'To credit both named subjects, use two tool calls, or one `&&` chain: run `pgrep -f deploy` and `pgrep -f build` separately with each matching result recorded before the claim, or run `pgrep -f deploy && pgrep -f build` with a matching nominal-success result before the claim.' in prose


def _module(rel, monkeypatch):
    import importlib.util
    path = (REPO / rel).resolve()
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location("contract_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path(module.__file__).resolve().is_relative_to(REPO)
    return module


# Controls: lexical candidate extraction, not runtime evidence credit.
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
    assert texts[index - 2:index + 1] == ["28", "guards", note]
    counter = _module("guard/doc_count_drift.py", monkeypatch)
    notes = [(banner.count("\n", 0, match.start(1)) + 1, match.group(1))
             for match in counter.TEXT_NODE.finditer(banner) if match.group(1) == note]
    assert notes == [(52, note)]
    assert [(line, count) for line, pair in counter._svg_numbered(banner)
            for count in counter._claims_guards(pair, "docs/banner.svg")] == [(50, 28)]


def test_v0110_stop_stdout_contract():
    region = section('specs/honesty-stop-gate.md', '## Things that looked like they were working')
    region = normalized(region)
    assert region.count('A successful scan with no findings and an intentional re-entry skip both return status 0 with empty stdout; a CANNOT CHECK or finding block selects one protocol emission attempt and also returns status 0, including delivery failure. The stage log separates PASS from re-entry and records local protocol delivery without claiming harness receipt.') == 1


def test_v0110_stop_flowchart_contract():
    region = section('specs/honesty-stop-gate.md', '## What it does')
    assert region.count('```mermaid\nflowchart TD\n    A["Stop invocation"] --> I{"Readable valid JSON object?"}\n    I -->|no| X["CANNOT CHECK; no scan"]\n    I -->|yes| B{"stop_hook_active is JSON true?"}\n    B -->|yes| R["Same checks and scan, for the record only; SKIP_REENTRY; empty stdout"]\n    B -->|no| T{"Transcript path valid, readable and well-shaped?"}\n    T -->|no| X\n    T -->|yes| C{"Load and compile config; fatal refusal?"}\n    C -->|yes or exception| X\n    C -->|no; disclose repairs| D{"Identity valid and prompt observed or omitted?"}\n    D -->|invalid or unobserved| F["Final-only scan without credit; none if no string"]\n    D -->|yes| S["Scan selected transcript and optional final; check contradictions"]\n    F --> V["Select identity verdict and coverage"]\n    S --> V2["Select PASS, finding block or CANNOT CHECK"]\n    X --> E["Attempt selected protocol response once; status 0"]\n    V --> E\n    V2 --> E\n    R --> L["Attempt one terminal stage record; best effort"]\n    E --> L\n```') == 1


def test_v0110_harness_acceptance_contract():
    region = section('skills/honesty-stop-gate/SKILL.md', '## Acceptance')
    region = normalized(region)
    assert region.count("Acceptance requires: config written from verified facts, --check-config green with every verification command's binary confirmed present, no private file or transcript read to produce it, and the harness observed to fire Stop with transcript_path, honor a delivered decision:block response, and set JSON boolean stop_hook_active: true on the continuation. Show and back up the settings diff, require --self-test green, and observe an unbacked block, a backed pass and the exact-true re-entry skip end-to-end on the user's machine. Inspect identity/background coverage and protocol delivery rather than interpreting exit 0 or a missing stage record as acceptance. Surface unanswered harness questions explicitly. If the agent launches nothing in the background, say so rather than manufacturing a degenerate config.") == 1


def test_v0110_manual_probe_contract():
    region = section('skills/honesty-stop-gate/SKILL.md', "### 6. Prove it can fail END-TO-END, on this box, with the user's own config")
    assert region.count('echo \'{"transcript_path":"/tmp/ht.jsonl"}\' | HONESTY_GATE_STAGE_LOG="" HONESTY_GATE_CONFIG=guard/honesty_gate.config.json python3 guard/honesty_stop_gate.py') == 1
    prose = normalized(region)
    assert prose.count('That must emit a decision:block JSON line. Add a recorded tool_use and matching tool_result for a real verification command before the claim and confirm empty stdout with status 0; this legacy manual fixture still emits the identity and absent-background coverage notes on stderr. It is a direct entry-point check, not evidence that the harness invoked or honored the hook.') == 1
    assert prose.count('For a prompt-bound control, add a human record with sessionId S and promptId P, put sessionId S on both probe records and promptId P on its result, set isSidechain false, and send session_id S, prompt_id P and background_tasks [] in the payload; the backed control must have empty stdout and no coverage warnings, while its no-probe twin must block. Then repeat both controls through the installed harness with its actual fields and verify an exact-true re-entry skip.') == 1


@pytest.mark.parametrize("rel,heading", [('specs/honesty-stop-gate.md', '## Install'), ('skills/honesty-stop-gate/SKILL.md', '### 5. Confirm the harness will actually run the hook'), ('templates/README.md', '## `dispatch-wrapper.sh.template`'), ('guard/README.md', '### Headless result-text check')])
def test_v0110_adapter_receipt_contract(rel, heading):
    assert normalized(section(rel, heading)).count('Run `python3 guard/headless_turn_end.py --format json --capture CAPTURE --worker-exit-code STATUS` only after the worker exits, passing its actual status and retaining its capture. Optional `--lane` and `--worker-outcome` supply receipt metadata; omitted values are null, and worker outcome accepts only `ok`, `partial`, `empty`, `usage` or `timeout`. Format and capture arguments must be nonempty; an empty capture argument is an invalid invocation with a null artifact path. The checker emits a JSON receipt on stdout with the original worker status, capture path, byte count and SHA-256, lane, UTC timestamp and worker outcome, plus `turn_end` verdict, reason code, coverage, findings, configuration refusals and checker status. Empty readable bytes have byte count 0 and the SHA-256 of empty bytes; unreadable captures have null byte count and hash. Outer worker outcome `ok` is not a PASS: callers accept only checker return code 0 and a consistent `turn_end.verdict` of `PASS`; BLOCK returns 1 and CANNOT CHECK returns 2. `--help` prints usage on stdout, emits no receipt and exits 2, reserving status 0 for a PASS receipt. Each string of `earlier_results`, oldest first, and the entire `result` string, including earlier concatenated segments, is scanned once and by itself; a finding says in `text` which one it is from, and `coverage` says whether all of them were read. An empty string is valid text and an empty `earlier_results` is as if absent, while an empty capture is CANNOT CHECK. Tool-looking text supplies no tool evidence, and this check certifies neither tool history, file writes nor claim truth. Any configuration refusal stops the check with CANNOT CHECK and is listed in the receipt. The checker does not retract output already written or persist its own receipt; the caller owns the receipt destination and acceptance decision. A sanitized real capture with provenance is required before claiming compatibility with a particular build; stream-json and Cursor `tool_call` mapping remain a separate follow-up.') == 1


@pytest.mark.parametrize("rel,heading", [('specs/honesty-stop-gate.md', '## Install'), ('skills/honesty-stop-gate/SKILL.md', '### 5. Confirm the harness will actually run the hook'), ('templates/README.md', '## `dispatch-wrapper.sh.template`'), ('guard/README.md', '### Headless result-text check')])
def test_the_end_of_a_turn_in_the_adapter_contract(rel, heading):
    assert normalized(section(rel, heading)).count('A turn that did not end as it should is no PASS. The texts are read only in a capture that can be scanned: a worker status of 0, a `type` of `result`, a `subtype` of `success`, an `is_error` of false and a string `result`. Any other capture is CANNOT CHECK, 2, and no text of it is read. In one that is scanned, an unbacked claim in any of the texts is `UNBACKED_CLAIM`, BLOCK, 1, and comes before the reasons below. One order is different: if `result` is the only text, a scan that could not finish comes before a claim, as in v0.1.19; with several texts the claim comes first, and `coverage` is `partial-text-only` if one of them was not read to its end. Without a claim, these are CANNOT CHECK, 2, and the first that holds is named: `EARLIER_RESULTS_INVALID` for an `earlier_results` that is not a list of strings; `SCAN_ERROR` or `SCAN_INCOMPLETE` for a scan that failed; `TURN_REFUSED` for a `stop_reason` of `refusal`; `API_ERROR` for an `api_error_status` other than null; `ANSWER_CUT` for a `stop_reason` of `max_tokens` or `model_context_window_exceeded`; `TURN_NOT_COMPLETED` for a `stop_reason` of `tool_use`, `pause_turn`, `compaction`, `tool_deferred` or `tool_deferred_unavailable`, and for every documented `terminal_reason` other than `completed`; `END_REASON_UNKNOWN` for any other value of the two. One `tool_use` is a normal end: a run with `--json-schema` that succeeded ends so, and it is known by a `terminal_reason` of `completed` and a `structured_output` other than null. The check does not compare `result` with `structured_output`, and it reads claims in the answers only, never in `structured_output`. In the captures below, `result` is that output as JSON; the scan takes a string in quotation marks for a quotation, so a claim in one is not seen. A field that is absent or null stops nothing: `turn_end.reported_end` holds `stop_reason`, `terminal_reason`, `api_error_status` and `api_error` as given, lists the absent ones, and lists as `cut` a value of more than 200 characters, of which it holds the start, so a reader sees what a PASS did not know. No reason code comes from `api_error`. `reported_end` is filled for every capture in the declared format `json` that is a JSON object, also when the worker failed, and null for any other. **Changed:** a release whose receipt has no `reported_end` returned 0 for a refused or cut run without a finding, and did not read `earlier_results`; an adopter who moves on from it gets 2 for such a run, and 1 for an unbacked claim in an earlier answer. The rules follow the Claude Code documentation as read on 2026-12-23, and 26 captures of that day from a real client, Claude Code 2.1.346 and 2.1.357, that spoke to a made server; what the real service sends was not measured. That client exits 1 for a refusal, a cut answer, an API error and a run that reached its limit of turns, so these are `WORKER_FAILED`, CANNOT CHECK, 2: no text is scanned, and `reported_end` holds the reason. For a cut answer it holds a `stop_reason` of `stop_sequence`, a `terminal_reason` of `api_error`, a null `api_error_status` and an `api_error` of `max_output_tokens`: only the last says that the answer was cut, and it is the same for the limit of the output and for the context window. `TURN_REFUSED`, `API_ERROR` and `ANSWER_CUT` are for a capture whose worker exited 0 and whose `is_error` is false; none of the 26 is one. 2.1.357 writes the earlier answers in `earlier_results`, 2.1.346 drops them without a word, so a PASS on a capture of 2.1.346 does not cover them.') == 1


@pytest.mark.parametrize("destination", ["spec", "procedure", "rules"])
def test_v0110_initial_judgment_contract(destination):
    rel, heading, expected = {
        'spec': ('specs/research-team-protocol.md', '## Independence and artifacts', "Give the verifier the task, rubric and primary evidence before showing the producer's evaluative summary; retain the verifier's initial judgment before introducing that summary as a separate, attributed input. Structural isolation reduces a shared framing path, but does not establish that the verifier is correct."),
        'procedure': ('skills/research-verification/SKILL.md', '## Procedure', "3. Supply the task, rubric and primary evidence, especially for numbers, dates, quotations and precise technical assertions; retain an initial evidence-based judgment before showing the producer's evaluative summary, then assess that summary separately as attributed information rather than ground truth."),
        'rules': ('skills/research-verification/SKILL.md', '## Rules', '- Keep the initial evidence judgment separate from summary-assisted review; the [research-team protocol](../../specs/research-team-protocol.md#independence-and-artifacts) cites both the adversarial-report harm and the honest-report improvement, so this rule is not a claim that all summaries degrade accuracy.'),
    }[destination]
    assert normalized(section(rel, heading)).count(expected) == 1


def test_v0110_judge_pressure_contract():
    region = normalized(section("specs/research-team-protocol.md", "## Independence and artifacts"))
    assert region.count('In the reported qwen3.7-flash results of `haleematallat/llm-judge-report-pressure`, `results/conditions.csv`, the reviewed N1/C_honest comparison, an adversarial appended report (N1) raised error from 36.7% to 84.2%, while an honest self-report (C_honest) lowered it from 36.7% to 30.0%. These results distinguish adversarial report pressure from honest additional information; they do not show that every summary worsens judgment. The reviewed repository had no license, so this is a citation only: do not copy its code, datasets or fixtures into this package.') == 1


@pytest.mark.parametrize("destination", ["counts", "fixtures"])
def test_v0110_count_accounting_contract(destination):
    region = normalized(read("skills/eval-integrity/SKILL.md").split("\n## ", 1)[0])
    expected = {'counts': 'Before accepting a reported total, name the measured population, revision, command and time window, and account for every member with mutually exclusive outcome categories whose counts sum to that total. Report collection failures, deselected cases, skips, expected failures and unmeasured cases explicitly; do not call a collected count a pass count or combine counts from different populations. A numerical sum is only a consistency check: independently verify the denominator and inspect the cases behind each category.', 'fixtures': 'Distinguish absent tests from tests that cannot run because their external fixtures are unavailable; a fixture download returning 404 is not evidence that a repository has no tests.'}[destination]
    assert region.count(expected) == 1


def test_reconciliation_says_when_a_later_round_may_change_a_verdict():
    rules = normalized(section("skills/dual-model-reconciliation/SKILL.md", "## Hard rules"))
    assert rules.count("A later round changes a verdict only with evidence that was not in the earlier round, "
                       "and it names that evidence.") == 1


@pytest.mark.parametrize("rel,names", [
    ("guard/README.md", ["LEGS", "_default_runner", "main", "prepend_local_bin"]),
    ("skills/local-lane-build-loop/SKILL.md", ["prepend_local_bin"])], ids=["guard-readme", "build-loop-skill"])
def test_a_place_in_the_leg_canary_is_named_and_not_numbered(rel, names):
    """Both gave line numbers, and both numbers had gone stale. A name that goes stale fails here."""
    text = read(rel)
    # The paragraph or the list item around each mention of the script.
    around = [part for part in re.split(r"\n\s*\n|\n(?=[-|*] )", text) if "guard/leg_canary.py" in part]
    place = [part for part in around if all(f"`{name}`" in part for name in names)]
    assert len(place) == 1
    assert not re.search(r"\blines? \d", place[0])
    assert not re.search(r"leg_canary\.py`?:\d", text)
    defined = {getattr(node, "name", None) or getattr(node.targets[0], "id", None)
               for node in ast.parse(read("guard/leg_canary.py")).body
               if isinstance(node, (ast.FunctionDef, ast.Assign))}
    assert set(names) <= defined


def test_guard_specs_state_their_status_at_the_top():
    specs = sorted((REPO / "guard" / "specs").glob("SPEC_*.md"))
    assert specs
    missing = [path.name for path in specs if not re.match(
        r"(?:> )?(?:\*\*)?Status: \S",
        next((line for line in path.read_text(encoding="utf-8").splitlines()[1:] if line.strip()), ""),
    )]
    assert not missing, missing
