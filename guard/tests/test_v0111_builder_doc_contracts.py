"""Documentation pins only; these assertions do not measure live harness or SDK behavior."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def read(relative):
    path = (ROOT / relative).resolve()
    assert path.is_relative_to(ROOT)
    return path.read_text(encoding="utf-8")


def test_red_sdk_policy_and_scope():
    spec = read("specs/honesty-stop-gate.md")
    row = '| Agent SDK callback | A callback that can fail should set TypeScript `onFailure: "block"` with SDK >=0.3.317, or Python `HookMatcher(..., on_failure="block")` with SDK >=0.2.177; the default allows the action after callback failure. | Supplied adjudication C9 confirms the policy; no callback execution was measured in this export. R7-J3a ships this documentation only; R7-J3b/FU-j remains open for static lint and test-only planted TS/Python fixtures. |'
    assert spec.splitlines().count(row) == 1
    assert spec.index("## Install") < spec.index(row) < spec.index("In four completed headless")
    harness = read("skills/honesty-stop-gate/SKILL.md").split("### 5. Confirm the harness will actually run the hook\n", 1)[1].split("### 6.", 1)[0]
    assert "[Agent SDK row](../../specs/honesty-stop-gate.md#install)" in harness


@pytest.mark.parametrize("sentence", ['An unbacked Write or prose assertion before a late target human record remains outside the envelope when its result is id-less or not yet flushed and no target-paired invocation brings that record into the scan (R1 sequence 1).', 'Whole-file tool_use.id uniqueness is UNKNOWN; this gate decides ambiguity among eligible unconsumed candidates for each result rather than assuming session-wide uniqueness.', 'Shared cloud/self-hosted runner sessions before CLI 2.1.317, and opt-in sharing afterward, are not isolated when session and prompt ids coincide without a sidechain marker; a different nested prompt can also leave id-less nested prose inside the conservative envelope, so runner isolation is not claimed (ADJ C4/C5; the restore setting is documented for self-hosted runners).', 'The background contradiction check covers only the declared anchored completion grammar and exact task-id or shell-command references; descriptions, aliases, paraphrases, unsupported adverb positions and other completion language remain outside that grammar.', 'The Stop process can exit 0 with an undelivered block; a local write success and a terminal stage record do not prove that the harness received or honored the decision.'], ids=["late-human-envelope", "tool-id-ambiguity", "runner-isolation", "background-grammar", "local-delivery"])
def test_control_declared_limitations(sentence):
    spec = read("specs/honesty-stop-gate.md")
    region = spec.split("## What it does\n", 1)[1].split("## The two failure modes", 1)[0]
    assert region.count(sentence) == 1


def test_red_table_observation_convention():
    text = read("guard/README.md")
    assert "### Seen running in\n" in text
    section = text.split("### Seen running in\n", 1)[1].split("### Headless result-text check\n", 1)[0]
    assert section.count('Observations below are limited to the named harness, build and mode; UNMEASURED means no qualifying dated planted event reaching this shipped guard is supplied, not that the guard cannot run. A payload probe demonstrates event delivery to that probe, not installation or enforcement of this guard. Direct Python/Bash tests are not a dated harness-installation observation. Every other harness or mode is UNMEASURED. Python command hook guards declare an anchored `Hook event: EVENT` line in their module docstring; a mention of a hook in prose is not a declaration.') == 1
