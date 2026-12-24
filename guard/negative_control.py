#!/usr/bin/env python3
"""negative_control.py — prove the runner can still fail, and for the RIGHT reason.

A committed, deliberately broken config must read as broken on every run. If it ever reads
clean, every green above it is a light wired to nothing.

★ WHY THE ACCEPTANCE TEST IS THIS NARROW. The first version accepted the step if the command
exited non-zero AND the token appeared anywhere in its combined output. Both halves are
satisfiable by accident: a crash that merely PRINTS the config it just read carries the token,
and so does `echo <token>; exit 13`. Measured — both were accepted as "the runner can fail".
A negative control that accepts any failure is not a control; it is a second way to pass.

So the verdict requires all four, together:
  * the gate's DOCUMENTED exit code for a bad config (1) — not merely non-zero,
  * the marker line the gate prints when it rejects a config,
  * the gate's own sentence about THIS token, which only its config validation can produce,
  * no recognized clean verdict line.

A crash, an import error, a missing interpreter, an environment problem: each is non-zero, none
of them produces those four. That failure is UNMEASURED (2) — the control did not run — and is
reported as such rather than being counted as proof of teeth. Output that holds a byte that is not
UTF-8 is UNMEASURED too, whatever its other lines say: they are printed and not judged.

Exit codes: 0 the control behaved · 1 it did not (the runner has lost the ability to fail)
· 2 the control itself could not be run.
"""
import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GATE = os.path.join(HERE, "honesty_stop_gate.py")
FIXTURE = os.path.join(HERE, "tests", "fixtures", "honesty_gate.config.broken.json")

# Named VERIFIER_NAME rather than VERIFIER_NAME: this is the NAME of a verification command that must
# fail to resolve, not a credential — and a constant called VERIFIER_NAME assigned a quoted string is
# what a secret scanner is built to flag, so the old name tripped this repo's own publish gate.
VERIFIER_NAME = "nonexistent-verifier-9f3a"
EXPECTED_RC = 1                      # the gate's documented "this config is bad" exit
MARKER = "check-config: PROBLEMS"    # printed only by the config validation's reject path
REASON = re.compile(r"verification command '%s' does not resolve" % re.escape(VERIFIER_NAME))


def classify(rc, out):
    """(state, reason): accepted 0, measured wrong 1, unmeasured 2."""
    lines = [line.strip() for line in out.splitlines()]
    rejected = any(line == MARKER for line in lines)
    clean = any(line == "check-config: OK" or line.startswith("check-config: OK — ")
                for line in lines)
    if re.search("[\udc80-\udcff]", out):         # run() gives one of these for a byte that is not UTF-8
        return 2, "exit %s, and the output holds bytes that are not UTF-8, so its lines were not judged" % rc
    # `out` is both streams. The runner looks for a crash on stderr only, because a guard may quote one.
    # This gate quotes none, so the sentence anywhere means that it crashed, also when it caught the
    # crash and printed it on stdout: such a run proves nothing, whatever verdict stands beside it.
    if ("Traceback (most recent call last)" in out or rc is None or rc == 127
            or rc < 0 or rc >= 128 or (rc == 1 and not rejected and not clean)):
        return 2, "exit %s without a measurable config verdict" % rc
    if rejected and clean:
        return 1, "conflicting config verdict lines: rejection and OK"
    if rc != EXPECTED_RC:
        return 1, ("exit %s, but a rejected config exits %s here. A non-zero for some other "
                   "reason is not evidence the check fired." % (rc, EXPECTED_RC))
    if not rejected:
        return 1, "exit %s without the %r line — that verdict came from somewhere else." % (
            rc, MARKER)
    if not REASON.search(out):
        return 1, ("the config was rejected, but not for the fixture's own planted reason. "
                   "Echoing the token is not detecting it.")
    return 0, "rejected with exit %s, the marker line, and its own named reason" % rc


def verdict(rc, out):
    """(accepted, reason) for one run of the gate against the broken fixture."""
    state, reason = classify(rc, out)
    return state == 0, reason


def run(config, gate=GATE):
    # Its lines are compared below, so it prints them as they are, whatever this program's own output can encode.
    env = dict(os.environ, HONESTY_GATE_CONFIG=config, PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run([sys.executable, gate, "--check-config"], env=env,
                              capture_output=True, encoding="utf-8", errors="surrogateescape")
    except OSError as exc:
        return None, str(exc)
    return proc.returncode, proc.stdout + proc.stderr


def no_command(text):
    """`text` as printed: a CI log reads `##[error]` or `##vso[...]` as a command, wherever it stands."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", no_command(self.prog if self.prog.isprintable() else repr(self.prog)))

    def error(self, message):
        super().error(no_command(message if message.isprintable() else repr(message)))


def shown(text):
    """`text` as printed, with the number of each byte that is not UTF-8."""
    return no_command(text.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace"))


def main(argv=None):
    ap = Parser(description="the runner's standing negative control")
    ap.add_argument("--config", default=FIXTURE, help="the deliberately broken config")
    args = ap.parse_args(argv)

    rc, out = run(args.config)
    state, why = classify(rc, out)
    if state == 2:
        print("2 UNMEASURED — the control could not be run: %s" % why)
        for line in out.splitlines():
            print("   | %s" % shown(line))
        return 2
    if state == 0:
        print("   broken fixture detected for its own named reason (%s) — the runner can fail" % why)
        return 0
    print("   ⛔ the broken fixture was NOT detected for its OWN reason: %s" % why)
    print("   The runner has lost the ability to fail; every green above it means nothing.")
    for line in out.splitlines():
        print("   | %s" % no_command(line))
    return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
