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


def show_crash(kind, error, trace) -> None:
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log. If that fails, Python would
    print both errors as they are, so one fixed line stands for it."""
    try:
        sys.stderr.write(no_command("".join(traceback.format_exception(kind, error, trace))))
    except BaseException:
        try:
            sys.stderr.write("Traceback (most recent call last) could not be shown\n")
        except BaseException:
            pass
