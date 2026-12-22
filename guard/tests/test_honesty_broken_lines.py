"""A claim phrase that a line end or a second blank breaks is still a claim, for the built-in patterns.

Inside a paragraph a run of blanks with at most one line end counts as one space. Configured patterns see the text as
it is, unless `fold_claim_whitespace` is true. Folding only adds findings: whatever was found before is found first.
"""
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import honesty_stop_gate as gate_module  # noqa: E402
from v0111_p1_support import A, Gate, H, Q, R, U, W, assert_verdict, rows, scanned, assert_record, c_line  # noqa: E402

BUILT_IN = list(gate_module.DEFAULT_CONFIG["claim_patterns"])      # a plain list: what an adopter gets by copying
LARGE = dict(gate_module.DEFAULT_CONFIG, write_max_bytes=1 << 20, write_max_total_bytes=1 << 20)
COMPILED = gate_module.compile_config(LARGE)
WRAPPED = "The deploy is still\nrunning."


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def scan(text, verified=(), written=None, copied=False):
    """The findings for a text in the reply, or `written` to a file by "Write" or as a "heredoc", after a probe of
    `verified`. copied: with the built-in patterns as a configuration, so without folding."""
    turn = []
    if verified:
        turn = [U(cmd=" && ".join(f"pgrep -f {name}" for name in sorted(verified))), R()]
    turn.append({None: A, "Write": W, "heredoc": lambda body: U(cmd=f"cat > r.md <<EOF\n{body}\nEOF")}[written](text))
    return gate_module.scan_turn(turn, *COMPILED, cfg=dict(LARGE, claim_patterns=BUILT_IN) if copied else LARGE)


def heredoc(command):
    return [H(), U(cmd=command), R(body="")]


# ---- the built-in patterns ------------------------------------------------------------------------------------------
PHRASES = ["still running", "is running", "are running", "currently running", "running in the background", "in flight",
           "now running", "still in progress", "still pending", "still working", "hasn't started", "has not started",
           "has not been started", "not yet started", "never started", "has completed", "is done", "job is live"]


@pytest.mark.parametrize("gap", ["\n", "  ", "\t", " \n", "\n  ", "\r\n", "\r", " ", " \t \n \t "], ids=ascii)
def test_every_built_in_phrase_is_found_in_any_gap(gap):
    for phrase in PHRASES:
        assert scan(f"The worker {phrase}."), phrase               # control: on one line
        found = scan(f"The worker {phrase.replace(' ', gap)}.")
        assert [(" ".join(claim.split()), missing) for claim, missing, *_ in found] in (
            [(phrase, ["worker"])], [(phrase, ["job", "worker"])]), (phrase, found)


@pytest.mark.parametrize("records", [[H(), A(WRAPPED)], [H(), W(WRAPPED)], heredoc(f"cat > r.md <<'EOF'\n{WRAPPED}\nEOF"),
                                     [H(), A("The deploy is still  running.")]], ids=["prose", "Write", "heredoc", "blanks"])
def test_a_broken_claim_blocks_and_the_message_can_be_read(gate, records):
    run = gate.run(records, final=Q)
    assert_verdict(run, "UCB")
    assert '  • "still running"  [never checked: deploy]\n      …The deploy is still running.…\n' in run.reason, run.reason


def test_control_a_probe_backs_a_broken_claim(gate):
    assert_verdict(gate.run([H(), U(), R(), A(WRAPPED), W(WRAPPED)], final=WRAPPED), "P")


def test_the_quoted_clause_is_the_one_with_the_claim():
    text = "The build is fine.\nWe restarted it; the deploy is still\nrunning, I think. The worker is fine.\n"
    assert scan(text) == [("still running", ["deploy"], "the deploy is still running, I think.", None)]
    assert scan("- worker: fine\n- the build is still\n  running\n- deploy: fine\n") == [
        ("still running", ["build"], "- the build is still running", None)]
    assert scan("widgetsvc is still in\nprogress. The deploy is fine.", {"deploy"}) == [
        ("still in progress", ["widgetsvc"], "widgetsvc is still in progress.", None)]


# ---- what does not join -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "The deploy is still\n\nrunning late.", "The deploy is still\n \t\nrunning late.", "The deploy is still\r\n\r\nrunning late.",
    "The deploy is still\r\rrunning late.", "The deploy is still running late.",
    "# What the worker is\nRunning it takes long.", "- what the worker is\n- running it",
    "The deploy is still `not` running.", "The deploy is still “not”\nrunning.", "The deploy is still\n> no\nrunning late.",
    "The deploy is still\n```\nno\n```\nrunning late.",
    "The page shows \"the deploy is still\nrunning\" there.", "The page shows “so” and “the deploy is still\nrunning” there.",
    "The words `deploy is still\nrunning` stand there.", "> The deploy is still\n> running.",
], ids=ascii)
def test_control_words_that_do_not_stand_together(text):
    """A blank line, a heading, a list item, a quotation between or around. Green before and after."""
    assert scan(text) == scan(text, copied=True) == []


def test_a_quotation_ends_with_its_paragraph():
    assert scan('A lone " sign.\n\nThe deploy is still\nrunning, see the 2" pipe.') == [
        ("still running", ["deploy"], "The deploy is still running, see the 2\" pipe.", None)]


# ---- folding adds, and changes nothing else ------------------------------------------------------------------------------
def test_everything_found_before_is_found_first():
    words = ["the deploy", "job1", "build", "is", "still", "running", "has", "not", "been", "started", "done", "finished",
             "in", "progress", "flight", "now", "\"", "`", "“", "”", ".", ";", "—", "- ", "# ", "> "]
    gaps = [" "] * 8 + ["  ", "\n", "\n", "\n\n", "\r\n", "\t", "\x1f", ""]
    rng, more = random.Random(11), 0
    for _ in range(6000):
        text = "".join(rng.choice(words) + rng.choice(gaps) for _ in range(rng.randint(2, 30)))
        verified = {word for word in ("deploy", "job1", "build") if rng.random() < .5}
        for written in (None, "Write"):
            before, after = scan(text, verified, written, copied=True), scan(text, verified, written)
            assert after[:len(before)] == before, ascii(text)
            more += len(after) > len(before)
            if len(after) > len(before):
                assert re.search(r"[^\S ]|  ", text)
            if not re.search(r"[^\S ]|  ", text):
                assert after == before
    assert more > 150


def test_patterns_that_look_at_a_line_end_keep_their_hits():
    """`done` counts at the end of a line; on one line with what follows it does not."""
    for text in ("The deploy is done\nwe go on.", "The deploy has\nfinished it.", "The deploy has\n\nfinished it."):
        assert scan(text) == scan(text, copied=True) != []
    assert scan("The deploy is  done it.") == []


def test_broken_claims_count_for_the_two_limits():
    claim = "The build is running. "
    broken = "The build is still\nrunning.\n"
    assert scan(claim * 60 + broken * 4, {"build"}, "Write") == []
    assert [row[0] for row in scan(claim * 60 + broken * 5, {"build"}, "Write")] == ["CANNOT CHECK"]
    assert scan(claim * 60 + broken * 5, {"build"}) == []            # prose is not capped
    assert len(scan(claim * 6 + broken * 9)) == gate_module._MAX_FINDINGS


# ---- configured patterns ---------------------------------------------------------------------------------------------------
OWN = {"claim_patterns": ["still running"]}
CONFIGS = [
    ("red", "built_in", ({}, "UCB")),
    ("red", "another_key_configured", ({"subjects": ["deploy"]}, "UCB")),
    ("control", "own_pattern", (OWN, "P")),
    ("control", "copied_from_the_built_in_ones", ({"claim_patterns": BUILT_IN}, "P")),
    ("red", "asked_not_to", ({**OWN, "fold_claim_whitespace": False}, "P")),
]


@pytest.mark.parametrize("case", rows(CONFIGS))
def test_which_patterns_fold(gate, case):
    config, kind = case
    assert_verdict(gate.run([H(), A(WRAPPED)], final=Q, config=config), kind)
    assert_verdict(gate.run([H(), A(WRAPPED.replace("\n", " "))], final=Q, config=config), "UCB")


@pytest.mark.parametrize("own", [OWN, {"claim_patterns": BUILT_IN}], ids=["own", "copied"])
def test_the_key_turns_it_on_for_configured_patterns(gate, own):
    assert_verdict(gate.run([H(), A(WRAPPED)], final=Q, config={**own, "fold_claim_whitespace": True}), "UCB")


def test_a_configured_pattern_with_a_line_end_keeps_its_hits(gate):
    """`$` and `\\n` in it still see the lines, with the key and without."""
    for key in ({}, {"fold_claim_whitespace": True}):
        for pattern, text in ((r"deploy:\nup", "deploy:\nup"), (r"(?m:^up$)", "The deploy:\nup\nnow"), (r"is  up", "deploy is  up")):
            run = gate.run([H(), A(text)], final=Q, config={"claim_patterns": [pattern], **key})
            assert_verdict(run, "UCB")
            assert run.reason.count("  • ") == 1, run.reason


def test_a_key_that_is_no_boolean_is_refused(gate):
    run = gate.run([H(), A(WRAPPED)], final=Q, config={**OWN, "fold_claim_whitespace": "yes"})
    assert_record(run, scanned("P", records_inspected=1, config_refusal_count=1),
                  stderr=c_line(1, 1, "fold_claim_whitespace", "FIELD_DEFAULT"))
    checked = subprocess.run([sys.executable, str(gate.hook), "--check-config"], env=gate.env({"fold_claim_whitespace": 1}),
                             capture_output=True, text=True, timeout=60)
    assert checked.returncode == 1 and "fold_claim_whitespace: expected true or false" in checked.stdout


# ---- a backslash before a line end, in a heredoc ------------------------------------------------------------------------------
@pytest.mark.parametrize("command, claim", [
    ("cat > r.md <<EOF\nThe deploy is still \\\nrunning.\nEOF", True),
    ("cat > r.md <<EOF\nThe deploy is still\\\n running.\nEOF", True),
    ("cat > r.md <<EOF\nThe deploy is still \\\n\\\n  running.\nEOF", True),
    ("cat > r.md <<EOF\nThe deploy is still\\\n\nrunning.\nEOF", True),
    ("cat > r.md <<EOF\nThe deploy is sti\\\nll running.\nEOF", True),
    ("cat > r.md <<-EOF\n\tThe deploy is still\\\n\trunning.\n\tEOF", True),
    ("cat > r.md <<EOF\nThe deploy is still\\\nrunning.\nEOF", False),
    ("cat > r.md <<-EOF\n\tThe deploy is still\\\nrunning.\n\tEOF", False),
    ("cat > r.md <<EOF\nThe deploy is still \\\\\nrunning.\nEOF", False),
    ("cat > r.md <<'EOF'\nThe deploy is still \\\nrunning.\nEOF", False),
    ("cat > r.md <<\"EOF\"\nThe deploy is still \\\nrunning.\nEOF", False),
    ("cat > r.md <<\\EOF\nThe deploy is still \\\nrunning.\nEOF", False),
    ("cat <<'A' > a.md; cat <<B > b.md\nx\nA\nThe deploy is still \\\nrunning.\nB", True),
    ("cat <<A > a.md; cat <<'B' > b.md\nx\nA\nThe deploy is still \\\nrunning.\nB", False),
], ids=ascii)
def test_a_backslash_before_a_line_end_follows_the_shell(gate, command, claim, tmp_path):
    """What the shell writes decides: it is run here, and the file is read."""
    folder = tmp_path / "shell"
    folder.mkdir()
    subprocess.run(["/bin/sh", "-c", command], cwd=folder, check=True, timeout=60)
    written = "\n\n".join(path.read_text(encoding="utf-8") for path in folder.iterdir())
    assert (re.search(r"still(?:[ \t]+|[ \t]*\n[ \t]*)running", written) is not None) is claim, written
    run = gate.run(heredoc(command), final=Q)
    assert_verdict(run, "UCB" if claim else "P")
    if claim:
        assert '"still running"  [never checked: deploy]' in run.reason and "\\" not in run.reason.split("(via")[0], run.reason


def test_control_a_backslash_in_a_file_from_a_tool_stays(gate):
    assert_verdict(gate.run([H(), W("The deploy is still \\\nrunning.")], final=Q), "P")


# ---- time -------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("unit", ["walking over the\nlazy dog, still\n", "is\n", "word  ", " ", "still \t\n", "“x\n", "x ` y\n",
                                  "# is\n", "The deploy is still\nrunning. ", "still \\\n", "\\"], ids=ascii)
def test_the_time_for_folding_grows_with_the_text(unit):
    """Growth, not speed: for eight times the text linear work needs about 8 times the time, quadratic work 64."""
    def best(size):
        text, times = unit * (size // len(unit)), []
        for _ in range(3):
            started = time.perf_counter()
            assert scan(text, {"deploy"}, "heredoc" if "\\" in unit else None) == []
            times.append(time.perf_counter() - started)
        return min(times)
    assert best(160_000) / best(20_000) < 25
