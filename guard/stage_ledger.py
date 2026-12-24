import argparse
import json
import re
import sys
from dataclasses import dataclass
from typing import List, Optional, Set, Tuple


@dataclass(frozen=True)
class StageRecord:
    stage: str
    items_in: int
    items_out: int
    dropped: dict          # reason -> count; reasons are free-form strings
    run_id: str

    @property
    def accounted(self) -> int:      # items_out + sum(dropped.values())
        return self.items_out + sum(self.dropped.values())

    @property
    def closes(self) -> bool:        # items_in == accounted
        return self.items_in == self.accounted


_FIELDS = ('stage', 'items_in', 'items_out', 'dropped', 'run_id')


def _is_int(value) -> bool:
    """True for an integer; JSON true and false are not counts, although bool is an int subclass."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_zero(value) -> bool:
    return _is_int(value) and value == 0


def _is_number(value) -> bool:
    """True for a number the closure and chain arithmetic can use, even when it is not a valid count."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _show(value) -> str:
    """A bounded, printable, ASCII form of any ledger value, in which its type is visible. Never raises."""
    try:
        text = ascii(value)
    except (ValueError, RecursionError):
        # An integer over the digit limit, or nesting deeper than repr can follow.
        size = f" of {value.bit_length()} bits" if _is_int(value) else ""
        return f"<{type(value).__name__}{size}, cannot be shown>"
    if len(text) > 160:
        text = f"{text[:100]}...<{len(text) - 120} more characters>...{text[-20:]}"
    return text


def _name(value) -> str:
    """_show() without the quotes, for a stage or run name, which is known to be a string."""
    text = _show(value)
    return text[1:-1] if isinstance(value, str) else text


def _closure(record: StageRecord) -> Optional[Tuple[bool, str]]:
    """(closes, message for when it does not), or None when the counts cannot be added up."""
    if not all(_is_number(c) for c in (record.items_in, record.items_out, *record.dropped.values())):
        return None
    try:
        dropped, accounted = sum(record.dropped.values()), record.accounted
    except OverflowError:  # an integer too large to add to a float
        return None
    try:
        unexplained = _show(record.items_in - accounted)
    except OverflowError:  # the two can still be compared
        unexplained = "(too large to compute)"
    return record.items_in == accounted, (
        f"{_name(record.stage)}: {_show(record.items_in)} in, {_show(record.items_out)} out + "
        f"{_show(dropped)} dropped = {_show(accounted)} accounted — "
        f"{unexplained} items unexplained"
    )


def _record_problem(data: dict) -> Optional[str]:
    """Why this object cannot be read as a record, or None. Bad counts are left to check()."""
    missing = [field for field in _FIELDS if field not in data]
    if missing:
        return "missing " + ", ".join(repr(field) for field in missing)
    for field, kind, name in (('stage', str, 'a string'), ('run_id', str, 'a string'),
                              ('dropped', dict, 'an object')):
        if not isinstance(data[field], kind):
            return f"{field!r} is not {name}"
    return None


def _parse(line: str) -> Tuple[object, list, list]:
    """(value, its top-level (key, value) pairs when it is an object, the keys any one object repeats)."""
    top: list = []
    repeated: dict = {}

    def build(pairs: list) -> dict:
        nonlocal top
        top = pairs  # inner objects are finished first, so the last call is for the outermost one
        seen = set()
        for key, _ in pairs:
            if key in seen:
                repeated[key] = None
            seen.add(key)
        return dict(pairs)

    return json.loads(line, object_pairs_hook=build), top, list(repeated)


class Ledger:
    def __init__(self, path: str, run_id: str, declared_stages: list[str]):
        self.path = path
        self.run_id = run_id
        self.declared_stages = declared_stages

    def record(self, stage, items_in, items_out, dropped=None) -> StageRecord:
        if dropped is None:
            dropped = {}
        
        # Just write the record without validation - all validation moves to check()
        seq = 0
        try:
            with open(self.path, 'r') as f:
                lines = f.readlines()
                seq = len(lines)
        except FileNotFoundError:
            pass

        record = StageRecord(stage, items_in, items_out, dropped, self.run_id)
        data = {
            'stage': stage,
            'items_in': items_in,
            'items_out': items_out,
            'dropped': dropped,
            'run_id': self.run_id,
            'seq': seq
        }
        
        with open(self.path, 'a') as f:
            f.write(json.dumps(data) + '\n')
            
        return record

    def records(self) -> List[StageRecord]:
        """The readable records of this run, in write order. read() also names the lines left out."""
        return self.read()[0]

    def read(self) -> Tuple[List[StageRecord], List[str], Set[str]]:
        """Return (records, errors, unread_stages) for this run.

        errors names, by 1-based line number, every line that could not be read and that does not say
        it belongs to another run. unread_stages holds the stage names given by those lines, if any.
        A ledger that does not exist yet has no records. Any other failure to open or read it raises.
        """
        found = [], [], set()
        try:
            f = self._open()
        except FileNotFoundError:
            return found
        self._read_into(f, *found)
        return found

    def _open(self):
        # Bytes that are not UTF-8 are let through here and refused in _read_into(), on their own line,
        # so one undecodable line cannot stop the others.
        return open(self.path, 'r', encoding='utf-8', errors='surrogateescape')

    def _read_into(self, f, records: list, errors: list, unread_stages: set) -> None:
        """Add what each line of f gives, see read(). When reading fails, the lines before are added."""
        with f:
            for line_num, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    line.encode('utf-8', 'surrogateescape').decode('utf-8')
                    data, pairs, repeated = _parse(line)
                except (ValueError, RecursionError) as e:
                    errors.append(f"ledger line {line_num}: unparseable JSON - {str(e)}")
                    continue
                if not isinstance(data, dict):
                    errors.append(f"ledger line {line_num}: non-dict JSON object")
                    continue
                # A repeated run_id names another run only when every one of its values does.
                run_ids = [value for key, value in pairs if key == 'run_id']
                if run_ids and all(isinstance(r, str) and r != self.run_id for r in run_ids):
                    continue
                problems = [f"repeated key {_show(repeated)[1:-1]}"] if repeated else []
                problems += filter(None, [_record_problem(data)])
                if problems:
                    errors.append(f"ledger line {line_num}: unreadable record - {'; '.join(problems)}")
                    unread_stages.update(v for key, v in pairs if key == 'stage' and isinstance(v, str))
                    continue
                records.append(StageRecord(**{field: data[field] for field in _FIELDS}))

    def check(self) -> Tuple[List[str], List[str]]:
        return self._check()[:2]

    def _check(self) -> Tuple[List[str], List[str], List[StageRecord]]:
        """check(), with the records it checked. The file is read once and never created."""
        records, violations, unread_stages = [], [], set()
        unmeasured = []
        try:
            self._read_into(self._open(), records, violations, unread_stages)
        except (OSError, ValueError) as e:  # ValueError: a path that open() refuses, such as one with a NUL
            # The lines read before the failure are still checked. What the rest holds is not known.
            unmeasured.append(f"UNMEASURED: the ledger cannot be read - {e}")
        read_to_the_end = not unmeasured

        # Build a mapping from stage to record
        stage_to_record = {r.stage: r for r in records}

        # Check each declared stage
        for i, stage in enumerate(self.declared_stages):
            if stage not in stage_to_record and not read_to_the_end:
                continue  # its record may be in the part that was not read
            elif stage not in stage_to_record and stage in unread_stages:
                unmeasured.append(f"UNMEASURED: {_name(stage)} — declared, but its record could not be read")
            elif stage not in stage_to_record:
                unmeasured.append(f"UNMEASURED: {_name(stage)} — declared but never recorded")
            else:
                record = stage_to_record[stage]
                # Check closure, once when a stage is declared twice. Counts that cannot be added up and
                # the closure of the stage's earlier records are reported below.
                closure = _closure(record)
                if closure and not closure[0] and stage not in self.declared_stages[:i]:
                    violations.append(closure[1])
                
                # Check chain with previous stage if both are recorded. A later record replaces a stage's
                # earlier one, so the chain is known only when the file was read to the end.
                if i > 0 and read_to_the_end:
                    prev_stage = self.declared_stages[i - 1]
                    if prev_stage in stage_to_record and stage in stage_to_record:
                        prev_record = stage_to_record[prev_stage]
                        curr_record = stage_to_record[stage]
                        passed_on, received = prev_record.items_out, curr_record.items_in
                        if _is_number(passed_on) and _is_number(received) and passed_on != received:
                            violations.append(
                                f"Chain break: {_name(prev_stage)} output ({_show(passed_on)}) "
                                f"does not match {_name(stage)} input ({_show(received)})"
                            )
        
        # Check for duplicate records
        seen = set()
        duplicate_records = set()
        for record in records:
            key = (record.run_id, record.stage)
            if key in seen:
                duplicate_records.add(key)
            else:
                seen.add(key)
        
        # Report duplicates with both sets of numbers
        for run_stage in duplicate_records:
            # Find all records with this run_id and stage
            dup_records = [r for r in records if (r.run_id, r.stage) == run_stage]
            if len(dup_records) >= 2:
                first = dup_records[0]
                second = dup_records[1]
                violations.append(
                    f"Duplicate record for (run_id, stage) = "
                    f"({_name(run_stage[0])}, {_name(run_stage[1])}): "
                    f"first: {_show(first.items_in)} in, {_show(first.items_out)} out; "
                    f"second: {_show(second.items_in)} in, {_show(second.items_out)} out"
                )
        
        # Check for negative or non-integer counts
        for record in records:
            if not _is_int(record.items_in) or record.items_in < 0:
                violations.append(
                    f"Invalid items_in count: {_show(record.items_in)} in stage {_name(record.stage)}"
                )
            if not _is_int(record.items_out) or record.items_out < 0:
                violations.append(
                    f"Invalid items_out count: {_show(record.items_out)} in stage {_name(record.stage)}"
                )
            for reason, count in record.dropped.items():
                if not _is_int(count) or count < 0:
                    violations.append(
                        f"Invalid dropped count for {_show(reason)}: {_show(count)} in stage {_name(record.stage)}"
                    )

        # ── ASSERT THE DENOMINATOR ───────────────────────────────────────────────────────────────
        # `items_in == items_out + dropped` is satisfied trivially by 0 == 0 + 0, so a pipeline that
        # processed NOTHING earned a clean bill of health: no violations, no unmeasured. Verified
        # 2026-07-31 — every declared stage at zero passed silently.
        #
        # The rule, from a peer agent's INV49 post-mortem the same day:
        #   **A check that finds nothing because it looked NOWHERE must FAIL, not pass.**
        # He hit the mirror image: an invariant whose scope collapsed to an empty file set, which
        # would have reported "zero violations over zero files" had he not made emptiness fatal.
        #
        # A legitimately empty run exists (an empty backlog), so this is a VIOLATION the operator
        # adjudicates — not a crash. What is not acceptable is silence.
        # Only integers count as zero, and a run with any other dropped count is not an empty one.
        zero = [r for r in records if _is_zero(r.items_in) and _is_zero(r.items_out)]
        all_zero = read_to_the_end and len(zero) == len(records)
        if records and all_zero and all(_is_zero(c) for r in zero for c in r.dropped.values()):
            violations.append(
                f"EMPTY RUN: all {len(records)} recorded stage(s) report 0 in / 0 out — the closure "
                f"check passed only because it had nothing to check (0 == 0 + 0). A run that "
                f"processed nothing must not report success; confirm the input was genuinely empty."
            )
        else:
            for record in records:
                closure = _closure(record)
                if closure is None:
                    continue  # its invalid count is reported above
                closes, failure = closure
                empty = _is_zero(record.items_in) and _is_zero(record.items_out)
                if closes and empty and (all_zero or not record.dropped):
                    violations.append(
                        f"{_name(record.stage)}: 0 in / 0 out — this stage contributed no evidence. Its "
                        f"closure holds vacuously; assert it was meant to receive nothing."
                    )
                elif not closes and not (record.stage in self.declared_stages
                                         and record is stage_to_record[record.stage]):
                    violations.append(failure)  # that of a declared stage's last record is reported above

        return (violations, unmeasured, records)


def check_file(path: str, run_id: str, declared_stages: list[str]) -> Tuple[List[str], List[str]]:
    ledger = Ledger(path, run_id, declared_stages)
    return ledger.check()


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


def _print(text: str) -> None:
    """Print one line that is no command for a CI log: a stage name can stand first in it. What stdout cannot
    encode is escaped, so that no finding is lost to an encoding error."""
    text = display_value(text)
    if text.lstrip().startswith("::"):
        text = text.replace("::", "\\x3a:", 1)
    encoding = getattr(sys.stdout, 'encoding', None) or 'utf-8'

    def fits(char: str) -> bool:
        try:
            char.encode(encoding)
        except UnicodeError:
            return False
        return True

    print(''.join(char if fits(char) else ascii(char)[1:-1] for char in text))


def main(argv=None) -> int:
    parser = Parser()
    parser.add_argument('path', help='Path to the ledger file')
    parser.add_argument('--run-id', required=True, help='Run ID')
    parser.add_argument('--stages', required=True, help='Comma-separated list of stages')
    
    args = parser.parse_args(argv)
    
    declared_stages = [s.strip() for s in args.stages.split(',')]
    
    # Handle malformed lines in the file
    violations = []
    unmeasured = []
    records = []
    
    try:
        violations, unmeasured, records = Ledger(args.path, args.run_id, declared_stages)._check()
    except Exception as e:
        # If there's an unexpected error during check, treat it as a violation
        violations.append(f"Unexpected error during check: {str(e)}")
    
    if unmeasured:
        for u in unmeasured:
            _print(u)
        if violations:
            for v in violations:
                _print(v)
        return 2
    elif violations:
        for v in violations:
            _print(v)
        return 1
    else:
        # Print the records that were checked, to show a clean run
        for record in records:
            _print(f"{_name(record.stage)}: {_show(record.items_in)} in, {_show(record.items_out)} out")
        return 0


if __name__ == '__main__':
    sys.exit(main())
