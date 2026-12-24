#!/usr/bin/env python3
# index every id you have already carded into known_ids.txt; grepping a rendered hub for URLs is how this fleet once re-staged a carded video and overwrote it.
"""Print source video entries whose normalized IDs are absent from a known-id list."""
import argparse
import os
import re
import sys
import traceback
from urllib.parse import parse_qs, urlparse


ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def normalize_id(value):
    """Return a YouTube ID from a supported URL or bare 11-character ID, else None.

    Byte order marks at the start are no part of it: left on, the first new entry of a list was not printed."""
    value = value.lstrip("\ufeff").strip()
    if ID_RE.fullmatch(value):
        return value
    parsed = urlparse(value)
    if parsed.netloc.lower().endswith("youtu.be"):
        candidate = parsed.path.strip("/").split("/", 1)[0]
        return candidate if ID_RE.fullmatch(candidate) else None
    candidate = parse_qs(parsed.query).get("v", [None])[0]
    return candidate if candidate and ID_RE.fullmatch(candidate) else None


def read_known(path):
    known = set()
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            candidate = normalize_id(line.split("|", 1)[0])
            if candidate:
                known.add(candidate)
    return known


def read_source(path, known):
    emitted = set()
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            raw_id, separator, title = line.partition("|")
            video_id = normalize_id(raw_id)
            if video_id and video_id not in known and video_id not in emitted:
                rows.append(f"{video_id}|{title.strip()}\n")
                emitted.add(video_id)
    return rows


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


def no_command(text):
    """`text` as printed, with its line breaks: what a CI log reads as a command, as in display_value, is escaped in it."""
    text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)
    return re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text)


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
            pass


def main(argv=None):
    parser = Parser(description=__doc__)
    parser.add_argument("--known", required=True, help="one known id or URL per line")
    parser.add_argument("--source", required=True, help="one new id|title, URL, or ID per line")
    parser.add_argument("--out", help="write output here instead of stdout")
    args = parser.parse_args(argv)
    for path in (args.known, args.source):
        if not os.path.isfile(path):
            print(f"error: missing input file: {display_value(path)}", file=sys.stderr)
            return 1
    rows = read_source(args.source, read_known(args.known))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.writelines(rows)
    else:
        # A title is text of a stranger. The file of --out, which the next program reads, has it as it is.
        sys.stdout.write("".join(no_command(row) for row in rows))
    return 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    raise SystemExit(main())
