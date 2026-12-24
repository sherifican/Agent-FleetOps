"""A command that was started in the background has no result yet; the report of its end is one.

The harness answers such a call at once, with a message that names a task. It reports the end later: in a notification,
which the transcript holds as an attachment or as a user record, or in the answer of a tool that reads the output of a
task. From the end on the gate judges the call like one in the foreground. The hook runs as a command. No command in a
transcript is executed.
"""
import shlex
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import A, BACKGROUND_NOTE, Gate, H, OMIT, Q, R, U, W, assert_verdict  # noqa: E402

CONFIG = {"verification_commands": [r"(?:pgrep|pytest|make)\b"], "subjects": ["suite", "deploy"],
          "claim_patterns": [r"is (?:passing|running)", r"has (?:finished|completed)"]}
SUITE, DEPLOY = "The suite is passing.", "The deploy is running."
NOTE = BACKGROUND_NOTE.replace("deploy", "{}")
RERUN = "  • Test run of suite: it passed, and a later run did not pass; run the tests again, or say what failed."
WRITTEN = "  • Test run of suite: a file was written after it; run the tests after the last write."
FAILED = "Exit code 1\n1 failed, 2 passed"
OUTPUT = "Output is being written to: /tmp/tasks/b1.output."
STARTED = f"Command running in background with ID: b1. {OUTPUT} You will be notified when it completes."
MOVED = {
    "by the user": f"Command was manually backgrounded by user with ID: b1. {OUTPUT}",
    "by the time limit": f"..\nCommand did not complete within its 120s timeout and was moved to the background (ID: b1). {OUTPUT}",
    "after a while": f"Command was moved to the background (ID: b1) after running for 180s. {OUTPUT}",
}


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def start(id="t", cmd="pytest suite", body=STARTED, asked=True):
    use = U(id, cmd)
    if asked is not None:
        use["message"]["content"][0]["input"]["run_in_background"] = asked
    return [use, R(id, body=body)]


def text_of_end(id="t", said="completed (exit code 0)", status=None, description="Run it"):
    return (f"<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>{id}</tool-use-id>\n"
            f"<output-file>/tmp/tasks/b1.output</output-file>\n<status>{status or said.split()[0]}</status>\n"
            f'<summary>Background command "{description}" {said}</summary>\n</task-notification>')


def attached(text, mode="task-notification", s="S"):
    record = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text, "commandMode": mode}}
    return record if s is OMIT else {**record, "sessionId": s}


def end(*a, **k):
    return attached(text_of_end(*a, **k))


def read_output(status, code, output="3 passed", tool="TaskOutput", key="task_id", task="b1", head=None):
    use = U("o", "")
    use["message"]["content"][0].update(name=tool, input={key: task})
    code = f"<exit_code>{code}</exit_code>\n\n" if code is not None else ""
    head = head if head is not None else "" if tool == "BashOutput" else f"<retrieval_status>success</retrieval_status>\n\n<task_id>{task}</task_id>\n\n"
    return [use, R("o", body=f"{head}<status>{status}</status>\n\n{code}<output>\n{output}\n</output>")]


def stop(gate, *records, final=SUITE, **payload):
    return gate.run([H(), *records], final=final, config=CONFIG, **payload)


def blocked(result, note=None):
    assert_verdict(result, "UCB")
    notes = [line for line in result.reason.splitlines() if line.startswith("  • ") and " of " in line and "[" not in line]
    assert notes == ([note] if note else []), result.reason


# ---- started only

@pytest.mark.parametrize("cmd, final, subject", [
    ("pytest suite", SUITE, "suite"), ("pgrep -f deploy", DEPLOY, "deploy"), ("make deploy", DEPLOY, "deploy"),
    ("cd a && pytest suite", SUITE, "suite"), ("pytest suite", "The suite has finished.", "suite"),
    ("pytest suite", "The suite is running.", "suite"),
], ids=str)
def test_started_is_not_a_result(gate, cmd, final, subject):
    blocked(stop(gate, *start(cmd=cmd), final=final), NOTE.format(subject))


@pytest.mark.parametrize("body", MOVED.values(), ids=MOVED)
def test_a_command_that_the_harness_moved_to_the_background(gate, body):
    blocked(stop(gate, *start(body=body, asked=None)), NOTE.format("suite"))
    assert_verdict(stop(gate, *start(body=body, asked=None), end()), "P")


ASKED = ("  • Probe of {}: the call asked for the background, its result names no started task, and this turn holds no "
         "report that it ended. That result may be the output of a finished run, which cannot be told from a start; run the "
         "probe as its own call, not in the background.")


@pytest.mark.parametrize("body", ['{"status":"working"}', "Exit code 0\n3 passed", "3 passed", ""],
                         ids=["words that the gate does not know", "an exit line of 0", "an output", "nothing"])
def test_a_request_for_the_background_without_a_reported_start(gate, body):
    """The request says that the command was only started, the result does not say so. The result of a run that has ended
    and a start in other words read the same, so it stays no result, and the note names what is missing."""
    blocked(stop(gate, *start(body=body)), ASKED.format("suite"))
    blocked(stop(gate, *start(cmd="pgrep -f deploy", body=body), final=DEPLOY), ASKED.format("deploy"))
    turn, module = [*start(body=body), A(SUITE)], gate.module()       # by scan_turn itself, with the older pairing
    notes = {}
    found = module.scan_turn(turn, *module.compile_config({**module.DEFAULT_CONFIG, **CONFIG}), status_notes=notes)
    assert [missing for _, missing, _, _ in found] == [["suite"]] and notes == {0: {"suite": "asked"}}


def test_control_what_ends_a_request_without_a_reported_start(gate):
    """The end, or a run in the foreground, is a result as before; a reported start keeps its own note."""
    asked = start(body="Exit code 0\n3 passed")
    assert_verdict(stop(gate, *asked, end()), "P")
    assert_verdict(stop(gate, *asked, U("f", "pytest suite"), R("f", body="3 passed")), "P")
    assert_verdict(stop(gate, U("f", "pytest suite"), R("f", body="3 passed"), *asked), "P")
    assert_verdict(stop(gate, *start(body="Exit code 0\n3 passed", asked=None)), "P")
    blocked(stop(gate, *asked, *start("u", body=STARTED)), NOTE.format("suite"))
    blocked(stop(gate, *start()), NOTE.format("suite"))


def test_the_same_without_a_prompt_id(gate):
    blocked(stop(gate, *start(), prompt_id=OMIT), NOTE.format("suite"))
    assert_verdict(stop(gate, *start(), end(), prompt_id=OMIT), "P")
    turn, module = start(), gate.module()              # by scan_turn itself, with the older pairing
    turn.append(A(SUITE))
    found = module.scan_turn(turn, *module.compile_config({**module.DEFAULT_CONFIG, **CONFIG}))
    assert [missing for _, missing, _, _ in found] == [["suite"]]


@pytest.mark.parametrize("record", [
    end("other"), attached(text_of_end(), mode="prompt"), attached(text_of_end(), s="another session"),
    attached(text_of_end(), s=OMIT), H(text=text_of_end()), A(text_of_end()),
    H(text=text_of_end(), p="P0", origin={"kind": "task-notification"}),
    attached(text_of_end().replace(" (exit code 0)", "")), end(said="was stopped", status="killed"),
    attached('<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>t</tool-use-id>\n<output-file>/tmp/b1</output-file>\n'
             '<summary>Background command "Run it" is still running after 45m, with no new output for 45m</summary>\n'
             '</task-notification>'),
], ids=["another call", "a message of a person", "another session", "no session", "pasted by a person", "said by the agent",
        "another prompt", "status not known", "stopped", "still running"])
def test_what_does_not_show_the_end(gate, record):
    blocked(stop(gate, *start(), record), NOTE.format("suite"))


@pytest.mark.parametrize("records", [
    read_output("running", None), read_output("running", None, "<status>completed</status>\n<exit_code>0</exit_code>"),
    read_output("completed", 0, task="b2"), read_output("completed", 0, tool="Read"),
], ids=["still running", "the words in the output", "another task", "another tool"])
def test_an_output_that_does_not_show_the_end(gate, records):
    blocked(stop(gate, *start(), *records), NOTE.format("suite"))


ID, FETCHED = "<task_id>{}</task_id>\n\n", "<retrieval_status>{}</retrieval_status>\n\n"


@pytest.mark.parametrize("head", [
    FETCHED.format("success") + ID.format("b2"), ID.format("b2"), FETCHED.format("timeout") + ID.format("b1"),
    FETCHED.format("not_ready") + ID.format("b1"), FETCHED.format("timeout"), ID.format("b2") + ID.format("b1"),
], ids=["another task", "another task, no more said", "timeout", "not ready", "timeout, no id", "two ids"])
def test_an_answer_that_is_not_the_end_of_the_task_asked_for(gate, head):
    """The call asks for b1. What the answer says about another task, or without having fetched one, is no end of b1."""
    blocked(stop(gate, *start(), *read_output("completed", 0, head=head)), NOTE.format("suite"))
    passed = [U("p", "pytest suite"), R("p", body="3 passed")]
    assert_verdict(stop(gate, *passed, *start(), *read_output("failed", 1, "1 failed", head=head)), "P")


@pytest.mark.parametrize("head", ["", ID.format("b1"), FETCHED.format("success"), "<task_type>local_bash</task_type>\n\n"],
                         ids=["neither", "the id", "fetched", "the type"])
def test_control_an_answer_that_leaves_something_out(gate, head):
    assert_verdict(stop(gate, *start(), *read_output("completed", 0, head=head)), "P")


def test_one_id_for_two_calls_in_the_background_is_no_evidence(gate):
    blocked(stop(gate, *start(), *start(cmd="pytest suite deploy"), end()), NOTE.format("suite"))


def test_another_prompt_between_start_and_end(gate):
    """As for a call in the foreground: a record of another prompt parts a call from what comes after it."""
    blocked(stop(gate, *start(), H(p="P0"), end()), NOTE.format("suite"))
    assert_verdict(stop(gate, *start(), H(), end()), "P")


def test_control_each_answer_finds_the_only_start_since_the_other_prompt(gate):
    first, second, third = start("a"), start("b"), start("c")
    # Two calls in one record have the same place. Both count, even with the results in reverse order.
    first[0]["message"]["content"].extend(second[0]["message"]["content"])
    reads = [read_output("completed", 0) for _ in range(6)]
    records = [H(), first[0], second[1], *reads[0], first[1], *reads[1], *reads[2],
               H(p="P0"), *reads[3], *third, *reads[4], *reads[5]]
    pairs = gate.module().select_records(records, {"prompt_id": "P", "session_id": "S"})[1]
    for (ask, answer), expected in zip(reads, [second, None, None, None, third, third], strict=True):
        assert pairs[id(answer["message"]["content"][0])] is ask["message"]["content"][0]
        if expected is None:
            assert id(answer) not in pairs
        else:
            (use, result), = pairs[id(answer)]
            assert use is expected[0]["message"]["content"][0] and result["is_error"] is False


def test_the_end_comes_after_the_claim(gate):
    blocked(stop(gate, *start(), A(SUITE), end(), final=Q), NOTE.format("suite"))
    result = stop(gate, *start(), W(SUITE), end(), final=Q)
    blocked(result, NOTE.format("suite"))
    assert "written to report.md" in result.reason


def test_only_the_call_that_ended_has_a_result(gate):
    records = [*start(), *start("d", "pytest deploy", STARTED.replace("b1", "b2")), end("d")]
    blocked(stop(gate, *records), NOTE.format("suite"))
    assert_verdict(stop(gate, *records, final="The deploy is passing."), "P")


# ---- started, and later finished

@pytest.mark.parametrize("records", [
    [end()], [H(text=text_of_end(), origin={"kind": "task-notification"})],
    [attached([{"type": "text", "text": text_of_end()}])], [attached("A task has ended.\n\n" + text_of_end())],
    [attached(text_of_end("x") + "\n" + text_of_end())], [end("x"), end()],
    read_output("completed", 0), read_output("completed", 0, tool="BashOutput", key="bash_id"),
], ids=["attachment", "user record", "text blocks", "words in front", "two in one record", "after another end",
        "output of the task", "output of the shell"])
def test_the_end_earns_what_the_same_call_in_front_earns(gate, records):
    assert_verdict(stop(gate, *start(), *records), "P")


@pytest.mark.parametrize("cmd, note", [("pytest suite | tail", "  • Probe of suite: status masked by a later command; run the probe as its own call."),
                                       ("pytest suite &", NOTE.format("suite"))], ids=str)
def test_a_masked_status_is_masked_also_in_the_background(gate, cmd, note):
    blocked(stop(gate, *start(cmd=cmd), end()), note)


def test_a_start_that_was_flagged_and_ended_all_the_same(gate):
    use, result = start()
    result["message"]["content"][0]["is_error"] = True
    blocked(stop(gate, use, result))
    assert_verdict(stop(gate, use, result, end()), "P")


def test_a_write_between_start_and_end(gate):
    blocked(stop(gate, *start(), W("x"), end()), WRITTEN)


# ---- started, and later failed

@pytest.mark.parametrize("records", [
    [end(said="failed with exit code 1")], [end(said="failed with exit code 1", description="x completed (exit code 0) y")],
    [end(said="completed (exit code 1: no matches found)")], read_output("failed", 1, "1 failed"), read_output("completed", 1),
], ids=["attachment", "a description that names an end", "a status that is not 0", "output of the task", "completed with 1"])
def test_a_failed_end(gate, records):
    blocked(stop(gate, *start(), *records))
    blocked(stop(gate, U("a", "pytest suite"), R("a"), *start(), *records), RERUN)


def test_a_failed_end_of_a_liveness_check_is_an_answer(gate):
    """`pgrep` ends with 1 when it finds nothing, and that is a measurement, as in the foreground."""
    assert_verdict(stop(gate, *start(cmd="pgrep -f deploy"), end(said="failed with exit code 1"), final=DEPLOY), "P")
    blocked(stop(gate, *start(cmd="pgrep -f deploy"), end(said="failed with exit code 2"), final=DEPLOY))


def test_a_start_does_not_give_back_what_a_failure_took(gate):
    steps = [U("a", "pytest suite"), R("a"), U("b", "pytest suite"), R("b", body=FAILED, err=True), *start()]
    blocked(stop(gate, *steps), NOTE.format("suite"))
    assert_verdict(stop(gate, *steps, end()), "P")


def test_the_order_is_the_one_in_which_the_runs_began(gate):
    """The run in front began later and passed; the one that began before it ends with a failure."""
    assert_verdict(stop(gate, *start(), U("a", "pytest suite"), R("a"), end(said="failed with exit code 1")), "P")


def test_limit_a_notification_does_not_say_that_the_shell_failed(gate):
    """`cd a` may have failed, not the tests, and the notification holds no output; the output of the task tells it."""
    before = [U("a", "cd a && pytest suite"), R("a"), *start(cmd="cd a && pytest suite")]
    assert_verdict(stop(gate, *before, end(said="failed with exit code 1")), "P")
    assert_verdict(stop(gate, *before, *read_output("failed", 1, "bash: line 1: cd: a: No such file or directory")), "P")
    blocked(stop(gate, *before, *read_output("failed", 1, "1 failed")), RERUN)


# ---- an ordinary command, and what was so before

def test_control_a_command_in_the_foreground(gate):
    for asked in (None, False):
        assert_verdict(stop(gate, *start(body="3 passed", asked=asked)), "P")
    blocked(stop(gate, U("t", "pytest suite"), R("t", body=FAILED, err=True)))
    blocked(stop(gate, U("t", "pytest suite &"), R("t", body="")), NOTE.format("suite"))


def test_control_an_output_that_quotes_the_words(gate):
    assert_verdict(stop(gate, *start(body=f"log: {STARTED}\n3 passed", asked=None)), "P")


def test_control_a_start_leaves_what_was_known(gate):
    assert_verdict(stop(gate, U("a", "pytest suite"), R("a"), *start()), "P")


def test_control_an_end_in_a_later_turn_earns_nothing(gate):
    """The turn holds the end, but not the call, nor what was written since."""
    before = [H(p="P0"), U("t", "pytest suite"), R("t", p="P0", body=STARTED), A("Started.")]
    before[1]["message"]["content"][0]["input"]["run_in_background"] = True
    note = H(text=text_of_end(), origin={"kind": "task-notification"})
    blocked(gate.run([*before, note], final=SUITE, config=CONFIG))
    blocked(gate.run([*before, H(), end()], final=SUITE, config=CONFIG))


def flagged_start(cmd="pytest suite", task="b1", id="t", asked=True):
    use, _ = start(id=id, cmd=cmd, asked=asked)
    return [use, R(id, body="Exit code 1\n" + STARTED.replace("b1", task), err=True)]


@pytest.mark.parametrize("asked", [True, None], ids=["requested", "reported"])
def test_flagged_launch_cannot_earn_a_result(gate, asked):
    # This filter reads a file too, so in the foreground the probe can back a result.
    records = flagged_start("pgrep -f suite | grep suite log", asked=asked)
    blocked(stop(gate, *records))
    blocked(stop(gate, *records, *flagged_start("pgrep -f suite", "b2", "u"), final="The suite is running."))


def test_flagged_launch_cannot_revoke_a_pass(gate):
    records = [U("p", "pytest suite"), R("p"), *flagged_start()]
    assert_verdict(stop(gate, *records), "P")
    assert_verdict(stop(gate, *records, *flagged_start(task="b2", id="u")), "P")


def test_control_flagged_launch_and_later_output(gate):
    blocked(stop(gate, *flagged_start()))
    assert_verdict(stop(gate, *flagged_start(), *read_output("completed", 0)), "P")
    blocked(stop(gate, U("p", "pytest suite"), R("p"), *flagged_start(), *read_output("failed", 1, "1 failed")), RERUN)
    assert_verdict(stop(gate, U("p", "pgrep -f suite | grep suite log"), R("p", body="Exit code 1", err=True)), "P")


@pytest.mark.parametrize("asked", [True, None], ids=["requested", "foreground"])
def test_flagged_rerun_without_a_start(gate, asked):
    use, _ = start(asked=asked)
    blocked(stop(gate, U("p", "pytest suite"), R("p", body="3 passed"),
                 use, R("t", body="Exit code 1\n1 failed", err=True)), RERUN)


def test_flagged_probe_without_a_start(gate):
    use, _ = start(cmd="pgrep -f suite | grep suite log")
    assert_verdict(stop(gate, use, R("t", body="Exit code 1", err=True)), "P")


def test_refused_background_request_neither_earns_nor_revokes(gate):
    use, _ = start()
    refused = R("t", body="Permission denied", err=True)
    blocked(stop(gate, use, refused))
    assert_verdict(stop(gate, U("p", "pytest suite"), R("p"), use, refused), "P")


def test_flagged_launch_leaves_the_or_note(gate):
    before = [U("p", "pytest suite || true"), R("p")]
    note = "  • Probe of suite: status masked by an OR chain; run the probe as its own call."
    blocked(stop(gate, *before), note)
    blocked(stop(gate, *before, *flagged_start("pgrep -f suite | grep suite log")), note)


# ---- started with `&` in the string that a shell is given

SHELLS = {**CONFIG, "verification_commands": [r"(?:pgrep|pytest|bash|sh)\b"]}


def shell(gate, cmd, *before, final=SUITE, body="3 passed", err=OMIT):
    return gate.run([H(), *before, U("t", cmd), R("t", body=body, err=err)], final=final, config=SHELLS)


@pytest.mark.parametrize("cmd", [
    "bash -c 'pytest suite &'", 'sh -c "pytest suite &"', "bash -c 'nohup pytest suite &'", "bash -c '( pytest suite ) &'",
    "bash -c 'setsid pytest suite &'", "bash -c 'pytest suite & wait'", "bash -c 'pytest suite &\nwait'",
    "bash -c 'pytest suite & disown'", "bash -lc 'cd a && pytest suite &'", "bash -c '(pytest suite &)'",
    "bash -c '{ pytest suite & }'", """bash -c 'bash -c "pytest suite &"'""", "bash -c 'pytest suite &' | grep suite",
    "bash -c 'pytest suite & echo started suite'", "bash -c 'pytest suite > suite.log & tail suite.log'",
    "bash -c 'pytest suite & pgrep -f suite'", "bash -c 'if pytest suite; then echo ok; fi & wait'",
    """bash -c 'pytest "$0" &' suite""", "pytest suite; bash -c 'pytest suite &'",
], ids=str)
def test_started_in_the_string_of_a_shell_is_not_a_result(gate, cmd):
    """As for `pytest suite &` itself: the shell does not wait, so its status is not the one of the run. `wait` without a
    job ends with 0 whatever the run did, and an `echo`, a look into a log or a process list beside it show no result."""
    blocked(shell(gate, cmd), NOTE.format("suite"))


def test_in_the_string_only_what_was_started_is_left_out(gate):
    cmd = "bash -c 'pytest suite & pytest deploy'"
    blocked(shell(gate, cmd), NOTE.format("suite"))
    assert_verdict(shell(gate, cmd, final="The deploy is passing."), "P")
    blocked(shell(gate, "bash -c 'pgrep -f deploy &'", final=DEPLOY, body="1 deploy"), NOTE.format("deploy"))


def test_a_start_in_a_string_does_not_give_back_what_a_failure_took(gate):
    before = [U("a", "pytest suite"), R("a"), U("b", "pytest suite"), R("b", body=FAILED, err=True)]
    blocked(shell(gate, "bash -c 'pytest suite &'", *before, body=""), NOTE.format("suite"))
    blocked(shell(gate, "bash -c 'pytest suite &' | tail", *before, body=""),
            "  • Probe of suite: status masked by a later command; run the probe as its own call.")


@pytest.mark.parametrize("cmd", [
    "bash -c 'pytest suite'", "bash -c 'pytest suite 2>&1'", "bash -c 'pytest suite &> log'", "bash -c 'pytest suite >& log'",
    "bash -c 'pytest suite && true'", """bash -c 'echo "a & b"; pytest suite'""", "bash -c 'pytest suite \\& x'",
    "bash -c 'pytest suite |& tail'", "bash -c '(sleep 1 &); pytest suite'", "bash -c 'sleep 1 & pytest suite'",
    "bash -c 'sleep 1 & cd a && pytest suite'", "bash -c 'pytest suite & pytest suite'",
    """bash -c 'pytest suite & bash -c "pytest suite"'""", "bash -c 'cat <<E &\npytest suite &\nE\npytest suite'",
], ids=str)
def test_control_a_string_whose_shell_waits_for_the_run(gate, cmd):
    assert_verdict(shell(gate, cmd), "P")


def test_control_the_same_at_the_top_of_the_call(gate):
    for cmd in ("pytest suite &", "pytest suite & wait", "pytest suite & disown", "cd a && pytest suite &"):
        blocked(shell(gate, cmd), NOTE.format("suite"))
    assert_verdict(shell(gate, "bash -c 'pytest suite &'", U("p", "pytest suite"), R("p", body="3 passed"), body=""), "P")
    assert_verdict(shell(gate, "bash -c 'pytest suite &'", U("p", "pytest suite"), R("p", body="3 passed"), body=FAILED, err=True), "P")


@pytest.mark.parametrize("cmd", [
    """bash -c 'pytest "$0" # &' suite""", "bash -c 'cd a &\\\n& pytest suite'",
    """bash -c 'pytest "$0"; echo ${x:-&}' suite""", """bash -c 'echo $(( 6 & 3 )); pytest "$0"' suite""",
    """bash -c 'case a in a) true ;& b) pytest "$0";; esac' suite""",
    """bash -c 'case a in a) true ;;& b) pytest "$0";; esac' suite""",
    "bash -c 'pytest suite && &&'", "bash -c 'case x in x) pytest suite ;; esac'",
], ids=["comment", "continued and", "parameter", "arithmetic", "fall through", "next pattern", "invalid list", "arm"])
def test_no_start_or_an_unreadable_string_keeps_its_credit(gate, cmd):
    assert_verdict(shell(gate, cmd), "P")


@pytest.mark.parametrize("string", [
    "pytest suite & &&", "pytest suite & case x in x) : ;; esac", "case x in x) pytest suite & ;; esac",
    "pytest suite & case a in a) true ;& b) : ;; esac", "pytest suite & case a in a) true ;;& b) : ;; esac",
    "pytest suite & true &\\\n& :; wait", 'pytest suite & echo "', r"ls $'a\' b'; pytest suite &",
], ids=["invalid list", "case", "arm", "fall through", "next pattern", "continued and", "open quote", "ANSI quote"])
def test_a_start_survives_the_rest_of_the_list(gate, string):
    blocked(shell(gate, f"bash -c {shlex.quote(string)}"), NOTE.format("suite"))


@pytest.mark.parametrize("word", [
    'a=( $(RUN) )', 'echo $(( $(RUN) + 0 ))', 'echo "$(RUN)"', 'echo ${x:-$(RUN)}',
    'echo "${x:-$(echo "$(RUN)")}"', 'echo "$(bash -c "RUN")"', 'echo "${x:-`RUN`}"',
    'echo "$(case x in x) RUN ;; esac)"', 'echo "$(true # ) &\nRUN)"', 'a=( <(RUN) )',
    """echo "${x:-'$(RUN)'}" """, 'a[$(RUN) & 3]=b',
], ids=["array", "arithmetic", "quotes", "parameter", "nested", "inner shell", "backticks", "case", "comment", "process",
        "apostrophes in double quotes", "index"])
@pytest.mark.parametrize("start_run", [True, False], ids=["start", "waited"])
def test_substitution_in_a_word(gate, word, start_run):
    string = word.replace("RUN", "pytest suite & echo 1" if start_run else "pytest suite")
    result = shell(gate, f"bash -c {shlex.quote(string)}")
    if start_run:
        blocked(result, NOTE.format("suite"))
    else:
        assert_verdict(result, "P")


@pytest.mark.parametrize("depth", [31, 32, 1100])
@pytest.mark.parametrize("start_run", [True, False], ids=["start", "waited"])
def test_deep_groups(gate, depth, start_run):
    string = "( " * depth + ("pytest suite &" if start_run else 'pytest suite "&"') + " )" * depth
    result = shell(gate, f"bash -c '{string}'")
    if start_run:
        blocked(result, NOTE.format("suite"))
    else:
        assert_verdict(result, "P")


@pytest.mark.parametrize("string", [
    'echo "$(sleep 1 &)"; pytest suite', 'echo "$(echo "&")"; pytest "$0"', 'echo ${x:-$(echo 6 2>&1)}; pytest "$0"',
    'echo "$(( 6 & 3 ))"; pytest "$0"', 'echo "\\$(x &)"; pytest "$0"', 'echo x # $(x &)\npytest "$0"',
    'sleep 1 & pytest ${x:-suite}', """echo '$(x &)'; pytest "$0" """, r"""echo $'a\' &'; pytest "$0" """,
    'echo $[6 & 3]; pytest "$0"', 'a[6 & 3]=b; pytest "$0"', """echo ${x:-'$(x &)'}; pytest "$0" """,
], ids=["separate check", "quoted", "redirect", "arithmetic", "escaped", "comment", "parameter", "single", "ANSI",
        "brackets", "index", "single in parameter"])
def test_control_a_word_beside_a_waited_check(gate, string):
    assert_verdict(shell(gate, f"bash -c {shlex.quote(string)} suite"), "P")


@pytest.mark.parametrize("cmd", [
    """bash -c 'true # "\npytest suite & # "\nwait'""",
    "bash -c 'pytest &' | grep suite", "bash -c 'pytest suite & true || pytest suite; wait'",
    """bash -c 'echo $(bash -c "pytest suite &")'""", """bash -c '( bash -c "pytest suite &" )'""",
], ids=["quotes in comments", "filter alone", "or chain", "substitution", "subshell"])
def test_a_start_without_a_waited_check(gate, cmd):
    blocked(shell(gate, cmd), NOTE.format("suite"))


def test_control_word_characters_filters_and_waited_checks(gate):
    for cmd in ("bash -c 'echo a#b; pytest suite &'", "bash -c 'echo $#; pytest suite &'",
                "bash -c 'pytest suite &' | grep suite", "bash -c 'echo $(pytest suite &)'",
                """bash -c 'bash -c "pytest suite &" || true'""", "bash -c 'pytest suite & echo ${x:-${y:-&}}'"):
        blocked(shell(gate, cmd), NOTE.format("suite"))
    for cmd in ("bash -c 'pytest' | grep suite", "bash -c 'pytest suite & true && pytest suite; wait'",
                "bash -c 'pytest suite & # trailing \\\npytest suite'", """bash -c 'echo $(bash -c "pytest suite")'"""):
        assert_verdict(shell(gate, cmd), "P")
    blocked(shell(gate, "bash -c 'pytest suite &' | tail"),
            "  • Probe of suite: status masked by a later command; run the probe as its own call.")
