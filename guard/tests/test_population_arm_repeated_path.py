"""Gate for guard/population_arm.py: one corpus file is counted once.

The breadth share is flagged/scanned over the corpus list. A file listed again used to be counted
again, so one flagged file and one clean file listed nine times gave a share of 0.10 and passed a
ceiling of 0.4, although half of the files were flagged. A corpus that names one file twice is now
CANNOT CHECK (exit 2), whatever spelling the second entry uses, and the candidate is not run. So is a
corpus with a spelling the system refuses, although os.path.realpath() finds a file for it.

Tests named test_control_* describe behaviour that was already right and must stay.
"""
import os
import shlex
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import population_arm as arm  # noqa: E402
from guard.population_arm import review  # noqa: E402

ARM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "population_arm.py")
EXACT = (sys.executable + " -c \"import sys;"
         "sys.exit(1 if 'PLANTED-DEFECT' in open(sys.argv[1]).read() else 0)\" {}")
FLAG_NONE = sys.executable + " -c \"import sys; sys.exit(0)\" {}"


def _logging_checker(log):
    """Answers like EXACT, follows a symlink chain of any length, and leaves a mark when it runs."""
    return (sys.executable + " -c \"import os,sys; open(sys.argv[2], 'a').write('x');"
            "sys.exit(1 if 'PLANTED-DEFECT' in open(os.path.realpath(sys.argv[1])).read() else 0)\""
            " {} " + shlex.quote(str(log)))


def _marking_checker(log):
    """Answers "clean" without looking at its input, and leaves a mark when it runs."""
    return sys.executable + " -c \"import sys; open(sys.argv[2], 'a').write('x')\" {} " + shlex.quote(str(log))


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
    log = tmp_path / "calls.log"
    _assert_refused(review([flagged, clean, other], _logging_checker(log), 0.4, [flagged]),
                    clean, other)
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


def test_a_symlink_chain_too_long_for_the_system_is_still_a_repeat(tmp_path, flagged, clean):
    """The first lookup fails on the chain, but its resolved path is the listed file. A candidate
    that resolves the path itself would measure that file twice."""
    target = "clean.txt"
    for i in range(41):
        os.symlink(target, str(tmp_path / ("hop%d" % i)))
        target = "hop%d" % i
    chain = str(tmp_path / target)
    with pytest.raises(OSError):
        os.stat(chain)
    log = tmp_path / "calls.log"
    _assert_refused(review([flagged, clean, chain], _logging_checker(log), 0.4, [flagged]),
                    clean, chain)
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


def test_a_symlink_chain_too_long_to_resolve_is_refused_before_the_candidate_runs(
        tmp_path, flagged, clean, monkeypatch):
    """Forced, because only some Python versions recurse here. The entry could be a file that is
    already listed, and a candidate able to follow the chain would count that file twice."""
    deep, real = str(tmp_path / "deep\n.txt"), os.path.realpath

    def realpath(path, **kw):
        if path == deep:
            raise RecursionError("maximum recursion depth exceeded")
        return real(path, **kw)
    monkeypatch.setattr(os.path, "realpath", realpath)
    log = tmp_path / "calls.log"
    checker = _marking_checker(log)
    unknown = ("  corpus path #3 %s has a symlink chain too long to resolve, so its identity is "
               "unknown" % deep.replace("\n", "\\n"))
    rc, lines = review([flagged, clean, deep], checker, 0.4, [])
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"
    assert rc == 2 and lines[0].startswith("CANNOT CHECK — 1 of 3 corpus entries"), lines
    assert lines[1:] == [unknown], lines
    # a repeat in the same corpus is still named
    rc, lines = review([flagged, clean, deep, clean], checker, 0.4, [])
    assert rc == 2 and lines[1:] == [
        unknown, "  corpus path #4 %s is the same file as corpus path #2 %s" % (clean, clean)], lines
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


@pytest.mark.parametrize("path, shown", [("nul\0path", "nul\\x00path"),
                                         ("surrogate\ud800path", "surrogate\\ud800path")],
                         ids=["nul", "surrogate"])
def test_an_unusable_path_listed_twice_reports_its_own_error(path, shown):
    rc, lines = review([path, path], EXACT, 0.5, [])
    assert rc == 2 and not any("same file" in ln for ln in lines), lines
    assert lines[1].startswith("  %s -> exit None  " % shown), lines


def _trailing_dot(tmp_path, clean):
    return clean + "/."


def _trailing_slash(tmp_path, clean):
    return clean + "/"


def _parent_of_a_file(tmp_path, clean):
    return os.path.join(str(tmp_path), "flagged.txt", "..", "clean.txt")


def _parent_of_a_missing_name(tmp_path, clean):
    return os.path.join(str(tmp_path), "gone", "..", "clean.txt")


@pytest.mark.parametrize("spell, reason", [
    (_trailing_dot, "Not a directory"), (_trailing_slash, "Not a directory"),
    (_parent_of_a_file, "Not a directory"), (_parent_of_a_missing_name, "No such file or directory"),
], ids=["trailing-dot", "trailing-slash", "parent-of-a-file", "parent-of-a-missing-name"])
def test_a_spelling_the_system_refuses_is_not_accepted_as_the_file(tmp_path, flagged, clean, spell, reason):
    """os.path.realpath() drops the part the system refuses, so the entry was taken for clean.txt: measured
    when it was listed alone, and called the same file beside it."""
    other, log = spell(tmp_path, clean), tmp_path / "calls.log"
    with pytest.raises(OSError):
        os.stat(other)
    assert os.path.realpath(other) == os.path.realpath(clean)
    for corpus in ([flagged, other], [flagged, other, clean]):
        rc, lines = review(corpus, _logging_checker(log), 0.6, [flagged])
        assert rc == 2 and lines[0].startswith("CANNOT CHECK — 1 of %d corpus entries" % len(corpus)), lines
        assert lines[1:] == ["  corpus path #2 %s is refused by the system as it is spelled (%s), so its "
                             "identity is unknown" % (other, reason)], lines
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


@pytest.mark.parametrize("path, shown", [("nul\0path", "nul\\x00path"),
                                         ("surrogate\ud800path", "surrogate\\ud800path")],
                         ids=["nul", "surrogate"])
def test_a_path_no_lookup_accepts_is_listed_beside_an_unresolved_one(
        tmp_path, flagged, clean, monkeypatch, path, shown):
    """The report of entries without an identity left it out."""
    deep, real = str(tmp_path / "deep.txt"), os.path.realpath

    def realpath(p, **kw):
        if p == deep:
            raise RecursionError("maximum recursion depth exceeded")
        return real(p, **kw)
    monkeypatch.setattr(os.path, "realpath", realpath)
    log = tmp_path / "calls.log"
    rc, lines = review([flagged, path, deep, clean], _logging_checker(log), 0.6, [flagged])
    assert rc == 2 and lines[0].startswith("CANNOT CHECK — 2 of 4 corpus entries"), lines
    assert lines[1:] == [
        "  corpus path #2 %s cannot be looked up at all, so its identity is unknown" % shown,
        "  corpus path #3 %s has a symlink chain too long to resolve, so its identity is unknown" % deep], lines
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


def test_the_selftest_goes_red_when_a_refused_spelling_is_accepted(monkeypatch, capsys):
    real = arm._file_key
    monkeypatch.setattr(arm, "_file_key", lambda path: real(path.removesuffix("/.")))
    assert arm.selftest() == 1
    assert "a path the system refuses must be CANNOT CHECK" in capsys.readouterr().out


def test_the_selftest_goes_red_when_a_path_no_lookup_accepts_is_left_out(monkeypatch, capsys):
    real = arm._repeated_paths

    def without_it(corpus):
        repeats, unresolved = real(corpus)
        return repeats, [ln for ln in unresolved if "cannot be looked up at all" not in ln]
    monkeypatch.setattr(arm, "_repeated_paths", without_it)
    assert arm.selftest() == 1
    assert "every entry without an identity named: nul\\x00path" in capsys.readouterr().out


def _long_spelling(tmp_path):
    return str(tmp_path) + "/." * 2500 + "/clean.txt"


def _long_name(tmp_path):
    return str(tmp_path / ("n" * 300))


@pytest.mark.parametrize("spell", [_long_spelling, _long_name], ids=["spelling", "name"])
def test_a_path_longer_than_the_system_allows_never_reaches_the_candidate(tmp_path, flagged, clean, spell):
    """A candidate that ignores its input answered "clean" for it, and the share fell."""
    longer, log = spell(tmp_path), tmp_path / "calls.log"
    checker = _marking_checker(log)
    for corpus in ([flagged, longer], [flagged, longer, clean]):
        rc, lines = review(corpus, checker, 0.5, [])
        assert rc == 2 and lines[0].startswith("CANNOT CHECK — 1 of %d corpus entries" % len(corpus)), lines
        assert lines[1:] == ["  corpus path #2 %s is refused by the system as it is spelled (File name too "
                             "long), so its identity is unknown" % longer], lines
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


@pytest.mark.parametrize("name", ["tab\tdir", "line\ndir", "plain dir"], ids=["tab", "newline", "control-plain"])
def test_the_selftest_is_green_in_a_directory_whose_name_is_shown_escaped(tmp_path, monkeypatch, capsys, name):
    """It looked for the raw path in a report that shows it escaped, and called its own rule broken."""
    (tmp_path / name).mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / name))
    assert arm.selftest() == 0, capsys.readouterr().out


def test_control_a_trailing_dot_on_a_directory_is_its_name(tmp_path):
    """The system accepts it there, so the two spellings are one entry listed twice."""
    folder = tmp_path / "folder"
    folder.mkdir()
    _assert_refused(review([str(folder), str(folder) + "/."], FLAG_NONE, 0.5, []), "is the same file as")


def _missing_through_a_linked_directory(tmp_path):
    os.symlink(str(tmp_path), str(tmp_path / "linked"))
    return str(tmp_path / "linked" / "gone.txt")


def _broken_symlink(tmp_path):
    os.symlink("gone.txt", str(tmp_path / "broken.txt"))
    return str(tmp_path / "broken.txt")


@pytest.mark.parametrize("spell", [_missing_through_a_linked_directory, _broken_symlink],
                         ids=lambda f: f.__name__.strip("_"))
def test_a_missing_file_behind_a_symlink_is_a_repeat(tmp_path, spell):
    gone, other, log = str(tmp_path / "gone.txt"), spell(tmp_path), tmp_path / "calls.log"
    checker = _marking_checker(log)
    _assert_refused(review([gone, other], checker, 0.5, []), gone, other)
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


def test_a_missing_file_under_two_spellings_is_a_repeat(tmp_path):
    """No file to compare, so the resolved path decides. This checker never opens its file."""
    gone = str(tmp_path / "gone.txt")
    other = str(tmp_path) + "/./gone.txt"
    _assert_refused(review([gone, other], FLAG_NONE, 0.5, []), gone, other)


def test_every_repeat_is_named_with_both_positions_and_the_checker_never_runs(tmp_path, flagged, clean):
    log = tmp_path / "calls.log"
    rc, lines = review([flagged, clean, clean, flagged], _marking_checker(log), 0.5, [])
    assert rc == 2 and len(lines) == 3, lines
    assert "corpus path #3" in lines[1] and "corpus path #2" in lines[1] and clean in lines[1], lines
    assert "corpus path #4" in lines[2] and "corpus path #1" in lines[2] and flagged in lines[2], lines
    assert not log.exists(), "the candidate ran on a corpus that cannot be measured"


def test_every_repeat_of_one_file_is_named(flagged, clean):
    rc, lines = review([flagged] + [clean] * 9, EXACT, 0.4, [flagged])
    assert rc == 2 and "8 of 10 corpus entries" in lines[0], lines
    assert lines[1:] == ["  corpus path #%d %s is the same file as corpus path #2 %s"
                         % (n, clean, clean) for n in range(3, 11)], lines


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

@pytest.mark.parametrize("directory", ["plain", "with a space", "with 'a quote"])
@pytest.mark.parametrize("make, positives", [(_logging_checker, True), (_marking_checker, False)],
                         ids=["logging", "marking"])
def test_control_the_checkers_leave_a_mark_when_they_run(tmp_path, flagged, clean, make, positives, directory):
    """Without this, "the log does not exist" could mean that the mark went somewhere else."""
    log = tmp_path / directory / "calls.log"
    log.parent.mkdir()
    rc, lines = review([flagged, clean], make(log), 0.5, [flagged] if positives else [])
    assert rc == 0 and log.read_text() == "xx", lines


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
