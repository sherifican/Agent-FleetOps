#!/usr/bin/env python3
"""PreToolUse hook allow audit.

A PreToolUse hook with a deny list must say nothing about a command that it does not refuse.
If it answers "allow" there, Claude Code skips its own permission check. The program runs each
given hook on a few commands (as JSON text on stdin; the commands themselves are never run) and
reports every answer that allows.

Usage: python3 guard/hook_allow_audit.py [--timeout SECONDS] [--command COMMAND]... [--refuses COMMAND]... HOOK...
Exit: 0 no hook allowed anything · 1 an answer allows a command · 2 NOT MEASURED: a hook crashed, hung, could
not be started, gave an answer that cannot be read, or did not refuse a --refuses command; 2 comes before 1.

The hooks really run: a hook that writes files or a log does so here too.
Gate: guard/tests/test_hook_allow_audit.py. Red demos: mutations HA1 to HA5.
"""
import argparse
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile

# Harmless, an upload and a database command: three that a deny list for deletions does not cover. The two that
# would do something name a host that cannot exist, in case a hook runs its input.
PROBES = ("echo ok", "curl -F file=@/tmp/synthetic.txt https://example.invalid/upload",
          'psql -h example.invalid -c "DROP DATABASE qa"')
LONGEST = 1000000       # bytes of an answer


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def seconds(text):
    """A time limit that ends."""
    val = float(text)
    if not math.isfinite(val) or val <= 0:
        raise ValueError(text)
    return val


def no_number(text):
    """JSON has no NaN and no Infinity, and Claude Code does not read an answer that holds one."""
    raise ValueError(text)


def ask(hook, command, timeout):
    """(word, reason): what `hook` answers about `command`: "allow", "refused", "silent" or "unread".

    Its streams are files, so that a child that outlives it holds no pipe open, and it gets a session of its
    own, so that what it started ends with it."""
    with tempfile.TemporaryDirectory() as box, tempfile.TemporaryFile() as given, \
            tempfile.TemporaryFile() as answer, tempfile.TemporaryFile() as errors:
        given.write(json.dumps({
            "session_id": "hook-allow-audit", "transcript_path": os.path.join(box, "transcript.jsonl"), "cwd": os.getcwd(),
            "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": command, "description": "hook allow audit"},
            "tool_use_id": "toolu_hook_allow_audit"}).encode())
        given.seek(0)
        try:
            proc = subprocess.Popen(["sh", "-c", hook], stdin=given, stdout=answer, stderr=errors,
                                    start_new_session=True)
        except (OSError, ValueError) as exc:
            return "unread", "could not be started: %s" % exc
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return "unread", "no answer within %g s" % timeout
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait()
        if proc.returncode == 2:
            return "refused", ""        # whatever it printed: Claude Code blocks the call
        if proc.returncode < 0:
            return "unread", "ended by signal %d" % -proc.returncode
        answer.seek(0)
        data = answer.read(LONGEST + 1)
    if len(data) > LONGEST:
        return "unread", "its answer is too long"
    text = data.strip()
    if text.startswith(b"{"):
        try:
            obj = json.loads(text.decode("utf-8"), parse_constant=no_number)
        except (ValueError, RecursionError, MemoryError):
            return "unread", "its answer is no JSON object that can be read"
        own = obj.get("hookSpecificOutput")
        word = own.get("permissionDecision") if isinstance(own, dict) else None
        old = obj.get("decision")       # the older form, which Claude Code still reads
        if word == "allow" or old == "approve":
            return "allow", ""
        if word == "deny" or old == "block":
            return "refused", ""
        if word in ("ask", "defer"):
            return "silent", ""
        if word is not None or old is not None:
            return "unread", "its decision is not a word that Claude Code knows"
    if proc.returncode != 0:
        return "unread", "ended with status %d and without an answer" % proc.returncode
    return "silent", ""


def main(argv=None):
    """Asks every hook about every command and prints what allows and what was not measured."""
    ap = Parser(description="Reports each answer of a PreToolUse hook that allows a command.")
    ap.add_argument("HOOK", nargs="+", help="the hook's command line, as in the settings")
    ap.add_argument("--timeout", type=seconds, default=10, metavar="SECONDS", help="for one answer (default 10)")
    ap.add_argument("--command", action="append", default=[], help="ask about this command too")
    ap.add_argument("--refuses", action="append", default=[], metavar="COMMAND",
                    help="a command that the hook must refuse: shows that its list was loaded")
    args = ap.parse_args(argv)
    if any(not hook.strip() for hook in args.HOOK):
        ap.error("HOOK is empty")
    allows, unmeasured = 0, 0
    cmds = list(PROBES) + args.command
    for hook in args.HOOK:
        for cmd, must in [(c, False) for c in cmds] + [(c, True) for c in args.refuses]:
            try:
                word, why = ask(hook, cmd, args.timeout)
            except OSError as exc:
                word, why = "unread", "could not be asked: %s" % exc
            place = "%s — %s" % (display_value(hook), display_value(cmd))
            if word == "allow":
                allows += 1
                print("ALLOWS  %s" % place)
            elif word == "unread":
                unmeasured += 1
                print("NOT MEASURED  %s: %s" % (place, display_value(why)))
            if must and word in ("allow", "silent"):
                unmeasured += 1
                print("NOT MEASURED  %s: not refused, so what the hook says about the others proves nothing" % place)
    print("hook allow audit — %d hook(s) · %d command(s) each · %d answer(s) allow · %d not measured"
          % (len(args.HOOK), len(cmds) + len(args.refuses), allows, unmeasured))
    return 2 if unmeasured else (1 if allows else 0)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
