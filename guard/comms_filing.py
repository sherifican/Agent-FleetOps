#!/usr/bin/env python3
"""comms_filing.py — an ANSWER must never be filed into the ASK queue.

WHY. Twice in one day a message was filed where the recipient was not looking:
  · 2026-07-31, a peer agent -> Fleet: a release-blocking brief landed OUTSIDE CLAUDE-COMMS/
    entirely. Eleven hours of "blocked on Fleet" that was really "blocked on filing".
  · 2026-07-31, Fleet -> a peer agent: a REPLY_* was filed into requests/ (the folder for ASKS).
    a peer agent reported "nothing new from you" and was correct. Sync was healthy; placement was not.

Neither side wrote the convention down, so both broke it. A filing convention nobody asserts is an
implicit contract, and an implicit contract is still a contract — the same class as the yt-dlp
filename shape that produced 0 parsed transcripts, and as the preamble/validator vocabulary drift.
This makes it mechanical.

THE RULE (exactly one, deliberately):
    A file named REPLY_* / NUDGE_* / FOLLOWUP_* must NOT sit in `requests/`.

`requests/` is a queue the recipient works through. An answer parked in it either reads as a new
obligation or is skipped entirely — which is precisely the 2026-07-31 failure.

WHAT THIS DELIBERATELY DOES *NOT* POLICE: `reports/` vs `replies/`. The first draft of this guard
asserted a full prefix->folder mapping and fired on **31 files** across a mature tree, because both
sides file REPLY_* into reports/ routinely. A red rate that high is a hypothesis about the CHECK, not
the corpus — the "always fires" defect, which is exactly as useless as one that never fires and worse,
because the next real red gets waved through. Scope was narrowed to the one misfiling that costs
something. (See feedback-automation-does-its-own-job, third mode.)

Exit codes: 0 = every file correctly filed · 1 = at least one misfiled · 2 = a root is unreadable
(UNMEASURED — never folded into success; a directory we could not check is absent, and absent is loud).

    usage: comms_filing.py [--root DIR] [--fix]
           --fix MOVES misfiled files to the correct sibling folder (prints every move).
"""
import argparse
import os
import re
import shutil
import sys
import traceback

# No baked-in default: one machine's directory layout is not an adopter's. Set COMMS_ROOT or
# pass --root; unset is CANNOT_CHECK, never a scan of a guessed path that happens to be empty.
DEFAULT_ROOT = os.path.expanduser(os.environ.get("COMMS_ROOT", "") or "") or None

# prefix -> the folder it belongs in
# NARROW BY DESIGN. A first draft asserted a full prefix->folder mapping and fired on 31 files across
# a mature tree — both sides routinely file REPLY_* into reports/. A red rate that high is a hypothesis
# about the CHECK, not the corpus (see feedback-automation-does-its-own-job, third mode). So this guard
# now asserts ONE thing, the only misfiling that actually costs anything:
#
#   AN ANSWER MUST NOT BE FILED AS AN ASK.
#
# requests/ is a queue the recipient works through. A REPLY/NUDGE/FOLLOWUP sitting in it is either
# read as a new obligation or skipped entirely — which is exactly what happened on 2026-07-31.
# reports/ vs replies/ is a genuine style split both sides use interchangeably; policing it would be
# noise, and a guard that cries wolf gets the next real one waved through.
ANSWER_PREFIXES = {"REPLY", "NUDGE", "FOLLOWUP"}
ASK_FOLDER = "requests"


# Only these directions are checked; topic sub-folders (kick_gate_sweep/, corpus_multitier/, …) are
# deliberate working areas and are NOT governed by the prefix rule.
DIRECTIONS = ("outbound", "inbound")  # EDIT ME: your channel direction names
GOVERNED = ("requests", "replies", "reports")


def prefix_of(filename):
    stem = os.path.basename(filename)
    head = stem.split("_", 1)[0].upper()
    return head if head in ANSWER_PREFIXES else None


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


def in_line(value):
    """Keep a field on its report line and escape commands for CI logs."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value.replace("\r", "\\r").replace("\n", "\\n"))


def show_crash(kind, error, trace):
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log, as in
    display_value. A message can quote a path, and a path can hold a line break. When this fails, Python would print both
    errors as they are, so one line without a word of theirs says that there was one. run_guards.sh knows it by its start."""
    try:
        # Escape frame names after source lookup, before formatting adds its own line breaks.
        report = traceback.TracebackException(kind, error, trace, compact=True)
        pending = [report]
        while pending:
            part = pending.pop()
            for frame in part.stack:
                frame.filename = in_line(frame.filename)
            pending.extend(part.exceptions or ())
            pending.extend(e for e in (part.__cause__, part.__context__) if e is not None)
        text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", "".join(report.format()))
        sys.stderr.write(re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text))
    except BaseException:
        try:
            name = kind.__name__
            name = ": " + name if name.isascii() and name.isidentifier() else ""
            sys.stderr.write("Traceback (most recent call last) could not be shown%s\n" % name)
        except BaseException:
            pass                                              # there is no stderr to write to


def check(root):
    """Return (misfiled, unmeasured). misfiled = [(path, actual_folder, expected_folder)]."""
    misfiled, unmeasured = [], []
    for direction in DIRECTIONS:
        base = os.path.join(root, direction)
        if not os.path.isdir(base):
            unmeasured.append(f"UNMEASURED: {display_value(base)} — not a readable directory")
            continue
        for folder in GOVERNED:
            d = os.path.join(base, folder)
            if not os.path.isdir(d):
                continue  # a direction need not use every folder
            try:
                names = sorted(os.listdir(d))
            except OSError as err:
                unmeasured.append(f"UNMEASURED: {display_value(d)} — {err.strerror or type(err).__name__}")
                continue
            for name in names:
                p = os.path.join(d, name)
                if not os.path.isfile(p) or not name.lower().endswith(".md"):
                    continue
                pre = prefix_of(name)
                if pre is None:
                    continue  # unrecognised prefix: not governed, not a violation
                if folder == ASK_FOLDER and pre in ANSWER_PREFIXES:
                    misfiled.append((p, folder, "replies"))
    return misfiled, unmeasured


def main(argv=None):
    ap = Parser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--fix", action="store_true",
                    help="MOVE each misfiled file into its correct sibling folder")
    args = ap.parse_args(argv)
    if not args.root:
        print("2 CANNOT_CHECK: no comms root. Pass --root, or set COMMS_ROOT — this check ships "
              "no default, because a guessed layout would scan nothing and report it as clean.")
        return 2

    misfiled, unmeasured = check(args.root)

    for u in unmeasured:
        print(u)
    if not misfiled:
        print(f"comms filing: clean — every governed message is in the folder its prefix implies "
              f"({display_value(args.root)})")
    for p, actual, expected in misfiled:
        print(f"MISFILED  {display_value(os.path.basename(p))}\n"
              f"          an ANSWER filed in {actual}/ (the ASK queue) — it reads as a new "
              f"obligation or is skipped; belongs in {expected}/")
        if args.fix:
            dest_dir = os.path.join(os.path.dirname(os.path.dirname(p)), expected)
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, os.path.basename(p))
            if os.path.exists(dest):
                print(f"          NOT MOVED — {display_value(dest)} already exists (resolve by hand)")
                continue
            shutil.move(p, dest)
            print(f"          -> moved to {expected}/")

    if unmeasured:
        return 2
    return 1 if misfiled else 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
