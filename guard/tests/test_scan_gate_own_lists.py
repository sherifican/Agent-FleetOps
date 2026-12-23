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

from test_scan_allow_stale_rows import CLEAN, MAIL, TERM, Tree

TERMS, HASHES = "identity_terms.txt", "owner_banned.hashes"
LISTS = pytest.mark.parametrize("name, what", [(TERMS, "identity-terms"), (HASHES, "owner-banned-hashes")])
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
