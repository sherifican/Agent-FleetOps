"""Daily, artifact-based reachability checks for fleet legs.

This file encodes the authors' policy: the LEGS roster, wrapper call conventions
and cron PATH are instance-specific; adopters replace these together.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import traceback
from typing import Callable


# ⚠ The accepted token must NOT appear in the prompt (fix 2026-08-03). It used to: the prompt said
# "reply with exactly CANARY-OK" and the checker accepted "CANARY-OK", so a leg that merely ECHOED its
# prompt back — or any wrapper that emitted the prompt on an error path — passed as ALIVE. The leg must now
# produce something it cannot copy: a trivial computation whose ANSWER is absent from the text it was sent.
CANARY_TOKEN = "CANARY-42"
CANARY_PROMPT = ("Reply with exactly one token and nothing else: the word CANARY, then a hyphen, then the "
                 "result of multiplying six by seven.")


@dataclass(frozen=True)
class Leg:
    name: str
    argv: list
    timeout: int = 120
    disabled: str = ""      # operator's reason; non-empty means DO NOT PROBE


@dataclass(frozen=True)
class Probe:
    leg: str
    outcome: str
    evidence: str
    rc: object


LEGS = [
    Leg("kimi", ["kimi-cli"]),
    Leg("grok", ["grok-dispatch.sh"]),
    Leg("codex", ["codex-luna"]),
    Leg("gemini36", ["agy-flash"]),
]


Runner = Callable[[list, str, int], tuple[int, str]]


def _artifact(result) -> str:
    text = result.stdout if isinstance(result.stdout, str) else ""
    if text.strip():
        return text
    err = result.stderr if isinstance(result.stderr, str) else ""
    return ("<stderr> " + err) if err.strip() else text


def _default_runner(argv: list, prompt: str, timeout: int) -> tuple[int, str]:
    """Run a real leg and return its exit status and response artifact."""
    def run(command: list):
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )

    if not argv:
        raise ValueError("empty command")
    command = argv[0]
    if command == "kimi-cli":
        result = run([*argv, prompt])
        return result.returncode, _artifact(result)

    if command in {"grok-dispatch.sh", "codex-luna", "agy-flash"}:
        with tempfile.TemporaryDirectory(
            prefix="leg_canary_", dir="."
        ) as directory:
            brief = Path(directory) / "brief.md"
            response = Path(directory) / "response.txt"
            brief.write_text(prompt, encoding="utf-8")
            result = run([*argv, str(brief), str(response)])
            file_text = response.read_text(encoding="utf-8") if response.exists() else ""
            text = file_text if file_text.strip() else _artifact(result)
            return result.returncode, text

    result = run([*argv, prompt])
    return result.returncode, _artifact(result)


def _has_token(text: object) -> bool:
    if not isinstance(text, str):
        return False
    return "".join(CANARY_TOKEN.lower().split()) in "".join(text.lower().split())


def probe(leg: Leg, *, runner: Runner | None = None) -> Probe:
    """Measure one leg; operational failures become UNMEASURED, never exceptions."""
    if leg.disabled:
        return Probe(leg.name, "DISABLED", leg.disabled, None)
    try:
        chosen_runner = _default_runner if runner is None else runner
        result = chosen_runner(leg.argv, CANARY_PROMPT, leg.timeout)
        rc, text = result
    except Exception as exc:
        return Probe(leg.name, "UNMEASURED", str(exc)[:200], None)

    if _has_token(text):
        return Probe(leg.name, "ALIVE", str(text).strip()[:200], rc)
    evidence = str(text).strip()[:200] or "<empty response>"
    return Probe(leg.name, "DEAD", evidence, rc)


def probe_all(legs=None, *, runner: Runner | None = None) -> list:
    return [probe(leg, runner=runner) for leg in (LEGS if legs is None else legs)]


def load_state(path) -> dict:
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def read_state(path) -> tuple[dict, str]:
    """Distinguish absent (bootstrap), corrupt, and ok state files."""
    p = Path(path)
    if not p.exists():
        return {}, "bootstrap"
    try:
        state = json.loads(p.read_text(encoding="utf-8"))
        return (state if isinstance(state, dict) else {}), "ok"
    except (OSError, ValueError, TypeError):
        return {}, "corrupt"


def save_state(path, state) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n", encoding="utf-8")


# How far after now a last-alive stamp may lie and still count as "just now". Stamps are whole hours of
# this machine's own clock. A correction that sets the clock back by seconds can cross an hour boundary,
# and then a stamp written moments ago reads one hour ahead. Two hours ahead needs a clock that was wrong
# by more than an hour.
CLOCK_TOLERANCE_HOURS = 1


def unmeasured_stamps(state, legs, *, now) -> list:
    """[(leg name, why)] for each enabled leg whose stored stamp says nothing about its age."""
    found = []
    for leg in legs:
        if leg.disabled or leg.name not in state:
            continue
        entry = state[leg.name]
        last_alive = entry.get("last_alive_seq") if isinstance(entry, dict) else entry
        if isinstance(entry, dict) and last_alive is None:
            continue                                    # never seen alive: that is stale, not unreadable
        if not isinstance(entry, dict) or type(last_alive) is not int:      # not isinstance: true is an int too
            found.append((leg.name, "is not a whole number of hours"))
        elif last_alive - now > CLOCK_TOLERANCE_HOURS:
            found.append((leg.name, f"lies {last_alive - now}h after now"))
    return sorted(found)


def stale(state, legs, *, now, max_age_hours=26) -> list:
    """The legs never seen alive, or not lately. A leg in unmeasured_stamps() is not among them."""
    unmeasured = {name for name, _why in unmeasured_stamps(state, legs, now=now)}
    stale_legs = []
    for leg in legs:
        if leg.disabled or leg.name in unmeasured:
            continue
        try:
            last_alive = state[leg.name]["last_alive_seq"]
        except (KeyError, TypeError):
            stale_legs.append(leg.name)
            continue
        if type(last_alive) is not int or now - last_alive > max_age_hours:
            stale_legs.append(leg.name)
    return sorted(stale_legs)


def run_record_path(state_path) -> str:
    """The file that says a run took place. It is not the state file, which only a live leg may change."""
    return f"{state_path}.last-run"


def record_run(path, now) -> None:
    """Write the run record to a new file and rename it over the old one.

    A run that dies while it writes leaves the old record whole, and a record that is a link to another
    file, the state file above all, is replaced instead of written through."""
    new = Path(f"{path}.new-{os.getpid()}-{time.time_ns()}")
    new.parent.mkdir(parents=True, exist_ok=True)
    fh = open(new, "x", encoding="utf-8")        # outside the try: a file that is there already is not ours
    try:
        with fh:
            fh.write(json.dumps({"last_run_seq": now}) + "\n")
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)


def _dry_runner(argv: list, prompt: str, timeout: int) -> tuple[int, str]:
    return 0, CANARY_TOKEN


def prepend_local_bin(env=None) -> str:
    """Put the account's own bin directory on PATH before any leg is looked up.

    Cron's default PATH lacks it, and every fleet leg binary lives there — the canary's first
    5 days logged only UNMEASURED [Errno 2] (cron-PATH class, second instance).

    ⚠ The tilde MUST be expanded here. `exec` does no tilde expansion, so a literal "~/.local/bin"
    entry is a dead string that silently contributes nothing: the remedy looks applied and is not.
    That is how this fix shipped inert. `test_local_bin_entry_is_expanded_not_literal` pins it.
    """
    env = os.environ if env is None else env
    local_bin = os.path.expanduser("~/.local/bin")
    env["PATH"] = local_bin + os.pathsep + env.get("PATH", "")
    return env["PATH"]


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


def main(argv=None) -> int:
    prepend_local_bin()
    parser = Parser()
    parser.add_argument("--state", default="leg_canary_state.json")
    parser.add_argument("--legs")
    parser.add_argument("--max-age-hours", type=int, default=26)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    selected = LEGS
    if args.legs is not None:
        wanted = {name.strip() for name in args.legs.split(",") if name.strip()}
        roster_names = {leg.name for leg in LEGS}
        if not wanted:
            print("SELECTION UNMEASURED: empty --legs selection -> nothing was probed")
            return 2
        unknown = wanted - roster_names
        if unknown:
            for name in sorted(unknown):
                print(f"SELECTION UNMEASURED: no such leg: {display_value(name)} -> nothing was probed")
            return 2
        selected = [leg for leg in LEGS if leg.name in wanted]
    elif not selected and not args.dry_run:
        print("UNMEASURED: no leg is configured")
        return 2
    now = int(time.time() // 3600)
    state, state_status = read_state(args.state)
    record_path = run_record_path(args.state)
    state_name, record_name = display_value(args.state), display_value(record_path)
    record_problem = state_unread = False
    if state_status == "bootstrap":
        record, record_status = read_state(record_path)
        if record_status == "bootstrap":
            print(f"BOOTSTRAP: no state file at {state_name} — first run")
        elif type(record.get("last_run_seq")) is int:
            print(f"NOT THE FIRST RUN: no state file at {state_name}, but {record_name} records an "
                  "earlier run — no leg has been alive yet, or the state file was removed")
        else:
            record_problem = True
            print(f"UNMEASURED: no state file at {state_name}, and the run record at {record_name} "
                  "could not be read — whether this is the first run is not known")
    elif state_status == "corrupt" and args.dry_run:
        print(f"UNMEASURED: state file at {state_name} did not parse — dry run, no copy written")
    elif state_status == "corrupt":
        try:
            raw = Path(args.state).read_bytes()
        except OSError as exc:          # no copy can be kept, so nothing may be written over it below
            state_unread = True
            print(f"UNMEASURED: state file at {state_name} could not be read ({exc.strerror}) — left as it is")
        else:
            ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            sibling = f"{args.state}.corrupt-{ts}"
            Path(sibling).write_bytes(raw)
            print(f"UNMEASURED: state file at {state_name} did not parse — bytes preserved at {display_value(sibling)}")
        state = {}
    runner = _dry_runner if args.dry_run else None
    if args.dry_run:
        print("DRY RUN: built-in fake runner; no cloud calls made")
    # Judged as loaded: a leg that answers now replaces its stamp below, and the bad one would be gone
    # without a word.
    bad_stamps = unmeasured_stamps(state, selected, now=now)
    results = probe_all(selected, runner=runner)

    for result in results:
        # What a leg said can have several lines. Each further one gets a bar in front, and `##[` and
        # `##vso[` are not shown as such: a CI log reads a line that begins with `::error::`, or holds one of them, as a command.
        evidence = "\n           | ".join(re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", result.evidence).splitlines())
        print(f"{result.outcome:<10} {result.leg}  rc={result.rc}  {evidence}")
        if result.outcome == "ALIVE":
            state[result.leg] = {"last_alive_seq": now}
    # ⚠ NEVER persist a dry run (fix 2026-08-03). `_dry_runner` returns a hardcoded success, so writing
    # state here stamped every leg 'freshly alive' on fabricated evidence — and because run_guards.sh
    # invokes this with --dry-run by DEFAULT, the staleness check could never fire. The instrument was
    # manufacturing the positive result that suppressed its own alarm.
    if args.dry_run:
        print("DRY RUN: state NOT written (a fake probe must never count as evidence of liveness)")
    else:
        # Every real run with a selection, whatever it found. The state file cannot carry this: a run without a live leg
        # leaves that file as it is.
        try:
            record_run(record_path, now)
        except OSError as exc:
            record_problem = True
            print(f"UNMEASURED: this run could not be recorded at {record_name} ({exc.strerror})")
        if any(r.outcome == "ALIVE" for r in results) and not state_unread:
            save_state(args.state, state)

    if args.dry_run:
        # Wiring proved, nothing measured. 2 = UNMEASURED, and 2 DOMINATES 1 in this subsystem.
        print("DRY RUN: wiring proved; NO leg was probed -> UNMEASURED")
        return 2

    stale_legs = stale(state, selected, now=now, max_age_hours=args.max_age_hours)
    for name in stale_legs:
        last_alive = state.get(name, {}).get("last_alive_seq")
        age = "never" if last_alive is None else f"{max(0, now - last_alive)}h ago"
        print(f"STALE: {name} (last alive {age})")
    for name, why in bad_stamps:
        print(f"UNMEASURED: the last-alive stamp of {name} {why} — neither fresh nor stale; the stamp or "
              "this machine's clock is wrong, and only a live leg replaces the stamp")

    if any(result.outcome == "UNMEASURED" for result in results):
        return 2
    if state_status == "corrupt" or bad_stamps or record_problem:
        return 2
    if any(result.outcome == "DEAD" for result in results) or stale_legs:
        return 1
    if results and all(r.outcome == "DISABLED" for r in results):
        print("DISABLED ONLY: no active leg was probed -> UNMEASURED")
        return 2
    return 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
    from verdict_file import claim, state
    verdict = claim()
    raise SystemExit(state(verdict, main()))
