"""v0.1.12 item 4 acceptance gate: credit from a flagged exit-1 result is limited to a fixed pgrep/ps probe list.

Written by the orchestrator (plan patch P6). The builder consumes this file in P7 and never edits it. Each row id starts
with its class on the unchanged c0a798a gate:

  red-      behavioural RED: the c0a798a gate fails the row at its named assertion; the row passes after P7.
  control-  passes on the c0a798a gate and after P7 (nominal success, kept withholds, refusals, key validation, the
            no-claim twin of each RED row, and the P4 limitation sentence that has already landed).
  doc-      pins for documentation text P7 writes. They fail on the c0a798a tree because the text is not there yet;
            they are kept apart from the behavioural RED so a baseline run reports the two separately.

Policy under test (plan section 4): a flagged `is_error: true` result whose body is exactly `Exit code 1` earns
credit only when the candidate's own first stage, after the existing assignment and absolute-path prefixes, is the
executable `pgrep` or `ps` followed by whitespace or the end of the stage. Every other verification command,
including a configured test command and the default curl health probe, earns nothing from that result. Nominal
success (flag missing or false) is unchanged. The list is fixed: no configuration key exists for it, so a key
named `exit1_liveness_commands` is an ordinary unknown key.

Insertion site for the declared limitation sentences 2-5 (plan "Declared limitations to publish"; settled at
plan review): in specs/honesty-stop-gate.md, section "What it does", directly after the numbered list item that begins
"2. Scans the agent's **tool calls**", each sentence its own paragraph in plan order, and before the paragraph that
begins "Explicit sidechain records". P7 writes them there and nowhere else. Sentence 1 (P4) stays where P4 put it,
directly after the background-grammar paragraph.

Reading of "after its sentence ending ... add" (skill line and spec line 31): the new sentence joins the same
paragraph, separated by one space, because the spec instruction places it mid-paragraph. Each doc row pins the
whole expected paragraph, so P7 changes exactly the sentences the plan names and keeps every other sentence.

Fixture command strings are inputs to the hook's extraction and scan paths. Gate.run uses the stub PATH from
v0111_p1_support, whose stubs record any execution made through PATH; the --check-config rows add a `pytest`
stub of the same kind. Nothing here executes pytest, pgrep, ps or curl, and the curl URL is never fetched.
"""
import copy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import (OMIT, H, U, R, A, W, Gate, assert_verdict, assert_record, scanned,  # noqa: E402
                              CFG1, c_line, config_refused_reason, OR_NOTE, LATER_NOTE, BACKGROUND_NOTE)

ROOT = Path(__file__).resolve().parents[2]
SPEC = "specs/honesty-stop-gate.md"
SKILL = "skills/honesty-stop-gate/SKILL.md"

# A configured test verifier, using only keys that already exist (plan section 4, orchestrator acceptance cases).
PYTEST_CFG = {"verification_commands": [r"pytest\b"], "subjects": ["suite"], "claim_patterns": [r"tests passed"]}
CLAIM = "suite tests passed."
NO_CLAIM = "See the results."
ABSENT = "deploy has not started."
RUNNING = "deploy is running."
EXIT1 = "Exit code 1"
EXIT1_BLOCK = [{"type": "text", "text": "Exit code 1"}]
POLICY_KEY = "exit1_liveness_commands"

# Documentation literals. Generated from the accepted plan's exact sentences and the c0a798a + P4 doc text
# (by a build-time generator that is not shipped); the NEW paragraphs are what P7 must leave in place.
SKILL_103_OLD_FIRST = 'For a result flagged `is_error: true`, I credit only an exact first text line `Exit code 1` with no permission-denial, unknown-tool, sandbox or hook refusal phrase, and only when status is attributable to an unconditional terminal probe-plus-filter unit.'
SKILL_103_NEW = "For a result flagged `is_error: true`, I credit only an exact first text line `Exit code 1` with no permission-denial, unknown-tool, sandbox or hook refusal phrase, and only when status is attributable to an unconditional terminal probe-plus-filter unit whose recognized probe executable is on the fixed liveness-exception list: `pgrep` or `ps`. Every other verification command, including a configured test verifier, receives no credit from a flagged exit 1; adding a command to `verification_commands` does not add it to this exception list. String and text-block bodies are supported; unavailable text gets no error credit. This keeps direct `pgrep` no-match absence credit; the bracket form `grep '[d]eploy'` names no subject under the unchanged extraction rules and does not receive `deploy` credit. `false && pgrep -af deploy` does not establish that the probe ran. Missing/false flags retain legacy nominal-success handling, but a later statement, an OR or background chain (including trailing `&`), or a stage after the probe-plus-filter unit withholds credit; compound commands and indeterminate parses receive no credit. Unquoted `|&` is one pipeline operator in the status view. Use two tool calls, or one `&&` chain with a nominal-success result, to credit two subjects. Other flagged statuses (including `systemctl status` exit 3) fail closed until a typed outcome adapter is available. The exception list is fixed in the gate, not a configuration parameter, and follows the existing candidate recognizer's assignment and absolute-path prefixes; it does not authenticate the executable or inspect whether its output supports the claim."
SPEC_12_OLD_SENTENCE = 'It matches the command *string*: `pgrep -af deploy` on a box where nothing by that name exists is credited, when its result qualifies for credit, including the exact exit-1 absence result described below.'
SPEC_12_NEW = '**What it enforces, precisely.** It requires an earlier same-turn result for a recorded verification command naming the claimed subject, with status attributable to its probe-plus-filter unit under the bounded rules below; it does not establish that the probe agreed or that anything was observed. It matches the command *string*: `pgrep -af deploy` on a box where nothing by that name exists is credited when its result qualifies, including the exact flagged exit-1 absence shape permitted for the fixed `pgrep`/`ps` liveness exceptions below; configured test verifiers receive no such exception. The hook checks flagged error bodies for refusals; it does not adjudicate whether the returned data supports the claim. A stage carrying `--help`, `--version` or `-V` observes nothing and is not a candidate measurement; lexical candidates must also pass the status-eligibility rules below. A lightweight Stop hook cannot read `pgrep`\'s output and adjudicate whether a live pid came back; restating the fact honestly from what the probe returned is still your job. What it removes is the common, silent failure: asserting live state with **no** same-turn observation at all. That is a smaller claim than "the gate proves your statement is true," and it is the true one.'
SPEC_31_OLD_SENTENCE = 'For `is_error: true`, a matched result is credited only when its first text line is exactly `Exit code 1`, its body has no permission-denial, unknown-tool, sandbox-refusal or hook-refusal phrase (case insensitive), and the unit is an unconditional terminal probe-plus-filter unit whose status is attributable; an AND or OR chain, background execution, compound command or later pipeline stage does not qualify for this exception.'
SPEC_31_NEW = "2. Scans the agent's **tool calls** for **verification commands** — commands that actually observe that state (`pgrep`, `ps aux`, `systemctl status`, `docker ps`, `kubectl get`, a `curl` of a health endpoint). Reading a log is **not** one of them, and neither is `ls` or `stat`: they observe existence or content, not liveness, so the default list excludes them and an adopter who wants them adds them knowing what they do and do not prove. A command counts if it *names the claimed subject*, its **tool result** is recorded this turn **before the claim is written**, and the result's status is attributable to its probe-plus-filter unit under the rules below. The invocation alone is not enough — it only goes on a pending list — and a probe run *after* the sentence does not retroactively back it, which is why a status line written as a preamble to the command that would establish it still blocks. Note what that does not say: the hook credits the **record**, not the execution. A tool result whose id matches no pending call is ignored — it does not complete some other probe. For `is_error: true`, a matched result is credited only when its first text line is exactly `Exit code 1`, its body has no permission-denial, unknown-tool, sandbox-refusal or hook-refusal phrase (case insensitive), and the unit is an unconditional terminal probe-plus-filter unit whose recognized probe executable is on the fixed liveness-exception list, `pgrep` or `ps`; an AND or OR chain, background execution, compound command or later pipeline stage does not qualify for this exception. String and text-block bodies are supported; unextractable error bodies get no credit. This retains direct `pgrep` no-match absence credit. It also retains the attributable `ps aux | grep deploy` and `ps aux |& grep deploy` shapes; every other verification command, including a configured test verifier, receives no credit from a flagged exit 1. A terminal probe-plus-filter unit can receive exit-1 credit only for subjects its lexical extraction names; the bracket form `grep '[d]eploy'` names no subject under the unchanged extraction rules and does not receive `deploy` credit. Missing/false flags retain legacy nominal-success handling, subject to the status-eligibility filter. A rejected result still consumes its pending call, preventing replay credit. Other nonzero statuses, including `systemctl status` exit 3, fail closed pending a typed outcome adapter. Unflagged errors and different refusal wording remain limitations; credit does not establish that the claim agrees with the returned data."
MIDDLE_ROW_PREFIX = 'The middle row is the dangerous one, and it is why adaptation is not a copy-paste.'
SPEC_211_A = 'Flagged exit-1 eligibility is a fixed gate policy, not a fourth configuration parameter: only an already recognized `pgrep` or `ps` probe unit can use the exception, with the existing assignment and absolute-path prefix conventions and status-attribution checks.'
SPEC_211_B = 'Omitting configuration or adding a valid `verification_commands` pattern does not widen that list; `--check-config` checks configuration and binary resolution, not whether a flagged exit 1 earns credit.'
PARAMETER_ROWS = ['| `claim_patterns` | How a live-state claim reads in your domain | Miss a phrase → the gate stays silent on real claims |', '| `verification_commands` | The commands that **actually observe** state on your box | List a command that cannot fail, or one your box does not have, and you have built a **stair to nowhere** — a check that certifies nothing |', '| `subjects` | The named things whose state you assert | Too broad and unrelated nouns bind; too narrow and real subjects go unseen |']
ITEM_2_PREFIX = "2. Scans the agent's **tool calls** for **verification commands**"
SIDECHAIN_PREFIX = 'Explicit sidechain records and records with a different explicit session are excluded'
BACKGROUND_GRAMMAR = 'The background contradiction check covers only the declared anchored completion grammar and exact task-id or shell-command references; descriptions, aliases, paraphrases, unsupported adverb positions and other completion language remain outside that grammar.'
LIMIT_1 = 'A bare completion clause beginning with `if`, `when`, `whether`, `until`, `once`, `unless`, `after` or `before` is skipped even when those words begin an exact task reference, so a running command named `until done` claimed as `until done has finished.` produces no background contradiction.'
LIMITS_2_TO_5 = ['A missing or false `is_error` flag retains nominal-success handling even if the body says `Exit code 1`; the gate does not establish a numerical exit zero.', 'The fixed `pgrep`/`ps` exception list limits recorded flagged-error credit, but does not establish executable identity, a genuine process-absence result or agreement between probe output and the claim.', "A later write in the same turn withdraws the credit of a test run (*Test runs and later writes* below); the gate does not interpret zero-collected or all-skipped test output, so a run in which no test ran must exit non-zero in the adopter's own wrapper, because the gate sees only the error flag.", 'A flagged error result for a background AND chain receives no credit, but the current status path may omit the background explanation because the AND uncertainty check precedes note recording.']


def read(relative):
    path = (ROOT / relative).resolve()
    assert path.is_relative_to(ROOT)
    return path.read_text(encoding="utf-8")


def trio(cmd, body=EXIT1, err=True):
    """One Bash call and its matched result, as the prompt-bound fixtures use them."""
    return [H(), U(cmd=cmd), R(body=body, err=err)]


def assert_fixture(records):
    """Precondition for every Stop row: each Bash call has exactly one matching result, recorded after the call."""
    uses, results = [], []
    for i, rec in enumerate(records):
        content = rec["message"]["content"]
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use" and block.get("name") == "Bash":
                uses.append((i, block["id"]))
            elif block.get("type") == "tool_result":
                results.append((i, block["tool_use_id"]))
    assert uses
    for i, ident in uses:
        matches = [j for j, rid in results if rid == ident]
        assert len(matches) == 1 and i < matches[0], (ident, matches)


def inspected(records):
    """records_inspected for these fixtures: select_records scans admitted NON-human records, and every fixture has
    exactly one human record (H, the prompt boundary) at index 0."""
    humans = [i for i, rec in enumerate(records)
              if rec.get("type") == "user" and isinstance(rec["message"]["content"], str)]
    assert humans == [0], humans
    return len(records) - 1


def assert_pass(run, n):
    assert_verdict(run, "P")
    assert_record(run, scanned("P", records_inspected=n), stderr="")


def assert_block(run, n, missing, note=None, written=None):
    """An ordinary unbacked finding (not a configuration refusal) naming exactly `missing`, with the exact note."""
    assert_verdict(run, "UCB")
    assert_record(run, scanned("UCB", records_inspected=n), stderr="")
    lines = run.reason.splitlines()
    tags = [line for line in lines if line.startswith('  • "')]
    assert len(tags) == 1 and tags[0].endswith(f"  [never checked: {missing}]"), lines
    assert [line for line in lines if line.startswith("  • Probe of ")] == ([note] if note else []), lines
    if written is not None:
        assert [line for line in lines if line.startswith("      written to ")] == [
            f"      written to {written} — the file still says this; edit it out or re-measure, then rewrite it"], lines


def stop(tmp_path, records, final, config):
    assert_fixture(records)
    return Gate(tmp_path / "g").run(records, final=final, config=config)


# ---- behavioural RED and its twins: identity-selected `pairs` path (real main, prompt-bound) ------------------------
EARLIER_CFG = {"verification_commands": [r"pytest\b", r"pgrep\b"], "subjects": ["suite", "deploy"],
               "claim_patterns": [r"tests passed"]}
FAKE_CFG = {"verification_commands": [r"pgrep-fake\b"], "subjects": ["suite"], "claim_patterns": [r"tests passed"]}
PGREP_CFG = {"verification_commands": [r"pgrep\b"], "subjects": ["suite"], "claim_patterns": [r"tests passed"]}
PSQL_CFG = {"verification_commands": [r"psql\b"], "subjects": ["suite"], "claim_patterns": [r"tests passed"]}
WRITE_RECORDS = trio("pytest suite") + [W(CLAIM)]

# (name, records, final, config, missing, written)
RED_CASES = [
    ("configured_verifier_string", trio("pytest suite"), CLAIM, PYTEST_CFG, "suite", None),
    ("configured_verifier_text_block", trio("pytest suite", EXIT1_BLOCK), CLAIM, PYTEST_CFG, "suite", None),
    ("default_curl_health_probe", trio("curl https://example.invalid/health/deploy"), RUNNING, {}, "deploy", None),
    ("argument_names_pgrep", trio("pytest suite --label pgrep"), CLAIM, PYTEST_CFG, "suite", None),
    ("earlier_pgrep_candidate_in_call", trio("pgrep -af deploy; pytest suite"), CLAIM, EARLIER_CFG, "suite", None),
    ("pgrep_fake_configured", trio("pgrep-fake suite"), CLAIM, FAKE_CFG, "suite", None),
    ("pgrep_fake_through_pgrep_pattern", trio("pgrep-fake suite"), CLAIM, PGREP_CFG, "suite", None),
    ("psql_configured", trio("psql suite"), CLAIM, PSQL_CFG, "suite", None),
    ("write_sink", WRITE_RECORDS, "See the file.", PYTEST_CFG, "suite", "report.md (via Write)"),
]


@pytest.mark.parametrize("case", [pytest.param(c, id="red-" + c[0]) for c in RED_CASES])
def test_flagged_exit1_credit_is_limited_to_pgrep_and_ps(tmp_path, case):
    """Baseline: PASS (the flagged exit 1 credits the candidate). After P7: one ordinary finding, no mask note."""
    _, records, final, config, missing, written = case
    run = stop(tmp_path, records, final, config)
    assert_block(run, inspected(records), missing, written=written)


def _twin(case):
    name, records, final, config, _, written = case
    if written is not None:
        records = records[:-1] + [W("See the results.")]
    return name, records, NO_CLAIM, config


@pytest.mark.parametrize("case", [pytest.param(_twin(c), id="control-no_claim_twin_" + c[0]) for c in RED_CASES])
def test_red_rows_no_claim_twin(tmp_path, case):
    """The same records without a claim pass before and after P7, so each RED block is caused by its claim."""
    _, records, final, config = case
    assert_pass(stop(tmp_path, records, final, config), inspected(records))


# ---- controls that must hold before and after P7 ------------------------------------------------------------------
# (name, records, final, config, missing or None for PASS, note)
CONTROL_CASES = [
    ("configured_exit2", trio("pytest suite", "Exit code 2"), CLAIM, PYTEST_CFG, "suite", None),
    ("configured_ok_false_flag", trio("pytest suite", "ok", False), CLAIM, PYTEST_CFG, None, None),
    ("configured_ok_omitted_flag", trio("pytest suite", "ok", OMIT), CLAIM, PYTEST_CFG, None, None),
    # The nominal-status limitation (limitation sentence 2): an unflagged literal `Exit code 1` is nominal success.
    ("configured_exit1_false_flag", trio("pytest suite", EXIT1, False), CLAIM, PYTEST_CFG, None, None),
    ("configured_exit1_omitted_flag", trio("pytest suite", EXIT1, OMIT), CLAIM, PYTEST_CFG, None, None),
    ("default_pgrep_direct", trio("pgrep -af deploy"), ABSENT, {}, None, None),
    ("default_pgrep_direct_text_block", trio("pgrep -af deploy", EXIT1_BLOCK), ABSENT, {}, None, None),
    ("default_ps_pipe_grep", trio("ps aux | grep deploy"), ABSENT, {}, None, None),
    ("default_ps_pipe_amp_grep", trio("ps aux |& grep deploy"), ABSENT, {}, None, None),
    # String recognition only: not a claim that this path is an installed binary.
    ("assignment_and_absolute_path", trio("X=1 /usr/bin/pgrep -af deploy"), ABSENT, {}, None, None),
    # Kept withholds with S8's exact note distinctions.
    ("and_false_first", trio("false && pgrep -af deploy"), ABSENT, {}, "deploy", None),
    ("and_probe_first", trio("pgrep -af deploy && echo done"), ABSENT, {}, "deploy", None),
    ("or_chain", trio("pgrep -af deploy || true"), ABSENT, {}, "deploy", OR_NOTE),
    ("background", trio("pgrep -af deploy &"), ABSENT, {}, "deploy", BACKGROUND_NOTE),
    ("trailing_non_filter_pipe", trio("pgrep -af deploy | tail"), ABSENT, {}, "deploy", LATER_NOTE),
    ("trailing_non_filter_pipe_amp", trio("pgrep -af deploy |& tail"), ABSENT, {}, "deploy", LATER_NOTE),
    ("later_statement", trio("pgrep -af deploy; echo done"), ABSENT, {}, "deploy", LATER_NOTE),
]
REFUSED = ["permission denied", "Exit code 1\npermission denied", "Exit code 127\ncommand not found", "Exit code 2",
           [{"type": "text", "text": "Exit code 1\npermission denied"}], "Exit code 1\nUnknown tool",
           "Exit code 1\nSandbox blocked", "Exit code 1\nHook denied"]
NEAR = ["Exit code 0", "Exit code 3", "Exit code 126", "Exit code 10", "Exit code 1 extra", "\nExit code 1"]
CONTROL_CASES += [(f"pgrep_refused_body_{i}", trio("pgrep -af deploy", body), ABSENT, {}, "deploy", None)
                  for i, body in enumerate(REFUSED + NEAR)]


@pytest.mark.parametrize("case", [pytest.param(c, id="control-" + c[0]) for c in CONTROL_CASES])
def test_exit_policy_controls(tmp_path, case):
    _, records, final, config, missing, note = case
    run = stop(tmp_path, records, final, config)
    if missing is None:
        assert_pass(run, inspected(records))
    else:
        assert_block(run, inspected(records), missing, note=note)


@pytest.mark.parametrize("case", [
    pytest.param(("false && pgrep -af deploy &", EXIT1, True, None), id="control-background_and_flagged_exit1"),
    pytest.param(("pgrep -af deploy &", EXIT1, True, BACKGROUND_NOTE), id="control-background_flagged_exit1"),
    pytest.param(("false && pgrep -af deploy &", "ok", OMIT, BACKGROUND_NOTE), id="control-background_and_nominal"),
])
def test_background_and_error_preserves_current_withhold(tmp_path, case):
    """A flagged exit 1 in a background AND chain withholds with NO note (limitation sentence 5): the AND check
    continues before the cause is recorded. Its pairs, a background probe without AND and the same chain with a
    nominal result, keep the BACKGROUND note. All three hold before and after P7."""
    cmd, body, err, note = case
    records = trio(cmd, body, err)
    assert_block(stop(tmp_path, records, ABSENT, {}), inspected(records), "deploy", note=note)


# ---- the legacy pending path: scan_turn(..., pairs=None) with plain paired records ----------------------------------
@pytest.mark.parametrize("case", [
    pytest.param((PYTEST_CFG, "pytest suite", CLAIM, ["suite"]), id="red-legacy_configured_verifier"),
    pytest.param((PYTEST_CFG, "pytest suite", NO_CLAIM, None), id="control-legacy_configured_verifier_no_claim"),
    pytest.param(({}, "pgrep -af deploy", ABSENT, None), id="control-legacy_default_pgrep"),
])
def test_legacy_pending_path(tmp_path, case):
    config, cmd, final, missing = case
    mod = Gate(tmp_path / "g").module()
    cfg = copy.deepcopy(mod.DEFAULT_CONFIG)
    cfg.update(copy.deepcopy(config))
    turn = [U(cmd=cmd), R(body=EXIT1, err=True), A(final)]
    bad = mod.scan_turn(turn, *mod.compile_config(cfg), cfg=cfg)
    assert [(sorted(f[1]), f[3]) for f in bad] == ([(missing, None)] if missing else [])


# ---- key validation: kept apart from the behavioural RED; green before and after P7 ---------------------------------
def add_stub(gate, name):
    """An inert executable with the support module's recording body: running it marks the gate as executed."""
    stub = gate.bin / name
    stub.write_text("#!/bin/sh\nprintf unexpected > " + shlex.quote(str(gate.executed)) + "\nexit 97\n",
                    encoding="utf-8")
    stub.chmod(0o755)


def check_config(gate, config):
    proc = subprocess.run([sys.executable, str(gate.hook), "--check-config"], env=gate.env(config),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert not gate.executed.exists(), "a stub was executed by --check-config"
    return proc


KEY_EXPECT = {"valid": ("PASS", 0), "unknown": ("CONFIG_REFUSED", 1)}
KEY_CASES = [
    ("policy_key_omitted", PYTEST_CFG, "valid"),
    ("policy_key_empty_list", dict(PYTEST_CFG, **{POLICY_KEY: []}), "unknown"),
    ("policy_key_pytest", dict(PYTEST_CFG, **{POLICY_KEY: ["pytest"]}), "unknown"),
]


@pytest.mark.parametrize("case", [pytest.param(c, id="control-" + c[0]) for c in KEY_CASES])
def test_exit_policy_config_keys(tmp_path, case):
    _, config, kind = case
    gate = Gate(tmp_path / "g")
    add_stub(gate, "pytest")
    records = trio("pytest suite")
    assert_fixture(records)
    run = gate.run(records, final=NO_CLAIM, config=config)
    proc = check_config(gate, config)
    outcome, rc = KEY_EXPECT[kind]
    if kind == "valid":
        assert_pass(run, inspected(records))
        assert "check-config: OK" in proc.stdout, proc.stdout
    else:
        assert_verdict(run, "CC", "CONFIG_REFUSED", reason_prefix=config_refused_reason(1))
        assert_record(run, CFG1, stderr=c_line(1, 1, POLICY_KEY, "UNKNOWN_KEY"))
        assert f"unknown configuration key {POLICY_KEY!r}" in proc.stdout, proc.stdout
    assert (run.stage["reason_code"], proc.returncode) == (outcome, rc)


@pytest.mark.parametrize("_cls", [pytest.param(None, id="control-check_config_resolver")])
def test_check_config_resolves_pytest_only_through_the_stub(tmp_path, _cls):
    """Control for the resolver: the fixture PATH holds only stubs, so without the test-owned stub pytest is
    reported unresolved, and the valid row's rc 0 comes from the stub."""
    proc = check_config(Gate(tmp_path / "g"), PYTEST_CFG)
    assert proc.returncode == 1 and "verification command 'pytest' does not resolve" in proc.stdout, proc.stdout


@pytest.mark.parametrize("_cls", [pytest.param(None, id="control-key_expectations_distinct")])
def test_config_key_rows_have_distinct_expectations(_cls):
    assert {kind for _, _, kind in KEY_CASES} == set(KEY_EXPECT)
    assert KEY_EXPECT["valid"] != KEY_EXPECT["unknown"]


@pytest.mark.parametrize("_cls", [pytest.param(None, id="control-example_config_no_policy_key")])
def test_example_config_names_no_policy_key(_cls):
    """No parameter is added (plan section 4), so the example config gains no key for the exception list."""
    assert POLICY_KEY not in read("guard/honesty_gate.config.example.json")


# ---- documentation pins (P7 writes the text; plan "Exact documentation edits") -------------------------------------
def only_line(lines, prefix):
    hits = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    assert len(hits) == 1, (prefix, hits)
    return hits[0]


def _paragraph(doc, new_line, old_sentence):
    """The whole expected paragraph occurs once, and the sentence it replaces is gone from the file."""
    text = read(doc)
    assert text.splitlines().count(new_line) == 1
    assert old_sentence not in text


def _parameter_section():
    """The two paragraphs follow the parameter-table paragraph in "What is mechanism and what you change"; the
    three parameter rows stay as they are."""
    lines = read(SPEC).splitlines()
    i = only_line(lines, MIDDLE_ROW_PREFIX)
    assert lines[i + 1:i + 7] == ["", SPEC_211_A, "", SPEC_211_B, "", "## Install"], lines[i + 1:i + 7]
    for row in PARAMETER_ROWS:
        assert lines.count(row) == 1, row


@pytest.mark.parametrize("check", [
    pytest.param(lambda: _paragraph(SKILL, SKILL_103_NEW, SKILL_103_OLD_FIRST), id="doc-skill_exit1_paragraph"),
    pytest.param(lambda: _paragraph(SPEC, SPEC_12_NEW, SPEC_12_OLD_SENTENCE), id="doc-spec_command_string_paragraph"),
    pytest.param(lambda: _paragraph(SPEC, SPEC_31_NEW, SPEC_31_OLD_SENTENCE), id="doc-spec_tool_call_item"),
    pytest.param(_parameter_section, id="doc-spec_parameter_section"),
])
def test_fixed_exit_policy_documentation(check):
    check()


def _limit_count(sentence):
    assert read(SPEC).count(sentence) == 1


def _limits_site():
    """The ONE insertion site, recorded in this module's docstring."""
    text = read(SPEC)
    lines = text.splitlines()
    i = only_line(lines, ITEM_2_PREFIX)
    region = text.split("## What it does\n", 1)[1].split("## The two failure modes", 1)[0]
    assert lines[i] in region.splitlines()
    want = ["", LIMITS_2_TO_5[0], "", LIMITS_2_TO_5[1], "", LIMITS_2_TO_5[2], "", LIMITS_2_TO_5[3], ""]
    assert lines[i + 1:i + 10] == want, lines[i + 1:i + 10]
    assert lines[i + 10].startswith(SIDECHAIN_PREFIX), lines[i + 10]


def _limit_1_site():
    """Sentence 1 landed in P4; it stays one paragraph, directly after the background-grammar paragraph."""
    lines = read(SPEC).splitlines()
    i = only_line(lines, BACKGROUND_GRAMMAR)
    assert lines[i + 1:i + 3] == ["", LIMIT_1], lines[i + 1:i + 3]
    _limit_count(LIMIT_1)


@pytest.mark.parametrize("check", [
    *[pytest.param(lambda s=s: _limit_count(s), id=f"doc-limit_{n}_count") for n, s in zip((2, 3, 4, 5), LIMITS_2_TO_5)],
    pytest.param(_limits_site, id="doc-limits_2_to_5_site"),
    pytest.param(_limit_1_site, id="control-limit_1_p4_site"),
])
def test_exit_policy_declared_limits(check):
    check()
