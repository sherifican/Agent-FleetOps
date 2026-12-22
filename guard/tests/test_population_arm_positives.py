"""Gate for guard/population_arm.py: which corpus entry a labelled positive is.

A positive used to be looked up in the corpus by its text. "./LICENSE" for a corpus file "LICENSE" was
reported MISSED although the candidate had flagged that file, and so was a positive the corpus does not
hold at all, on which the candidate was never run. Two spellings of one file are now one file, and a
positive outside the corpus is NOT MEASURED (exit 2).

Tests named test_control_* describe behaviour that was already right and must stay.
"""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import population_arm as arm  # noqa: E402
from guard.population_arm import review  # noqa: E402

ARM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "population_arm.py")
EXACT = (sys.executable + " -c \"import sys;"
         "sys.exit(1 if 'PLANTED-DEFECT' in open(sys.argv[1]).read() else 0)\" {}")
FLAG_ALL = sys.executable + " -c \"import sys; sys.exit(1)\" {}"
# Decides by the name it is given and never opens anything, so a corpus entry need not be a file.
BY_NAME = sys.executable + " -c \"import sys; sys.exit(1 if 'bad' in sys.argv[1] else 0)\" {}"


def _file(directory, name, text="clean line\n"):
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.fixture
def corpus(tmp_path):
    """[flagged.txt, clean.txt, other.txt]; the candidate EXACT flags the first."""
    return [_file(tmp_path, "flagged.txt", "PLANTED-DEFECT\n"), _file(tmp_path, "clean.txt"),
            _file(tmp_path, "other.txt")]


def _dot(tmp_path, path):
    return os.path.join(str(tmp_path), ".", os.path.basename(path))


def _parent_step(tmp_path, path):
    (tmp_path / "sub").mkdir()
    return os.path.join(str(tmp_path), "sub", "..", os.path.basename(path))


def _relative(tmp_path, path):
    return os.path.relpath(path)


def _symlink(tmp_path, path):
    os.symlink(path, str(tmp_path / "link.txt"))
    return str(tmp_path / "link.txt")


def _hard_link(tmp_path, path):
    os.link(path, str(tmp_path / "hard.txt"))
    return str(tmp_path / "hard.txt")


SPELLINGS = pytest.mark.parametrize("spell", [_dot, _parent_step, _relative, _symlink, _hard_link],
                                    ids=lambda f: f.__name__.strip("_"))


def _positive_lines(lines):
    return [ln for ln in lines if ln.startswith("labelled positive")]


@SPELLINGS
def test_a_flagged_positive_under_another_spelling_is_caught(tmp_path, corpus, spell):
    other = spell(tmp_path, corpus[0])
    assert other != corpus[0] and os.path.samefile(other, corpus[0])
    rc, lines = review(corpus, EXACT, 0.5, [other])
    assert _positive_lines(lines) == [
        "labelled positive checked: %s (in the corpus as %s) -> flagged" % (other, corpus[0])], lines
    assert rc == 0 and lines[-1].startswith("review pass"), lines


@SPELLINGS
def test_an_unflagged_positive_under_another_spelling_is_missed_and_names_the_entry(tmp_path, corpus, spell):
    other = spell(tmp_path, corpus[1])
    rc, lines = review(corpus, EXACT, 0.5, [other])
    assert _positive_lines(lines) == [
        "labelled positive checked: %s (in the corpus as %s) -> MISSED" % (other, corpus[1])], lines
    assert rc == 1 and any(ln.startswith("REVIEW FAIL — 1 labelled positive(s)") for ln in lines), lines


def test_the_corpus_may_hold_the_link_and_the_positive_its_target(tmp_path, corpus):
    link = _symlink(tmp_path, corpus[0])
    rc, lines = review([link] + corpus[1:], EXACT, 0.5, [corpus[0]])
    assert rc == 0 and "(in the corpus as %s) -> flagged" % link in _positive_lines(lines)[0], lines


def _assert_not_measured(result, positive, reason):
    rc, lines = result
    assert _positive_lines(lines) == ["labelled positive NOT MEASURED: %s — %s" % (positive, reason)], lines
    assert rc == 2, lines
    assert lines[-1].startswith("CANNOT CHECK — 1 of 1 labelled positive(s) were not found in the pinned corpus"), lines
    assert not any("REVIEW FAIL" in ln or "review pass" in ln or "MISSED" in ln for ln in lines), lines


@pytest.mark.parametrize("text", ["PLANTED-DEFECT\n", "clean line\n"], ids=["would-flag", "would-not"])
def test_a_positive_outside_the_corpus_was_never_run(tmp_path, corpus, text):
    """An equal copy of a corpus file is another file, so the bytes make no difference."""
    outside = _file(tmp_path, "outside.txt", text)
    _assert_not_measured(review(corpus, EXACT, 0.5, [outside]), outside, "it is not in the corpus")


def test_a_missing_positive_that_the_corpus_does_not_list_was_never_run(tmp_path, corpus):
    gone = str(tmp_path / "gone.txt")
    _assert_not_measured(review(corpus, EXACT, 0.5, [gone]), gone, "it is not in the corpus")


@pytest.mark.parametrize("spell, reason", [
    (lambda path: path + "/.", "is refused by the system as it is spelled (Not a directory)"),
    (lambda path: "", "is refused by the system as it is spelled (No such file or directory)"),
    (lambda path: "nul\0path", "cannot be looked up at all"),
], ids=["trailing-dot", "empty", "nul"])
def test_a_positive_without_an_identity_is_not_taken_for_a_corpus_file(corpus, spell, reason):
    positive = spell(corpus[0])
    _assert_not_measured(review(corpus, EXACT, 0.5, [positive]), positive.replace("\0", "\\x00"),
                         "it %s, so it cannot be found in the corpus" % reason)


def test_a_positive_whose_symlink_chain_is_too_long_to_resolve_has_no_identity(tmp_path, corpus, monkeypatch):
    deep, real = str(tmp_path / "deep.txt"), os.path.realpath

    def realpath(path, **kw):
        if path == deep:
            raise RecursionError("maximum recursion depth exceeded")
        return real(path, **kw)
    monkeypatch.setattr(os.path, "realpath", realpath)
    _assert_not_measured(review(corpus, EXACT, 0.5, [deep]), deep,
                         "it has a symlink chain too long to resolve, so it cannot be found in the corpus")


def test_two_entries_without_an_identity_are_not_each_other():
    """The checker takes no path, so a corpus entry that no lookup accepts still gets a result."""
    no_path = sys.executable + " -c \"import sys; sys.exit(1)\""
    rc, lines = review(["nul\0one"], no_path, 1.0, ["nul\0two"])
    assert rc == 2 and "NOT MEASURED: nul\\x00two" in _positive_lines(lines)[0], lines
    rc, lines = review(["nul\0one"], no_path, 1.0, ["nul\0one"])
    assert rc == 0 and _positive_lines(lines) == ["labelled positive checked: nul\\x00one -> flagged"], lines


NO_DIRECTORY = ("it names no file and its directory cannot be looked up as it is spelled, so it cannot be "
                "found in the corpus")


def test_a_name_that_is_no_path_is_found_by_equal_text_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                  # no directory "rule" there
    names = ["rule/bad", "rule/fine", "rule/plain"]
    rc, lines = review(names, BY_NAME, 0.5, ["rule/bad"])
    assert rc == 0 and _positive_lines(lines) == ["labelled positive checked: rule/bad -> flagged"], lines
    for other in ("./rule/bad", "rule/bad2"):
        _assert_not_measured(review(names, BY_NAME, 0.5, [other]), other, NO_DIRECTORY)


@pytest.fixture
def around(tmp_path, monkeypatch):
    """The working directory: regular.txt, sub/, linked -> sub. No file is called "bad"."""
    monkeypatch.chdir(tmp_path)
    _file(tmp_path, "regular.txt")
    (tmp_path / "sub").mkdir()
    os.symlink("sub", "linked")
    os.symlink("nodir/../bad", "detour")
    os.symlink("bad", "broken")


@pytest.mark.parametrize("refused", ["regular.txt/../bad", "nodir/../bad", "sub/nodir/../../bad", "bad/", "bad/.",
                                     "detour"])
def test_a_spelling_refused_before_its_last_name_is_not_the_missing_corpus_entry(around, refused):
    """The first version took it for the entry its resolved path names, and passed the review. The other
    way round, the candidate ran on the refused spelling, which says nothing about "bad"."""
    _assert_not_measured(review(["bad"], BY_NAME, 1.0, [refused]), refused, NO_DIRECTORY)
    rc, lines = review([refused], BY_NAME, 1.0, ["bad"])
    assert rc == 2 and _positive_lines(lines) == [
        "labelled positive NOT MEASURED: bad — it is not in the corpus"], lines


@pytest.mark.parametrize("listed, positive", [("bad", "./bad"), ("bad", "sub/../bad"), ("bad", "linked/../bad"),
                                              ("sub/bad", "linked/bad"), ("bad", "broken"), ("broken", "bad")])
def test_a_missing_file_under_two_good_spellings_is_one_entry(around, listed, positive):
    always = sys.executable + " -c \"import sys; sys.exit(1)\" {}"
    rc, lines = review([listed], always, 1.0, [positive])
    assert rc == 0 and _positive_lines(lines) == [
        "labelled positive checked: %s (in the corpus as %s) -> flagged" % (positive, listed)], lines


@pytest.mark.parametrize("positive", ["sub/bad", "bad2", "./bad2"])
def test_another_missing_file_is_another_entry(around, positive):
    _assert_not_measured(review(["bad"], BY_NAME, 1.0, [positive]), positive, "it is not in the corpus")


def test_a_name_below_a_regular_file_is_not_a_missing_file(around):
    """Both spellings are refused at regular.txt, so neither says which name is missing where."""
    _assert_not_measured(review(["regular.txt/bad"], BY_NAME, 1.0, ["./regular.txt/bad"]), "./regular.txt/bad",
                         NO_DIRECTORY)


def test_not_measured_dominates_a_miss_and_an_over_broad_candidate_and_hides_neither(tmp_path, corpus):
    outside = _file(tmp_path, "outside.txt")
    rc, lines = review(corpus, EXACT, 0.1, [corpus[0], corpus[1], outside])
    assert rc == 2, lines
    assert any("over-broad" in ln for ln in lines), lines
    assert any(ln.startswith("REVIEW FAIL — 1 labelled positive(s) not flagged") for ln in lines), lines
    assert any(ln.startswith("CANNOT CHECK — 1 of 3 labelled positive(s)") for ln in lines), lines
    assert _positive_lines(lines) == [
        "labelled positive checked: %s -> flagged" % corpus[0],
        "labelled positive checked: %s -> MISSED" % corpus[1],
        "labelled positive NOT MEASURED: %s — it is not in the corpus" % outside], lines


def test_the_positive_is_looked_up_before_the_candidate_can_replace_a_file(tmp_path, corpus):
    """This candidate rewrites each file it reads, so afterwards the hard link is another file."""
    hard = _hard_link(tmp_path, corpus[0])
    replaces = (sys.executable + " -c \"import os,sys; t=open(sys.argv[1]).read(); os.remove(sys.argv[1]);"
                "open(sys.argv[1], 'w').write(t); sys.exit(1 if 'PLANTED-DEFECT' in t else 0)\" {}")
    rc, lines = review(corpus, replaces, 0.5, [hard])
    assert not os.path.samefile(hard, corpus[0]), "CONTROL: the candidate did replace the file"
    assert rc == 0, lines


def test_every_line_stays_one_printable_line(tmp_path, corpus):
    odd = _file(tmp_path, "a\nreview pass.txt", "PLANTED-DEFECT\n")
    rc, lines = review([odd] + corpus[1:], EXACT, 0.5, [os.path.join(str(tmp_path), ".", "a\nreview pass.txt")])
    assert rc == 0 and all(ln.isprintable() for ln in lines), lines
    rc, lines = review(corpus, EXACT, 0.5, [odd])
    assert rc == 2 and all(ln.isprintable() for ln in lines), lines


def test_the_command_line_exits_2_and_names_a_positive_outside_the_corpus(tmp_path, corpus):
    outside = _file(tmp_path, "outside.txt")
    manifest = _file(tmp_path, "corpus.list", "\n".join(corpus) + "\n")
    for positive, want, text in ((outside, 2, "NOT MEASURED: " + outside),
                                 (_dot(tmp_path, corpus[0]), 0, "(in the corpus as %s) -> flagged" % corpus[0])):
        p = subprocess.run([sys.executable, ARM, "--corpus", manifest, "--checker", EXACT, "--positives",
                            _file(tmp_path, "positives.list", positive + "\n")],
                           capture_output=True, text=True, timeout=60)
        assert p.returncode == want and text in p.stdout and not p.stderr, (p.stdout, p.stderr)


@pytest.mark.parametrize("entry, message", [
    (lambda corpus, positives: [(p, None) if p in corpus else (None, "it is not in the corpus")
                                for p in positives], "under another spelling must be found"),
    (lambda corpus, positives: [(p, None) for p in positives], "outside the corpus must be CANNOT CHECK"),
], ids=["text-only", "never-absent"])
def test_the_selftest_goes_red_when_the_lookup_is_wrong(monkeypatch, capsys, entry, message):
    monkeypatch.setattr(arm, "_positive_entries", entry)
    assert arm.selftest() == 1
    assert message in capsys.readouterr().out


# --- controls: these pass on the source before the change too -----------------------------------

def test_control_a_positive_spelled_as_the_corpus_spells_it_reads_as_before(corpus):
    rc, lines = review(corpus, EXACT, 0.5, [corpus[0]])
    assert (rc, lines[1:]) == (0, [
        "labelled positive checked: %s -> flagged" % corpus[0],
        "review pass — breadth under the ceiling and every labelled positive caught"])
    rc, lines = review(corpus, EXACT, 0.5, [corpus[1]])
    assert rc == 1 and lines[1] == "labelled positive checked: %s -> MISSED" % corpus[1], lines


def test_control_an_over_broad_candidate_still_fails(corpus):
    rc, lines = review(corpus, FLAG_ALL, 0.5, [corpus[0]])
    assert rc == 1 and any("over-broad" in ln for ln in lines), lines


def test_control_a_missing_corpus_file_that_is_also_the_positive_is_measured(tmp_path, corpus):
    """The candidate decides what a missing file means. This one flags it by name."""
    gone = str(tmp_path / "bad.txt")
    assert review(corpus + [gone], BY_NAME, 0.5, [gone])[0] == 0
