"""A write takes back what an earlier test run in the turn had earned, and nothing else.

The runner is one that an adopter configured; none is built in. No command in here is executed.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import A, Gate, H, Q, R, U, W, _meta, assert_verdict  # noqa: E402

CONFIG = {"verification_commands": [r"pgrep\b", r"pytest\b", r"systemctl\s+status\b", r"supervisorctl\s+status\b", r"\./verify\b"],
          "subjects": [r"suite", r"deploy", r"api[\w-]*"], "claim_patterns": [r"is (?:passing|running)"]}
CLAIM = "The suite is passing."
NOTE = "  • Test run of suite: a file was written after it; run the tests after the last write."


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def ran(id="t", cmd="pytest -q suite", **result):
    return [U(id, cmd), R(id, body="3 passed", **result)]


def tool(name, id="w", failed=False, **fields):
    use = _meta({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": id, "name": name, "input": fields or {"file_path": "/x/a.py", "content": "x = 1"}}]}},
        "P", "S", False)
    return [use, R(id, body="File has not been read yet" if failed else "ok", **({"err": True} if failed else {}))]


def run(gate, *steps, final=CLAIM, config=CONFIG):
    return gate.run([H(), *(record for step in steps for record in step)], final=final, config=config)


def stale(result):
    assert_verdict(result, "UCB")
    assert result.reason.count("  • ") == 2 and NOTE in result.reason.splitlines(), result.reason
    assert "[never checked: suite]" in result.reason


@pytest.mark.parametrize("name", ["Write", "Edit", "NotebookEdit"])
def test_a_write_after_the_run_takes_the_credit_back(gate, name):
    stale(run(gate, ran(), tool(name)))


def test_a_configured_write_tool_counts_too(gate):
    for tools in ({"Save": ["body"]}, {"Save": ["body"], "Write": ["content"]}):
        stale(run(gate, ran(), tool("Save"), config={**CONFIG, "write_tools": tools}))
    assert_verdict(run(gate, ran(), tool("Save")), "P")           # a tool the gate does not know


def test_a_failed_write_counts(gate):
    """The flag says that the call failed, not that the file is as it was."""
    stale(run(gate, ran(), tool("Edit", failed=True)))


def test_a_write_without_a_result_counts(gate):
    stale(run(gate, ran(), tool("Write")[:1]))


def test_a_write_issued_while_the_tests_ran_counts(gate):
    test, write = ran(), tool("Write")
    stale(run(gate, [test[0], write[0], test[1], write[1]]))
    stale(run(gate, [test[0], write[0], write[1], test[1]]))
    assert_verdict(run(gate, [write[0], test[0], write[1], test[1]]), "P")      # written first, then tested


def test_the_same_without_a_prompt_id(gate):
    """The older pairing of calls and results, by scan_turn itself."""
    module = gate.module()
    cfg = dict(module.DEFAULT_CONFIG, **CONFIG)

    def found(*steps):
        return [row[:2] for row in module.scan_turn([r for step in steps for r in step], *module.compile_config(cfg), cfg=cfg)]
    test, write = ran(), tool("Write")
    assert found(test, [A(CLAIM)]) == found(write, test, [A(CLAIM)]) == []
    assert found(test, write, [A(CLAIM)]) == found([test[0], write[0], test[1]], [A(CLAIM)]) == [("is passing", ["suite"])]


def test_a_new_run_earns_it_again(gate):
    assert_verdict(run(gate, ran(), tool("Edit"), ran("t2")), "P")
    stale(run(gate, ran(), tool("Edit"), ran("t2"), tool("Edit", "w2")))
    masked = run(gate, ran(), tool("Edit"), ran("t2", "pytest suite; echo done"))
    assert "status masked by a later command" in masked.reason and NOTE not in masked.reason


FAILED_AGAIN = "  • Test run of suite: a file was written after it, and the last attempt to run it again did not pass."
FAILS = {"err": True, "body": "Exit code 1\n1 failed, 2 passed"}


def again(id="t2", cmd="pytest -q suite", err=True, body=FAILS["body"]):
    return [U(id, cmd), R(id, body=body, err=err)]


@pytest.mark.parametrize("steps", [
    (ran(), tool("Edit"), again()), (ran(), tool("Edit"), again(body="Exit code 2")),
    (ran(), tool("Edit"), again(body=[{"type": "text", "text": FAILS["body"]}])),
    (ran(), tool("Edit"), again(cmd="cd x && pytest -q suite")), (ran(), tool("Edit"), again("t2"), again("t3")),
    (ran(), tool("Edit"), again(), tool("Edit", "w2")),
    (ran(), tool("Edit"), again(body="Exit code 1\r\n1 failed, 2 passed\r\n")), (ran(), tool("Edit"), again(body="Exit code 10")),
], ids=["exit-1", "exit-2", "text-blocks", "after-cd", "twice", "and-a-write", "cr-lf", "exit-10"])
def test_a_new_run_that_fails_is_the_reason(gate, steps):
    """It said that the tests had to be run after the last write, and they had been."""
    result = run(gate, *steps)
    assert_verdict(result, "UCB")
    assert result.reason.count("  • ") == 2 and FAILED_AGAIN in result.reason.splitlines(), result.reason
    assert "[never checked: suite]" in result.reason


def test_control_what_is_no_failed_run_after_the_write_keeps_its_sentence(gate):
    """Green before and after. A refused call did not run, one that began before the write tested the old file, and the
    status of a pipe is not the one of the tests."""
    refused = again(body="Permission to use Bash has been denied."), again(body="PreToolUse:Bash hook error: no")
    for last in (*refused, again(cmd="pytest -q deploy"), again(cmd="ls suite"), again()[:1],
                 again(cmd="pgrep -af suite", body="Exit code 2"), again(cmd="pytest suite | head", body="Exit code 2")):
        stale(run(gate, ran(), tool("Edit"), last))
    test, write = again(), tool("Edit")
    stale(run(gate, ran(), [test[0], write[0], write[1], test[1]]))
    assert_verdict(run(gate, ran(), tool("Edit"), again(), ran("t3")), "P")
    masked = run(gate, ran(), tool("Edit"), again(), ran("t3", "pytest suite; echo done"))
    assert "status masked by a later command" in masked.reason and "did not pass" not in masked.reason
    alone = run(gate, again())
    assert_verdict(alone, "UCB")
    assert "Test run of" not in alone.reason


@pytest.mark.parametrize("body", [
    "Exit code 0", "Exit code 0\n3 passed", "Exit code 00", "Exit code 1\nPreToolUse hook refused Bash before execution",
    "Exit code 1\r\nThe sandbox blocked this command", "Exit code 126\nbash: /usr/bin/pytest: Permission denied",
    "Exit code 1 and more", "Exit code", "",
], ids=ascii)
def test_a_status_of_0_or_a_refusal_is_no_run_that_failed(gate, body):
    """The reason said that the last attempt did not pass. The call was refused, or no status says that it failed."""
    stale(run(gate, ran(), tool("Edit"), again(body=body)))


def test_control_before_the_write_the_credit_holds(gate):
    """In the reply, and in the body of the write itself. Green before and after."""
    assert_verdict(run(gate, ran()), "P")
    assert_verdict(run(gate, tool("Write"), ran()), "P")
    assert_verdict(run(gate, ran(), [A(CLAIM)], tool("Write"), final=Q), "P")
    assert_verdict(run(gate, ran(), [W(CLAIM)], final=Q), "P")


def test_the_second_report_has_no_credit(gate):
    result = run(gate, ran(), [W(CLAIM, "w1"), W(CLAIM, "w2")], final=Q)
    assert_verdict(result, "UCB")
    assert result.reason.count("written to report.md") == 1 and NOTE in result.reason


@pytest.mark.parametrize("probe, claim", [
    ("pgrep -af deploy", "The deploy is running."),
    ("pgrep -af suite", "The suite is running."),
    ("pgrep -af 'pytest suite'", "The suite is running."),
    ("systemctl status suite", CLAIM),
    ("supervisorctl status api-test", "The api-test is running."),
    ("supervisorctl status deploy", "The deploy is running."),
    ("./verify deploy", "The deploy is running."),
], ids=str)
def test_control_a_liveness_check_keeps_its_credit(gate, probe, claim):
    """Also when it names a suite or a thing with `test` in its name. Green before and after."""
    assert_verdict(run(gate, ran(cmd=probe), tool("Edit"), final=claim), "P")


@pytest.mark.parametrize("probe", ["pgrep -af suite", "pgrep -af 'pytest suite'"])
def test_a_process_list_has_no_credit_for_a_result(gate, probe):
    """Two rows of the control above said that it backs "is passing". It keeps its credit for "is running" only."""
    for steps in ([ran(cmd=probe)], [ran(cmd=probe), tool("Edit")]):
        result = run(gate, *steps)
        assert_verdict(result, "UCB")
        assert "it only lists processes, and that shows no result" in result.reason


def test_only_the_credit_of_the_test_run_goes(gate):
    result = run(gate, ran(), ran("p", "pgrep -af deploy"), tool("Edit"), final="The suite is passing. The deploy is running.")
    stale(result)
    for steps in ([ran(), ran("p", "pgrep -af suite")], [ran("p", "pgrep -af suite"), ran()]):      # both had credited it
        assert_verdict(run(gate, *steps, tool("Edit"), final="The suite is running."), "P")
        assert_verdict(run(gate, *steps), "P")
        stale(run(gate, *steps, tool("Edit")))          # but only the test run had shown that it is passing


def test_a_runner_under_its_own_name_is_known_by_the_suite_it_credits(gate):
    stale(run(gate, ran(cmd="./verify suite"), tool("Edit")))


def test_a_known_runner_loses_the_credit_for_any_subject(gate):
    claim = "The deploy is passing."
    assert_verdict(run(gate, ran(cmd="pytest deploy"), final=claim), "P")
    result = run(gate, ran(cmd="pytest deploy"), tool("Edit"), final=claim)
    assert_verdict(result, "UCB")
    assert NOTE.replace("suite", "deploy") in result.reason.splitlines(), result.reason


@pytest.mark.parametrize("command", ["cd x && npm test deploy", "cd x && CI=1 make test deploy", "cd x && go test deploy",
                                     "python3 -B -q -u -m pytest deploy", "python3 -W ignore -m pytest deploy",
                                     "env X=1 python3 -m pytest deploy", "timeout 60 pytest deploy"])
def test_how_the_run_is_started_does_not_matter(gate, command):
    config = {**CONFIG, "verification_commands": [r"(?:env|timeout|python3)\b.*\bpytest\b", r"(?:npm|make|go) test\b", r"grep\b"]}
    claim = "The deploy is passing."
    assert_verdict(run(gate, ran(cmd=command), final=claim, config=config), "P")
    result = run(gate, ran(cmd=command), tool("Edit"), final=claim, config=config)
    assert_verdict(result, "UCB")
    assert NOTE.replace("suite", "deploy") in result.reason.splitlines(), result.reason
    assert_verdict(run(gate, ran(cmd="grep pytest deploy.log deploy"), tool("Edit"), final=claim, config=config), "P")


def test_control_a_shell_command_that_writes_is_not_recognised(gate):
    """The stated limit."""
    for command in ("sed -i s/a/b/ a.py", "cat > a.py <<'EOF'\nx = 1\nEOF", "echo x > a.py"):
        assert_verdict(run(gate, ran(), ran("s", command)), "P")


RUNS = ["pytest", "pytest -q a", "py.test a", "/usr/bin/pytest a", "CI=1 pytest a", "python3 -m pytest a", "python -m unittest a",
        "python3.12 -u run_tests.py", "uv run pytest a", "poetry run pytest", "npx jest a", "npx vitest run", "npm test", "npm run test:unit",
        "yarn test a", "go test ./...", "cargo test", "cargo nextest run", "make test", "make check", "./gradlew check", "ctest", "tox -e a",
        "./run_tests.sh", "bash scripts/test.sh", "scripts/run-suite a", "bundle exec rspec", "node --test", "runTests a",
        "python3 -B -q -u -m pytest a", "python3 -B -q -u -E -s -I -m pytest a", "python3 -W ignore -m pytest a",
        "python3 -X dev -W 'ignore:a b' -m pytest a", "python3 -BW ignore -mpytest a", ".venv/bin/python -m pytest a",
        "env X=1 python3 -m pytest a", "env pytest a", "/usr/bin/env -i -u HOME X='a b' python3 -W ignore -m pytest a", "timeout 60 pytest a",
        "timeout -k 5 --signal=INT 60 python3 -m pytest a", "X='a b' pytest a", "X=1 timeout 60 env Y=2 pytest a",
        "bash -euo pipefail scripts/test.sh", "/usr/bin/npm test", "pnpm test", "bun test", "deno test", "mvn test",
        "gradle test", "mix test", "swift test", "dotnet test", "manage.py test a", "nextest run", "anything test a", "env X=1 make tests",
        "ssh test pytest a", "find test -exec pytest a"]
SEARCHES = ["grep test a.log", "grep tests a", "grep test: a.log", "/usr/bin/grep test a", "X=1 grep test a", "timeout 5 grep test a",
            "env X=1 zgrep test a", "'grep' test a", "\\grep test a", "(grep test a", "rg test a", "sed test a", "awk test a",
            "cat test a", "timeout 5 cat test", "head test", "less test", "curl test a", "ping test a", "jq test a.json",
            "stat test", "lsof test", "look test words.txt", "/usr/bin/look test a"]
OTHERS = ["supervisorctl status test-worker", "pm2 describe test", "squeue -u test", "docker ps --filter ancestor=img:latest",
          "curl http://test/health", "kubectl get pods -n test", "pgrep -af pytest", "ps -C pytest", "systemctl status test",
          "/opt/test/bin/ctl status a", "MODE=test ctl status a", "test -f a.pid", "latest a", "contest a", "attest a", "inspect a",
          "special a", "testbedctl a", "cargo check", "health check", "grep pytest a", "cat pytest.log", "pgrep pytest",
          "timeout 5 grep pytest a", "env X=1 pgrep -f pytest", "timeout 5 pgrep test", "timeout 60 cat pytest.log", "timeout 5 test -f a.pid",
          "python3 -W ignore status.py pytest", *SEARCHES, "env X=pytest ctl a", "env", "timeout 5", "timeout -k", "bash -x deploy.sh pytest"]
STATED_LIMITS_TOO_MANY = ["sudo test -f a.pid", "nohup test -f a.pid"]
STATED_LIMITS = ["uv run --with x python -m pytest a", "sudo pytest a", "nice pytest a", "docker run img pytest a", "node -r x --test a",
                 "./verify a"]


def test_a_search_for_the_word_test_is_no_test_run(gate):
    """It lost its credit to a write, and the reason called it a test run."""
    claim, config = "The deploy is running.", {**CONFIG, "verification_commands": [r"grep\b"]}
    for word in ("test", "error"):
        assert_verdict(run(gate, ran(cmd=f"grep {word} deploy.log"), tool("Edit"), final=claim, config=config), "P")
    config = {**CONFIG, "verification_commands": [r"look\b"]}
    assert_verdict(run(gate, ran(cmd="look test deploy"), tool("Edit"), final=claim, config=config), "P")


SHELLS = {**CONFIG, "verification_commands": [r"(?:(?:ba|da|z)?sh|env|timeout|test|\./test|npm)\b", r"\["], "claim_patterns": [r"is (?:running|passing)"]}


@pytest.mark.parametrize("command", [
    'bash -c "test -f deploy.pid"', "sh -c 'test -f deploy.pid'", "/bin/sh -c 'test -f deploy.pid'", "env test -f deploy.pid",
    'env X=1 bash -c "test -f deploy.pid"', 'bash -lc "test -f deploy.pid"',
    'bash -euo pipefail -c "(test -f deploy.pid)"', "bash -c $'test -f deploy.pid'", 'bash -c "test -f deploy.pid && echo yes"',
    'cd x && env test -f deploy.pid', 'cd x && bash -c "test -d x || test -f deploy.pid"',
    'cd x && test -f suite.pid', "test -f suite.pid", "[ -f suite.pid ]", 'bash -c "[ -f suite.pid ]"',
    'bash -c "test -f suite.pid; echo yes"', 'bash -c "test -d x; ! test -f suite.pid"', "env /usr/bin/test -f suite.pid",
    "timeout 5 test -f suite.pid", "X=1 test -f suite.pid", "X=1 test -f deploy.pid"])
def test_the_own_test_of_the_shell_is_no_test_run(gate, command):
    """It looks at a file. It lost its credit to a write, and the reason called it a test run."""
    claim = f"The {'suite' if 'suite' in command else 'deploy'} is running."
    assert_verdict(run(gate, ran(cmd=command), tool("Edit"), final=claim, config=SHELLS), "P")


@pytest.mark.parametrize("command", [
    'bash -c "test -d venv && pytest deploy"', "sh -c 'test -d venv || exit 1; npm test deploy'",
    'env X=1 bash -c "test -d venv && (cd x; python3 -m pytest deploy)"', 'bash -c "! test -d x && ./verify suite"',
    'bash -c "pytest deploy"', "env npm test deploy", "test -d venv && npm test deploy", "./test suite",
    "bash test.sh deploy", 'bash -c "test.sh deploy"', "sh tests/run.sh deploy"])
def test_control_a_runner_beside_it_is_still_a_test_run(gate, command):
    """Green before and after."""
    subject = "suite" if "suite" in command else "deploy"
    result = run(gate, ran(cmd=command), tool("Edit"), final=f"The {subject} is passing.", config=SHELLS)
    assert_verdict(result, "UCB")
    assert NOTE.replace("suite", subject) in result.reason.splitlines(), result.reason


@pytest.mark.parametrize("command", ["bash -c 'true; test -f suite.pid'", "bash -c 'test -d x; ls; echo \"a; pytest suite; b\"'"])
def test_limit_what_the_string_of_a_shell_can_hide(gate, command):
    """Taken for a test run, before and after. It asks for a new run after a write and never lets a claim through."""
    assert_verdict(run(gate, ran(cmd=command), final="The suite is running.", config=SHELLS), "P")
    assert_verdict(run(gate, ran(cmd=command), tool("Edit"), final="The suite is running.", config=SHELLS), "UCB")


@pytest.mark.parametrize("command", [
    "bash -c 'test -z x && echo \"not run; pytest suite\"'", "bash -c \"test -f 'x; pytest suite'\"", "sh -c \"[ -f 'a|pytest suite' ]\"",
    "bash -c 'test -d x; echo \"a; pytest suite; b\"'", "bash -c 'echo \"pytest suite\"'", "bash -c 'cd a && printf \"pytest suite\"'",
    "bash -c 'if test -z x; then echo \"no pytest suite\"; fi'", "bash -c '{ test -z x; echo \"a; pytest suite\"; }'",
    "bash -c \"test -z x; bash -c 'echo pytest suite'\"", "bash -c 'test -z x # pytest suite'",
    "timeout 5 bash -c 'test -z x && echo \"a; pytest suite\"'", "bash -c 'export MESSAGE=\"pytest suite\"'", "bash -c 'set -- suite'",
    "bash -c \"cd 'x; pytest suite'\"", "bash -c \"export A='x; pytest suite'\"", "bash -c 'set -- \"x; pytest suite\"'",
    "bash -c 'echo \"literal \\$(pytest suite)\"'", "bash -c 'echo \\`pytest suite\\`'", "bash -c \"echo '\\$(pytest suite)'\"",
    "bash -c 'echo \"a <(pytest suite)\"'"])
def test_text_in_the_string_of_a_shell_is_no_command(gate, command):
    """Nothing runs in it but the shell's own test and what only says something, so it checked no suite."""
    result = run(gate, ran(cmd=command), final="The suite is passing.", config=SHELLS)
    assert_verdict(result, "UCB")
    assert "[never checked: suite]" in result.reason


@pytest.mark.parametrize("command", [
    "bash -c 'unset A; echo \"pytest suite\"'", "bash -c 'readonly A=1; echo \"pytest suite\"'", "bash -c 'readonly A=\"pytest suite\"'",
    "bash -c 'unset suite'", "bash -c \"unset A; bash -c 'echo pytest suite'\"", "bash -c 'readonly A; printf \"pytest suite\"'"])
def test_unset_and_readonly_look_at_nothing(gate, command):
    """Like `export`: beside them the text of an `echo` is still only text."""
    result = run(gate, ran(cmd=command), final="The suite is passing.", config=SHELLS)
    assert_verdict(result, "UCB")
    assert "[never checked: suite]" in result.reason


@pytest.mark.parametrize("command", [
    "bash -c 'unset A; pytest suite'", "bash -c 'readonly A=\"$(pytest suite)\"'", "bash -c 'unset A; echo \"pytest suite\" | sh'",
    "bash -c 'declare -p suite'", "bash -c 'typeset -p suite'", "bash -c 'declare A=1; echo \"pytest suite\"'"])
def test_control_what_runs_beside_them_keeps_its_credit(gate, command):
    """Green before and after. `declare` and `typeset` are not on the list: with `-p` they do look at something."""
    assert_verdict(run(gate, ran(cmd=command), final="The suite is passing.", config=SHELLS), "P")


@pytest.mark.parametrize("command", [
    "bash -c 'pytest suite'", "bash -c 'test -d v && pytest suite'", "bash -c 'test -d v; pytest suite; echo done'",
    "bash -c 'test -d v && pytest suite | tee log'", "bash -c 'test -d v; (cd a && pytest suite)'", "bash -c 'x=$(pytest suite)'",
    "bash -c 'test -d v && echo \"got $(pytest suite)\"'", "bash -c 'test -d v && `pytest suite`'", "bash -c 'if test -d v; then pytest suite; fi'",
    "bash -c 'test -d v && { pytest \"suite\"; }'", "bash -c \"test -d v && bash -c 'pytest suite'\"", "bash -c 'pytest \"$1\"' _ suite",
    "bash -c 'export A=\"$(pytest suite)\"'", "bash -c \"echo '$(pytest suite)'\"", "bash -c 'echo \"it is \\\" $(pytest suite)\"'",
    "bash -c 'export A=1; pytest suite'", "bash -c './verify && echo \"suite ok\"'", "bash -c \"bash -c './verify'; echo suite ok\"", "bash -c 'test -d v && echo \"pytest suite\" | sh'", "bash -c 'test -d v && ssh h \"cd a; pytest suite\"'"])
def test_control_a_runner_in_the_string_of_a_shell_keeps_its_credit(gate, command):
    """Green before and after: it is a check, and it is a test run that a write makes old."""
    assert_verdict(run(gate, ran(cmd=command), final="The suite is passing.", config=SHELLS), "P")
    assert_verdict(run(gate, ran(cmd=command), tool("Edit"), final="The suite is passing.", config=SHELLS), "UCB")


@pytest.mark.parametrize("command", ["bash -c 'test -f suite.pid'", "bash -c 'test -f suite.pid && echo yes'", "bash -c \"test -f 'my suite'\"",
                                     "bash -c \"test -d v; bash -c 'test -f suite.pid'\"", "bash -c 'cd suite && test -f x.pid'", "bash -c 'cd suite'",
                                     "bash -c 'test -f \"$1\"' _ suite.pid"])
def test_control_a_file_that_a_string_tests_is_looked_at(gate, command):
    assert_verdict(run(gate, ran(cmd=command), final="The suite is running.", config=SHELLS), "P")


def test_a_file_check_with_a_runner_in_its_text_is_no_test_run(gate):
    """A write makes no file check old, and `echo` beside it runs nothing."""
    command = "bash -c 'test -f suite.pid && echo \"a; pytest suite\"'"
    assert_verdict(run(gate, ran(cmd=command), tool("Edit"), final="The suite is running.", config=SHELLS), "P")


def test_limit_text_beside_another_command_keeps_its_credit(gate):
    """`ls` checks nothing here, but the gate cannot tell it from a check, so the old answer stands."""
    assert_verdict(run(gate, ran(cmd="bash -c 'ls; echo \"pytest suite\"'"), final="The suite is passing.", config=SHELLS), "P")


def test_which_commands_run_tests(gate):
    module = gate.module()
    assert [c for c in RUNS if module._tested(c, {"a"}) != {"a"}] == []
    assert [c for c in OTHERS if module._tested(c, {"a"})] == []
    assert [c for c in STATED_LIMITS_TOO_MANY if module._tested(c, {"a"}) != {"a"}] == []
    assert [c for c in STATED_LIMITS if module._tested(c, {"a"})] == []
    assert module._tested("ctl show", {"a", "suite", "unit-tests", "api-test", "test-runner", "latest", "spec"}) == {"suite", "unit-tests", "spec"}


LIVE = "The deploy is still running."
STOP_NOTE = "Probe of deploy: a later command could stop or restart it"


def observed(id="p", cmd="pgrep -af deploy", body="12345 deploy"):
    return [U(id, cmd), R(id, body=body)]


@pytest.mark.parametrize("command", [
    "pkill -f deploy", "systemctl stop deploy", "systemctl restart deploy", "kill 12345",
    "cd x && sudo /bin/systemctl --user restart deploy.service", "kill -TERM 77 12345 &", "pkill -n deploy",
    "k\"\"ill 12345", "\\pkill deploy", "system'ctl' stop deploy",
])
def test_stop_withdraws_only_older_liveness_credit(gate, command):
    first = [*observed(), *observed("b", "pgrep -af build", "77 build"), A(LIVE)]
    stopped = [H(), *first, U("s", command), R("s", body="")]
    blocked = gate.run(stopped)
    assert_verdict(blocked, "UCB", contains=[STOP_NOTE])
    assert "never checked: deploy" not in blocked.reason
    assert_verdict(gate.run([*stopped, *observed("again")]), "P")
    if "77" not in command:
        assert_verdict(gate.run(stopped, final="The build is still running."), "P")


@pytest.mark.parametrize("command", [
    "pkill -f deploy2", "systemctl status deploy", "systemctl stop build > deploy.log",
    "kill 1234", "kill 123456", "kill -0 12345", "echo 'pkill -f deploy'",
    "cat <<EOF\nsystemctl stop deploy\nEOF", "true # kill 12345",
])
def test_stop_near_misses(gate, command):
    assert_verdict(gate.run([H(), *observed(), U("s", command), R("s", body="")]), "P")


@pytest.mark.parametrize("command", ["pkill -f deploy", "kill 12345"])
def test_stop_in_a_batch_follows_issue_order(gate, command):
    probe, result = observed(body=[{"type": "text", "text": "12345 deploy"}])
    stop = U("s", command)
    for after in ([], [R("s", body="Exit code 1", err=True)], [R("s", body="Permission denied", err=True)],
                  [R("s", body="Command running in background with ID: b1")]):
        assert_verdict(gate.run([H(), probe, stop, *after, result]), "UCB", contains=[STOP_NOTE])
        assert_verdict(gate.run([H(), stop, probe, result, *after]), "P")
    newer = observed("new", body="88 deploy")
    assert_verdict(gate.run([H(), *newer, probe, stop, result]), "UCB", contains=[STOP_NOTE])
    assert_verdict(gate.run([H(), probe, stop, *newer, result]), "P")


def test_stop_pid_belongs_to_the_observation(gate):
    both = observed(cmd="ps aux | grep -E 'deploy|build'", body="user 12345 0 deploy\nuser 99 0 build")
    rows = [H(), *both, U("s", "kill -9 12345")]
    assert_verdict(gate.run(rows), "UCB", contains=[STOP_NOTE])
    assert_verdict(gate.run(rows, final="The build is still running."), "P")
    assert_verdict(gate.run([H(), *observed(body="99 deploy --port 12345"), U("s", "kill 12345")]), "P")
    assert_verdict(gate.run([H(), *observed(body="count 12345"), U("s", "kill 12345")]), "P")
    assert_verdict(gate.run([H(), *observed(), U("s", "pkill deploy"), *observed("n", body="88 deploy"),
                             U("k", "kill 12345")]), "P")


def test_stop_respects_claim_order_and_status(gate):
    earlier = [H(), *observed(), W(LIVE), U("s", "systemctl stop deploy")]
    assert_verdict(gate.run(earlier, final=Q), "P")
    assert_verdict(gate.run([*earlier, W(LIVE, id="w2")], final=Q), "UCB", contains=[STOP_NOTE, "report.md"])
    assert_verdict(gate.run([*earlier, *observed("later", "pgrep -af deploy | tail")]), "UCB")
    assert_verdict(gate.run([H(), *observed(cmd="pgrep -af deploy && pkill deploy")]), "UCB", contains=[STOP_NOTE])
    assert_verdict(gate.run([H(), *observed(cmd="pkill deploy && pgrep -af deploy")]), "P")
    assert_verdict(gate.run([H(), U("s", "pkill deploy")]), "UCB")
    assert_verdict(gate.run([H(), *observed(), U("s", "pkill deploy", side=True)]), "P")


REPORT = "cat > report.md <<EOF\n%s\nEOF\n" % LIVE


@pytest.mark.parametrize("command,verdict", [
    (REPORT, "P"), (REPORT + "pkill -f deploy", "P"), (REPORT + "pkill -f deploy > /dev/null 2>&1", "P"),
    (REPORT + "kill 12345; true", "P"), ("echo '%s' > report.md && systemctl stop deploy" % LIVE, "P"),
    ("echo '%s' | tee report.md; pkill deploy" % LIVE, "P"),
    ("pkill -f deploy\n" + REPORT, "UCB"), ("pkill deploy | cat\n" + REPORT, "UCB"),
    (REPORT + "pkill deploy\n" + REPORT, "UCB"), ("pkill deploy; echo '%s' | tee report.md" % LIVE, "UCB"),
    (REPORT + "pkill deploy | tee log.txt", "UCB"),
    (REPORT + "pkill deploy &", "P"), (REPORT + "echo 'for a while (then) &' && pkill deploy", "P"),
    ("while true; do " + REPORT + "pkill deploy; done", "UCB"), ("for i in 1 2; do\n" + REPORT + "pkill deploy\ndone", "UCB"),
    ("f() {\n" + REPORT + "}\npkill deploy\nf", "UCB"), ("f() (\n" + REPORT + ")\npkill deploy\nf", "UCB"),
    ("echo '%s' > report.md & pkill deploy" % LIVE, "UCB"), ("(echo '%s' > report.md) & pkill deploy" % LIVE, "UCB"),
    ("(echo '%s' > report.md &); pkill deploy" % LIVE, "UCB"),
    ("{ " + REPORT + "} & pkill deploy", "UCB"),
])
def test_stop_and_report_in_one_call(gate, command, verdict):
    rows = [H(), *observed(), U("s", command), R("s", body="")]
    assert_verdict(gate.run(rows, final=Q), verdict, contains=[STOP_NOTE, "report.md"] if verdict == "UCB" else [])
    assert_verdict(gate.run(rows), "P" if command == REPORT else "UCB")


def test_stop_in_the_background_counts_without_a_result(gate):
    stop = U("s", "pkill -f deploy")
    stop["message"]["content"][0]["input"]["run_in_background"] = True
    assert_verdict(gate.run([H(), *observed(), stop]), "UCB", contains=[STOP_NOTE])
    assert_verdict(gate.run([H(), *observed(), stop, *observed("again")]), "P")


def test_stop_names_only_the_stopped_subject_for_a_new_check(gate):
    both = "The deploy and the build are still running."
    rows = [H(), *observed(), U("s", "pkill -f deploy"), R("s", body="")]
    assert_verdict(gate.run(rows, final=both), "UCB", contains=["[check again: deploy; never checked: build]"])


def test_stop_keeps_test_results_separate(gate):
    checks = [*ran(), *observed(cmd="systemctl status suite"), U("s", "pkill suite")]
    assert_verdict(run(gate, checks), "P")
    assert_verdict(run(gate, checks, tool("Edit")), "UCB", contains=[NOTE])
    assert_verdict(run(gate, checks[2:]), "UCB", contains=["Probe of suite: a later command"])
