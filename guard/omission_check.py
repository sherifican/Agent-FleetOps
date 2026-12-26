#!/usr/bin/env python3
"""omission_check.py — name what an output left out of its approved input.

A model that is asked to label, translate or tidy a list can leave out an item or empty a field and still
report success. Its text does not say so. This check compares the output with the input item by item and
names each item and each field that is gone, changed, new or there twice.

    python3 guard/omission_check.py approved.jsonl output.jsonl --key id --new label

Both files hold JSON objects: one per line, or one JSON list. `--key` names the field that identifies an
item. `--new` names a field that the task was to fill in: it must not be empty, and it may differ from the
input. Every other field must hold the same value. The order of the items does not count.

What was left out on purpose is declared, with a reason, in a third file (`--declared`), one object per line:

    {"key": "b7", "reason": "a duplicate of b6"}
    {"key": "b9", "field": "seq", "reason": "cut to the coding part, as asked"}

The first covers an item that is missing or was added, the second one field of an item. A declaration that
fits no difference is a finding too.

It compares values and does not judge them: it cannot say whether a filled-in label is right. Names of
items and fields are printed, and the reasons; the value of a field never is. See
guard/specs/SPEC_omission_check.md.

Exit: 0 no undeclared difference · 1 at least one · 2 NOT MEASURED: a file could not be read as items, the
input holds none, or an item stands in it twice; also wrong use. 2 comes before 1.
Gate: guard/tests/test_omission_check.py. Red demos: mutations OC1 to OC6.
"""
import argparse
import decimal
import json
import os
import re
import sys


class Unmeasured(Exception):
    """A file cannot be used; the text is the reason."""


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


def load(path):
    """The JSON objects in a file: one JSON list, or one object per line."""
    where = path
    try:
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8-sig")
        whole = text.lstrip().startswith("[")
        items = []
        for number, part in enumerate([text] if whole else text.split("\n"), 1):
            if part.strip():
                where = path if whole else "%s, line %d" % (path, number)
                # Decimal: a float would make two long numbers equal.
                value = json.loads(part, parse_float=decimal.Decimal, parse_constant=no_constant, object_pairs_hook=unique)
                items.extend(value if whole else [value])
    except UnicodeDecodeError as exc:                       # its own text quotes the byte
        raise Unmeasured("%s: not UTF-8 at byte %d" % (path, exc.start)) from None
    except (OSError, ValueError, ArithmeticError, RecursionError, MemoryError) as exc:
        raise Unmeasured("%s: %s" % (where, exc)) from None
    if not all(isinstance(item, dict) for item in items):
        raise Unmeasured("%s: an entry is not a JSON object" % path)
    return items


def identity(item, key, path):
    """What tells an item from the others. The number 1 and the text "1" are two items."""
    value = item.get(key)
    if type(value) not in (str, int):                       # True is an int for isinstance
        raise Unmeasured("%s: an entry has no text and no whole number as its %r" % (path, key))
    return type(value).__name__, value


def by_key(path, key):
    """{identity: [the items with it]}, in the order of the file."""
    found = {}
    for item in load(path):
        found.setdefault(identity(item, key, path), []).append(item)
    return found


def same(a, b):
    """Equal in type too: for Python, true == 1."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[name], b[name]) for name in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def empty(value):
    """No answer: null, nothing but white space, or an empty list or object. 0 and false are answers."""
    return value is None or isinstance(value, (str, list, dict)) and not (value.strip() if isinstance(value, str) else value)


def unfilled(one, copy, new):
    return [("NOT FILLED", one, name) for name in new if empty(copy.get(name))]


def differences(approved, output, new):
    """[(word, identity, field or None)], each once. Every copy of an item is compared, so a second one hides nothing."""
    found = []
    for one, (item,) in approved.items():
        copies = output.get(one, [])
        if not copies:
            found.append(("MISSING", one, None))
        if len(copies) > 1:
            found.append(("TWICE", one, None))
        for copy in copies:
            found += unfilled(one, copy, new)
            for name in item:
                if name not in new and name not in copy:
                    found.append(("FIELD GONE", one, name))
                elif name not in new and not same(item[name], copy[name]):
                    found.append(("CHANGED", one, name))
            found += [("FIELD NEW", one, name) for name in copy if name not in item and name not in new]
    for one, copies in output.items():
        if one not in approved:
            found.append(("EXTRA", one, None))
            if len(copies) > 1:
                found.append(("TWICE", one, None))
            found += [finding for extra in copies for finding in unfilled(one, extra, new)]
    return list(dict.fromkeys(found))


def declarations(path):
    """{(identity, field or None): reason}"""
    found = {}
    for entry in load(path):
        one = identity(entry, "key", path)
        field, reason = entry.get("field"), entry.get("reason")
        if entry.keys() - {"key", "field", "reason"}:
            raise Unmeasured("%s: a declaration holds only key, field and reason" % path)
        if "field" in entry and not isinstance(field, str):
            raise Unmeasured("%s: the field of a declaration is a text" % path)
        if not isinstance(reason, str) or not reason.strip():
            raise Unmeasured("%s: a declaration needs a reason" % path)
        if (one, field) in found:
            raise Unmeasured("%s: declared twice: %s" % (path, subject(one, field)))
        found[one, field] = reason.strip()
    return found


def subject(one, field):
    """The item, and the field if there is one, as part of a report line. In quotes, so two names never look the same."""
    return ": ".join(display_value(json.dumps(name, ensure_ascii=False)) for name in (one[1], field) if name is not None)


def main(argv=None):
    ap = Parser(description="Compare an output with its approved input and name what was left out or changed.")
    ap.add_argument("approved", metavar="APPROVED", help="the input: JSON objects, one per line or one list")
    ap.add_argument("output", metavar="OUTPUT", help="what the model or the program made of it")
    ap.add_argument("--key", required=True, metavar="NAME", help="the field that identifies an item")
    ap.add_argument("--new", action="append", default=[], metavar="FIELD",
                    help="a field that the task was to fill in: it must not be empty and may differ; can be repeated")
    ap.add_argument("--declared", metavar="FILE", help="differences that are meant, each with a reason")
    args = ap.parse_args(argv)
    if args.key in args.new:
        ap.error("--new names the key, which must stay the same")

    try:
        if os.path.exists(args.approved) and os.path.exists(args.output) and os.path.samefile(args.approved, args.output):
            raise Unmeasured("%s and %s are the same file" % (args.approved, args.output))
        approved, output = by_key(args.approved, args.key), by_key(args.output, args.key)
        if not approved:
            raise Unmeasured("%s: no item to compare with" % args.approved)
        for one, items in approved.items():
            if len(items) > 1:
                raise Unmeasured("%s: this item stands there twice: %s" % (args.approved, subject(one, None)))
        declared = declarations(args.declared) if args.declared is not None else {}
        found = differences(approved, output, args.new)
    except (Unmeasured, OSError, RecursionError) as exc:
        print("NOT MEASURED  %s" % display_value(str(exc)))
        return 2

    open_ones, used = 0, set()
    for word, one, field in found:
        line = "%s  %s" % (word, subject(one, field))
        if word != "TWICE" and (one, field) in declared:
            used.add((one, field))
            print("DECLARED  %s — %s" % (line, display_value(declared[one, field])))
        else:
            open_ones += 1
            print(line)
    for one, field in declared:
        if (one, field) not in used:
            open_ones += 1
            print("NOT SO  declared, but there is no such difference: %s" % subject(one, field))
    print("omission check — %d approved · %d in the output · %d difference(s) · %d declared"
          % (len(approved), sum(map(len, output.values())), open_ones, len(used)))
    return 1 if open_ones else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
