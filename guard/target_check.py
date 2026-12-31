#!/usr/bin/env python3
"""target_check.py — was the number that was asked for reached, and is it shown.

    python3 guard/target_check.py target.json result.json
    python3 guard/target_check.py --one-run target1.json result1.json target2.json result2.json

target.json holds name, unit, compare and threshold, and may hold the field and the run. result.json holds name, unit, value,
artifact and field. The value is read from the artifact and must be the same number. With --one-run the values must also come
from one run, whose name stands where each target says. See guard/specs/SPEC_target_check.md.

Exit: 0 MET · 1 NOT MET, NOT SHOWN or NOT ONE RUN · 2 NOT EVALUATED. With several pairs the worst line decides; ONE RUN and
RUNS NOT COMPARED add nothing to it.
"""
import argparse
import decimal
import json
import operator
import os
import re
import stat
import sys


class NotEvaluated(Exception):
    """The target or the result cannot be used; the text is the reason."""


class NotShown(Exception):
    """The result does not show the number that was asked for; the text is the reason."""


TARGET_FIELDS = ("name", "unit", "compare", "threshold")
MAY_HOLD = ("field", "run")                     # where the number has to stand and where the run is named, when the target says so

COMPARE = {
    ">=": operator.ge,
    ">": operator.gt,
    "<=": operator.le,
    "<": operator.lt,
    "==": operator.eq,
}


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


def number(text):
    """The number as it is written, or None for one that no Decimal can hold. It matters only where it is used."""
    try:
        return decimal.Decimal(text)
    except ArithmeticError:
        return None


def load(path, wrong, others=()):
    """Read one JSON document from path. Raises wrong(reason) on any failure, also when the file that was opened is
    one of the others: (its name in the report, what os.fstat said when it was opened)."""
    try:
        with open(os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)), "rb") as fh:
            opened = os.fstat(fh.fileno())
            if not stat.S_ISREG(opened.st_mode):
                raise wrong("%s is not a regular file" % path)
            for name, other in others:
                if os.path.samestat(opened, other):
                    raise wrong("artifact is the same file as the %s" % name)
            raw = fh.read()
        text = raw.decode("utf-8-sig")
        return json.loads(text, parse_float=number, parse_int=number,
                          parse_constant=no_constant, object_pairs_hook=unique), opened
    except UnicodeDecodeError as exc:
        raise wrong("%s: not UTF-8 at byte %d" % (path, exc.start)) from None
    except (OSError, ValueError, ArithmeticError, RecursionError, MemoryError) as exc:
        raise wrong("%s: %s" % (path, exc)) from None


def is_number(value):
    """True when value is a JSON number (parsed as decimal.Decimal)."""
    return type(value) is decimal.Decimal


def unescape(segment):
    """Decode one JSON Pointer reference segment: ~1 -> /, ~0 -> ~."""
    result = []
    i = 0
    while i < len(segment):
        if segment[i] == "~":
            if i + 1 >= len(segment):
                raise ValueError("trailing ~ in pointer segment")
            if segment[i + 1] == "1":
                result.append("/")
            elif segment[i + 1] == "0":
                result.append("~")
            else:
                raise ValueError("invalid escape ~%s in pointer" % segment[i + 1])
            i += 2
        else:
            result.append(segment[i])
            i += 1
    return "".join(result)


def parse_index(segment):
    """Parse a list index segment: must be "0" or ASCII digits without a leading zero."""
    if not segment:
        raise ValueError("empty list index")
    if not all(c in "0123456789" for c in segment):
        raise ValueError("not a valid list index: %s" % segment)
    if len(segment) > 1 and segment[0] == "0":
        raise ValueError("leading zero in list index: %s" % segment)
    return int(segment)


def pointer(value, field):
    """Follow a JSON Pointer (RFC 6901) into value. Raises ValueError on any problem."""
    if field == "":
        return value
    if not isinstance(field, str) or not field.startswith("/"):
        raise ValueError("pointer must start with / or be empty")
    current = value
    for segment in field[1:].split("/"):
        decoded = unescape(segment)
        if isinstance(current, list):
            index = parse_index(segment)
            if index >= len(current):
                raise ValueError("index %d out of range" % index)
            current = current[index]
        elif isinstance(current, dict):
            if decoded not in current:
                raise ValueError("key %s not found" % decoded)
            current = current[decoded]
        else:
            raise ValueError("cannot index into %s" % type(current).__name__)
    return current


def read_target(path):
    """Read and validate target.json. Raises NotEvaluated on any problem."""
    data, opened = load(path, NotEvaluated)
    if not isinstance(data, dict):
        raise NotEvaluated("target is not a JSON object")
    for key in TARGET_FIELDS:
        if key not in data:
            raise NotEvaluated("target is missing %r" % key)
    for key in data:
        if key not in TARGET_FIELDS + MAY_HOLD:
            raise NotEvaluated("target has a field that is not known: %r" % key)
    name = data["name"]
    if not isinstance(name, str) or not name.strip():
        raise NotEvaluated("target name must be a non-empty string")
    unit = data["unit"]
    if not isinstance(unit, str) or not unit.strip():
        raise NotEvaluated("target unit must be a non-empty string")
    compare = data["compare"]
    if not isinstance(compare, str) or compare not in COMPARE:
        raise NotEvaluated("target compare must be one of >=, >, <=, <, ==")
    threshold = data["threshold"]
    if not is_number(threshold):
        raise NotEvaluated("target threshold must be a number")
    field = data.get("field")
    if "field" in data and (not isinstance(field, str) or field and not field.startswith("/")):
        raise NotEvaluated("target field must be a JSON Pointer")
    try:
        unescape(field or "")
    except ValueError as exc:
        raise NotEvaluated("target field: %s" % exc) from None
    run = data.get("run")
    if "run" in data:
        try:
            if not isinstance(run, str) or not run.startswith("/"):
                raise ValueError("no pointer")
            unescape(run)
        except ValueError:
            raise NotEvaluated("target run must be a JSON Pointer to a name inside the artifact") from None
    return (name, unit, compare, threshold, field, run), opened


def read_result(path):
    """Read result.json. Raises NotEvaluated only when the document is not a JSON object."""
    data, opened = load(path, NotEvaluated)
    if not isinstance(data, dict):
        raise NotEvaluated("result is not a JSON object")
    return data, opened


def judge(target_path, result_path, need_run=False, others=()):
    """Judge one result and print its line. Returns the exit status and the name of the run: None if the line does not
    show the number, or if the target does not say where the run is named. No file of the others can be the artifact."""
    try:
        (name, unit, compare, threshold, wanted, run), target_file = read_target(target_path)
        if need_run and run is None:
            raise NotEvaluated("the target does not say where the run is named")
        result, result_file = read_result(result_path)
    except NotEvaluated as exc:
        print("NOT EVALUATED  %s" % display_value(str(exc)))
        return 2, None

    try:
        for field in ("name", "unit", "value", "artifact", "field"):
            if field not in result:
                raise NotShown("the result has no %s" % field)

        r_name = result["name"]
        r_unit = result["unit"]
        r_value = result["value"]
        r_artifact = result["artifact"]
        r_field = result["field"]

        if r_name != name:
            raise NotShown("name mismatch: result has %r, target has %r" % (r_name, name))
        if r_unit != unit:
            raise NotShown("unit mismatch: result has %r, target has %r" % (r_unit, unit))
        if not is_number(r_value):
            raise NotShown("result value is not a number")
        if not isinstance(r_artifact, str) or not r_artifact:
            raise NotShown("artifact must be a non-empty string")
        if not isinstance(r_field, str):
            raise NotShown("field must be a string")
        if wanted is not None and r_field != wanted:
            raise NotShown("the target asks for the number at %r, the result points at %r" % (wanted, r_field))

        artifact_path = r_artifact if os.path.isabs(r_artifact) else os.path.join(os.path.dirname(result_path), r_artifact)

        artifact, _ = load(artifact_path, NotShown, (("target", target_file), ("result", result_file), *others))
        try:
            measured = pointer(artifact, r_field)
        except ValueError as exc:
            raise NotShown(str(exc)) from None

        if not is_number(measured):
            raise NotShown("artifact does not hold a number at the given field")

        if measured != r_value:
            raise NotShown("result value %s does not match artifact value %s" % (r_value, measured))

        run_name = None
        if run is not None:
            part = run[:run.rindex("/") + 1]                    # the object that holds the name, up to its slash
            if not r_field.startswith(part):
                raise NotShown("the number at %r is not in the part of the artifact that %r names" % (r_field, run))
            try:
                if not isinstance(pointer(artifact, part[:-1]), dict):
                    raise ValueError("%r is a place in a list and no name" % run)
                run_name = pointer(artifact, run)
            except ValueError as exc:
                raise NotShown("the run: %s" % exc) from None
            if not isinstance(run_name, str) or not run_name.strip():
                raise NotShown("the artifact names no run at %r" % run)
            key, inner = unescape(run[len(part):]), r_field[len(part):].split("/")
            for depth in range(1, len(inner)):                  # a part of that object may be a run with its own name
                nearer = pointer(artifact, part + "/".join(inner[:depth]))
                if isinstance(nearer, dict) and key in nearer:
                    raise NotShown("the number stands in a part with a %r of its own, and %r is not that one" % (key, run))

    except NotShown as exc:
        print("NOT SHOWN  %s" % display_value(str(exc)))
        return 1, None

    met = COMPARE[compare](r_value, threshold)
    word = "MET  " if met else "NOT MET  "
    line = "%s%s: %s %s %s %s, read from %s %s" % (
        word,
        display_value(name),
        display_value(str(r_value)),
        display_value(compare),
        display_value(str(threshold)),
        display_value(unit),
        display_value(r_artifact),
        display_value(r_field),
    )
    print(line if run_name is None else "%s, run %s" % (line, display_value(run_name)))
    return (0 if met else 1), run_name


def main(argv=None):
    ap = Parser(description="Check whether a result meets its target and shows the measured number.")
    ap.add_argument("--one-run", action="store_true",
                    help="the results are told as one event: every target says where its run is named, and it must be one run")
    ap.add_argument("files", nargs="+", metavar="TARGET RESULT",
                    help="a target (name, unit, compare, threshold) and its result (name, unit, value, artifact, field); "
                         "with --one-run two or more such pairs")
    args = ap.parse_args(argv)
    files = args.files
    if len(files) % 2 or (len(files) < 4 if args.one_run else len(files) != 2):
        ap.error("give one target and one result, or two or more such pairs with --one-run")
    if not args.one_run:
        return judge(*files)[0]

    given = []                                                  # one result is no evidence for another one
    for i, path in enumerate(files):
        try:
            given.append((("result" if i % 2 else "target") + " of a pair", os.stat(path)))
        except (OSError, ValueError):
            pass                                                # judge() reads it and gives the reason
    verdicts = [judge(target, result, need_run=True, others=given) for target, result in zip(files[::2], files[1::2])]
    runs = [run for _, run in verdicts]
    status = max(status for status, _ in verdicts)
    if None in runs:
        print("RUNS NOT COMPARED  not every result shows its number and its run")
        return status
    if len(set(runs)) > 1:
        print("NOT ONE RUN  %s" % ", ".join(display_value(run) for run in runs))
        return 1
    print("ONE RUN  %s: %d results" % (display_value(runs[0]), len(runs)))
    return status


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
