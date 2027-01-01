#!/usr/bin/env python3
"""dispatch_outcome.py — how did a dispatched job end, or is that unknown.

    python3 guard/dispatch_outcome.py OUTPUT [OUTPUT ...]

Beside each OUTPUT stand the two records that templates/dispatch-wrapper.sh.template writes: OUTPUT.started.json,
written before the worker starts, and OUTPUT.receipt.json, written on every exit path. One line per OUTPUT, in the
order given. A start record without a receipt of the same attempt is an UNKNOWN outcome, not a failure: the worker
may still be running, or may have done part of its work. Check what it changed before you start it again.

Exit: 0 every line OK · 1 a job that ended otherwise · 2 an unknown outcome or a record that cannot be used.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys

MAX_RECORD = 1_000_000
OUTCOMES = ("ok", "partial", "empty", "usage", "timeout")
FLAGS = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)


class Unusable(Exception):
    """A record or an artifact cannot be used; the text is the reason."""


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def no_constant(name):
    raise ValueError("%s is no JSON number" % name)


def unique(pairs):
    """An object as a dict. With a name in it twice, json.loads keeps the last value and says nothing."""
    found = {}
    for name, value in pairs:
        if name in found:
            raise ValueError("a name stands twice in one object")
        found[name] = value
    return found


def opened(path):
    """`path` as an open regular file, or None when nothing is there. A dead link, a folder or a FIFO is there."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return None
    fd = os.open(path, FLAGS)
    if not stat.S_ISREG(os.fstat(fd).st_mode):            # asked before open(), which leaves the descriptor of a folder open
        os.close(fd)
        raise Unusable("not a regular file")
    return open(fd, "rb")


def read_record(path):
    """One record as a dict, or None when it is not there at all. Raises Unusable on anything else."""
    try:
        fh = opened(path)
        if fh is None:
            return None
        with fh:
            raw = fh.read(MAX_RECORD + 1)
        if len(raw) > MAX_RECORD:
            raise Unusable("larger than %d bytes" % MAX_RECORD)
        record = json.loads(raw.decode("utf-8"), parse_constant=no_constant, object_pairs_hook=unique)
        if not isinstance(record, dict):
            raise Unusable("not a JSON object")
        if "attempt" in record:
            text_of(record, "attempt")
        return record
    except (Unusable, OSError, ValueError, RecursionError) as exc:
        raise Unusable("%s cannot be used: %s" % (os.path.basename(path), exc))


def text_of(record, key):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise Unusable("%s is no text" % key)
    return value


def check_receipt(receipt):
    """A receipt with a value that this program does not know is refused, not read as something near to it."""
    if text_of(receipt, "outcome") not in OUTCOMES:
        raise Unusable("the outcome of the receipt is none of " + ", ".join(OUTCOMES))
    if type(receipt.get("exit_status")) is not int:
        raise Unusable("the exit_status of the receipt is no whole number")
    if not isinstance(receipt.get("sha256", 0), (str, type(None))):
        raise Unusable("the sha256 of the receipt is neither text nor null")


def digest_of(path):
    """The sha256 of the artifact, or None when it is not there or holds nothing, as the wrapper writes it."""
    try:
        fh = opened(path)
        if fh is None:
            return None
        digest, empty = hashlib.sha256(), True
        with fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
                empty = False
        return None if empty else digest.hexdigest()
    except (Unusable, OSError) as exc:
        raise Unusable("the artifact cannot be read: %s" % exc)


def judge(path):
    """(exit code, line) for one OUTPUT."""
    shown = display_value(path)
    try:
        started, receipt = read_record(path + ".started.json"), read_record(path + ".receipt.json")
        if started is None and receipt is None:
            raise Unusable("no start record and no receipt, so nothing here says that a job was started")
        if started is not None:
            attempt, begun = text_of(started, "attempt"), text_of(started, "timestamp")
            if receipt is None or receipt.get("attempt") != attempt:
                return 2, ("OUTCOME UNKNOWN: %s: started %s, and %s. It may still be running, or it was cut off. "
                           "Check what it changed before you start it again." % (shown, display_value(begun),
                           "there is no receipt of this attempt" if receipt is None else "the receipt there is of another attempt"))
        check_receipt(receipt)
        outcome, status, digest = receipt["outcome"], receipt["exit_status"], receipt["sha256"]
        if digest_of(path) != digest:
            raise Unusable("the file is not the one that the receipt describes")
        if read_record(path + ".started.json") != started:     # hashing takes time, and the next run may have begun
            raise Unusable("another run at this path began during the check")
        if outcome == "ok" and (status != 0 or digest is None):
            raise Unusable("the receipt says ok and contradicts itself")
    except Unusable as exc:
        return 2, "CANNOT CHECK: %s: %s" % (shown, display_value(str(exc)))
    note = "" if started is not None else " (no start record)"
    if outcome == "ok":
        return 0, f"OK: {shown}{note}"
    # "usage" says that no worker was started. An older wrapper wrote it after a closed terminal, too, and then the output
    # exists, if only as an empty file.
    hint = "" if outcome == "usage" and not os.path.lexists(path) else ". It may have changed something before it ended: look at that before you start it again."
    return 1, f"ENDED {outcome} (exit {status}): {shown}{note}{hint}"


def main(argv=None):
    ap = Parser(description="Say how a dispatched job ended, or that its outcome is unknown.")
    ap.add_argument("outputs", nargs="+", metavar="OUTPUT", help="the output file of a dispatched job")
    worst = 0
    for path in ap.parse_args(argv).outputs:
        code, line = judge(path)
        print(display_value(line))
        worst = max(worst, code)
    return worst


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
