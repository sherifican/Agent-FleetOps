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


def scan(text, verified=(), written=None, copied=False, own=None):
    """The findings for a text in the reply, or `written` to a file by "Write" or as a "heredoc", after a probe of
    `verified`. copied: with the built-in patterns as a configuration, so without folding. own: a configured pattern
    that folds."""
    turn = []
    if verified:
        turn = [U(cmd=" && ".join(f"pgrep -f {name}" for name in sorted(verified))), R()]
    turn.append({None: A, "Write": W, "heredoc": lambda body: U(cmd=f"cat > r.md <<EOF\n{body}\nEOF")}[written](text))
    if own:
        cfg = dict(LARGE, claim_patterns=[own], fold_claim_whitespace=True)
        return gate_module.scan_turn(turn, *gate_module.compile_config(cfg), cfg=cfg)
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
    "The deploy is still\frunning late.", "The deploy is still\vrunning late.", "The deploy is still\x85running late.",
    "# What the worker is\frunning", "# What the worker is\nRunning it takes long.",
    "# What the worker is\r\nRunning it takes long.", "# What the worker is\rRunning it takes long.",
    "x\r## What the worker is \t\rRunning it takes long.", "- what the worker is\n- running it",
    "The deploy is still `not` running.", "The deploy is still “not”\nrunning.", "The deploy is still\n> no\nrunning late.",
    "The deploy is still\n```\nno\n```\nrunning late.",
    "The page shows \"the deploy is still\nrunning\" there.", "The page shows “so” and “the deploy is still\nrunning” there.",
    "The words `deploy is still\nrunning` stand there.", "> The deploy is still\n> running.",
], ids=ascii)
def test_control_words_that_do_not_stand_together(text):
    """A blank line, a heading, a list item, a quotation between or around. Green before and after."""
    assert scan(text) == scan(text, copied=True) == []


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"], ids=ascii)
def test_a_heading_ends_with_its_line(end):
    """What stands below it folds, whichever way the lines end."""
    assert scan(f"# Status{end}The deploy is still\nrunning.") == scan(f"# Status{end}The deploy is still\rrunning.") != []


def test_a_match_over_a_quotation_is_no_claim(gate):
    pattern = r"still running(?:\s+now)?"
    assert scan("The deploy is still\nrunning late now.", own=r"still running\s+now") == []
    for quoted in ('"so"', "`so`", "“so\nso”"):
        assert scan(f"The deploy is still\nrunning {quoted} now.", own=r"still running\s+now") == []
        for start in ("The deploy is still\nrunning", "The deploy is still  running"):    # the part before it is one
            found = scan(f"{start} {quoted} now.", own=pattern)
            assert [row[:2] for row in found] == [("still running", ["deploy"])], found
    run = gate.run([H(), A("The deploy is\nstill  running \"so\" now, a `x` job.")], final=Q,
                   config={"claim_patterns": [pattern], "fold_claim_whitespace": True, "subjects": [r"deploy", r"now,\s+a\s+job"]})
    assert_verdict(run, "UCB")
    assert "\x1f" not in run.reason and "\0" not in run.reason


TAIL = r"(?:[\s\S]+now)?"


@pytest.mark.parametrize("tail", [TAIL, r"(?:.+now)?", r"(?:.*now)?", r"(?:\s+now)?", r"(?:[^;]+now)?", r"[\s\S]*", r"[\s\S]*?now|still running"])
def test_a_pattern_that_can_run_over_a_quotation_keeps_the_part_before_it(gate, tail):
    """Whatever the pattern takes for the quotation: no sign in its place could stop `[\\s\\S]`."""
    for text in ('The deploy is still\nrunning "so" now.', 'The deploy is still  running `x` "so" now "y" now.',
                 'The deploy is still\nrunning "so\nso" now.'):
        run = gate.run([H(), A(text)], final=Q, config={"claim_patterns": ["still running" + tail], "fold_claim_whitespace": True})
        assert_verdict(run, "UCB")
        assert '"still running' in run.reason and "deploy]" in run.reason and "\x1f" not in run.reason


def test_every_part_beside_a_quotation_is_looked_at():
    text = 'The build is still\nrunning. "a" The deploy is still\nrunning "b". The worker is still\nrunning, now.'
    own = "still running" + TAIL
    assert [row[1] for row in scan(text, own=own)] == [["build"], ["deploy"], ["worker"]]
    assert [row[1] for row in scan(text, {"build", "worker"}, own=own)] == [["deploy"]]
    assert scan(text, {"build", "deploy", "worker"}, own=own) == []
    # and nothing twice: neither what follows such a match nor what is found on one line anyway
    text = 'The deploy is still\nrunning "so" now. The build is still\nrunning.'
    assert [row[1] for row in scan(text, own=r"still running(?:[\s\S]+?now)?")] == [["deploy"], ["build"]]
    assert [row[:2] for row in scan('All is\nfine. The deploy is still running "so" now.', own=own)] == [
        ("still running   now", ["deploy"])]


@pytest.mark.parametrize("pattern, text, claims", [
    # a claim that was cut: the text ends at the quotation, and does not begin at it
    (r"(?<=still )running" + TAIL, 'The deploy is still\nrunning "so" now.', ["running"]),
    (r"still running[\s\S]+now|(?<=\s)up late", 'The deploy is still\nrunning "so" up\nlate now.', ["up late"]),
    (r"still running[\s\S]+now|(?<=\A)up late", 'The deploy is still\nrunning "so"up\nlate now.', []),
    (r"still running(?=\s*$|\s+now)" + TAIL, 'The deploy is still\nrunning "so" now.', ["still running"]),
    (r"still running(?=\s+now)" + TAIL, 'The deploy is still\nrunning "so" now.', []),
    (r"still running\s*$|still running[\s\S]+now", 'The deploy is still\nrunning"so" now.', ["still running"]),
    (r"still running[\s\S]+now|^up late", 'The deploy is still\nrunning "so"up\nlate now.', []),
    (r"still running[\s\S]+now|\bup late\b", 'The deploy is still\nrunning "so"up\nlate"so" now.', ["up late"]),
    (r"still running\b" + TAIL, 'The deploy is still\nrunning"so"now.', ["still running"]),
    (r"still running\B" + TAIL, 'The deploy is still\nrunning"so"now.', []),
    # a claim beside a quotation: looking is not taking, and the quotation is a blank
    (r"still running(?=\s+now)", 'The deploy is still\nrunning "so" now.', ["still running"]),
    (r"still running(?!\s+now)", 'The deploy is still\nrunning "so" now.', []),
    (r"still running\s*$", 'The deploy is still\nrunning "so" now.', []),
    (r"(?<=\s)still running", 'The deploy is "so"still\nrunning.', ["still running"]),
], ids=ascii)
def test_what_a_pattern_sees_at_the_edge_of_a_quotation(pattern, text, claims):
    found = scan(text, own=pattern)
    assert [row[0].strip() for row in found] == claims, found


def test_control_on_one_line_a_match_over_a_quotation_stays():
    """As without folding. Green before and after."""
    assert [row[0] for row in scan('The deploy is still running "so" now.', own=r"still running\s+now")] == ["still running   now"]


def test_a_pattern_that_looks_beside_the_phrase():
    """The phrase has the same characters with and without the line end; the pattern matches only without it."""
    for pattern, claim in ((r"(?<=still )running", "running"), (r"still(?= running)", "still")):
        for text in ("widgetsvc is still\nrunning. The deploy is fine.", "widgetsvc is still running. The deploy is fine."):
            assert scan(text, {"deploy"}, own=pattern) == [
                (claim, ["widgetsvc"], "widgetsvc is still running.", None)], (pattern, text)
            assert scan(text.replace("widgetsvc", "The worker"), {"worker"}, own=pattern) == []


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


LONGER = "widgetsvc is still running. The deploy is fine."


@pytest.mark.parametrize("typed", [LONGER.replace(a, b) for a, b in (
    ("still", "sti\\\nll"), ("still ", "still \\\n"), ("still ", "still\\\n "), ("widgetsvc", "widget\\\nsvc"),
    ("running", "\\\nrun\\\nning"), ("widgetsvc is still ", "widgetsvc \\\nis\\\n \\\nstill \\\n"))] + [
    'It says "a\\\nb" and widgetsvc is still running "c". The deploy is fine.'], ids=ascii)
def test_the_text_that_the_file_will_hold_is_judged(gate, typed, tmp_path):
    """Phrase, subject and clause are those of the joined line, and a probe of another subject backs nothing."""
    path = tmp_path / "r.md"
    subprocess.run(["/bin/sh", "-c", f"cat > {path} <<EOF\n{typed}\nEOF"], check=True, timeout=60)
    held = path.read_text(encoding="utf-8").rstrip("\n")
    assert "\n" not in held
    one = [row[:3] for row in scan(held, {"deploy"}, "Write")]
    assert [row[:2] for row in one] == [("still running", ["widgetsvc"])]
    assert [row[:3] for row in scan(typed, {"deploy"}, "heredoc")] == one


def test_control_a_probe_backs_a_phrase_that_is_joined():
    """Green before and after."""
    assert scan("The worker is sti\\\nll running. The deploy is fine.", {"worker"}, "heredoc") == []


def test_joining_adds_and_takes_nothing_away():
    """What the lines show as they are typed stays found, and all that the joined text shows is found too."""
    words = ["the deploy", "job1", "build", "wor", "ker", "worker", "is", "still", "sti", "ll", "running", "has", "finished", "done", "in",
             "progress", '"', "`", ".", ";", "- ", "# ", "> ", "\\"]
    gaps = [" "] * 6 + ["\\\n", " \\\n", "\\\n ", "\n", "\n\n", "  ", ""]
    rng, more, joined = random.Random(12), 0, 0
    for _ in range(6000):
        text = "".join(rng.choice(words) + rng.choice(gaps) for _ in range(rng.randint(2, 30))) + "."
        verified = {word for word in ("deploy", "job1", "build", "worker") if rng.random() < .4}
        lines, held = [], ""
        for line in text.split("\n"):                       # what the shell does with a body behind an unquoted tag
            held += line
            if (len(line) - len(line.rstrip("\\"))) % 2:
                held = held[:-1]
            else:
                lines.append(held)
                held = ""
        file = scan("\n".join(lines), verified, "Write")
        after, before = scan(text, verified, "heredoc"), scan(text, verified, "heredoc", copied=True)
        assert [row[:3] for row in after][:len(file)] == [row[:3] for row in file], ascii(text)
        assert after or not before, ascii(text)
        joined += len(lines) <= text.count("\n")
        more += len(file) > 0 and not before
    assert joined > 2000 and more > 100, (joined, more)


def test_control_what_only_the_typed_lines_show_stays_found():
    """Green before and after: the second half of a name was asked for, and still is."""
    for gap, asked in ((" ", ["ker"]), ("\n", ["ker"]), (" \\\n", [])):
        assert [row[1:3] for row in scan(f"The wor\\\nker is still{gap}running.", {"worker"}, "heredoc")] == [
            (asked, "ker is still running.")], gap
    assert scan('It says "a \\\nthe deploy is still running \\\nb".', (), "heredoc") != []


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


@pytest.mark.parametrize("own, unit, end", [
    (r"still running(?:\s+now)?", "The deploy is still\nrunning. ", '"so" now'),            # many matches, one quotation
    (r"still running" + TAIL, 'The deploy is still\nrunning. "so" now. ', ""),               # many quotations
    (r"still running[\s\S]+never|the", 'the "so" fox still  running ', "never"),
], ids=ascii)
def test_the_time_for_matching_beside_quotations_grows_with_the_text(own, unit, end):
    """Many matches and one quotation, many quotations. A pattern such as `still running[\\s\\S]+now` is slow by itself
    where many places begin it and none ends it, folded or not; here every part between two quotations is short."""
    def best(size):
        text, times = unit * (size // len(unit)) + end, []
        for _ in range(3):
            started = time.perf_counter()
            scan(text, {"deploy"}, own=own)
            times.append(time.perf_counter() - started)
        return min(times)
    assert best(160_000) / best(20_000) < 25
