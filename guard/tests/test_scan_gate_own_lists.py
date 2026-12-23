"""The publication scan names a list of its own that it cannot read, and says why.

It reads three: the private terms, the hashes of the banned phrases, and the allow list of the tree. A list of
terms that was not UTF-8 was refused as "input-error None", and one that may not be read as "missing". The
refusal gives the name, the reason and at most a place, never a term or a byte. Every case runs the command.
Terms are made up.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from test_scan_allow_stale_rows import CLEAN, MAIL, PHRASE, TERM, Tree

TERMS, HASHES = "identity_terms.txt", "owner_banned.hashes"
LISTS = pytest.mark.parametrize("name, what", [(TERMS, "identity-terms"), (HASHES, "owner-banned-hashes")])
NAMED = "PERSONAL\towner-identity\tname\tdocs/%s.md:0\n" % TERM
MARK = "\ufeff".encode()       # a byte order mark: EF BB BF
FOUND = "PERSONAL\towner-identity\tcontent\tdocs/a.md:1\n"
NO_READ = "/proc/self/mem"      # a regular file that opens, and whose first byte cannot be read


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    """A tree with one finding, so that a scan that takes a broken list for an empty one shows. It holds the
    CLEAN report of an earlier run."""
    made = Tree(tmp_path, "export")
    made.write("docs/a.md", "ask " + TERM + "\n")
    made.write("_reports/scan_report.txt", CLEAN)
    return made


def run(tree: Tree, *args: str) -> tuple:
    done = subprocess.run([sys.executable, str(tree.tool / "scan_gate.py"), *(args or [str(tree.root)])],
                          env=tree.env, capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout, done.stderr


def refused(text: str) -> tuple:
    return 2, "", "scan_gate: REFUSED %s\n" % text


@LISTS
@pytest.mark.parametrize("padding", [0, 3000], ids=["near", "far"])      # far: behind the piece Python decodes first
def test_a_list_that_is_not_utf8_is_named_with_the_place(tree: Tree, name: str, what: str, padding: int) -> None:
    path = tree.tool / name
    before = path.read_bytes() + b"# filler\n" * padding + b"# quagga "
    path.write_bytes(before + b"\xe9 quagga\n")
    assert run(tree) == refused("%s-not-utf8 '_tools/%s' (byte offset %d)" % (what, name, len(before)))
    assert tree.report() == "scan_gate: REFUSED %s-not-utf8\n" % what


def test_the_self_test_names_the_list_too(tree: Tree) -> None:
    """The pre-push hook says only that the self-test failed. This is what a person then runs."""
    (tree.tool / TERMS).write_bytes(b"\xe9\n")
    assert run(tree, "--self-test") == refused("identity-terms-not-utf8 '_tools/identity_terms.txt' (byte offset 0)")


@LISTS
def test_a_list_that_may_not_be_read_is_named_and_not_called_missing(tree: Tree, name: str, what: str) -> None:
    path = tree.tool / name
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this account can read a file of mode 000")
    assert run(tree) == refused("unreadable-%s '_tools/%s' (Permission denied)" % (what, name))


@pytest.mark.skipif(not os.path.isfile(NO_READ), reason="there is no " + NO_READ)
@LISTS
def test_a_list_whose_bytes_cannot_be_read_is_named(tree: Tree, name: str, what: str) -> None:
    (tree.tool / name).unlink()
    (tree.tool / name).symlink_to(NO_READ)
    assert run(tree) == refused("unreadable-%s '_tools/%s' (Input/output error)" % (what, name))


@pytest.mark.skipif(not os.path.isfile(NO_READ), reason="there is no " + NO_READ)
def test_an_allow_list_whose_bytes_cannot_be_read_is_named(tree: Tree) -> None:
    (tree.root / "_tools").mkdir()
    (tree.root / "_tools/scan_allow.tsv").symlink_to(NO_READ)
    assert run(tree) == refused("allowlist-unreadable '_tools/scan_allow.tsv' (Input/output error)")


@LISTS
def test_control_a_missing_list_is_still_called_missing(tree: Tree, name: str, what: str) -> None:
    (tree.tool / name).unlink()
    rc, out, err = run(tree)
    assert (rc, out) == (2, "") and err.startswith("scan_gate: _tools/%s missing" % name)
    assert err.endswith("\nscan_gate: REFUSED missing-%s\n" % what)


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"], ids=["LF", "CRLF", "CR"])
def test_control_the_rows_of_a_good_list_are_read_as_before(tree: Tree, end: str) -> None:
    """Each line end, and a U+2028, which ends no line: what follows it is still the comment and no term.
    The allow list excuses the address."""
    (tree.tool / TERMS).write_bytes(("# n\u00e4mes\u2028reason" + end + "  " + TERM + "  " + end).encode("utf8"))
    (tree.tool / HASHES).write_bytes((tree.tool / HASHES).read_bytes().replace(b"\n", end.encode()))
    tree.write("docs/b.md", MAIL + "\nreason\n")
    tree.write("_tools/scan_allow.tsv", "docs/b.md\temail" + end)
    rc, out, err = run(tree)
    assert (rc, err, tree.report()) == (1, "", FOUND) and FOUND in out


@pytest.mark.parametrize("before, after", [
    ("", "\n"), ("", "\nanother-made-up-term\n"), ("", "\r\nanother-made-up-term\r\n"), ("# a comment\n", "\n")],
    ids=["only term", "first term", "first term, CRLF", "comment first"])
def test_a_mark_before_the_terms_hides_no_term(tree: Tree, before: str, after: str) -> None:
    """With the mark on it, the first term matched nothing: CLEAN, status 0. A comment first was harmless before."""
    text = (before + TERM + after).encode()
    tree.write("docs/%s.md" % TERM, "nothing here\n")
    answers = []
    for terms in (text, MARK + text):
        (tree.tool / TERMS).write_bytes(terms)
        answers.append((*run(tree), sorted(tree.report().splitlines(True))))
    assert answers[1] == answers[0]
    assert (answers[1][0], answers[1][3]) == (1, sorted([FOUND, NAMED]))


@pytest.mark.parametrize("before", ["", "# a comment\n"], ids=["row first", "comment first"])
def test_a_mark_before_the_phrase_hashes_is_no_malformed_row(tree: Tree, before: str) -> None:
    path = tree.tool / HASHES
    path.write_bytes(MARK + before.encode() + path.read_bytes())
    tree.write("docs/a.md", "a %s b\n" % PHRASE)
    assert (run(tree)[0], tree.report()) == (1, "BANNED\towner-phrase\tcontent\tdocs/a.md:1\n")


@LISTS
def test_the_place_of_a_bad_byte_counts_the_mark(tree: Tree, name: str, what: str) -> None:
    (tree.tool / name).write_bytes(MARK + b"# quagga \xe9\n")
    assert run(tree) == refused("%s-not-utf8 '_tools/%s' (byte offset 12)" % (what, name))


LATER = pytest.mark.parametrize("before", [
    MARK, MARK * 2, b"# a comment\n", MARK + b"# a comment\n" + MARK, b"# a comment\r\n", b"# a comment\r"],
    ids=["two marks", "three marks", "second row", "joined files", "after CRLF", "after CR"])


@LATER
def test_marks_at_the_start_of_any_row_hide_no_term(tree: Tree, before: bytes) -> None:
    (tree.tool / TERMS).write_bytes(before + MARK + TERM.encode() + b"\n")
    assert (run(tree)[0], tree.report()) == (1, FOUND)


@LATER
def test_marks_at_the_start_of_any_row_hide_no_phrase(tree: Tree, before: bytes) -> None:
    path = tree.tool / HASHES
    path.write_bytes(before + MARK + path.read_bytes())
    tree.write("docs/a.md", "a %s b\n" % PHRASE)
    assert (run(tree)[0], tree.report()) == (1, "BANNED\towner-phrase\tcontent\tdocs/a.md:1\n")


@pytest.mark.parametrize("row", [TERM[:3] + "\ufeff" + TERM[3:], TERM + "\ufeff"], ids=["in the word", "at its end"])
def test_control_a_mark_inside_a_row_stays_in_its_term(tree: Tree, row: str) -> None:
    """The term finds the text that has the mark too, and not the word alone."""
    (tree.tool / TERMS).write_text(row + "\n", encoding="utf-8")
    assert (run(tree)[0], tree.report()) == (0, CLEAN)
    tree.write("docs/a.md", "ask " + row + "\n")
    assert (run(tree)[0], tree.report()) == (1, FOUND)


@pytest.mark.parametrize("at", [1, 64, 66], ids=["in the first field", "before the blank", "before the length"])
def test_control_a_mark_inside_a_phrase_row_is_malformed(tree: Tree, at: int) -> None:
    path = tree.tool / HASHES
    lines = path.read_text(encoding="utf-8").splitlines(True)
    rows = [n for n, line in enumerate(lines) if line.strip() and not line.startswith("#")]
    for n in rows:
        lines[n] = lines[n][:at] + "\ufeff" + lines[n][at:]
    path.write_text("".join(lines), encoding="utf-8")
    tree.write("docs/a.md", "a %s b\n" % PHRASE)
    assert run(tree) == refused("malformed-owner-banned-hashes")


MODES = pytest.mark.parametrize("mode", ["index", "export"])
ROW = b"docs/a.md\towner-identity\n"


@MODES
@pytest.mark.parametrize("before", [
    b"", MARK, MARK * 2, MARK + b"# a comment\n", b"# a comment\n" + MARK, MARK + b"# a comment\n" + MARK * 2,
    MARK + b"# a comment\r\n" + MARK, b"# a comment\r" + MARK, MARK + b"\n"],
    ids=["no mark", "first row", "two marks", "first comment", "second row", "joined files", "after CRLF",
         "after CR", "a row of one mark"])
def test_marks_at_the_start_of_any_row_of_the_allow_list_are_no_part_of_it(tmp_path: Path, mode: str,
                                                                           before: bytes) -> None:
    """The row exempts what it names, and is counted by its line in the file."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask " + TERM + "\n")
    assert tree.scan_raw(before + ROW, code=0) == [] and tree.report() == CLEAN
    number = len(re.split(b"\r\n|\r|\n", before))
    assert "scan_allow.tsv line %d: 'docs/a.md' 'owner-identity' content: hid 1 matching line\n" % number in tree.stdout


@MODES
@pytest.mark.parametrize("path, shown", [("docs/\ufeffa.md", r"docs/\ufeffa.md"), (" \ufeffdocs/a.md", r" \ufeffdocs/a.md")],
                         ids=["in the path", "after a blank"])
def test_control_a_mark_inside_a_row_of_the_allow_list_stays(tmp_path: Path, mode: str, path: str, shown: str) -> None:
    """The row exempts nothing, and the line about it shows the mark."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask " + TERM + "\n")
    (line,) = tree.scan_raw(path + "\towner-identity\n", code=1)
    assert line.startswith("line 1: '%s' 'owner-identity' content: " % shown) and tree.report() == FOUND


@MODES
def test_a_broken_row_behind_a_mark_is_refused_as_without_it(tmp_path: Path, mode: str) -> None:
    tree = Tree(tmp_path, mode)
    for row, why in ((b"docs/a.md\n", "malformed-row"), (b"\towner-identity\n", "malformed-row"), (b"# \xe9\n", "not-utf8")):
        tree.scan_raw(MARK + row, code=2)
        assert tree.stderr == "scan_gate: REFUSED allowlist-%s '_tools/scan_allow.tsv'\n" % why


@MODES
def test_a_row_behind_a_mark_does_not_exempt_the_file_whose_name_begins_with_one(tmp_path: Path, mode: str) -> None:
    tree = Tree(tmp_path, mode)
    tree.write("\ufeffa.md", "ask " + TERM + "\n")
    (line,) = tree.scan_raw(MARK + b"a.md\towner-identity\n", code=1)
    assert line.startswith("line 1: 'a.md' 'owner-identity' content: ") and "content" in tree.report()
