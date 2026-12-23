"""The publication scan names a list of its own that it cannot read, and says why.

It reads three: the private terms, the hashes of the banned phrases, and the allow list of the tree. A list of
terms that was not UTF-8 was refused as "input-error None", and one that may not be read as "missing". The
refusal gives the name, the reason and at most a place, never a term or a byte. Every case runs the command.
Terms are made up.
"""
import os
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
    assert run(tree) == refused("allowlist-unreadable '_tools/scan_allow.tsv'")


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


@pytest.mark.parametrize("before", [MARK, b"another-made-up-term\n"], ids=["second mark", "second row"])
def test_a_mark_anywhere_else_stays_in_its_term(tree: Tree, before: bytes) -> None:
    """The term is then the mark and the word, and it finds only that. The word alone is not found."""
    (tree.tool / TERMS).write_bytes(before + MARK + TERM.encode() + b"\n")
    assert (run(tree)[0], tree.report()) == (0, CLEAN)
    tree.write("docs/a.md", "ask \ufeff" + TERM + "\n")
    assert (run(tree)[0], tree.report()) == (1, FOUND)


def test_control_a_mark_before_a_later_phrase_row_is_malformed(tree: Tree) -> None:
    path = tree.tool / HASHES
    path.write_bytes(b"# a comment\n" + MARK + path.read_bytes())
    assert run(tree) == refused("malformed-owner-banned-hashes")


@pytest.mark.parametrize("mode", ["index", "export"])
def test_control_an_allow_list_with_a_mark_exempts_nothing_in_its_first_row(tmp_path: Path, mode: str) -> None:
    """It fails closed, and the line about the row shows the mark. A comment behind the mark is a malformed row."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask " + TERM + "\n")
    row = b"docs/a.md\towner-identity\n"
    assert len(tree.scan_raw(row, code=0)) == 0 and tree.report() == CLEAN
    (line,) = tree.scan_raw(MARK + row, code=1)
    assert line.startswith(r"line 1: '\ufeffdocs/a.md' 'owner-identity' content: ") and tree.report() == FOUND
    tree.scan_raw(MARK + b"# a comment\n" + row, code=2)
    assert tree.stderr == "scan_gate: REFUSED allowlist-malformed-row '_tools/scan_allow.tsv'\n"
