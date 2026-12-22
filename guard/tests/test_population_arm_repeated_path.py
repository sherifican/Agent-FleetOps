"""Gate for guard/population_arm.py: one corpus file is counted once.

The breadth share is flagged/scanned over the corpus list. A file listed again used to be counted
again, so one flagged file and one clean file listed nine times gave a share of 0.10 and passed a
ceiling of 0.4, although half of the files were flagged. A corpus that names one file twice is now
CANNOT CHECK (exit 2), whatever spelling the second entry uses, and the candidate is not run.

Tests named test_control_* describe behaviour that was already right and must stay.
"""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard.population_arm import review  # noqa: E402

ARM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "population_arm.py")
EXACT = (sys.executable + " -c \"import sys;"
         "sys.exit(1 if 'PLANTED-DEFECT' in open(sys.argv[1]).read() else 0)\" {}")
FLAG_NONE = sys.executable + " -c \"import sys; sys.exit(0)\" {}"


def _file(directory, name, text):
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.fixture
def flagged(tmp_path):
    return _file(tmp_path, "flagged.txt", "PLANTED-DEFECT\n")


@pytest.fixture
def clean(tmp_path):
    return _file(tmp_path, "clean.txt", "clean line\n")


def _assert_refused(result, *shown):
    rc, lines = result
    assert rc == 2, lines
    assert lines[0].startswith("CANNOT CHECK"), lines
    assert not any("share" in ln and "ceiling" in ln for ln in lines), lines
    for text in shown:
        assert any(text in ln for ln in lines), (text, lines)


def test_a_clean_path_listed_nine_times_cannot_lower_the_share(flagged, clean):
    _assert_refused(review([flagged] + [clean] * 9, EXACT, 0.4, [flagged]), clean)


def test_a_flagged_path_listed_twice_cannot_raise_the_share(flagged, clean):
    _assert_refused(review([flagged, flagged, clean], EXACT, 0.5, [flagged]), flagged)


def _parent_step(tmp_path, clean):
    (tmp_path / "sub").mkdir()
    return os.path.join(str(tmp_path), "sub", "..", "clean.txt")


def _dot_and_double_slash(tmp_path, clean):
    return str(tmp_path) + "/.//clean.txt"


def _relative(tmp_path, clean):
    return os.path.relpath(clean)


def _symlink(tmp_path, clean):
    os.symlink(clean, str(tmp_path / "link.txt"))
    return str(tmp_path / "link.txt")


def _through_a_linked_directory(tmp_path, clean):
    os.symlink(str(tmp_path), str(tmp_path / "linked"))
    return str(tmp_path / "linked" / "clean.txt")


def _hard_link(tmp_path, clean):
    os.link(clean, str(tmp_path / "hard.txt"))
    return str(tmp_path / "hard.txt")


@pytest.mark.parametrize("spell", [_parent_step, _dot_and_double_slash, _relative, _symlink,
                                   _through_a_linked_directory, _hard_link],
                         ids=lambda f: f.__name__.strip("_"))
def test_one_file_under_two_spellings_is_a_repeat(tmp_path, flagged, clean, spell):
    other = spell(tmp_path, clean)
    assert other != clean and os.path.samefile(other, clean)
    _assert_refused(review([flagged, clean, other], EXACT, 0.4, [flagged]), clean, other)


def test_a_missing_file_under_two_spellings_is_a_repeat(tmp_path):
    """No file to compare, so the resolved path decides. This checker never opens its file."""
    gone = str(tmp_path / "gone.txt")
    other = str(tmp_path) + "/./gone.txt"
    _assert_refused(review([gone, other], FLAG_NONE, 0.5, []), gone, other)


def test_every_repeat_is_named_with_both_positions_and_the_checker_never_runs(tmp_path, flagged, clean):
    log = tmp_path / "calls.log"
    checker = (sys.executable + " -c \"import sys; open(sys.argv[2], 'a').write('x')\" {} "
               + str(log))
    rc, lines = review([flagged, clean, clean, flagged], checker, 0.5, [])
    assert rc == 2 and len(lines) == 3, lines
    assert "corpus path #3" in lines[1] and "corpus path #2" in lines[1] and clean in lines[1], lines
    assert "corpus path #4" in lines[2] and "corpus path #1" in lines[2] and flagged in lines[2], lines
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


def test_a_repeated_path_is_shown_as_one_printable_line(tmp_path):
    odd = _file(tmp_path, "a\nreview pass.txt", "clean line\n")
    rc, lines = review([odd, odd], EXACT, 0.5, [])
    assert rc == 2 and all(ln.isprintable() for ln in lines), lines
    assert any("a\\nreview pass.txt" in ln for ln in lines), lines


def test_the_command_line_exits_2_on_a_repeated_manifest_line(tmp_path, flagged, clean):
    manifest = _file(tmp_path, "corpus.list", "\n".join([flagged] + [clean] * 9) + "\n")
    p = subprocess.run([sys.executable, ARM, "--corpus", manifest, "--checker", EXACT,
                        "--max-share", "0.4"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2, (p.stdout, p.stderr)
    assert p.stdout.startswith("CANNOT CHECK") and clean in p.stdout and not p.stderr


# --- controls: these pass on the source before the change too -----------------------------------

def test_control_the_same_two_files_listed_once_each_fail_the_ceiling(flagged, clean):
    rc, lines = review([flagged, clean], EXACT, 0.4, [flagged])
    assert rc == 1 and "flagged 1 / scanned 2 (share 0.50" in lines[0], lines


def test_control_separate_files_with_identical_bytes_are_separate_members(tmp_path, flagged):
    """The guard under review will be run on each of them, and may decide by path. Real trees hold
    many identical files (empty package markers), so equal bytes are not a repeat."""
    copies = [_file(tmp_path, "copy%d.txt" % i, "") for i in range(9)]
    rc, lines = review([flagged] + copies, EXACT, 0.4, [flagged])
    assert rc == 0 and "flagged 1 / scanned 10 (share 0.10" in lines[0], lines


def test_control_a_repeated_positive_cannot_change_the_verdict(flagged, clean):
    for positives in ([flagged], [flagged] * 9):
        assert review([flagged, clean], EXACT, 0.5, positives)[0] == 0
    for positives in ([clean], [clean, clean], [flagged] * 9 + [clean]):
        assert review([flagged, clean], EXACT, 0.5, positives)[0] == 1


def test_control_a_path_that_cannot_be_looked_up_is_still_an_error_for_that_file(clean):
    rc, lines = review([clean, "nul\0path", "surrogate\ud800path"], EXACT, 0.5, [])
    assert rc == 2 and "2 of 3 corpus file(s)" in lines[0], lines
