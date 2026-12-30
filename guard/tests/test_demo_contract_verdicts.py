"""examples/demo_contract_verdicts.py is the first thing a visitor runs, so it must show real verdicts.

Each test runs the script as a visitor does, or runs it on a copy whose guard has been broken."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEMO = "examples/demo_contract_verdicts.py"
NEEDED = [DEMO, "guard/contract_agreement.py", "check_leg_contract.py", "ACTIONABLE_ADDENDUM.md",
          "actionable_rollup.py", "stage_video_research.py"]


def run(root, cwd, *args):
    return subprocess.run([sys.executable, str(Path(root) / DEMO), *args], cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", timeout=60)


@pytest.fixture
def copy(tmp_path):
    for name in NEEDED:
        (tmp_path / "tree" / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / "tree" / name)
    return tmp_path / "tree"


def break_guard(tree, old, new):
    path = tree / "guard/contract_agreement.py"
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


VOCABS = ["ACTIONS", "BUCKETS", "PRIOS", "RATINGS", "PROJECTS"]
AGREE = r"%s: \d+ surfaces agree \([1-9]\d* values\)"


def guard_lines(done):
    """The guard's lines of each case: the ones that the demo indents by four spaces."""
    parts = re.split(r"^exit status: \d+.*$", done.stdout, flags=re.M)
    return [[line[4:] for line in part.splitlines() if line.startswith("    ")] for part in parts[:-1]]


def test_four_cases_with_the_guards_own_lines(tmp_path):
    done = run(ROOT, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert re.findall(r"^exit status: (\d+)", done.stdout, re.M) == ["0", "1", "2", "2"]
    clean, violation, unmeasured, both = guard_lines(done)
    for lines, wanted in (
            (clean, [AGREE % v for v in VOCABS]),
            (violation, ["ACTIONS: addendum has SHELVE not in validator", "ACTIONS: addendum has SHELVE not in rollup"]
             + [AGREE % v for v in VOCABS[1:]]),
            (unmeasured, [r"UNMEASURED: rollup — \S.*"] + [AGREE % v for v in VOCABS]),
            (both, [r"UNMEASURED: rollup — \S.*", "ACTIONS: addendum has SHELVE not in validator"]
             + [AGREE % v for v in VOCABS[1:]])):
        assert len(lines) == len(wanted), lines
        for line, pattern in zip(lines, wanted):
            assert re.fullmatch(pattern, line), (line, pattern)
    assert "All four cases were as expected." in done.stdout


def test_the_result_does_not_depend_on_the_current_directory(tmp_path):
    there, here = run(ROOT, tmp_path), run(ROOT, ROOT)
    assert there.returncode == here.returncode == 0
    assert there.stdout == here.stdout


def test_the_files_of_the_checkout_and_the_temporary_folder_stay_as_they_were(copy, tmp_path):
    before = {p.relative_to(copy): p.read_bytes() for p in copy.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    done = subprocess.run([sys.executable, str(copy / DEMO)], cwd=tmp_path, capture_output=True, text=True,
                          encoding="utf-8", timeout=60, env={**os.environ, "TMPDIR": str(scratch)})
    assert done.returncode == 0, done.stdout + done.stderr
    after = {p.relative_to(copy): p.read_bytes() for p in copy.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    assert after == before
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("old,new", [
    ("    return 1 if disagreements else 0\n", "    return 0\n"),                       # a violation passes
    ("    if errors:\n        return 2\n", ""),                                         # an unread surface passes
    ("    return 1 if disagreements else 0\n", "    return 1\n"),                       # clean text fails
    ('        print(f"UNMEASURED: {surface} — {display_value(error)}")\n', "        pass\n"),  # the reason is gone
    ("    disagreements = compare(readings)\n", "    disagreements = ['ACTIONS: wrong'] if compare(readings) else []\n"),
    # the right exit status with the wrong text
    ("    disagreements = compare(readings)\n",
     "    disagreements = ['ACTIONS: addendum has SHELVE not in banana'] if compare(readings) else []\n"),
    ("    disagreements = compare(readings)\n", "    disagreements = compare(readings)[:1]\n"),
    ('        print(f"UNMEASURED: {surface} — {display_value(error)}")\n', '        print(f"UNMEASURED: {surface}_extra — x")\n'),
    ('        print(f"UNMEASURED: {surface} — {display_value(error)}")\n', '        print(f"UNMEASURED: {surface} — ")\n'),
    ('            print(f"{vocab}: {len(declared)} surfaces agree ({len(_normalised(declared[0]))} values)")\n',
     '            print(f"{vocab}: {len(declared)} surfaces agree (0 values)")\n'),
    ('            print(f"{vocab}: {len(declared)} surfaces agree ({len(_normalised(declared[0]))} values)")\n',
     '            print("ACTIONS: 3 surfaces agree (7 values)")\n'),
    ('            print(f"{vocab}: {len(declared)} surfaces agree (', '            print(f"{vocab}: {len(declared) + 1} surfaces agree ('),
    ('        print(f"UNMEASURED: {surface} — {display_value(error)}")\n', '        print(f"UNMEASURED: {surface} — a reason that says nothing")\n'),
])
def test_a_guard_that_gives_a_wrong_answer_makes_the_demo_fail(copy, tmp_path, old, new):
    break_guard(copy, old, new)
    done = run(copy, tmp_path)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "NOT AS EXPECTED" in done.stdout


def test_the_old_exit_order_fails_only_the_case_with_both_faults(copy, tmp_path):
    break_guard(copy, "    if errors:\n        return 2\n    return 1 if disagreements else 0\n",
                "    if disagreements:\n        return 1\n    return 2 if errors else 0\n")
    done = run(copy, tmp_path)
    assert done.returncode == 1, done.stdout + done.stderr
    assert re.findall(r"^exit status: (\d+)", done.stdout, re.M) == ["0", "1", "2", "1"]
    assert done.stdout.count("NOT AS EXPECTED") == 1


def test_what_the_guard_writes_to_stderr_is_shown(copy, tmp_path):
    break_guard(copy, "    del argv  # The public hook is intentionally argument-free for use from tests and CI.\n",
                "    sys.stderr.write('planted warning\\n')\n")
    done = run(copy, tmp_path)
    assert done.returncode == 0 and "All four cases were as expected." in done.stdout
    parts = re.split(r"^exit status: .*$", done.stdout, flags=re.M)
    assert len(parts) == 5 and [part.count("stderr:     planted warning") for part in parts] == [1, 1, 1, 1, 0]


def test_a_guard_that_crashes_makes_the_demo_fail(copy, tmp_path):
    break_guard(copy, "    del argv  # The public hook is intentionally argument-free for use from tests and CI.\n",
                "    raise RuntimeError('planted')\n")
    done = run(copy, tmp_path)
    assert done.returncode == 1 and "NOT AS EXPECTED" in done.stdout


def test_a_missing_file_is_not_a_result(copy, tmp_path):
    (copy / "actionable_rollup.py").unlink()
    done = run(copy, tmp_path)
    assert done.returncode == 2
    assert "actionable_rollup.py" in done.stdout + done.stderr and "Traceback" not in done.stderr


def test_an_argument_is_refused(tmp_path):
    done = run(ROOT, tmp_path, "--fast")
    assert done.returncode == 2 and "exit status" not in done.stdout
    assert "--fast" in done.stderr


def test_the_output_survives_a_terminal_that_cannot_show_every_character(tmp_path):
    done = subprocess.run([sys.executable, str(ROOT / DEMO)], cwd=tmp_path, capture_output=True, timeout=60,
                          env={**os.environ, "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0", "LC_ALL": "C"})
    assert done.returncode == 0, (done.stdout + done.stderr).decode("utf-8", "replace")
