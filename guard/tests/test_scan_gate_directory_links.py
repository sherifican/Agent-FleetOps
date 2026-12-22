"""A link to a directory is an entry of the publication scan of a plain directory, as it is in an index.

WHAT WAS WRONG. ``os.walk`` lists a link to a directory under the directories and does not enter it,
and the scan took its entries from the files alone. So a private term, a credential or a prohibited
phrase in the NAME of such a link, or in the text of its target, gave CLEAN and exit status 0. The
pre-push hook scans plain directories, so a push went through with it; ``test_pre_push_hook.py`` has
the arm for that.

WHAT IS PINNED. The same report from an index and from a plain directory, for the name and for the
target. Nothing behind the link is read or walked. A link whose name the scan skips stays skipped.
Links to files and links to nothing keep their answers. Allow rows work for such a link.

Assertion prefixes follow the sibling files: CONTROL passes on the old scanner too, REPAIRED fails
on it, for the plain directory. Terms and matches are made up and assembled at run time.
"""
import importlib.util
import os
from pathlib import Path

import pytest

from test_scan_allow_stale_rows import (ABSENT, AWS, CLEAN, MAIL, NO_IDENTITY, NO_MATCH, NO_PATH,
                                        PHRASE, SKIPPED, TERM, Tree)

BOTH = pytest.mark.parametrize("mode", ["index", "export"])
PLANTS = pytest.mark.parametrize("plant, found", [
    pytest.param(TERM, "PERSONAL\towner-identity", id="term"),
    pytest.param(AWS, "SECRET\taws-key", id="key"),
    pytest.param(PHRASE, "BANNED\towner-phrase", id="phrase"),
])


def with_link(tmp_path: Path, mode: str, name: str, target) -> Tree:
    """A tree with a file, and beside it one link."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask nobody\n")
    (tree.root / "docs" / name).symlink_to(target)
    return tree


@BOTH
@PLANTS
def test_the_name_of_a_link_to_a_directory_is_scanned(
        tmp_path: Path, mode: str, plant: str, found: str) -> None:
    """REPAIRED: one hit, on the name surface, at the path of the link."""
    tree = with_link(tmp_path, mode, "see-" + plant, ".")
    tree.scan(code=1)
    assert tree.report() == "%s\tname\tdocs/see-%s:0\n" % (found, plant)


@BOTH
@PLANTS
def test_the_text_of_the_target_is_scanned(tmp_path: Path, mode: str, plant: str, found: str) -> None:
    """REPAIRED: the text of the target is what git stores for the link. The line break shows that it
    is the text that is read: the hit is on its second line."""
    (tmp_path / ("behind\n" + plant)).mkdir()
    tree = with_link(tmp_path, mode, "link", "../../behind\n" + plant)
    tree.scan(code=1)
    assert tree.report() == "%s\tcontent\tdocs/link:2\n" % found


@BOTH
def test_nothing_behind_the_link_is_read_or_walked(tmp_path: Path, mode: str) -> None:
    """CONTROL: a directory outside the tree with private names and contents, a directory nobody may
    list, the parent of the tree and the tree itself. Each would give a hit, a refusal or a loop."""
    behind, closed = tmp_path / "behind", tmp_path / "closed"
    behind.mkdir()
    closed.mkdir()
    (behind / (TERM + ".md")).write_text(AWS + "\n", encoding="utf8")
    tree = with_link(tmp_path, mode, "link", "../../behind")
    for name, target in (("closed", "../../closed"), ("parent", "../.."), ("self", "..")):
        (tree.root / "docs" / name).symlink_to(target)
    closed.chmod(0)
    try:
        assert tree.scan(code=0) == []
    finally:
        closed.chmod(0o700)
    assert tree.report() == CLEAN


@BOTH
@pytest.mark.parametrize("name", ["node_modules", "__pycache__", ".venv"])
def test_a_link_with_a_skipped_name_stays_skipped(tmp_path: Path, mode: str, name: str) -> None:
    """CONTROL: also when its target would be a hit, and a link below a skipped directory."""
    (tmp_path / TERM).mkdir()
    tree = with_link(tmp_path, mode, name, "../../" + TERM)
    (tree.root / "node_modules").mkdir()
    (tree.root / "node_modules" / TERM).symlink_to(".")
    assert tree.scan("docs/%s\towner-identity" % name) == [
        "line 1: 'docs/%s' 'owner-identity' content: %s" % (name, SKIPPED)]
    assert tree.report() == CLEAN


@BOTH
def test_allow_rows_work_for_a_link_to_a_directory(tmp_path: Path, mode: str) -> None:
    """REPAIRED: a row for the name and a row for the target exempt their own surface, and a live row
    is not named. A path behind the link is not in the index, and not looked at in a directory."""
    (tmp_path / MAIL).mkdir()
    link = "docs/see-" + TERM
    tree = with_link(tmp_path, mode, "see-" + TERM, "../../" + MAIL)
    name, target = link + "\towner-identity\tname", link + "\temail\tcontent"
    own = "_tools/scan_allow.tsv\towner-identity"      # the list holds the term itself
    assert tree.scan(own, name, target) == []
    assert tree.report() == CLEAN
    tree.scan(own, name, code=1)
    assert tree.report() == "PERSONAL\temail\tcontent\t%s:1\n" % link
    tree.scan(own, target, code=1)
    assert tree.report() == "PERSONAL\towner-identity\tname\t%s:0\n" % link


@BOTH
def test_the_notes_for_a_link_to_a_directory_are_right(tmp_path: Path, mode: str) -> None:
    """REPAIRED: the link was looked at, so its rows are stale, and "does not read that path" is only
    said of what lies behind it. The last row names a neighbour."""
    tree = with_link(tmp_path, mode, "link", ".")
    gone = NO_PATH if mode == "index" else ABSENT
    assert tree.scan("docs/link\temail", "docs/link\towner-identity\tname", "docs/link/a.md\temail",
                     "docs/link-a.md\temail") == [
        "line 1: 'docs/link' 'email' content: " + NO_MATCH,
        "line 2: 'docs/link' 'owner-identity' name: " + NO_IDENTITY,
        "line 3: 'docs/link/a.md' 'email' content: " + (NO_PATH if mode == "index" else SKIPPED),
        "line 4: 'docs/link-a.md' 'email' content: " + gone]


def linked_tools(tmp_path: Path, mode: str, target: str) -> Tree:
    """A tree with one private term, whose `_tools` is a link to a directory that gets the allow list."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask " + TERM + "\n")
    (tree.root / "_tools").symlink_to(target)
    (tree.root / target).mkdir()
    tree.expected = "PERSONAL\towner-identity\tcontent\tdocs/a.md:1\n"
    return tree


@BOTH
@pytest.mark.parametrize("target", ["../elsewhere", "docs/tools"])
def test_a_list_behind_a_link_exempts_nothing(tmp_path: Path, mode: str, target: str) -> None:
    """REPAIRED, for the plain directory: `_tools` is a link, so the index has no list, and an export
    took the list it leads to. Outside the tree and inside it. Nor is a row of that list named."""
    tree = linked_tools(tmp_path, mode, target)
    assert tree.scan("docs/a.md\towner-identity", "docs/gone.md\temail", code=1) == []
    assert tree.report() == tree.expected


@pytest.mark.parametrize("target", ["../../elsewhere.tsv", "../docs/list.tsv"])
@pytest.mark.parametrize("mode, code", [("index", 2), ("export", 1)])
def test_a_list_that_is_a_link_exempts_nothing(tmp_path: Path, mode: str, code: int, target: str) -> None:
    """REPAIRED, for the plain directory: the list itself is a link, out of the tree or inside it. An
    index holds the text of the link, which is no row, and refuses. Neither exempts."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask " + TERM + "\n")
    (tree.root / "_tools").mkdir()
    (tree.root / "_tools" / "scan_allow.tsv").symlink_to(target)
    tree.scan("docs/a.md\towner-identity", code=code)
    if mode == "export":
        assert tree.report() == "PERSONAL\towner-identity\tcontent\tdocs/a.md:1\n"


@BOTH
def test_the_same_list_in_the_tree_itself_exempts(tmp_path: Path, mode: str) -> None:
    """CONTROL: the same row in a real `_tools`."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", "ask " + TERM + "\n")
    assert tree.scan("docs/a.md\towner-identity") == []
    assert tree.report() == CLEAN


@pytest.mark.parametrize("allow, reason", [
    ("docs/a.md\n", "allowlist-malformed-row"), (b"\xff\n", "allowlist-not-utf8")], ids=["malformed", "not UTF-8"])
def test_a_list_behind_a_link_that_was_refused_still_is(tmp_path: Path, allow, reason: str) -> None:
    """CONTROL: status 2 does not become 0 or 1. An index does not look behind the link, so it differs."""
    tree = linked_tools(tmp_path, "export", "../elsewhere")
    tree.scan_raw(allow, code=2)
    assert "REFUSED %s '_tools/scan_allow.tsv'" % reason in tree.stderr


def test_links_to_files_and_to_nothing_keep_their_answers(tmp_path: Path) -> None:
    """CONTROL: a link to a file gives the bytes of the file, a dangling link refuses the scan."""
    (tmp_path / "private.md").write_text("ask " + TERM + "\n", encoding="utf8")
    tree = with_link(tmp_path, "export", "link", "../../private.md")
    tree.scan(code=1)
    assert tree.report() == "PERSONAL\towner-identity\tcontent\tdocs/link:1\n"
    (tree.root / "docs" / "link").unlink()
    (tree.root / "docs" / "link").symlink_to("nowhere")
    tree.scan(code=2)
    assert "REFUSED unreadable-input 'docs/link'" in tree.stderr


def test_a_link_that_is_replaced_before_it_is_read_refuses(tmp_path: Path) -> None:
    """REPAIRED: listed as a link, and a directory when its text is asked for. Its text was not read,
    and that is no clean scan."""
    tree = with_link(tmp_path, "export", "link", ".")
    spec = importlib.util.spec_from_file_location("scan_gate_link_swap", tree.tool / "scan_gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    listed = module._publishable_files

    def then_swapped(*args):
        entries = listed(*args)
        os.unlink(tree.root / "docs" / "link")
        os.mkdir(tree.root / "docs" / "link")
        return entries

    module._publishable_files = then_swapped
    with pytest.raises(module.ScanRefused, match="unreadable-input 'docs/link'"):
        module.scan(str(tree.root))
