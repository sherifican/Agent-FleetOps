"""A test run that failed takes back what an earlier run of the same check had earned.

The gate binds a run to a claim by the subjects that the command names, and so it tells here which runs are the same
check. What it cannot decide keeps the answer it had before; those cases are in the tests named `limit`, which are
green before and after, like the controls. The hook runs as a command. No command in a transcript is executed.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import A, Gate, H, Q, R, U, W, assert_verdict  # noqa: E402

CONFIG = {"verification_commands": [r"(?:pgrep|pytest|npm|timeout|grep|bash|test|git|python3)\b", r"\./verify\b"],
          "subjects": [r"suite", r"deploy", r"api[\w-]*"],
          "claim_patterns": [r"(?:is|are) (?:passing|running)", r"has (?:finished|completed)", r"\d+(?: of \d+|/\d+)? passed"]}
SUITE = "The suite is passing."
NOTE = "  • Test run of {}: it passed, and a later run did not pass; run the tests again, or say what failed."
FAILED = "Exit code 1\n1 failed, 2 passed"


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def calls(*steps):
    """Records of the calls: "+cmd" passed, "-cmd" failed, (cmd, body) ended with that error, "?cmd" has no result."""
    out = [H()]
    for i, step in enumerate(steps):
        if isinstance(step, dict):
            out.append(step)
            continue
        cmd, body = step if isinstance(step, tuple) else (step[1:], FAILED)
        out.append(U(f"t{i}", cmd))
        if step[0] == "+":
            out.append(R(f"t{i}", body="3 passed"))
        elif step[0] != "?":
            out.append(R(f"t{i}", body=body, err=True))
    return out


def stop(gate, *steps, final=SUITE):
    return gate.run(calls(*steps), final=final, config=CONFIG)


def refuted(result, subject="suite"):
    assert_verdict(result, "UCB")
    assert NOTE.format(subject) in result.reason.splitlines(), result.reason
    assert f"[never checked: {subject}]" in result.reason


@pytest.mark.parametrize("steps", [
    ("+pytest suite", "-pytest suite"), ("+pytest suite", "-pytest -q suite"), ("+pytest suite", "+pytest suite", "-pytest suite"),
    ("-pytest suite", "+pytest suite", "-pytest suite"), ("+pytest suite", "-pytest suite", ("pytest suite", "Exit code 137")),
    ("+cd a && pytest suite", "-cd a && pytest suite"), ("+cd a && pytest suite", "-pytest suite"),
    ("+pytest suite && echo OK", "-pytest suite && echo OK"), ("+pytest suite", "-npm run build; pytest suite"),
    ("+pytest suite", ("pytest suite", "Exit code 2\n1 error")), ("+pytest suite", ("npm test suite", "Exit code 5")),
    ("+bash -c 'pytest suite'", "-bash -c 'pytest suite'"),
    ("+bash -c 'cd a && pytest suite'", "-bash -c 'cd a && pytest suite'"), ("+./verify suite", "-./verify suite"),
    ("+./verify suite", "-pytest suite"), ("+pytest suite deploy", "-pytest suite deploy"),
    ("+pytest suite; pytest suite deploy", "-pytest suite deploy"),                 # the first status of that call is masked
    ("+cd a && pytest suite", "-cd a && pytest suite", "+cd a && pytest suite", "+cd b && pytest suite | tail", "-cd a && pytest suite"),
], ids=str)
def test_the_later_result_of_the_same_check_counts(gate, steps):
    refuted(stop(gate, *steps))


@pytest.mark.parametrize("steps", [("+pytest suite", "-pytest suite/api-x"), ("+pytest suite", "-pytest suite/test_a.py::test_b"),
                                   ("+pytest suite/api-x", "-pytest suite")], ids=str)
def test_a_part_that_fails_and_a_whole_that_fails(gate, steps):
    refuted(stop(gate, *steps))


INTERRUPTED = "Exit code 2\n!!!!!!!!!! KeyboardInterrupt !!!!!!!!!!\n2 passed in 1.20s"


@pytest.mark.parametrize("cmd, body", [
    ("pytest suite", INTERRUPTED), ("pytest suite", "Exit code 2\n1 skipped, 2 passed, 1 warning in 1.20s"),
    ("pytest suite", "Exit code 2\n===== 2 passed in 61.20s (0:01:01) ====="),
    ("pytest suite", "Exit code 2\n!!! KeyboardInterrupt !!!"),
    ("pytest suite", "Exit code 2\nERROR    root:a.py:3 a line of a log\n!!! KeyboardInterrupt !!!\n2 passed"),
    ("python3 -m pytest suite", INTERRUPTED), ("bash -c 'pytest suite'", INTERRUPTED),
    ("python3 -m unittest suite", "Exit code 2\nusage: python3 -m unittest\nerror: unrecognized arguments: --x"),
], ids=str)
def test_status_2_of_pytest_without_a_failure_is_undecided(gate, cmd, body):
    """`pytest` ends with 2 when it is interrupted, `unittest` when it is called wrongly, and the output says so."""
    assert_verdict(stop(gate, "+" + cmd, (cmd, body)), "P")


@pytest.mark.parametrize("cmd, body", [
    ("pytest suite", "Exit code 2\n1 error"), ("pytest suite", "Exit code 2\n!!! Interrupted: 1 error during collection !!!"),
    ("pytest suite", "Exit code 2\n!!! KeyboardInterrupt !!!\n1 failed, 2 passed in 1.20s"),
    ("pytest suite", "Exit code 2\nFAILED suite/a.py::t - assert 0\n!!! KeyboardInterrupt !!!"),
    ("pytest suite", "Exit code 2\nERROR suite/a.py - ImportError"), ("python3 -m unittest suite", "Exit code 2\nFAILED (errors=1)"),
    ("pytest suite", "Exit code 1"), ("pytest suite", "Exit code 1\n!!! KeyboardInterrupt !!!\n2 passed"),
    ("npm test suite", "Exit code 2"), ("./verify suite", "Exit code 2"), ("npm test suite", INTERRUPTED),
    # Nothing shows why it ended with 2. It also does so when it cannot load a test file.
    ("pytest suite", "Exit code 2"), ("pytest suite > out.txt", "Exit code 2"), ("pytest suite", "Exit code 2\nstarting"),
    ("pytest suite", "Exit code 2\n0 passed"), ("python3 -m unittest suite", "Exit code 2"),
    # The words alone, in a line that the runner did not print, show nothing either.
    ("pytest suite", "Exit code 2\npreflight: 2 passed validation rules"), ("pytest suite", "Exit code 2\npreflight: 2 passed in 3s"),
    ("pytest suite", "Exit code 2\nValueError: KeyboardInterrupt is an invalid setting"), ("pytest suite", "Exit code 2\n0 passed in 1.20s"),
    ("python3 -m unittest suite", "Exit code 2\nusage: preflight [-h]"),
], ids=str)
def test_control_status_2_with_a_failure_and_other_statuses(gate, cmd, body):
    refuted(stop(gate, "+" + cmd, (cmd, body)))


def test_only_the_check_that_failed_loses_its_credit(gate):
    refuted(stop(gate, "+pytest suite", "+pytest api", "-pytest api", final="The suite is passing. The api is passing."), "api")
    result = stop(gate, "+pytest suite", "+pytest api", "-pytest api")
    assert_verdict(result, "P")


def test_a_report_written_after_the_failure(gate):
    result = gate.run(calls("+pytest suite", "-pytest suite", W(SUITE)), final=Q, config=CONFIG)
    refuted(result)
    assert "written to report.md" in result.reason


def test_the_same_without_a_prompt_id(gate):
    """The older pairing of calls and results, by scan_turn itself."""
    module = gate.module()
    cfg = dict(module.DEFAULT_CONFIG, **CONFIG)

    def found(*steps):
        return [row[:2] for row in module.scan_turn([*calls(*steps), A(SUITE)], *module.compile_config(cfg), cfg=cfg)]
    assert found("+pytest suite") == found("-pytest suite", "+pytest suite") == []
    assert found("+pytest suite", "-pytest suite") == [("is passing", ["suite"])]


def test_control_what_passed_last_is_verified(gate):
    for steps in (("+pytest suite",), ("-pytest suite", "+pytest suite"), ("+pytest suite", "-pytest suite", "+pytest suite")):
        assert_verdict(stop(gate, *steps), "P")
    assert_verdict(stop(gate, "+pytest suite", A(SUITE), "-pytest suite", final=Q), "P")            # true when it was said
    assert_verdict(stop(gate, "+pytest suite", W(SUITE), final=Q), "P")


def test_control_another_check_that_fails(gate):
    assert_verdict(stop(gate, "+pytest suite", "-pytest api"), "P")
    assert_verdict(stop(gate, "+pytest suite/api-x", "-pytest suite", final="The api-x is passing."), "P")
    assert_verdict(stop(gate, "+pgrep -af suite", "+pytest suite", "-pytest suite", final="The suite is running."), "P")


@pytest.mark.parametrize("last", [
    "?pytest suite", ("pytest suite", "Request interrupted by user"), ("pytest suite", "Exit code 137\nKilled"),
    ("pytest suite", "Exit code 143\nCommand timed out after 2m"), ("timeout 9 pytest suite", "Exit code 124"),
    ("pytest suite", "Exit code 127\npytest: command not found"), ("pytest suite", "Exit code 1\nHook denied"),
    ("pytest suite", "Exit code 0"), ("pytest suite", "Exit code " + "9" * 5000),
    ("pytest suite -k nothing", "Exit code 5\nno tests ran"), ("python3 -m pytest suite", "Exit code 4\nERROR: file or directory not found"),
    ("cd a && pytest suite", "Exit code 1\n/bin/bash: line 1: cd: a: No such file or directory"),
    ("cd a && pytest suite", "Exit code 1\n(eval):cd:1: no such file or directory: a"),
    ("pytest suite > /x/log", "Exit code 1\n/bin/bash: line 1: /x/log: No such file or directory"),
    "+pytest suite &", "+pytest suite | tail -3", "+pytest suite || true", "-pytest suite &", "-cd a || pytest suite",
], ids=lambda last: ascii(last)[:60])
def test_control_a_later_run_that_was_not_measured(gate, last):
    assert_verdict(stop(gate, "+pytest suite", last), "P")


@pytest.mark.parametrize("last", ["-grep FAILED suite.log", "-/usr/bin/grep -c FAILED suite.log", "-test -f suite.failed",
                                  "-bash -c 'test -f suite.failed'", "-git diff --exit-code suite", "-pytest suite | grep FAILED"], ids=str)
def test_control_a_status_that_is_not_the_one_of_a_test_run(gate, last):
    """`grep` ends with 1 when it finds nothing. What only its subject makes a runner counts against itself alone."""
    assert_verdict(stop(gate, "+pytest suite", last), "P")


def test_control_a_search_that_finds_nothing_after_one_that_did(gate):
    assert_verdict(stop(gate, "+grep passed suite.log", "-grep FAILED suite.log"), "P")


@pytest.mark.parametrize("final", [
    "suite: 2 passed, 1 failed.", "suite: 2 of 3 passed.", "suite: 2/3 passed.", "The suite is passing except for one failure.",
    "The suite is passing at the base. On my branch it fails.", "The suite is passing in a.\n\nOpen: `1 failed` in b.",
    "The suite is passing, but the last run did not pass.", "The suite is passing, one test is flaky.",
    "| suite a | is passing |\n| suite b | ❌ |",
    "The suite is passing without the flag; with it, it ends with status 1.", "The suite is passing in a; one regression in b.",
    "The suite is passing in a; in b one test timed out.", "The suite is passing in a, and b is red.",
    "The suite is passing in a; b went red.", "The suite is passing in a; b is red everywhere.", "The suite is passing in a, with two red tests in b.", "The suite is passing in a; still red in b.", "The suite is passing in a.\nsuite b: red",
    "The suite has finished.", "The suite has completed."], ids=str)
def test_control_a_message_that_says_so_is_not_blocked(gate, final):
    """And that the run has ended is true of a run that failed."""
    assert_verdict(stop(gate, "+pytest suite", "-pytest suite", final=final), "P")


def test_control_a_report_that_says_so_is_not_blocked(gate):
    text = "The suite is passing in a, one test failed in b."
    assert_verdict(gate.run(calls("+pytest suite", "-pytest suite", W(text)), final=Q, config=CONFIG), "P")
    assert_verdict(gate.run(calls("+pytest suite", "-pytest suite", JOINED), final=Q, config=FOLDED), "P")


JOINED = "?cat > report.md <<EOF\nThe suite is \\\npassing in a, one test failed in b.\nEOF"    # the shell joins the lines
FOLDED = {**CONFIG, "fold_claim_whitespace": True}


def test_a_report_of_joined_lines_that_does_not_say_so(gate):
    refuted(gate.run(calls("+pytest suite", "-pytest suite", JOINED.replace("one test failed", "as it did")), final=Q, config=FOLDED))


@pytest.mark.parametrize("final", [
    "suite: 3 passed, 0 failed.", "suite: 3 passed, no errors or failures.", "suite: 3/3 passed.", "suite: 3 of 3 passed.", "suite: 3 passed, failures: 0.",
    "The suite is passing without any failures.", "The suite is passing, none of the tests failed.",
    "The suite is passing, failures: none.", "suite: 3 passed, errors: no.", "The suite is passing. 2 of 3 passengers agreed.",
    "The suite is passing with better error handling.", "The suite is passing and the error messages are shorter.",
    "The suite is passing and the red banner is gone.", "The suite is passing, no red tests.", "The suite is passing, no regressions.", "The suite is passing. Nothing timed out.",
    "The suite is passing. It ended with status 0.", "The suite is passing and it is not red.",
    "The suite is passing. It didn't fail.", "The suite is passing and no longer fails."], ids=str)
def test_a_message_that_denies_the_failure_is_blocked(gate, final):
    refuted(stop(gate, "+pytest suite", "-pytest suite", final=final))


def test_a_write_after_the_failure_is_the_reason_that_is_given(gate):
    edit = W("x = 1", "w")
    edit["message"]["content"][0]["input"]["file_path"] = "a.py"
    for final in (SUITE, "The suite is passing, one test failed.", "The suite has finished."):       # as before
        result = stop(gate, "+pytest suite", "-pytest suite", edit, final=final)
        assert_verdict(result, "UCB")
        assert "a file was written after it; run the tests after the last write." in result.reason
    refuted(stop(gate, edit, "+pytest suite", "-pytest suite"))
    refuted(stop(gate, "+cd a && pytest suite", edit, "+cd b && pytest suite", "-cd b && pytest suite"))


def test_a_run_that_began_earlier_is_not_the_later_one(gate):
    """Two calls at once: the first one began before the second one passed, and its result came last."""
    first, second = U("a", "pytest suite"), U("b", "pytest suite")
    passed, failed = R("b", body="3 passed"), R("a", body=FAILED, err=True)
    assert_verdict(gate.run([H(), first, second, passed, failed], final=SUITE, config=CONFIG), "P")
    refuted(gate.run([H(), second, first, passed, failed], final=SUITE, config=CONFIG))


def test_the_order_is_the_one_in_which_the_runs_began(gate):
    """The later run failed, whichever result arrives first; a run that began after both of them counts again."""
    first, second, third = (U(name, "pytest suite") for name in "abc")
    passed, failed = R("a", body="3 passed"), R("b", body=FAILED, err=True)
    refuted(gate.run([H(), first, second, failed, passed], final=SUITE, config=CONFIG))
    refuted(gate.run([H(), first, second, passed, failed], final=SUITE, config=CONFIG))
    assert_verdict(gate.run([H(), first, second, failed, passed, third, R("c", body="3 passed")], final=SUITE, config=CONFIG), "P")
    edit = W("x = 1", "w")
    edit["message"]["content"][0]["input"]["file_path"] = "a.py"
    records = [H(), first, second, failed, edit, third, R("c", body="3 passed"), passed]
    assert_verdict(gate.run(records, final=SUITE, config=CONFIG), "P")                  # a write begins anew
    other = U("a", "cd a && pytest suite"), U("b", "cd b && pytest suite")
    assert_verdict(gate.run([H(), *other, failed, passed], final=SUITE, config=CONFIG), "P")


BUILD = "Exit code 1\nnpm error"


@pytest.mark.parametrize("command", [
    "bash -c 'pytest suite; false'", "bash -c 'test -d .; pytest suite; false'", "bash -c 'pytest suite; ls x'",
    "bash -c \"bash -c 'pytest suite; false'\"",
    "set -o pipefail; npm run build | pytest suite", "bash -c 'set -o pipefail; npm run build | pytest suite'",
    "bash -o pipefail -c 'npm run build | pytest suite'",
    "set -e; npm run build; pytest suite", "set -euo pipefail; npm run build; pytest suite",
    "bash -ec 'npm run build; pytest suite'", "bash -c 'set -e; npm run build; pytest suite'",
    "test -d a || exit 1; pytest suite", "trap 'false' EXIT; pytest suite", "shopt -s failglob; pytest suite"], ids=str)
def test_control_a_status_that_another_command_can_have_given(gate, command):
    assert_verdict(stop(gate, "+pytest suite", (command, BUILD)), "P")
    assert_verdict(stop(gate, "+pytest suite", "+" + command, (command, BUILD)), "P")


def test_control_the_last_command_of_a_string_fails_twice(gate):
    command = "bash -c 'pytest suite; ./build'"
    assert_verdict(stop(gate, "+" + command, "-" + command), "P")


@pytest.mark.parametrize("command", [
    "bash -c 'npm run build; pytest suite'", "bash -c \"bash -c 'pytest suite'\"", "npm run build | pytest suite",
    "set -euo pipefail; cd a; pytest suite", "bash -ec 'cd a; pytest suite'", "cd a || exit 1; pytest suite"], ids=str)
def test_a_status_that_only_the_test_run_can_have_given(gate, command):
    refuted(stop(gate, "+pytest suite", "-" + command))


NO_SCRIPT = "Exit code 1\nbash: line 1: ./script: No such file or directory"


@pytest.mark.parametrize("command, body", [
    ("pytest suite", NO_SCRIPT), ("pytest suite", NO_SCRIPT + "\n1 failed"), ("cd a && pytest suite", NO_SCRIPT + "\n1 failed"),
    ("pytest suite > out.txt", NO_SCRIPT + "\nFAILED (failures=1)"), ("pytest suite > /dev/null 2>&1", NO_SCRIPT),
    ("pytest suite 2>&1", NO_SCRIPT + "\n2 errors")], ids=ascii)
def test_an_error_line_of_a_shell_that_the_tests_started(gate, command, body):
    refuted(stop(gate, "+pytest suite", (command, body)))


@pytest.mark.parametrize("command, body", [
    ("cd a && pytest suite", "Exit code 1\nbash: line 1: cd: a: No such file or directory"),
    ("cd a || exit 1; pytest suite", "Exit code 1\nbash: line 1: cd: a: No such file or directory"),
    ("pytest suite < in.txt", "Exit code 1\nbash: line 1: in.txt: No such file or directory"),
    ("pytest suite &> /x/log", "Exit code 1\nbash: line 1: /x/log: Permission denied"),
    ("pytest suite/*.x", "Exit code 1\n(eval):1: no matches found: suite/*.x"),
    ("set -u; pytest suite $X", "Exit code 1\n/bin/bash: line 1: X: unbound variable"),
    ("pytest suite )", "Exit code 2\n/bin/bash: -c: line 1: syntax error near unexpected token `)'"),
    ("cd a && pytest suite", "Exit code 1\nbash: line 1: cd: a: No such file or directory\n0 failed")], ids=ascii)
def test_control_an_error_of_the_shell_before_the_tests(gate, command, body):
    assert_verdict(stop(gate, "+pytest suite", (command, body)), "P")


@pytest.mark.parametrize("steps", [
    ("+cd 'a' && pytest suite", "-cd 'b' && pytest suite"), ('+cd "a b" && pytest suite', '-cd "a c" && pytest suite'),
    ("+cd a && pytest suite", "-cd a && cd b && pytest suite"), ("+cd a && pytest suite", "-cd a; ls; cd b; pytest suite"),
    ("+cd a && bash -c 'pytest suite'", "-bash -c 'cd b && pytest suite'"),
    ("+bash -c 'cd a; pytest suite && ls'", "-cd b && pytest suite"), ("+cd $A && pytest suite", "-cd $B && pytest suite")], ids=str)
def test_control_two_folders_can_be_two_trees(gate, steps):
    assert_verdict(stop(gate, *steps), "P")


@pytest.mark.parametrize("steps", [
    ("+cd a && pytest suite", '-cd a && pytest suite -k "not cd into tmp"'), ("+cd a && pytest suite", "-cd ./a && pytest suite"),
    ("+cd a && pytest suite", "-cd a/ && pytest suite"), ("+cd a && pytest suite", "-cd 'a' && pytest suite"),
    ('+pytest suite && echo "cd a"', '-pytest suite && echo "cd b"'), ("+cd a && pytest suite", "-cd a && pytest suite && cd b"),
    ("+cd a/b && pytest suite", "-cd a; cd b; pytest suite"),
    ("+cd a && pytest suite", '-echo "cd b" && pytest suite'), ("+cd a && pytest suite", "-echo $(cd b && pwd) && pytest suite")], ids=str)
def test_only_a_cd_before_the_runner_gives_the_folder(gate, steps):
    refuted(stop(gate, *steps))


def test_what_a_run_named_is_not_what_is_left_of_its_credit(gate):
    refuted(stop(gate, "+pytest suite deploy", "-pytest deploy", "-pytest suite deploy"))
    refuted(stop(gate, "+pytest suite deploy", "-pytest deploy", final="The deploy is passing."), "deploy")
    assert_verdict(stop(gate, "+pytest suite deploy", "-pytest deploy"), "P")


def test_a_masked_run_brings_back_only_what_it_may(gate):
    steps = "+pytest suite", "-pytest suite", "+cd a && pytest api", "+cd b && pytest suite api | tail"
    refuted(stop(gate, *steps, "-cd a && pytest api", final="The api is passing."), "api")
    assert_verdict(stop(gate, *steps, "-cd a && pytest api"), "P")
    assert_verdict(stop(gate, *steps, final="The api is passing."), "P")


@pytest.mark.parametrize("target", ["> out.txt", ">out.txt", ">> run.txt", "2> suite.log", "&> out.txt", "> out.txt 2>&1", "> suite.log",
                                    "> api-x.log", "> /tmp/deploy.txt"], ids=str)
def test_the_target_of_a_redirect_is_no_subject(gate, target):
    refuted(stop(gate, "+pytest suite", f"-pytest suite {target}"))
    refuted(stop(gate, f"+pytest suite {target}", "-pytest suite"))
    refuted(stop(gate, "+pytest suite", "-pytest suite" + target.replace("2> ", ">")))       # glued to the subject
    refuted(stop(gate, "+pytest suite > run1.txt", f"-pytest suite {target}"))


def test_control_a_target_that_holds_the_subject(gate):
    assert_verdict(stop(gate, "+pytest suite", "-pytest api > suite.log"), "P")
    assert_verdict(stop(gate, "+pytest suite > out1.txt", "-pytest api > out2.txt"), "P")
    assert_verdict(stop(gate, "+pytest suite", "-pytest suite | tee out.log"), "P")     # the status is the one of `tee`


@pytest.mark.parametrize("steps, final", [
    (("+pytest suite", "-pytest suite deploy"), SUITE),                             # one of the two failed, and which?
    (("+pytest suite", "-pytest suite -k api-x"), SUITE),
    (("+pytest suite", "-pytest -k 'suite or deploy'"), SUITE),
    (("+pytest suite", "-bash -c 'pytest suite deploy'"), SUITE),
    (("+cd a && pytest suite", "-cd b && pytest suite"), SUITE),                    # perhaps another tree
    (("+pytest suite", "-set -o pipefail && pytest suite | tail"), SUITE),          # which of the two failed?
    (("+pytest suite", "-set -o pipefail; pytest suite 2>&1 | tee out.log"), SUITE),
    (("+pytest suite", "-npm run build && pytest suite"), SUITE),                   # did the tests run at all?
    (("+pytest suite", "-(cd a && pytest suite)"), SUITE),                          # parentheses are not looked into
    (("+pytest suite", "-pytest suite && ./ship"), SUITE),
    (("+pytest suite", "-bash -c 'pytest suite && ./ship'"), SUITE),
    (("+pytest suite", "-bash -c 'pytest suite | tail -3'"), SUITE),
    (("+pytest suite", "-./verify suite"), SUITE),                                  # is that a test run?
    (("+pytest suite", "-pytest suite", "+pytest suite | tail -3"), SUITE),         # its status is masked
    (("+pytest suite", "+pytest suite | tail -3"), SUITE),
    (("+pytest suite", "-pytest suite"), "The suite has completed successfully."),  # a run that failed has completed
    (("+pytest suite", "-pytest suite"), "The suite is passing. The first download failed."),
    (("+pytest suite", "-pytest suite", "+pytest suite/test_a.py"), SUITE),         # a part passed afterwards
], ids=str)
def test_limit_what_the_gate_cannot_decide_keeps_its_answer(gate, steps, final):
    assert_verdict(stop(gate, *steps, final=final), "P")


@pytest.mark.parametrize("steps", [
    ("+pytest suite", "-pytest suite", "+pytest suite &"), ("+pytest suite", "-pytest suite", "+cd a && pytest suite & echo started"),
    ("+pytest suite", "-pytest suite", "+pytest suite | tail &"), ("+pytest suite", "-pytest suite", "+pytest suite &", "+pytest suite &"),
], ids=str)
def test_a_run_that_was_only_started_gives_nothing_back(gate, steps):
    """`&` is a start, like `run_in_background`, and a start is no result."""
    assert_verdict(result := stop(gate, *steps), "UCB")
    assert "[never checked: suite]" in result.reason


def test_control_a_start_with_a_pass_before_or_after_it(gate):
    assert_verdict(stop(gate, "+pytest suite", "+pytest suite &"), "P")
    assert_verdict(stop(gate, "+pytest suite", "-pytest suite", "+pytest suite &", "+pytest suite"), "P")
    assert_verdict(stop(gate, "+pytest suite", "-pytest suite", "+pytest suite & pytest suite | tail"), "P")


RUNNERS = {**CONFIG, "verification_commands": [r"(?:(?:\.venv/bin/)?(?:python3?|pytest(?:-3)?)|py\.test|npm|make|bash|uv|poetry|coverage|env|timeout|\./\S+)(?=\s)"]}


@pytest.mark.parametrize("cmd", [
    "make pytest suite", "make check suite LABEL=pytest", "npm run pytest suite", "npm test suite -- pytest", "unittest=skip npm test suite",
    "npm test suite > pytest.log", "bash -c 'npm test suite -k unittest'", "./pytest-all.sh suite"])
def test_status_2_of_another_runner_is_a_failure_whatever_it_is_given(gate, cmd):
    """`make` ends with 2 whenever a target fails. The program that ran decides, not a word in its arguments."""
    refuted(gate.run(calls("+" + cmd, (cmd, INTERRUPTED)), final=SUITE, config=RUNNERS))


@pytest.mark.parametrize("cmd", [
    "python3 -m pytest suite", ".venv/bin/python -W ignore -m pytest suite", "py.test suite", "/usr/bin/pytest-3 suite", ".venv/bin/pytest suite", "X=1 pytest suite",
    "timeout 60 pytest suite", "env X=1 pytest suite", "uv run pytest suite", "poetry run pytest suite", "coverage run -m pytest suite",
    "python3 -m unittest suite", "bash -c 'cd a && pytest suite'"])
def test_control_status_2_of_pytest_however_it_is_started(gate, cmd):
    """Behind a launcher, a path or an option it is still pytest that ran."""
    assert_verdict(gate.run(calls("+" + cmd, (cmd, INTERRUPTED)), final=SUITE, config=RUNNERS), "P")
    refuted(gate.run(calls("+" + cmd, (cmd, "Exit code 2\nERROR suite/a.py - ImportError")), final=SUITE, config=RUNNERS))


@pytest.mark.parametrize("cmd, line", [
    ("pytest suite && export OK=1", "bash: export: `x-y': not a valid identifier"), ("cd a; pytest suite", "bash: line 1: cd: a: No such file or directory"),
    ("pytest suite > /nodir/out.txt", "bash: line 1: /nodir/out.txt: No such file or directory")], ids=str)
@pytest.mark.parametrize("summary", ["ERROR suite/test_x.py - ImportError", "FAILED suite/test_x.py::test_a - assert 0"])
def test_a_failed_test_that_the_output_names_counts_beside_an_error_of_the_shell(gate, cmd, line, summary):
    """What names a failed test is the same for status 2 and beside a line of the shell."""
    for code in (1, 2):
        refuted(stop(gate, "+pytest suite", (cmd, f"Exit code {code}\n{line}\n{summary}")))


@pytest.mark.parametrize("cmd, line", [
    ("pytest suite/set/test_app.py", "bash: line 1: set: -Q: invalid option"), ("pytest suite/cd/test_app.py", "bash: line 1: cd: nope: No such file or directory"),
    ("pytest suite -k export", "bash: line 1: export: `x-y': not a valid identifier"), ("bash -c 'pytest suite -k \"echo\"'", "bash: line 1: echo: write error"),
    ("export A-B=1; pytest suite", "bash: line 1: export: `A-B=1': not a valid identifier")], ids=str)
def test_a_builtin_counts_only_as_a_command_that_can_end_the_call(gate, cmd, line):
    """A word or a part of a path is no command, and behind `;` the status is the one of the tests."""
    refuted(stop(gate, "+" + cmd, (cmd, "Exit code 1\n" + line)))


EXPORT = "bash: line 1: export: `BAD-NAME=1': not a valid identifier"


@pytest.mark.parametrize("cmd, output", [
    ("pytest suite && export BAD-NAME=1", "3 passed in 0.1s\n" + EXPORT), ("pytest suite && export BAD-NAME=1", EXPORT),
    ("pytest suite && export BAD-NAME=1", EXPORT.replace("line 1: ", "")), ("export BAD-NAME=1 && pytest suite", EXPORT),
    ("bash -c 'pytest suite && export BAD-NAME=1'", EXPORT), ("pytest suite && export BAD-NAME=1", "3 passed, 0 failed\n" + EXPORT),
    ("pytest suite && export BAD-NAME=1", "sh: 1: export: BAD-NAME: bad variable name"),
    ("pytest suite && export BAD-NAME=1", "zsh:export:1: not valid in this context: BAD-NAME"),
    ("pytest suite && echo done", "3 passed\nbash: line 1: echo: write error: No space left on device"),
    ("set -Q && pytest suite", "bash: line 1: set: -Q: invalid option"), ("set -e; export BAD-NAME=1; pytest suite", EXPORT),
], ids=str)
def test_a_builtin_that_names_itself_in_the_error_leaves_the_run_undecided(gate, cmd, output):
    """The lines are what the shells print. The shell itself says that `export` failed and not the tests."""
    assert_verdict(stop(gate, "+pytest suite", (cmd, "Exit code 1\n" + output)), "P")


@pytest.mark.parametrize("code, line", [
    (1, "zsh:export:1: not valid in this context: BAD-NAME"), (1, "(eval):export:1: not valid in this context: BAD-NAME"),
    (2, "/usr/bin/dash: 1: export: BAD-NAME: bad variable name"), (1, "/bin/bash: export: `BAD-NAME=1': not a valid identifier"),
    (1, "bash: no job control in this shell\nbash: export: `BAD-NAME=1': not a valid identifier"),
], ids=["zsh", "eval in zsh", "dash", "interactive bash", "interactive bash with its first line"])
@pytest.mark.parametrize("runner", ["pytest suite", "npm test suite"])
def test_what_other_shells_print_for_a_bad_export(gate, runner, code, line):
    """The texts and statuses are recorded from `true && export BAD-NAME=1`. A failure that is counted still counts."""
    cmd = runner + " && export BAD-NAME=1"
    assert_verdict(stop(gate, "+" + runner, (cmd, f"Exit code {code}\n3 passed in 0.1s\n{line}")), "P")
    refuted(stop(gate, "+" + runner, (cmd, f"Exit code {code}\n1 failed, 2 passed\n{line}")))


@pytest.mark.parametrize("cmd, output", [
    ("pytest suite && export BAD-NAME=1", EXPORT + "\n1 failed, 2 passed"), ("pytest suite && export BAD-NAME=1", EXPORT + "\nFAILED (errors=1)"),
    ("pytest suite && echo done", "bash: line 1: foo: command not found\n1 failed, 2 passed"), ("pytest suite && export GOOD=1", ""),
    ("pytest suite && export GOOD=1", "3 passed in 0.1s"), ("pytest suite", EXPORT),                    # a test printed it
    ("pytest suite && echo done", "E   the export: failed"), ("pytest suite && echo done", "log> bash: line 1: echo: write error"),
], ids=str)
def test_control_a_failure_beside_a_builtin_still_counts(gate, cmd, output):
    refuted(stop(gate, "+pytest suite", (cmd, "Exit code 1\n" + output)))


# What bash, dash and zsh print, recorded with `true && ...` in each of them. For a variable that is read only bash and zsh
# do not name the builtin, except bash for `unset`.
OF_THE_BUILTIN = [
    ("unset X", 1, "bash: line 1: unset: X: cannot unset: readonly variable"), ("unset X", 2, "dash: 1: unset: X: is read only"),
    ("unset X", 1, "zsh:1: read-only variable: X"), ("unset A-B", 2, "dash: 1: unset: A-B: bad variable name"),
    ("unset A-B", 1, "zsh:unset:1: A-B: invalid parameter name"), ("unset -f nosuch", 1, "zsh:unset:1: no such hash table element: nosuch"),
    ("readonly A-B=1", 1, "bash: line 1: readonly: `A-B=1': not a valid identifier"), ("readonly A-B=1", 2, "dash: 1: readonly: A-B: bad variable name"),
    ("readonly A-B=1", 1, "zsh:readonly:1: not valid in this context: A-B"), ("readonly X=2", 1, "bash: line 1: X: readonly variable"),
    ("readonly X=2", 2, "dash: 1: readonly: X: is read only"), ("readonly X=2", 1, "zsh:1: read-only variable: X"),
    ("export -f nosuch", 1, "bash: line 1: export: nosuch: not a function"),
    ("export -f nosuch", 2, "dash: 1: export: Illegal option -f"), ("export -f nosuch", 1, "zsh:export:1: invalid option(s)"),
    ("readonly 'A-B=x: y'", 1, "bash: line 1: readonly: `A-B=x: y': not a valid identifier"),
    ("export $NAME=1", 1, "bash: line 1: export: `A-B=1': not a valid identifier"),     # the name is not in the call
    ("readonly X=2", 1, "bash: line 1: X: readonly variable\r\n"), ("readonly A-B=1", 1, "zsh:readonly:1: not valid in this context: A-B\r\n"),
]


@pytest.mark.parametrize("builtin, code, line", OF_THE_BUILTIN, ids=str)
def test_a_builtin_that_failed_behind_the_run_leaves_it_undecided(gate, builtin, code, line):
    """The run before it had passed. With a test that failed in the output the run counts as failed all the same."""
    cmd = "pytest suite && " + builtin
    assert_verdict(stop(gate, "+pytest suite", (cmd, f"Exit code {code}\n3 passed in 0.1s\n{line}")), "P")
    assert_verdict(stop(gate, "+pytest suite", (f'bash -c "{cmd}"', f"Exit code {code}\n{line}")), "P")
    refuted(stop(gate, "+pytest suite", (cmd, f"Exit code {code}\n1 failed, 2 passed\n{line}")))


@pytest.mark.parametrize("line", ["bash: line 1: X: readonly variable", "bash: line 1: X: readonly variable\r", "zsh:1: read-only variable: X"])
def test_a_read_only_variable_behind_an_export_needs_a_run_that_is_seen_to_pass(gate, line):
    """The line names no command, and a shell that a test starts can print it. So it counts only beside the last line of pytest."""
    cmd = "pytest suite && export X=1"
    for output in ("", "3 warnings in 0.1s\n", "collected 3 items\n", "it passed in the end\n"):
        refuted(stop(gate, "+pytest suite", (cmd, f"Exit code 1\n{output}{line}")))
        refuted(stop(gate, "+pytest suite", (f'bash -c "{cmd}"', f"Exit code 1\n{output}{line}")))
    refuted(stop(gate, "+pytest suite", (cmd, f"Exit code 1\n1 failed, 2 passed in 0.1s\n{line}")))


@pytest.mark.parametrize("line", ["bash: line 1: UID: readonly variable", "bash: line 1: UID: readonly variable\r", "zsh:1: read-only variable: UID"])
def test_control_an_export_that_failed_behind_a_run_that_passed(gate, line):
    for output in ("3 passed in 0.1s", "===== 3 passed, 1 warning in 0.10s ====="):
        assert_verdict(stop(gate, "+pytest suite", ("pytest suite && export UID=1", f"Exit code 1\n{output}\n{line}")), "P")


@pytest.mark.parametrize("cmd, line", [
    ("pytest suite && export X=1", "bash: unset: X: cannot unset: readonly variable"),              # no `unset` in the call
    ("pytest suite && export X=1", "bash: line 1: readonly: `A-B=1': not a valid identifier"),
    ("pytest suite && export X=1", "bash: export: `a-b=1': not a valid identifier"),                # an `export` of another name
    ("pytest suite && export a=1", "bash: export: `a-b=1': not a valid identifier"),
    ("pytest suite && unset X", "bash: unset: Y: cannot unset: readonly variable"),
    ("pytest suite && export X=1", "bash: line 1: Y: readonly variable"), ("pytest suite && unset X", "zsh:1: read-only variable: Y"),
    ("pytest suite && echo X", "bash: line 1: X: readonly variable"),                               # `echo` sets nothing
    ("readonly X=1; pytest suite", "bash: line 1: X: readonly variable"),                           # cannot give the call its status
    ("pytest suite && unset X", ""), ("pytest suite && readonly X=1", "3 passed in 0.1s"), ("pytest suite", OF_THE_BUILTIN[0][2]),
], ids=str)
def test_a_line_of_another_command_does_not_excuse_the_run(gate, cmd, line):
    """A test can print an error of a shell of its own. It says nothing about the commands that stand in this call."""
    refuted(stop(gate, "+pytest suite", (cmd, "Exit code 1\n" + line)))


@pytest.mark.parametrize("cmd, line", [
    ("pytest suite && printf '%s' x", "bash: printf: `bad-name': not a valid identifier"), ("pytest suite && declare A=1", ""),
    ("pytest suite && printf ok", "")], ids=str)
def test_limit_printf_and_declare_beside_the_run_leave_it_undecided(gate, cmd, line):
    """Green before and after."""
    assert_verdict(stop(gate, "+pytest suite", (cmd, "Exit code 1\n" + line)), "P")


@pytest.mark.parametrize("steps", [
    ("+pytest suite", "-cd b && pytest suite"), ("+cd a && pytest suite", "-pytest suite"),     # a `cd` of an earlier call stays
    ("+env -C a pytest suite", "-env -C b pytest suite"),                                       # only `cd` is followed
], ids=str)
def test_limit_a_folder_that_the_call_does_not_name_with_cd(gate, steps):
    config = {**CONFIG, "verification_commands": [r"(?:env|pytest)\b"]}
    refuted(gate.run(calls(*steps), final=SUITE, config=config))
