"""The publication scan names the path that is not UTF-8 when it refuses the tree because of it.

The phrase arm hashes the text of a path, and such a path has no UTF-8 text. If it was as long as the shortest
phrase, the refusal was "input-error None" and nobody knew which file to rename. Terms are made up.
"""
import os
from pathlib import Path

import pytest

from test_scan_allow_stale_rows import AWS, CLEAN, MAIL, PHRASE, TERM, Tree

BOTH = pytest.mark.parametrize("mode", ["index", "export"])


def _tree(tmp_path: Path, mode: str, name: bytes) -> Tree:
    tree = Tree(tmp_path, mode)
    tree.write("docs/" + os.fsdecode(name), "ask nobody\n")
    return tree


@BOTH
@pytest.mark.parametrize("name, shown", [
    (b"a-rather-long-name-\xff.md", r"'docs/a-rather-long-name-\udcff.md'"),
    (b"half-a-character-\xe2\x82.md", r"'docs/half-a-character-\udce2\udc82.md'"),
    (b"##[error]a-long-name\n\xff.md", r"'docs/##\x5berror]a-long-name\n\udcff.md'"),
], ids=["one byte", "half a character", "a command and a line feed"])
def test_the_refusal_names_the_path_on_one_line(tmp_path: Path, mode: str, name: bytes, shown: str) -> None:
    tree = _tree(tmp_path, mode, name)
    tree.scan(code=2)
    assert (tree.stdout, tree.stderr) == ("", "scan_gate: REFUSED name-not-utf8 %s\n" % shown)


@BOTH
@pytest.mark.parametrize("plant", [
    TERM.encode() + b"-\xff", TERM[:9].encode() + b"\xff" + TERM[9:].encode(), MAIL.encode() + b"-\xff",
    b"a\xff" + b".".join([b"10", b"20", b"30", b"40"]), b"\xff-" + PHRASE.encode(), PHRASE[:9].encode() + b"\xff" + PHRASE[9:].encode(), AWS.encode() + b"-\xff",
], ids=["term", "term around the byte", "address", "word before the byte", "phrase", "phrase around the byte", "key"])
def test_a_path_that_a_pattern_matches_is_withheld(tmp_path: Path, mode: str, plant: bytes) -> None:
    """The refusal withholds it. A key is a finding by itself, and the line of a finding gives its path, as for every
    other name: these two lines are all that stands before the refusal, and no other plant has them."""
    tree = _tree(tmp_path, mode, plant)
    tree.scan(code=2)
    *before, last = tree.stderr.splitlines()
    assert (tree.stdout, last) == ("", "scan_gate: REFUSED name-not-utf8 (path withheld)")
    assert before == ([
        "scan_gate: the scan was refused before it finished; 1 hit(s) found so far follow, and the list is INCOMPLETE",
        "SECRET\taws-key\t'docs/%s-\\udcff':0" % AWS] if AWS.encode() in plant else []), before


@BOTH
@pytest.mark.parametrize("name", [b"a\xff.md", "a-rather-long-name-ü.md".encode()], ids=["short", "UTF-8"])
def test_control_a_path_that_can_be_judged_is_scanned(tmp_path: Path, mode: str, name: bytes) -> None:
    tree = _tree(tmp_path, mode, name)
    tree.scan(code=0)
    assert tree.report() == CLEAN
