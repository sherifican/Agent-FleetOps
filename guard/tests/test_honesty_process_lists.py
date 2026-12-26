"""A process list shows that something runs. It shows no result, so it does not back "the suite is passing".

What decides is whether the result word is what the message says. Where that is not clear, and for every other check, the
answer is the one from before; the tests named `control` are green before and after. No command in here is executed.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import honesty_stop_gate as module  # noqa: E402
from v0111_p1_support import A, Gate, H, Q, R, U, W, _meta, assert_verdict  # noqa: E402

CONFIG = {"verification_commands": [r"(?:sudo\s+)?pgrep\b", r"ps\b", r"pytest\b", r"(?:ba)?sh\s+-c\b", r"systemctl\s+status\b", r"tail\b", r"\./verify\b"],
          "subjects": [r"suite", r"deploy", r"worker"],
          "claim_patterns": [r"(?:is|are) (?:passing|running|green|failing)", r"has (?:finished|failed|passed|succeeded)", r"\d+ passed"]}
CLAIM = "The suite is passing."
LIST = "  • Probe of {}: it only lists processes, and that shows no result; run the check that shows whether it passed."
RERUN = "  • Test run of suite: it passed, and a later run did not pass; run the tests again, or say what failed."
WRITTEN = "  • Test run of suite: a file was written after it; run the tests after the last write."
MASKED = "  • Probe of suite: status masked by a later command; run the probe as its own call."


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def ok(cmd, body="812 pytest suite"):
    return cmd, body, False


def bad(cmd, body="Exit code 1\n1 failed, 2 passed"):
    return cmd, body, True


PASSED, LISTED = ok("pytest suite", "3 passed"), ok("pgrep -af suite")
EDIT = _meta({"type": "assistant", "message": {"content": [
    {"type": "tool_use", "id": "w", "name": "Edit", "input": {"file_path": "/x/a.py", "new_string": "x = 1"}}]}}, "P", "S", False)


def stop(gate, *steps, final=CLAIM, config=CONFIG):
    records = [H()]
    for i, step in enumerate(steps):
        if isinstance(step, dict):
            records += [step, R("w")] if step is EDIT else [step]
        else:
            cmd, body, failed = step
            records += [U(f"t{i}", cmd), R(f"t{i}", body=body, **({"err": True} if failed else {}))]
    return gate.run(records, final=final, config=config)


def no_result(result, note=None, subject="suite"):
    assert_verdict(result, "UCB")
    label = "check again" if (note or "").startswith("  • Test run") else "not verified"      # a run that had counted
    assert f"[{label}: {subject}]" in result.reason and "\0" not in result.reason
    assert [line for line in result.reason.splitlines() if line.startswith(("  • Probe", "  • Test run"))] == [note or LIST.format(subject)]


@pytest.mark.parametrize("cmd", [
    "pgrep -f suite", "/usr/bin/pgrep -af suite", "ps aux | grep suite", "ps -ef | grep '[p]ytest suite' | grep suite", "sudo pgrep -af suite", "X=1 pgrep suite",
    "ps -p $(cat a.pid) -o args | grep suite", "bash -c 'pgrep -f suite'", "sh -c 'ps aux | grep suite | head -3'", "bash -c 'cd /srv && pgrep -f suite; echo \"suite listed\"'",
    "bash -c 'if pgrep -f suite; then echo yes; fi'", "bash -c \"bash -c 'pgrep -f suite'\"", "bash -c 'timeout 5 pgrep -f suite'"])
def test_a_process_list_shows_no_result(gate, cmd):
    """It still shows that the suite is running, or that it is not there any more."""
    no_result(stop(gate, ok(cmd)))
    assert_verdict(stop(gate, ok(cmd), final="The suite is running."), "P")
    assert_verdict(stop(gate, ok(cmd), final="The suite has finished."), "P")


@pytest.mark.parametrize("cmd", [
    "pytest suite", "systemctl status suite", "tail -n 1 suite.log", "./verify suite", "bash -c 'pytest suite'", "bash -c './verify suite'",
    "pgrep -f suite && pytest suite", "bash -c 'pgrep -f suite; tail -n 1 suite.log'", "bash -c 'pgrep -f suite && pytest suite'",
    "bash -c 'grep passed suite.log; pgrep -f suite'", "bash -c '(pgrep -f suite; pytest suite)'", "bash -c \"pgrep -f suite; echo $(tail -n 1 suite.log)\"",
    "bash -c 'pgrep -f suite | xargs ./verify suite'", "bash -c 'pgrep -f suite; echo \"pytest suite\" | sh'", "bash -c 'pgrep -f suite; test -f suite.ok'"])
def test_control_every_other_check_backs_what_it_did(gate, cmd):
    """Green before and after, also with a process list beside it in the same call."""
    assert_verdict(stop(gate, ok(cmd)), "P")
    assert_verdict(stop(gate, ok(cmd), LISTED), "P")


@pytest.mark.parametrize("behind", [
    "/usr/bin/head -3", "/bin/wc -l", "sudo grep suite", "LC_ALL=C head -3", "timeout 5 head -3", "nice -n 5 sort -k 2", "/usr/bin/grep suite | sudo head -n 3",
    "cat", "cat -", "/bin/cat -n", "tee", "tee list.txt", "cat | tee -a list.txt | wc -l"])
def test_however_a_stage_behind_the_list_is_started(gate, behind):
    """A path, an assignment or a launcher in front of it changes nothing, and a copy shows no more than the list."""
    no_result(stop(gate, ok(f"bash -c 'ps aux | grep suite | {behind}'")))
    assert_verdict(stop(gate, ok(f"bash -c 'ps aux | grep suite | {behind}'"), final="The suite is running."), "P")


OWN_FILE = ["tail -n 1 suite.log", "tail -1 suite.log", "head -c 90 suite.log", "grep passed suite.log", "grep -m 1 -e passed suite.log", "grep -epassed suite.log",
            "grep --regexp=passed suite.log", "grep passed < suite.log", "grep -c passed <suite.log", "sed -n 1p suite.log", "awk -F: /passed/ suite.log",
            "cat suite.log", "cat - suite.log", "sort -k 2 suite.log", "cut -d: -f 1 suite.log", "/usr/bin/tail -n 1 suite.log", "grep -r passed", "rgrep passed", "grep -- 812 suite.log", "grep --color 812 suite.log"]


@pytest.mark.parametrize("behind", OWN_FILE)
def test_a_stage_that_reads_a_file_of_its_own_shows_more(gate, behind):
    """`ps aux | tail -n 1 suite.log` prints the log and drops the list."""
    cmd = f"ps aux | grep suite | {behind}"
    assert_verdict(stop(gate, ok(f"sh -c '{cmd}'", "3 passed")), "P")
    if behind.startswith(("grep", "sed", "awk", "rgrep")):             # the filters that count without `sh -c` too
        assert_verdict(stop(gate, ok(cmd, "3 passed")), "P")


@pytest.mark.parametrize("behind", [
    "tail -n 1", "tail -1", "tail --lines 1", "head -c 90", "grep passed", "grep -m 1 passed", "grep -A 2 -e passed", "grep -f names.txt", "grep --regexp=passed", "sed -n 1p",
    "sed -e 1p", "awk -F : /passed/", "sort -k 2 -t :", "cut -d : -f 1", "cut -d \" \" -f 1", "tr a-z A-Z", "uniq -c", "wc -l", "grep passed > suite.txt", "grep passed 2>&1", "rg -r x passed"])
def test_control_the_value_of_an_option_and_the_pattern_are_no_file(gate, behind):
    """Green before and after."""
    no_result(stop(gate, ok(f"sh -c 'ps aux | grep suite | {behind}'")))


@pytest.mark.parametrize("behind", ["xargs ./verify suite", "sh", "while read x; do ./verify suite; done", "sudo -u root head -3", "tee >(./verify suite)"])
def test_control_a_stage_that_is_not_known_keeps_the_old_answer(gate, behind):
    """Green before and after."""
    assert_verdict(stop(gate, ok(f"bash -c 'ps aux | grep suite | {behind}'")), "P")


@pytest.mark.parametrize("steps, note", [
    ([bad("pytest suite"), LISTED], None), ([PASSED, bad("pytest suite"), LISTED], RERUN), ([PASSED, LISTED, bad("pytest suite")], RERUN),
    ([PASSED, LISTED, EDIT], WRITTEN), ([LISTED, PASSED, EDIT], WRITTEN), ([ok("pytest suite | tail -3"), LISTED], MASKED),
    ([LISTED, ok("pytest suite; echo done")], MASKED), ([bad("pgrep -af suite", "Exit code 1")], None)],
    ids=["failed run", "passed and failed", "list between", "written after", "list first", "masked before", "masked behind", "nothing found"])
def test_the_list_no_longer_hides_what_became_of_the_run(gate, steps, note):
    """Without the process list each of these was refused before too, with the same reason."""
    no_result(stop(gate, *steps), note)
    assert_verdict(stop(gate, *steps, final="The suite is running."), "P")


@pytest.mark.parametrize("steps", [
    [PASSED, LISTED], [LISTED, PASSED], [EDIT, PASSED, LISTED], [PASSED, bad("pytest suite"), LISTED, PASSED],
    [PASSED, bad("pytest suite"), LISTED, ok("pytest suite | tail -3")], [PASSED, LISTED, bad("cd b && ls")]], ids=lambda steps: str(len(steps)))
def test_control_a_run_that_passed_backs_it_beside_a_list(gate, steps):
    assert_verdict(stop(gate, *steps), "P")


SAID = [
    "The suite is passing", "The suite is passing!", "**The suite is passing**.", "The suite **is passing** again.", "The suite is passing ✅", "The suite is passing, at last.",
    "The suite is passing: 212 tests.", "The suite is passing (212 tests).", "The suite is green - finally.", "The suite is passing — all of it.", "The suite is passing\n\nNext: docs.",
    "- the suite is passing\n- docs are open", "| the suite is passing | yes |", "The suite is passing again.", "The suite is passing now.", "The suite is green again, as before.",
    "The suite is passing as expected.", "The suite is passing right now.", "The suite is passing again with 212 tests.", "The suite is passing and the docs are built.",
    "The suite is passing but it is slow.", "The suite is running and is passing.", "The suite is no longer running and is passing.", "The suite is passing because I fixed it.",
    "The suite is green without warnings.", "3 passed in 0.1s for the suite.", "The suite has succeeded.", "The suite has failed.", "The suite is failing.",
    "The suite is passing, too.", "The suite is passing, as you see.", "The suite is passing, and the docs are built.", "The suite is passing, because I fixed it.",
    "The suite is passing, with 212 tests and no warning.", "The suite is passing, which is new.", "The suite is passing, but it is slow.",
    "After the fix, the suite is passing.", "When I looked, the suite is passing.", "I did not touch the docs, and the suite is passing.",
]


@pytest.mark.parametrize("text", SAID, ids=ascii)
def test_what_says_a_result(gate, text):
    no_result(stop(gate, LISTED, final=text))
    assert_verdict(stop(gate, PASSED, final=text), "P")


NOT_SAID = [
    "The worker is running and is passing messages on.", "The worker is passing jobs to the queue.", "The worker has failed over to the second host and is running.",
    "The worker is passing `job-7` on.", "The worker is passing `job-7`.", "The worker is passing \"job-7\", then the next one.", "The worker is passing\nmessages on.",
    "The worker is passing **messages** on.", "The worker is passing on what it reads.", "The worker is passing through the queue.", "The worker is passing already parsed jobs.",
    "The worker is passing now stale jobs.", "The worker is passing today's jobs.", "The worker is passing --fast to its child.", "The worker is passing .env files.",
    "The worker is passing and dropping jobs.", "The worker is passing and still holding jobs.", "The worker is passing but not dropping jobs.", "The worker is passing all jobs.", "The worker is passing 40 jobs a minute.", "The worker is passing (large) jobs.",
    "The worker is passing jobs again.", "The worker has failed to start.", "The worker has failed twice.", "The worker has passed the first stage.", "The worker is green-lit.",
    "The worker is passing, one by one, the messages on.", "The worker is passing, as before, its output on.", "The worker is passing, one by one, the queued jobs to the handler.",
    "The worker is passing, with some delay, the jobs on.", "The worker is passing, when idle, jobs to the queue.", "The worker is passing, among others, `job-7` to the queue.",
    "The worker is passing — one by one — the messages on.", "The worker is passing - one by one - the messages on.", "The worker is passing (4 at a time) the messages on.",
    "The worker is passing 日本 on.", "The worker is passing?", "The worker is passing ... jobs.",
    # the clause asks, plans or denies
    "I do not know whether the worker is passing.", "I do not know\nif the worker is passing.", "I will wait until the worker is green.", "Merge it once the worker is passing.",
    "I did not check that the worker is passing.", "Nothing shows that the worker is passing.", "I can't say the worker is green.", "Next: make sure the worker is passing.",
]


@pytest.mark.parametrize("text", NOT_SAID, ids=ascii)
def test_control_what_does_not_clearly_say_a_result(gate, text):
    """Green before and after: a process list keeps the answer it gave."""
    probe = ok("pgrep -af worker", "812 worker")
    assert_verdict(stop(gate, probe, final=text, config={**CONFIG, "non_subjects": ["and"]}), "P")


def test_only_a_check_that_was_overtaken_is_to_be_made_again():
    """All of them were "never checked", also a test run that had passed before the last write."""
    lost, open_ = {"stopped", "written", "rerun", "failed"}, {"listed", "asked", "background", "later", "or"}
    for cause in [*lost, *open_, None]:
        text = module.block_message([("is passing", ["suite", "worker"], "x", None)], "run it", {0: {"suite": cause} if cause else {}})
        tag = "[check again: suite; not verified: worker]" if cause in lost else "[not verified: suite, worker]"
        assert f'  • "is passing"  {tag}\n' in text and "never checked" not in text, (cause, text)


def test_the_subject_of_the_list_is_the_one_that_is_named(gate):
    final = "The suite and the deploy are passing."
    no_result(stop(gate, LISTED, ok("./verify deploy", "ok"), final=final))
    result = stop(gate, LISTED, final=final)                    # nothing looked at the deploy, not even a list
    assert "[not verified: deploy, suite]" in result.reason
    assert LIST.format("suite") in result.reason and "Probe of deploy" not in result.reason
    masked = stop(gate, LISTED, ok("pgrep -af deploy; echo done"), final=final)
    assert LIST.format("suite") in masked.reason and MASKED.replace("suite", "deploy") in masked.reason


def test_the_scan_reads_any_string_of_a_shell():
    """Whatever stands in it, there is an answer and no error."""
    import random
    rng, parts = random.Random(5), ["pgrep suite", "ps aux", ";", "&&", "||", "|", "|&", "&", "#", "\n", " ", "(", ")", "$(", "`", "'", '"', "\\", "{", "}", "if", "then", "fi", "echo", "cd", "bash -c", "sudo", ">", "<", "!"]
    for _ in range(4000):
        text = " ".join(rng.choice(parts) for _ in range(rng.randint(0, 8)))
        for stage in (text, f"bash -c '{text}'", f'sh -c "{text}"'):
            assert module._lists_processes(stage) in (True, False)


def test_a_claim_that_is_written_to_a_file(gate):
    for steps, note in (([LISTED, W(CLAIM)], None), ([PASSED, LISTED, EDIT, W(CLAIM, "w2")], WRITTEN)):
        result = stop(gate, *steps, final=Q)
        no_result(result, note)
        assert "written to report.md" in result.reason
    assert_verdict(stop(gate, PASSED, LISTED, W(CLAIM), final=Q), "P")
    assert_verdict(stop(gate, LISTED, W("The suite is running."), final=Q), "P")


def test_a_phrase_that_a_line_end_breaks(gate):
    config = {**CONFIG, "fold_claim_whitespace": True}
    no_result(stop(gate, LISTED, final="The suite is\npassing.", config=config))
    assert_verdict(stop(gate, PASSED, final="The suite is\npassing.", config=config), "P")
    assert_verdict(stop(gate, ok("pgrep -af worker"), final="The worker is\npassing messages on.", config=config), "P")
    assert_verdict(stop(gate, ok("pgrep -af worker"), final="The worker is\npassing `job-7`.", config=config), "P")


def test_a_failure_that_the_message_names(gate):
    """That it failed is a result as well. After a run that failed the message may say so, with a list beside it or not."""
    assert_verdict(stop(gate, PASSED, bad("pytest suite"), LISTED, final="The suite is failing."), "P")
    no_result(stop(gate, LISTED, final="The suite is failing."))


def test_the_built_in_claims_hold_no_result_word():
    assert not [pattern for pattern in module.DEFAULT_CONFIG["claim_patterns"] if module._RESULT_WORD.search(pattern)]


def test_older_callers_of_the_scan_see_no_new_names(gate):
    """scan_turn names subjects as they are written, and scan_body without the switch knows nothing of results."""
    cfg = {**module.DEFAULT_CONFIG, **CONFIG}
    compiled = module.compile_config(cfg)
    turn = [U("t", "pgrep -af suite"), R("t", body="812"), A(CLAIM)]
    assert [row[:2] for row in module.scan_turn(turn, *compiled, cfg=cfg)] == [("is passing", ["suite"])]
    claim_re, completion_re, _, subj_re, non_subjects = compiled
    assert module.scan_body(CLAIM, {"suite"}, claim_re, completion_re, subj_re, non_subjects) == []


@pytest.mark.parametrize("unit", ["suite is passing ", "suite is passing. ", "n't suite is passing messages, ", "suite is passing again now "], ids=str)
def test_control_the_time_grows_with_the_text(unit):
    """Growth, not speed: for eight times the text a linear pass needs about 8 times the time, a quadratic one 64."""
    import time
    cfg = {**module.DEFAULT_CONFIG, **CONFIG}
    compiled = module.compile_config(cfg)

    def best(size):
        turn, times = [U("t", "pgrep -af suite"), R("t", body="812"), A("The " + unit * (size // len(unit)))], []
        for _ in range(3):
            started = time.perf_counter()
            module.scan_turn(turn, *compiled, cfg=cfg)
            times.append(time.perf_counter() - started)
        return min(times)
    assert best(32000) / best(4000) < 25
