#!/usr/bin/env python3
"""Pin counts written into prose to the thing that can actually be counted.

A number in a sentence is a copy of a measurement, and copies decay independently of
what they describe. This repository shipped three surfaces reading 170, 218 and 309
hermetic unit gates at the same time, because whoever corrected one corrected only the
one they were looking at; the same week, two surfaces still described a 55-row operating
log that had grown to 67. Every one of those numbers was right when it was typed. None
of them had an instrument.

So each documented count gets one. A CHECK pairs a live measurement with the narrow
phrasings that assert it, and every assertion found is compared against the measurement.

Exit codes follow the runner's vocabulary:

  0  every documented count matches its instrument
  1  a documented count disagrees  (drift — the thing this exists to catch)
  2  UNMEASURED — an instrument could not be read, or a check found nothing to check

That last clause is the load the rest of this file carries. A checker that scans for a
pattern nothing matches prints a clean sweep, and a clean sweep is indistinguishable
from a real one. If prose is reworded so a pattern stops matching, this guard silently
stops being able to fail — so finding zero claim sites is reported as UNMEASURED, which
the runner treats as worse than a violation, rather than as a pass.

A NUMBER IN A CLAIM has one grammar, used by every claim finder: ASCII digits, without grouping
("1175") or with a comma before every group of three ("1,175"). Where a finder's label follows
something that is shaped like a number and is not one ("170.5", "1,75", "1 175", "1.2k", digits of
another script), the place is listed and the run is UNMEASURED: the reader sees a claim there, and a
part of it must not be compared as if it were the count. A name, a date, a time or a commit id that
ends in a digit ("python3", "utf-8", "#12", "2026-08-03") is no claim. See _numeral().

Breadth is not rigour, either. The first cut matched any "<n> hermetic tests" and
immediately flagged a changelog line reading "6 hermetic tests" — a true sentence about
how many tests one change added. A guard that reports true sentences as drift gets
muted, and a muted guard catches nothing, so the patterns below name their subject.

GUARD-CLASS: guard — a documented count that no longer matches its instrument must go red
"""

import csv
import errno
import html
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import tomllib
import traceback
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- instruments

# A collector that could not import part of a suite still prints a total, and that total
# is a floor, not a count. Measuring a suite whose dependencies are absent silently omits
# every test in the modules that failed to import, so comparing prose against that partial
# collection would flag a CORRECT number as drift. A partial read is not a smaller reading;
# it is a different question answered. Deliberately no integers here: an illustrative count
# in a comment goes stale exactly like the prose this file exists to catch.
SKIP_DEPS = "the suite's own test dependencies are not installed here"


class DependencySkip(str):
    """Preserve the skip marker API while carrying the measured missing names."""

    def __new__(cls, modules):
        note = super().__new__(cls, SKIP_DEPS)
        note.modules = tuple(sorted(set(modules)))
        return note


# Keep pytest session state and exception evidence separate from captured output.
# Neither stdout nor stderr participates in the count decision.
_COLLECT_PROBE = r"""
import builtins, functools, importlib, importlib.util, json, sys
from pathlib import Path
import pytest
def missing(exc):
    # The name a ModuleNotFoundError gives, and whether its top-level module is absent.
    name = exc.name if type(exc) is ModuleNotFoundError else None
    absent = False
    if isinstance(name, str) and name:
        try:
            # A top-level lookup does not import a parent package.
            absent = importlib.util.find_spec(name.split('.')[0]) is None
        except (ImportError, ValueError, AttributeError):
            pass  # an indeterminate lookup is not evidence of absence
    return {'name': name, 'absent': absent}
class Receipt:
    def __init__(self):
        self.failed = set()
        self.skipped = {}
        self.causes = {}
        self.collected = None
        self.deselected = 0
        self.collection_finished = False
        self.modules_shown = False
    def pytest_deselected(self, items):
        self.deselected += len(items)
    @pytest.hookimpl(hookwrapper=True)
    def pytest_collection(self, session):
        # pytest_collection_finish also runs when a hook stops the collection early.
        outcome = yield
        self.collection_finished = outcome.excinfo is None
        if not self.collection_finished and isinstance(outcome.excinfo[1], session.Failed):
            self.modules_shown = True  # pytest's own stop at a failure (-x) is excused
    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self):
        self.modules_shown = True  # pytest calls this once every module has been collected
    @pytest.hookimpl(hookwrapper=True)
    def pytest_make_collect_report(self, collector):
        # Read the cause from the very skip that ended this module, not from one it caught.
        outcome = yield
        if outcome.excinfo is None:
            report = outcome.get_result()
            call = getattr(report, 'call', None)
            if report.skipped and call is not None and call.excinfo is not None:
                self.skipped[report.nodeid] = getattr(call.excinfo.value, 'missing_library', None)
    def pytest_sessionfinish(self, session, exitstatus):
        self.collected = session.testscollected
    def pytest_collectreport(self, report):
        if report.failed:
            self.failed.add(report.nodeid)
        elif report.skipped:
            self.skipped.setdefault(report.nodeid, None)
    def pytest_exception_interact(self, node, call, report):
        if isinstance(report, pytest.CollectReport):
            exc = call.excinfo.value
            # Pytest wraps import failures in its own collection exception.
            if type(exc) is pytest.Collector.CollectError:
                exc = exc.__cause__
            self.causes[report.nodeid] = missing(exc)
receipt = Receipt()
def observed(importorskip):
    @functools.wraps(importorskip)
    def wrapper(modname, *args, **kwargs):
        # The skip does not carry the import error, so watch the import of modname made in here:
        # the first one of that name. Others, such as those of a version lookup, explain nothing.
        own = []
        def watched(load):
            @functools.wraps(load)
            def call(name, *args, **kwargs):
                mine = name == modname and not own
                if mine:
                    own.append(None)
                try:
                    return load(name, *args, **kwargs)
                except BaseException as exc:
                    if mine:
                        own[0] = exc
                    raise
            return call
        loaders = builtins.__import__, importlib.import_module
        builtins.__import__, importlib.import_module = map(watched, loaders)
        try:
            return importorskip(modname, *args, **kwargs)
        except pytest.skip.Exception as skipped:
            # The module can have skipped itself inside this import: that skip has its cause already.
            if not hasattr(skipped, 'missing_library'):
                skipped.missing_library = missing(own[0]) if own and own[0] is not None else None
            raise
        finally:
            builtins.__import__, importlib.import_module = loaders
            own.clear()
    return wrapper
pytest.importorskip = observed(pytest.importorskip)
status = pytest.main(sys.argv[2:], plugins=[receipt])
Path(sys.argv[1]).write_text(json.dumps(
    {'collected': receipt.collected, 'deselected': receipt.deselected,
     'collection_finished': receipt.collection_finished, 'modules_shown': receipt.modules_shown,
     'failures': [receipt.causes.get(node) for node in sorted(receipt.failed)],
     'skipped': sorted(receipt.skipped),
     'skip_causes': [receipt.skipped[node] for node in sorted(receipt.skipped)]}),
    encoding='utf-8')
sys.exit(status)
"""


def _declared_imports(root, rel):
    """Read only the suite project's runtime/dev and requirements declarations.

    Distribution spelling maps to a lowercase import with runs of '-', '.', '_'
    replaced by '_'. This covers this repository's declarations, not arbitrary
    distribution/import aliases or undeclared transitive dependencies. Markers,
    extras and version constraints do not change this name-only inventory.
    """
    project = Path(root) / Path(rel).parent
    requirements = []
    try:
        pyproject = project / 'pyproject.toml'
        if pyproject.is_file():
            data = tomllib.loads(pyproject.read_text(encoding='utf-8')).get('project', {})
            requirements.extend(data.get('dependencies', []))
            requirements.extend(data.get('optional-dependencies', {}).get('dev', []))
        reqfile = project / 'requirements.txt'
        if reqfile.is_file():
            requirements.extend(line.split('#', 1)[0].strip()
                                for line in reqfile.read_text(encoding='utf-8').splitlines()
                                if line.split('#', 1)[0].strip())
        names = set()
        for requirement in requirements:
            match = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)(?=\s*(?:\[|[<>=!~;@]|$))",
                             requirement)
            if not match:
                return set()  # unsupported declarations cannot authorize a skip
            names.add(re.sub(r"[-_.]+", "_", match[1]).lower())
        return names
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def _external_missing_modules(root, causes, declared):
    """Require declared names, child-measured absence and no repository ownership."""
    if not isinstance(causes, list) or not causes:
        return False
    tops = set()
    for cause in causes:
        if not isinstance(cause, dict):
            return False
        name = cause.get('name')
        if not isinstance(name, str) or not re.fullmatch(r"[\w]+(?:\.[\w]+)*", name):
            return False
        if name not in declared or cause.get('absent') is not True:
            return False
        tops.add(name.split('.')[0])
    # Include untracked source in flat/src/nested layouts, but prune conventional
    # environment roots and roots carrying venv/conda markers. Never follow links.
    def environment(path):
        return (path.name in {'.venv', 'venv', '.env', 'env', 'site-packages', 'dist-packages'}
                or (path / 'pyvenv.cfg').is_file() or (path / 'conda-meta').is_dir())

    def unreadable(error):
        raise error

    try:
        for directory, dirs, files in os.walk(root, onerror=unreadable):
            dirs[:] = [d for d in dirs if d not in ('.git', '__pycache__', '.pytest_cache')
                       and not environment(Path(directory) / d)]
            if tops.intersection(dirs) or any(top + '.py' in files for top in tops):
                return False
    except OSError:
        return False
    return True


def _collect(root, rel):
    """Return a count only when collection succeeded without omissions."""
    evidence = None
    try:
        with tempfile.TemporaryDirectory(prefix="count-receipt-") as directory:
            receipt = Path(directory) / "collection.json"
            p = subprocess.run(
                [sys.executable, "-c", _COLLECT_PROBE, str(receipt), rel,
                 "--collect-only", "-q", "--color=no"],
                cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
                env=dict(os.environ, PYTEST_ADDOPTS=""))
            if receipt.is_file():
                evidence = json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, "the collector could not be run or its collection receipt could not be read"
    if not os.path.isdir(os.path.join(root, rel)):
        return None, f"{rel} is not present"
    # The child receipt is a trusted pytest observation, not authenticated data.
    # Reject absent/malformed observations even if stdout claims a valid count.
    if (not isinstance(evidence, dict)
            or type(evidence.get('collected')) is not int
            or evidence['collected'] < 0
            or type(evidence.get('deselected')) is not int
            or evidence['deselected'] < 0
            or type(evidence.get('collection_finished')) is not bool
            or not isinstance(evidence.get('failures'), list)
            or not isinstance(evidence.get('skipped'), list)
            or any(not isinstance(path, str) for path in evidence['skipped'])):
        return None, "the collector supplied no valid collection receipt"
    failures, skip_causes = evidence['failures'], evidence.get('skip_causes')
    # A module can fail to import without a library, or skip itself (pytest.importorskip). The missing
    # library is the whole answer only if it explains every failure AND every skip, with nothing deselected.
    # A collection that a hook stopped before the last module has not shown them all; only pytest's own
    # stop at a failure (-x) is excused.
    if (p.returncode in ((1, 2) if failures else (0, 5)) and evidence.get('modules_shown') is True
            and not evidence['deselected']
            and isinstance(skip_causes, list) and len(skip_causes) == len(evidence['skipped'])
            and _external_missing_modules(root, failures + skip_causes, _declared_imports(root, rel))):
        return None, DependencySkip(cause['name'] for cause in failures + skip_causes)
    if evidence['skipped']:
        paths = ', '.join(display_value(path or ".") for path in evidence['skipped'])
        also = ["deselection"] if evidence['deselected'] else []
        also += ["errors"] if failures or p.returncode not in (0, 5) else []
        also += ["an early stop"] if not also and not evidence['collection_finished'] else []
        return None, (f"collection skipped {paths}; the total is a lower bound"
                      + (f" (the collector also reported {' and '.join(also)})" if also else ""))
    if p.returncode == 5:
        if evidence['deselected']:
            return None, "the collector reported deselection; the suite total is unmeasured"
        return None, "the collector collected no tests (pytest exit status 5)"
    if p.returncode != 0 or failures:
        also = " and deselection" if evidence['deselected'] else ""
        return None, f"the collector reported errors{also}, so its total is a floor"
    if not evidence['collection_finished']:
        return None, "the collector did not finish collection"
    if evidence['deselected']:
        return None, "the collector reported deselection; the suite total is unmeasured"
    return evidence['collected'], None


def measure_guard_suite(root):
    """Tests collected from guard/tests/ — the collector run_guards.sh itself runs."""
    return _collect(root, os.path.join("guard", "tests"))


def measure_tui_suite(root):
    return _collect(root, os.path.join("tui", "tests"))


def _not_text(root, path, exc):
    """The file and the place, not the text of the error: that quotes a byte of the file."""
    return f"{os.path.relpath(path, root)} is not valid UTF-8 (byte offset {exc.start})"


def _bench_rows(root):
    """(rows, None), or (None, why there are none)."""
    path = os.path.join(root, "bench", "local_model_throughput.csv")
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            # Read whole: line by line, a decoding error would give its place within a piece of the file.
            return list(csv.DictReader(io.StringIO(fh.read(), newline=""))), None
    except UnicodeDecodeError as exc:
        return None, _not_text(root, path, exc)
    except (OSError, csv.Error):
        return None, "the operating log could not be read"


def measure_bench_rows(root):
    rows, why = _bench_rows(root)
    return (None, why) if rows is None else (len(rows), None)


def measure_bench_tags(root):
    rows, why = _bench_rows(root)
    if rows is None:
        return None, why
    return len({r["model"] for r in rows if r.get("model")}), None


# ---------------------------------------------------------------- claim sites

class Unreadable(str):
    """The text of something shaped like a count that is not a number a claim may use."""


# The one grammar. [0-9], not \d: \d also matches the digits of every other script.
_COUNT = re.compile(r"[0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+")
# Where a label can follow a number: a digit, with the suffixes that make it an approximation.
_COUNT_END = re.compile(r"\d[kKM]?\+?\Z")
# Words that start with a digit, joined by anything except white space and the marks that separate two
# phrases. "28/28", "1.175" and "1e-3" are one run each; the 309 in "tests=309" is a run of its own.
_RUN = re.compile(r"(?<!\w)\d\w*(?:[^\w\s|()\[\]{}\"“”;=—]+\d\w*)*\+?\Z")
# What stands before a run that is the tail of a name or of a reference: "utf-8", "v1.2", "#12".
_NAME_LEAD = re.compile(r"(?:\w[-./]|[#§])\Z")
# A sign or a decimal mark that belongs to the number: "-5", ".5". Doubled, it is punctuation.
_SIGN = re.compile(r"(?<![\w\-−.,])[-−.,]\Z")
# Groups set apart by one white-space character: the "1 " of "1 175".
_SPACED_GROUPS = re.compile(r"(?<![\w#§])(?<!\w[-./])(?:\d{1,3}\s)+\Z")
# A date, a time of day or a commit id: the word after it is prose about it, not what it counts.
_NOT_A_COUNT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?"
                          r"|(?=[0-9]*[a-f])[0-9a-f]{7,40}")


def _numeral(text):
    """(start, value) of the number that `text` ends with, or None when it ends with no such claim.

    `value` is an int, or an Unreadable holding the text that is shaped like a number and is not one.
    """
    if not _COUNT_END.search(text[-3:]):
        return None
    word = text.rsplit(None, 1)[-1]
    found = _RUN.search(word)
    if found is None:
        return None                               # the digit ends a word: "python3"
    lead, run = word[:found.start()], found.group()
    start = len(text) - len(run)
    if _NAME_LEAD.search(lead) or _NOT_A_COUNT.fullmatch(run):
        return None
    sign = _SIGN.search(lead)
    if sign:
        return start - 1, Unreadable(sign.group() + run)
    if not lead and re.fullmatch(r"\d{3}", run):
        spaced = _SPACED_GROUPS.search(text[:start])
        if spaced:
            return spaced.start(), Unreadable(text[spaced.start():])
    return start, _value(run)


def _value(text):
    """The int that `text` spells by the one grammar, or `text` as Unreadable."""
    try:
        return int(text.replace(",", "")) if _COUNT.fullmatch(text) else Unreadable(text)
    except ValueError:                            # more digits than int() converts
        return Unreadable(text)


def _counts(line, label, before=None):
    """Every number in `line` that the regex `label` follows and, when given, `before` precedes."""
    line, out = html.unescape(line), []           # "1&nbsp;175" is one number to the reader
    for m in re.finditer(r"(?<!\s)(?:%s)" % label, line, re.I):   # one try for each run of spaces
        found = _numeral(line[:m.start()])
        if found and (before is None or re.search(before + r"\Z", line[:found[0]], re.I)):
            out.append(found[1])
    return out


_LINE_START = r"\A\ufeff*\s*"      # a byte order mark is no part of the line: left on, its claim was not read
# "#12", "§5" and a footnote mark point at something. They state no number, wherever they stand.
_REFERENCE = re.compile(r"[#§]\d+|\[\^[^\]]*\]")


def _none_readable(claims):
    return all(isinstance(claim, Unreadable) for claim in claims)


def _claims_guard_suite(line, rel):
    """A count of THIS suite: the repo's own term for it, or a line that runs it.

    A later phrasing is read when the earlier ones gave no number: beside a readable count, "<n> tests"
    is about something else. An unreadable one is no reason to skip the rest of the line."""
    out = _counts(line, r"\s+hermetic\s+unit\s+gates?")
    if _none_readable(out) and "guard/tests" in line:
        out += _counts(line, r"\s+tests?\b")
    if _none_readable(out) and rel.endswith(".svg"):
        out += _counts(line, r"\s+guard\b", _LINE_START)
    return out


def _claims_bench_rows(line, rel):
    label = r"\s+measure(?:ments|d rows)\b"
    out = _counts(line, label)
    for cell in re.findall(r"\|\s*Total measurements\s*\|([^|]*)\|", html.unescape(line), re.I):
        if re.fullmatch(r"\s*\*{0,2}(?:\S+|\d{1,3}(?:\s\d{3})+)" + label + r"\*{0,2}\s*", cell, re.I) \
                and _counts(cell, label):
            continue                              # "| 67 measurements |" is one claim, read above
        text = _REFERENCE.sub(" ", cell)          # a cell with no number in it states none
        if any(_numeral(text[:m.end()]) for m in re.finditer(r"\S*\d", text)):
            out.append(_value(re.fullmatch(r"\s*\*{0,2}(.*?)\*{0,2}\s*", cell, re.S).group(1)))
    return out


def _claims_bench_tags(line, rel):
    return _counts(line, r"\s+model tags\b")


def _claims_tui_suite(line, rel):
    out = _counts(line, r"[- ]test hermetic suite")
    # The adoption guides publish a pytest result rather than a suite label, and two of them
    # publish the CURRENT acceptance result in different words. Scope the alternate phrasing to
    # those guides' VERIFY assertion, so a historical result elsewhere in the tree is still not
    # read as a claim about the current TUI suite.
    if rel in ("adopt/10_tui.md", "adopt/90_verify_all.md") and \
            "**VERIFY — expected output:**" in line:
        out.extend(_counts(line, r" passed`", r"reports `"))
        out.extend(_counts(line, r" cases", r"the same "))
    if rel.endswith(".svg"):
        # The first field is one word, or groups of digits, whatever it says: the other check judges it.
        # Free text would count this claim twice, since _svg_numbered() also pairs the node before with it.
        out.extend(_counts(line, r"\s+TUI\b",
                           _LINE_START + r"(?:\S+|\d{1,3}(?:\s\d{3})+)\s+guard\s*\+\s*"))
    return out


def _count_files(root, rel_dir, pred):
    d = os.path.join(root, rel_dir)
    if not os.path.isdir(d):
        return None, f"{rel_dir} is not present"
    return len([f for f in os.listdir(d) if pred(f)]), None


def measure_protocol_specs(root):
    return _count_files(root, "specs", lambda f: f.endswith(".md"))


def measure_skills(root):
    d = os.path.join(root, "skills")
    if not os.path.isdir(d):
        return None, "skills/ is not present"
    return len([s for s in os.listdir(d)
                if os.path.isfile(os.path.join(d, s, "SKILL.md"))]), None


def measure_adoption_steps(root):
    return _count_files(root, "adopt",
                        lambda f: re.match(r"^\d+_.*\.md$", f) is not None)


def measure_guards(root):
    """Modules that can actually go red in a run: what the runner invokes, plus the
    script-guards the mutation harness drives. Counting `guard/*.py` instead would count
    shared helpers that no run can turn red, which is not what the banner claims."""
    rg = os.path.join(root, "guard", "run_guards.sh")
    mh = os.path.join(root, "guard", "mutation_harness.py")
    try:
        with open(rg, encoding="utf-8") as fh:
            invoked = set(re.findall(r"python3 guard/([a-z_]+)\.py", fh.read()))
        with open(mh, encoding="utf-8") as fh:
            scripts = set(re.findall(r'\("guard/(test_[a-z_]+)\.py"', fh.read()))
    except UnicodeDecodeError as exc:
        return None, _not_text(root, fh.name, exc)      # the one of the two that was open last
    except OSError:
        return None, "the runner or the mutation harness could not be read"
    if not invoked:
        return None, "no invocations found in the runner — the pattern may have gone stale"
    return len(invoked | scripts), None


def measure_repo_tests(root):
    """Both hermetic suites. Skipped whenever either half cannot be fully collected."""
    g, gn = measure_guard_suite(root)
    u, un = measure_tui_suite(root)
    if g is None:
        return None, gn
    if u is None:
        return None, un
    return g + u, None


# These labels are ordinary English, so they are read only where the number OPENS the
# statement — the shape a banner stat has, and the shape a passing mention does not.
# Unanchored, "<n> guards" matched a quoted anecdote about a DIFFERENT system's harness
# ("28/28 guards have teeth") and reported it as this repo's guard count drifting.
def _stat(label):
    def finder(line, rel):
        return _counts(line, rf"\s+{label}\b", _LINE_START)
    return finder


_claims_protocol_specs = _stat("protocol specs")
_claims_skills = _stat("skills")
_claims_adoption_steps = _stat("adoption steps")
_claims_guards = _stat("guards")


def _claims_repo_tests(line, rel):
    # "<n> tests" is far too common in prose to match everywhere, so this claim is read
    # only off the banner, where the label is the whole sentence.
    if not rel.endswith(".svg"):
        return []
    return _stat("tests")(line, rel)


# (name, instrument, claim-finder, canonical phrasing). The fourth entry exists so the
# selftest can plant a claim for EVERY check from the registry itself. A fixture that
# hand-lists three of four counts passes on a machine where the fourth is skipped and
# fails on one where it is not — the fixture has to track the registry, not a memory of it.
CHECKS = [
    ("guard unit suite", measure_guard_suite, _claims_guard_suite,
     lambda n: f"{n} hermetic unit gates"),
    ("bench measurement rows", measure_bench_rows, _claims_bench_rows,
     lambda n: f"{n} measurements"),
    ("bench model tags", measure_bench_tags, _claims_bench_tags,
     lambda n: f"{n} model tags"),
    ("fleet-tui suite", measure_tui_suite, _claims_tui_suite,
     lambda n: f"behind a {n}-test hermetic suite"),
    ("protocol specs", measure_protocol_specs, _claims_protocol_specs,
     lambda n: f"{n} protocol specs"),
    ("guards that can go red", measure_guards, _claims_guards,
     lambda n: f"{n} guards"),
    ("skills", measure_skills, _claims_skills, lambda n: f"{n} skills"),
    ("adoption steps", measure_adoption_steps, _claims_adoption_steps,
     lambda n: f"{n} adoption steps"),
    ("both hermetic suites", measure_repo_tests, _claims_repo_tests,
     lambda n: f"{n} tests"),
]


# ---------------------------------------------------------------- the sweep

TEXT_NODE = re.compile(r">([^<>]+)</text>")


def _svg_lines(text):
    """An SVG banner states a count in one <text> node and its subject in the next.

    Neither element is a sentence, so a line-oriented sweep reads them as two unrelated
    fragments and matches nothing — which is how the most public surface in the repo went
    unchecked while every number on it drifted. Pairing consecutive nodes reconstructs the
    claim the reader actually sees.
    """
    return [pair for _line, pair in _svg_numbered(text)]


def _svg_numbered(text):
    """[(source line, pair string)] — the pairs `_svg_lines` returns, each tagged with the
    SOURCE line of its first node, the one carrying the number.

    Reports used to cite the pair INDEX ("docs/banner.svg:19") where the number
    actually sat on source line 56, so the line the reviewer was sent to did not exist.
    """
    found = [(text.count("\n", 0, m.start(1)) + 1, m.group(1).strip())
             for m in TEXT_NODE.finditer(text)]
    return [(line_a, f"{a} {b}") for (line_a, a), (_line_b, b) in zip(found, found[1:])]


def _behind_link(path):
    """Why a directory behind the link PATH was not read, or None: no link, or none that leads to one."""
    if not os.path.islink(path):
        return None
    try:
        return "a link to a directory is not followed" if stat.S_ISDIR(os.stat(path).st_mode) else None
    except OSError as err:              # a target that is not there is no directory; of any other, nobody knows
        return None if err.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP) else err.strerror or type(err).__name__


def _docs(root, unlisted=None):
    """The documents of the index, or without one those of the directories. A dict passed as UNLISTED then
    receives {path + "/": reason} for each directory that could not be listed, and for each link to one."""
    try:
        out = subprocess.run(["git", "ls-files", "-z", "*.md", "*.svg"], cwd=root,
                             capture_output=True, timeout=60)
        # Not text=True: it makes a line feed of a carriage return, and fails on a name that is not UTF-8.
        names = [f for f in os.fsdecode(out.stdout).split("\0") if f]
        if out.returncode == 0 and names:
            return names
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    unlisted = {} if unlisted is None else unlisted

    def not_listed(err):
        unlisted[os.path.join(os.path.relpath(err.filename, root), "")] = err.strerror or type(err).__name__

    for dirpath, dirnames, filenames in os.walk(root, onerror=not_listed):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        links = [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
        for fn in filenames + links:
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            if fn.endswith((".md", ".svg")) and fn not in links:
                found.append(rel)                # check() opens it, and names it when it cannot
                continue
            why = _behind_link(os.path.join(dirpath, fn))
            if why:
                unlisted[os.path.join(rel, "")] = why
    return sorted(found)


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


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


def _first(rel):
    """`rel` where nothing but blanks stands before it on its line."""
    shown = display_value(rel)
    return repr(shown) if shown.lstrip().startswith("::") else shown


def check(root=ROOT, measured=None, release=False):
    """Return (exit_code, report_lines).

    `measured` maps a check name to its value, letting the selftest point the doc sweep
    at a planted tree while still comparing against real numbers — a fixture supplying
    its own expected count would be checking the fixture, not the guard.

    `release` makes count coverage MANDATORY: an instrument that
    could not be read because the suite's dependencies are absent (SKIP_DEPS) is, in
    ordinary mode, a skip — optional, disclosed, never counted as a pass. Before a release
    that is not good enough: the banner's combined total was left unverified by a run that
    printed a green seven-check summary, because the one instrument behind that claim had
    been skipped. In release mode a skipped instrument with documented claim sites is
    UNMEASURED (2), and every affected claim site is listed so the reviewer can see exactly
    which published numbers nobody measured. Claim sites are computed BEFORE the skip
    disposition so that listing is possible; a check with zero claim sites stays UNMEASURED
    in both modes, as before.

    A claim site whose number is Unreadable is UNMEASURED in both modes, whatever the instrument
    said, and is listed by document and line. The readable claims of the same check are still
    compared, so a drift beside it stays visible.

    Inventory note: `_docs()` takes its filenames from `git ls-files`, so release mode
    measures the STAGED/COMMITTED snapshot's file list against WORKING-TREE bytes. Stage
    every intended document before trusting a release-mode verdict; an untracked document
    is outside the inventory and a clean verdict says nothing about it.

    Without git the documents come from the directories. A directory that cannot be listed there, and a
    link to a directory, which is not followed, is named: a count documented in it was not checked. The
    status is then 2, and a drift found elsewhere keeps 1.
    """
    docs, unreadable, unlisted = [], [], {}
    for rel in _docs(root, unlisted):
        full = os.path.join(root, rel)
        # A document the inventory lists but the run cannot read is NOT silently
        # dropped — its claim sites vanish from the sweep, and a vanished site cannot drift.
        # It is UNMEASURED in both modes, named by path.
        if not os.path.isfile(full):
            unreadable.append((rel, "listed by the inventory but missing from the working tree"))
            continue
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                body = fh.read()
        except OSError as exc:
            unreadable.append((rel, "could not be read: %s" % (exc.strerror or exc)))
            continue
        # Each document is a list of (source line, text). For an SVG the text is a reconstructed
        # node pair and the line is where its number node sits in the file (R5).
        docs.append((rel, _svg_numbered(body) if rel.endswith(".svg")
                     else list(enumerate(body.splitlines(), 1))))

    lines, worst, verified, skipped = [], 0, 0, 0
    for rel, why in unreadable:
        lines.append(f"   UNMEASURED  document {display_value(rel)}: {why} — any count it documents was not "
                     f"checked")
        worst = max(worst, 2)
    for name, instrument, claimer, _plant in CHECKS:
        if measured and name in measured:
            n, note = measured[name]          # (value, note), same shape an instrument returns
        else:
            n, note = instrument(root)

        # Claim sites first, BEFORE the skip disposition: a skipped instrument still has to
        # say which published numbers it left unverified.
        sites = [(rel, i, c)
                 for rel, body in docs
                 for i, line in body
                 for c in claimer(line, rel)]
        unread = [s for s in sites if isinstance(s[2], Unreadable)]
        sites = [s for s in sites if not isinstance(s[2], Unreadable)]
        if unread:
            lines.append(f"   UNMEASURED  {name}: {len(unread)} documented claim(s) do not state a "
                         f"number this check can read — write ASCII digits, with or without a comma "
                         f"before every group of three")
            for rel, i, c in unread:
                lines.append(f"                  {_first(rel)}:{i} says {ascii(str(c))} — not verified")
            worst = max(worst, 2)
            if not sites:
                continue

        # Zero claim sites is UNMEASURED in BOTH modes, whether the instrument
        # answered or skipped — a check that has nothing to compare verified nothing, and a
        # "skipped" line for it would read as an optional integration rather than a silent gap.
        if not sites:
            reading = f"measured {n}" if n is not None else f"instrument not read ({note})"
            lines.append(f"   UNMEASURED  {name}: {reading}, but no documented count "
                         f"matched any known phrasing — this check verified nothing")
            worst = max(worst, 2)
            continue

        if n is None:
            detail = (f"{note} (missing: {', '.join(note.modules)})"
                      if isinstance(note, DependencySkip) else note)
            if note == SKIP_DEPS and not release:
                skipped += 1
                lines.append(f"   skipped     {name}: {detail} "
                             f"(NOT CONFIGURED — not counted as a pass; "
                             f"{len(sites)} documented claim(s) left unverified)")
                for rel, i, c in sites:
                    lines.append(f"                  {_first(rel)}:{i} says {c} — not verified")
            elif note == SKIP_DEPS:
                lines.append(f"   UNMEASURED  {name}: {detail} — release mode requires every "
                             f"instrument; {len(sites)} documented claim(s) cannot be verified")
                for rel, i, c in sites:
                    lines.append(f"                  {_first(rel)}:{i} says {c} — affected")
                worst = max(worst, 2)
            else:
                lines.append(f"   UNMEASURED  {name}: {note}")
                worst = max(worst, 2)
            continue

        verified += 1
        bad = [s for s in sites if s[2] != n]
        lines.append(f"   {'DRIFT     ' if bad else 'ok        '}  {name}: measured {n} · "
                     f"{len(sites)} claim(s) in {len({s[0] for s in sites})} file(s)")
        for rel, i, c in sites:
            if c != n:
                lines.append(f"                  {_first(rel)}:{i} says {c}")
            elif release:
                # Release mode emits the full claim inventory the README sends the
                # reviewer to read — every verified site, not only the drifted ones.
                lines.append(f"                  {_first(rel)}:{i} says {c} — verified")
        if bad:
            worst = max(worst, 1)

    if verified == 0:
        worst = max(worst, 2)
        lines.append("   UNMEASURED  no check verified anything — a sweep that compared "
                     "nothing reports the same green as a real one")

    for rel, why in sorted(unlisted.items()):
        lines.append(f"   UNMEASURED  directory {display_value(rel)}: {why} — any count documented in it was "
                     f"not checked")
    if unlisted and not worst:                   # a drift keeps 1: it is certain, whatever was not read
        worst = 2

    if skipped:
        # Ordinary mode with a skipped instrument: a pass, but SAY the coverage is partial.
        # The receipt that motivated release mode read "7 checked" and nothing else.
        green = (f"every documented count that could be measured matches its instrument "
                 f"({verified} checked, {skipped} skipped — coverage is partial)")
    else:
        green = f"every documented count matches its instrument ({verified} checked)"
    head = {0: green,
            1: "documented counts disagree with what was measured — the prose is stale",
            2: "UNMEASURED — a count could not be checked; worse than a violation"}[worst]
    return worst, [head] + lines


def _selftest():
    import tempfile
    import pathlib
    failures = []

    def case(name, ok):
        print(f"   {'ok  ' if ok else 'FAIL'}  {name}")
        if not ok:
            failures.append(name)

    real, notes = {}, {}
    for name, fn, _c, _p in CHECKS:
        real[name], notes[name] = fn(ROOT)

    # Replay each instrument's real answer — value AND note — so a check that legitimately
    # skips here keeps skipping in the fixture instead of turning into a false UNMEASURED.
    sim = {name: (real[name], notes[name]) for name, _f, _c, _p in CHECKS}
    if all(v is None for v in real.values()):
        print(f"SELFTEST UNMEASURED: no instrument could be read: {notes}")
        return 2

    g = real["guard unit suite"]
    rows = real["bench measurement rows"]
    tags = real["bench model tags"]
    if g is None or rows is None or tags is None:
        print(f"SELFTEST UNMEASURED: a core instrument was unreadable: {notes}")
        return 2

    def doc_for(bump=None, delta=0, extra=""):
        """A doc asserting the correct count for every measurable check.

        `bump` names one check whose planted count is wrong by `delta`, so exactly one
        thing differs between the green case and each red one.
        """
        out = []
        for name, _f, _c, plant in CHECKS:
            v = real[name]
            if v is None:
                # An instrument this box cannot read still gets a claim SITE (its number is
                # never compared), so the check is a disclosed skip. Without one it has zero
                # sites, and zero sites is UNMEASURED in both modes (R4) — which would turn
                # every green case below red on a box lacking the optional dependencies.
                out.append(plant(999))
                continue
            out.append(plant(v + delta if name == bump else v))
        return "\n".join(out) + "\n" + extra

    with tempfile.TemporaryDirectory() as td:
        doc = pathlib.Path(td) / "DOC.md"
        svg = pathlib.Path(td) / "DOC.svg"

        def rc_for(text, measured=None, release=False):
            """Plant the same claims in both shapes a real surface uses.

            Some claims are read only off a banner, so a fixture that wrote prose alone
            left those checks with nothing to compare and turned every case UNMEASURED —
            on a machine where they could run. The SVG mirrors the banner: the count in
            one text node, its subject in the next.
            """
            doc.write_text(text)
            nodes = []
            for line in text.splitlines():
                m = re.match(r"^\s*(\d+)\s+(.*)$", line)
                if m:
                    nodes.append(f"<text>{m.group(1)}</text>")
                    nodes.append(f"<text>{m.group(2)}</text>")
            svg.write_text("<svg>" + "".join(nodes) + "</svg>")
            return check(td, measured=measured or sim, release=release)[0]

        case("every count correct passes (green)", rc_for(doc_for()) == 0)
        tui = real["fleet-tui suite"]
        if tui is not None:
            adoption = pathlib.Path(td) / "adopt" / "10_tui.md"
            adoption.parent.mkdir()
            def acceptance(n):
                return ("**VERIFY — expected output:** pytest exits `0`; this export's "
                        f"acceptance run reports `{n} passed`.\n")
            adoption.write_text(acceptance(tui - 5))
            case("a stale TUI adoption acceptance count is caught (red)",
                 rc_for(doc_for()) == 1)
            adoption.write_text(
                f"**VERIFY — expected output:** TUI pytest exercises the same {tui - 5} cases.\n")
            case("a stale TUI same-cases adoption count is caught (red)",
                 rc_for(doc_for()) == 1)
            adoption.write_text(acceptance(tui))
            case("the current TUI adoption acceptance count passes (green)",
                 rc_for(doc_for()) == 0)
            adoption.write_text(f"A historical run reported `{tui - 5} passed`.\n")
            case("a historical adoption result is not a current suite claim",
                 rc_for(doc_for()) == 0)
            adoption.unlink()
            other = adoption.parent / "30_guards.md"
            other.write_text(acceptance(tui - 5))
            case("another adoption guide's acceptance is not a TUI claim",
                 rc_for(doc_for()) == 0)
            other.unlink()
        case("a wrong suite count is caught (red)",
             rc_for(doc_for("guard unit suite", +1)) == 1)
        case("a wrong bench row count is caught (red)",
             rc_for(doc_for("bench measurement rows", +1)) == 1)
        case("a wrong model-tag count is caught (red)",
             rc_for(doc_for("bench model tags", +1)) == 1)
        case("a table row is checked (red)",
             rc_for(doc_for(extra=f"| Total measurements | **{rows + 5}** |\n")) == 1)
        case("a line that RUNS the suite is checked (red)",
             rc_for(doc_for(extra=f"| gates | `pytest guard/tests/ -q` | {g + 7} tests |\n")) == 1)
        case("a count with comma grouping is read whole (green)",
             rc_for(doc_for(extra=f"{g:,} hermetic unit gates\n")) == 0)
        case("a number this grammar does not have is UNMEASURED, never read in part",
             rc_for(doc_for(extra=f"{g}.5 hermetic unit gates\n")) == 2)
        case("a changelog's per-change test count is not a suite claim",
             rc_for(doc_for(extra="this change adds 6 hermetic tests\n")) == 0)
        case("a tree asserting nothing is UNMEASURED, not a pass",
             rc_for("the suite is hermetic and needs no live fleet\n") == 2)
        case("one silent check makes the whole sweep UNMEASURED",
             rc_for(f"{g} hermetic unit gates\n{rows} measurements\n") == 2)

        # A skipped instrument must not be compared against. Forced here rather than
        # depending on whether this machine happens to have the optional deps.
        forced = dict(sim, **{"fleet-tui suite": (None, SKIP_DEPS)})
        case("a suite whose deps are absent is SKIPPED, never compared",
             rc_for(doc_for(extra="behind a 999-test hermetic suite\n"),
                    measured=forced) == 0)
        # Same planted tree (correct counts + the 999 TUI claim the skipped instrument cannot
        # judge): ordinary mode must SAY its coverage is partial; release mode (A5) must refuse
        # to pass — UNMEASURED, naming the check and the affected claim site.
        _head = check(td, measured=forced)[1][0]
        _n_skip = sum(1 for v in forced.values() if v[1] == SKIP_DEPS)   # forced + any live skip
        case("ordinary mode says its coverage is partial when a check skipped",
             "partial" in _head and f"{_n_skip} skipped" in _head)
        _rc, _report = check(td, measured=forced, release=True)
        case("release mode: a skipped instrument behind a live claim is UNMEASURED (2)",
             _rc == 2 and any("UNMEASURED" in ln and "fleet-tui suite" in ln for ln in _report)
             and any("DOC.md" in ln for ln in _report))
        case("a skip does not hide a real drift elsewhere",
             rc_for(doc_for("guard unit suite", +1,
                            extra="behind a 999-test hermetic suite\n"),
                    measured=forced) == 1)
        # With every instrument readable, release mode is exactly as strict as ordinary mode:
        # correct counts pass, a wrong one is a violation. Instruments this box cannot read
        # are given a planted value here so the case does not depend on local dependencies.
        complete = {name: (v if v is not None else 11, None) for name, v in real.items()}
        full_doc = "\n".join(plant(complete[name][0]) for name, _f, _c, plant in CHECKS) + "\n"
        case("release mode: every count correct passes (green)",
             rc_for(full_doc, measured=complete, release=True) == 0)
        stale = dict(complete, **{"skills": (complete["skills"][0] + 1, None)})
        case("release mode: a wrong count is still a violation (red), not UNMEASURED",
             rc_for(full_doc, measured=stale, release=True) == 1)

    case("the instruments that answered returned real values",
         all(v > 0 for v in real.values() if v is not None))

    if failures:
        print(f"SELFTEST FAILED ({len(failures)}): " + ", ".join(failures))
        return 1
    print("doc_count_drift selftest: goes red on every drifted count, stays quiet on counts "
          "about other things, skips a suite it cannot fully collect, and refuses to pass "
          "on a check that verified nothing")
    return 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    if "--selftest" in sys.argv:
        raise SystemExit(_selftest())
    # --release: count coverage is mandatory — a skipped instrument behind a documented
    # claim is UNMEASURED (2), with the affected claim sites listed. Run it against the
    # staged publication snapshot before tagging (see check()).
    code, report = check(release="--release" in sys.argv)
    print("doc count drift — " + report[0])
    for ln in report[1:]:
        print(ln)
    raise SystemExit(code)
