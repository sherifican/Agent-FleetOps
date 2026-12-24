"""
Fleet CLI control-plane.

What it prints can quote a path, an argument, a name or the output of a program. A CI log reads `##[error]` and `##vso[...]`
anywhere in a line, in any letter case, and `::error::` at the start of one, as a command. So every program here prints through
say() and say_json() only.
"""
import json
import re
import sys
import traceback

_COMMAND = re.compile(r"(?ai)(##(?:vso)?)\[")


def no_command(text: str) -> str:
    """`text` with `##[` as `##\\x5b`, and `::` at the start of a line as `\\x3a:`; everything else as it is."""
    return re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", _COMMAND.sub(r"\1\\x5b", text))


def say(text="", file=None) -> None:
    """print(), but no line of it is a command for a CI log."""
    print(no_command(str(text)), file=file)


def say_json(value, **options) -> None:
    """Print `value` as JSON. A `[` that would begin such a command is written as `\\u005b`, the same to a JSON reader."""
    print(_COMMAND.sub(r"\1\\u005b", json.dumps(value, **options)))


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
