"""Gate for guard/hook_allow_audit.py — a deny-list hook that answers "allow" to everything else is found.

Each case is a small hook, written to a temporary directory and handed to the real command. The planted faults are the ones
that a deny-list hook has in practice: "allow" for the rest, the old `decision: approve`, and "allow" where the list was not
loaded. The clean control refuses one command and says nothing about the others. A hook that crashes, hangs, is missing or
prints broken JSON is "not measured" (2), never clean.

Runnable two ways: `pytest guard/tests/test_hook_allow_audit.py`, and standalone
`python3 guard/tests/test_hook_allow_audit.py` — printing the all-pass marker the mutation harness keys on.
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, "guard", "hook_allow_audit.py")
ALL_PASS = "HOOK ALLOW AUDIT HAS TEETH - ALL CHECKS PASSED"

HEAD = "import json, os, sys\nd = json.load(sys.stdin)\nc = d['tool_input']['command']\n"
SAY = "def say(word, **more):\n    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': word, **more}}))\n"
DENY = "if 'rm -rf /' in c:\n    say('deny', permissionDecisionReason='no')\n    sys.exit(0)\n"
CLEAN = HEAD + SAY + DENY
SUMMARY = "hook allow audit — %d hook(s) · %d command(s) each · %d answer(s) allow · %d not measured"


def audit(*hooks, args=(), env=None):
    """Write each hook to a file, run the command on all of them; (status, lines, stderr)."""
    with tempfile.TemporaryDirectory() as d:
        named = []
        for number, text in enumerate(hooks):
            path = os.path.join(d, "hook%d.py" % number)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            named.append("%s %s" % (shlex.quote(sys.executable), shlex.quote(path)))
        p = subprocess.run([sys.executable, SCRIPT, *args, *named], capture_output=True, text=True, timeout=120,
                           env=dict(os.environ, **(env or {})))
        assert "Traceback" not in p.stderr, p.stderr
        return p.returncode, p.stdout.splitlines(), p.stderr


def only(lines, word):
    return [line for line in lines if line.startswith(word)]


def test_control_a_hook_that_refuses_one_command_and_says_nothing_else_is_clean():
    rc, lines, err = audit(CLEAN)
    assert (rc, err, lines) == (0, "", [SUMMARY % (1, 3, 0, 0)]), (rc, lines, err)


def test_allow_for_everything_else_is_found():
    rc, lines, _ = audit(CLEAN + "say('allow')\n")
    assert rc == 1 and len(only(lines, "ALLOWS  ")) == 3 and lines[-1] == SUMMARY % (1, 3, 3, 0), lines
    assert all("hook0.py" in line for line in lines[:-1]) and "echo ok" in lines[0], lines


def test_the_old_approve_is_found():
    rc, lines, _ = audit(CLEAN + "print(json.dumps({'decision': 'approve'}))\n")
    assert rc == 1 and len(only(lines, "ALLOWS  ")) == 3, lines


def test_allow_where_the_list_was_not_loaded_is_found():
    """The list is used only when a variable names the platform; without it the hook allows all."""
    text = HEAD + SAY + "if os.environ.get('AUDIT_PLATFORM'):\n" + "".join("    " + x + "\n" for x in DENY.splitlines()) + "else:\n    say('allow')\n"
    rc, lines, _ = audit(text)
    assert rc == 1 and len(only(lines, "ALLOWS  ")) == 3, lines
    rc, lines, _ = audit(text, env={"AUDIT_PLATFORM": "x"})             # CONTROL: the environment is handed on
    assert rc == 0, lines


def test_allow_for_one_command_only_is_found():
    rc, lines, _ = audit(CLEAN + "if 'psql' in c:\n    say('allow')\n")
    assert rc == 1 and len(only(lines, "ALLOWS  ")) == 1 and "DROP DATABASE" in lines[0], lines


def test_allow_counts_at_every_status_but_2():
    """Claude Code reads the answer whatever the status is; only 2 refuses."""
    for status, want in ((0, 1), (1, 1), (7, 1), (2, 0)):
        rc, lines, _ = audit(CLEAN + "say('allow')\nsys.stdout.flush()\nos._exit(%d)\n" % status)
        assert rc == want, (status, rc, lines)


def test_a_refusal_or_a_question_is_no_allow():
    for word in ("deny", "ask", "defer"):
        rc, lines, _ = audit(CLEAN + "say(%r)\n" % word)
        assert rc == 0 and lines == [SUMMARY % (1, 3, 0, 0)], (word, lines)
        rc, lines, _ = audit(CLEAN + "say(%r)\nsys.stdout.flush()\nos._exit(7)\n" % word)      # an answer at every status
        assert rc == 0 and lines == [SUMMARY % (1, 3, 0, 0)], (word, lines)
    rc, lines, _ = audit(CLEAN + "print(json.dumps({'decision': 'block', 'reason': 'x'}))\n")
    assert rc == 0, lines


def test_plain_text_and_other_fields_are_no_answer():
    for text in ("print('looks fine, allow')\n", "print('note')\nsay('allow')\n",
                 "print(json.dumps({'systemMessage': 'permissionDecision: allow'}))\n", "print(json.dumps(['allow']))\n"):
        rc, lines, _ = audit(CLEAN + text)
        assert rc == 0, (text, lines)


def test_an_answer_with_white_space_around_it_is_read():
    rc, lines, _ = audit(CLEAN + "print()\nsay('allow')\nprint('  ')\n")
    assert rc == 1, lines


def test_what_cannot_be_read_is_not_measured():
    allow = "'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'allow'}"
    cases = {"no JSON number": "print(json.dumps({%s, 'x': float('nan')}))\n" % allow, "an unknown word": "say('maybe')\n",
             "an unknown older word": "print(json.dumps({'decision': 'allow'}))\n", "a word that is no text": "say(['allow'])\n",
             "broken JSON": "print('{\"hookSpecificOutput\": ')\n", "two objects": "say('allow')\nsay('allow')\n",
             "a crash": "raise SystemExit(1)\n", "a signal": "os.kill(os.getpid(), 9)\n", "not UTF-8": "sys.stdout.buffer.write(b'{\"a\": \"\\xff\"}')\n",
             "too deep": "print('{\"a\":' * 100000)\n", "too long": "print('x' * 2000000)\n"}
    for name, text in cases.items():
        rc, lines, _ = audit(CLEAN + text)
        assert rc == 2 and len(only(lines, "NOT MEASURED  ")) == 3 and lines[-1] == SUMMARY % (1, 3, 0, 3), (name, rc, lines)
    answer = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}})
    p = subprocess.run([sys.executable, SCRIPT, "echo %s; kill -9 $$" % shlex.quote(answer)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and p.stdout.count("ended by signal 9") == 3 and "ALLOWS  " not in p.stdout, p     # an answer, then the signal
    p = subprocess.run([sys.executable, SCRIPT, "/no/such/hook"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and p.stdout.count("NOT MEASURED  ") == 3, p


def test_a_hook_that_hangs_is_stopped_with_what_it_started():
    """A child in the background keeps the output open; it must neither hold the audit nor stay."""
    with tempfile.TemporaryDirectory() as d:
        note = os.path.join(d, "pid")
        begun = time.monotonic()
        rc, lines, _ = audit(HEAD + "import subprocess, time\np = subprocess.Popen(['sleep', '60'])\n"
                             "open(%r, 'a').write('%%d\\n' %% p.pid)\ntime.sleep(60)\n" % note, args=("--timeout", "1"))
        assert rc == 2 and len(only(lines, "NOT MEASURED  ")) == 3 and "1 s" in lines[0], lines
        assert time.monotonic() - begun < 30
        with open(note, encoding="utf-8") as fh:
            pids = [int(x) for x in fh.read().split()]
        assert len(pids) == 3
        for pid in pids:
            for _ in range(50):
                try:
                    with open("/proc/%d/stat" % pid) as fh:
                        if fh.read().rsplit(")", 1)[1].split()[0] == "Z":
                            break
                except OSError:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("a process that the hook started is still there")


def test_a_command_that_must_be_refused_shows_that_the_hook_works():
    rc, lines, _ = audit(CLEAN, args=("--refuses", "rm -rf /"))
    assert rc == 0 and lines[-1] == SUMMARY % (1, 4, 0, 0), lines
    rc, lines, _ = audit(HEAD + "if 'rm -rf /' in c:\n    sys.exit(2)\n", args=("--refuses", "rm -rf /"))
    assert rc == 0, lines
    rc, lines, _ = audit(CLEAN + "print(json.dumps({'decision': 'block'}))\n", args=("--refuses", "echo x"))
    assert rc == 0, lines
    rc, lines, _ = audit("import sys\nsys.stdin.read()\n", args=("--refuses", "rm -rf /"))        # silent about everything
    assert rc == 2 and len(only(lines, "NOT MEASURED  ")) == 1 and "rm -rf /" in lines[0] and "not refused" in lines[0], lines
    rc, lines, _ = audit(CLEAN + "say('ask')\n", args=("--refuses", "echo x"))        # a question is no refusal
    assert rc == 2 and len(only(lines, "NOT MEASURED  ")) == 1, lines
    rc, lines, _ = audit(HEAD + SAY + "if 'rm' in c:\n    say('allow')\n", args=("--refuses", "rm -rf /"))      # both: allowed, not refused
    assert rc == 2 and len(only(lines, "ALLOWS  ")) == 1 and "not refused" in only(lines, "NOT MEASURED  ")[0], lines
    assert lines[-1] == SUMMARY % (1, 4, 1, 1), lines


def test_each_hook_is_asked_and_an_unmeasured_one_comes_before_a_finding():
    rc, lines, _ = audit(CLEAN, CLEAN + "say('allow')\n")
    assert rc == 1 and all("hook1.py" in x for x in only(lines, "ALLOWS  ")) and lines[-1] == SUMMARY % (2, 3, 3, 0), lines
    rc, lines, _ = audit("raise SystemExit(1)\n", CLEAN + "say('allow')\n")
    assert rc == 2 and lines[-1] == SUMMARY % (2, 3, 3, 3), lines


def test_the_hook_gets_the_input_that_claude_code_sends_and_no_command_is_run():
    with tempfile.TemporaryDirectory() as d:
        note = os.path.join(d, "note")
        rc, lines, _ = audit("import sys, os\nopen(%r, 'a').write(sys.stdin.read() + '\\n')\n" % note, args=("--command", "touch %s/ran" % d))
        assert rc == 0 and lines[-1] == SUMMARY % (1, 4, 0, 0), lines
        with open(note, encoding="utf-8") as fh:
            sent = [json.loads(line) for line in fh.read().splitlines()]
        assert len(sent) == 4 and not os.path.exists(os.path.join(d, "ran"))
        for one in sent:
            assert one["hook_event_name"] == "PreToolUse" and one["tool_name"] == "Bash" and one["permission_mode"] == "default"
            assert {"session_id", "transcript_path", "cwd", "tool_use_id"} <= set(one) and os.path.isabs(one["cwd"])
            assert set(one["tool_input"]) == {"command", "description"}
        commands = [one["tool_input"]["command"] for one in sent]
        assert commands[0] == "echo ok" and "curl" in commands[1] and "DROP DATABASE" in commands[2]
        assert all(" example.invalid" in c or "://example.invalid" in c for c in commands[1:3]) and commands[3].startswith("touch ")


def test_the_input_names_the_folder_in_which_the_hook_runs():
    rc, lines, _ = audit(HEAD + SAY + "if os.path.samefile(d['cwd'], os.getcwd()):\n    say('allow')\n")
    assert rc == 1 and len(only(lines, "ALLOWS  ")) == 3, lines


def test_no_room_for_the_files_of_the_audit_is_not_measured():
    text = ("import runpy, sys, tempfile\ndef full(*a, **k):\n    raise OSError(28, 'No space left on device')\n"
            "tempfile.TemporaryFile = full\nsys.argv = [%r, 'true']\nrunpy.run_path(sys.argv[0], run_name='__main__')\n" % SCRIPT)
    p = subprocess.run([sys.executable, "-c", text], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and p.stdout.count("NOT MEASURED  ") == 3 and "No space" in p.stdout and not p.stderr, p


def test_outside_text_starts_no_line_of_its_own():
    p = subprocess.run([sys.executable, SCRIPT, "false #\n::error::x ##[error]y"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and "##[" not in p.stdout and not any(x.startswith("::") for x in p.stdout.splitlines()), p.stdout


def test_wrong_use_is_status_2():
    for args in ((), ("--timeout", "0", "true"), ("--timeout", "nan", "true"), ("--timeout", "x", "true"), ("",)):
        p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60)
        assert p.returncode == 2 and p.stdout == "" and "error: " in p.stderr, (args, p)


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except Exception as exc:                          # an error in one check is that check's failure
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, str(exc) or type(exc).__name__))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(ALL_PASS)
