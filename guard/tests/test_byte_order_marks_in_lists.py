"""A byte order mark at the start of a row, one or several, is no part of that row.

An editor writes one at the start of a file, and joining files leaves it before a later row. In each list
here the row behind it was lost, and the guard then ended clean over a fault that the row names. The two lists
of the scanner are in test_scan_gate_own_lists.py, the installer is in test_hook_installation.py.
"""
import re
import sys

import pytest

from test_text_that_cannot_be_read import count_tree, counts, put, run, scrub

M = "\ufeff"
# What stands before the row under test: nothing but marks, or rows of the same list. {} is such a row.
BEFORE = pytest.mark.parametrize("before", [
    "", M, M + M, "{}\n" + M, M + "{}\n" + M, M + "# a comment\n" + M, "{}\r\n" + M, "{}\r" + M, "\n" + M + M],
    ids=["no mark", "first row", "two marks", "second row", "joined files", "after a comment", "after CRLF",
         "after CR", "two marks later"])


# --- the overlay of the scrub arm -------------------------------------------------------------------------

@BEFORE
@pytest.mark.parametrize("prefix, cls", [("", "private-material"), ("private-material: ", "private-material"),
                                         ("quoted-speech: ", "quoted-speech")], ids=["bare", "private", "quoted"])
def test_a_mark_hides_no_rule_of_an_overlay(tmp_path, before, prefix, cls):
    text = before.format("quagga") + prefix + "zebra\n"
    rc, out, err = scrub(tmp_path, "zebra\n", put(tmp_path / "o.txt", text))
    number = len(re.split("\r\n|\r|\n", text)) - 1
    assert (rc, err) == (1, "") and "a.md:1 [%s/overlay:%d] zebra" % (cls, number) in out, out


@pytest.mark.parametrize("text, status", [
    ("zebra\n" + M + "# quagga\n", 0), (M + "# quagga\n" + M + M + "# quagga\nzebra\n", 0),
    (M + "# quagga\n", 2)], ids=["second row", "joined files", "nothing else"])
def test_a_comment_behind_a_mark_is_no_rule_of_an_overlay(tmp_path, text, status):
    """An overlay that holds nothing else has no rule, and that is a refusal, not a pass."""
    rc, out, err = scrub(tmp_path, "a # quagga\n", put(tmp_path / "o.txt", text))
    assert (rc, err) == (status, "") and (status == 0 or "compiles to ZERO rules" in out), out


def test_the_place_of_a_bad_byte_in_an_overlay_counts_the_marks(tmp_path):
    overlay = put(tmp_path / "o.txt", (M + "# a\r\n" + M).encode() + b"\xe9\n")
    rc, out, err = scrub(tmp_path, "zebra\n", overlay)
    assert (rc, err) == (2, "") and "not valid UTF-8 (byte offset 11)" in out, out


@pytest.mark.parametrize("rule", ["zeb" + M + "ra", "zebra" + M, " " + M + "zebra"],
                         ids=["in it", "at its end", "after a blank"])
def test_control_a_mark_inside_a_rule_of_an_overlay_stays(tmp_path, rule):
    overlay = put(tmp_path / "o.txt", rule + "\n")
    assert scrub(tmp_path, "zebra\n", overlay)[0] == 0
    assert scrub(tmp_path, rule + "\n", overlay)[0] == 1


# --- the two manifests of the population arm --------------------------------------------------------------

# The checker flags a file that holds BAD. Python ends with 1, the flag, for a file that is not there.
FLAGS_BAD = "import sys; sys.exit('BAD' in open(sys.argv[1]).read())"
FLAGS_NOTHING = "import sys; open(sys.argv[1])"


def population(box, code, corpus, positives=None):
    paths = {name: str(put(box / name, text)) for name, text in
             (("bad1", "BAD\n"), ("bad2", "BAD\n"), ("ok1", "ok\n"), ("ok2", "ok\n"))}
    lists = ["--corpus", put(box / "corpus.txt", corpus.format_map(paths))]
    if positives:
        lists += ["--positives", put(box / "positives.txt", positives.format_map(paths))]
    return run("guard/population_arm.py", *lists, "--checker", '%s -c "%s" {}' % (sys.executable, code))


CORPORA = pytest.mark.parametrize("corpus", [
    "{bad1}\n{bad2}\n{ok1}\n", M + "{bad1}\n{bad2}\n{ok1}\n", M + M + "{bad1}\n{bad2}\n{ok1}\n",
    M + "# pinned\n{bad1}\n{bad2}\n{ok1}\n", M + "{ok1}\n{bad1}\n" + M + "{bad2}\n", "{ok1}\r\n{bad1}\r\n" + M + "{bad2}\r\n"],
    ids=["no mark", "first row", "two marks", "before a comment", "joined files", "after CRLF"])


@CORPORA
def test_a_mark_does_not_change_the_share_of_a_corpus(tmp_path, corpus):
    rc, out, err = population(tmp_path, FLAGS_BAD, corpus)
    assert (rc, err) == (1, "") and "flagged 2 / scanned 3 " in out and "REVIEW FAIL — over-broad" in out, out


@CORPORA
def test_a_missed_positive_behind_a_mark_is_missed(tmp_path, corpus):
    rc, out, err = population(tmp_path, FLAGS_NOTHING, corpus, positives=corpus)
    assert (rc, err) == (1, "") and "flagged 0 / scanned 3 " in out, out
    assert "REVIEW FAIL — 3 labelled positive(s) not flagged" in out, out


def test_control_a_path_that_begins_with_the_mark_can_be_written_with_its_directory(tmp_path):
    odd = put(tmp_path / (M + "bad3"), "BAD\n")
    rc, out, _err = population(tmp_path, FLAGS_BAD, "%s\n{ok1}\n{ok2}\n" % odd)
    assert rc == 0 and "flagged 1 / scanned 3 " in out, out


# --- the provenance manifest of the wall check ------------------------------------------------------------

@BEFORE
def test_a_mark_hides_no_source_that_the_wall_stops(tmp_path, before):
    """The rows before it name the same file with a source that may be published; the last row counts."""
    put(tmp_path / "a.md", "x\n")
    put(tmp_path / "_reports/provenance.tsv", before.format("a.md\t/x/fine.md") + "a.md\t/x/memory/a.md\n")
    rc, out, err = run("_tools/wall_check.py", tmp_path)
    assert rc == 1 and "a.md  ::  source wall: " in out + err and "NO PROVENANCE" not in out + err, out + err


def test_control_a_mark_inside_a_row_of_the_manifest_stays(tmp_path):
    put(tmp_path / "a.md", "x\n")
    put(tmp_path / "_reports/provenance.tsv", "a" + M + ".md\t/x/fine.md\n")
    rc, out, err = run("_tools/wall_check.py", tmp_path)
    assert rc == 1 and "NO PROVENANCE" in out + err, out + err


# --- a count that opens a document ------------------------------------------------------------------------

@pytest.mark.parametrize("before", ["", M, M + M, "text\n\n" + M, "text\r\n" + M],
                         ids=["no mark", "first line", "two marks", "later line", "after CRLF"])
def test_a_stale_count_behind_a_mark_is_drift(tmp_path, before):
    tree = count_tree(tmp_path)
    assert counts(tree)[0] == 0
    readme = tree / "README.md"
    put(readme, (before + "7 skills\n\n").encode() + readme.read_bytes())
    rc, out, err = counts(tree)
    line = 1 + before.count("\n")
    assert (rc, err) == (1, "") and "README.md:%d says 7" % line in out, out


def test_control_a_count_behind_a_mark_inside_a_line_is_not_read(tmp_path):
    tree = count_tree(tmp_path)
    put(tree / "docs/a.md", "all " + M + "7 skills\n")
    assert counts(tree)[0] == 0


# --- the two lists of the backlog ---------------------------------------------------------------------------

NEW, OLD = "dQw4w9WgXcQ", "oHg5SJYRHA0"


@BEFORE
def test_a_mark_hides_no_new_video_and_no_known_one(tmp_path, before):
    source = put(tmp_path / "source.txt", before.format(OLD + "|Old") + NEW + "|New\n")
    known = put(tmp_path / "known.txt", before.format(NEW + "|New") + OLD + "\n")
    nothing = put(tmp_path / "nothing.txt", "")
    listed = run("video_backlog_diff.py", "--known", put(tmp_path / "old.txt", OLD + "\n"), "--source", source)
    assert listed == (0, NEW + "|New\n", "")
    assert run("video_backlog_diff.py", "--known", known, "--source", put(tmp_path / "s", OLD + "|Old\n")) == (0, "", "")
    assert run("video_backlog_diff.py", "--known", nothing, "--source", source)[1].endswith(NEW + "|New\n")
