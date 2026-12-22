"""A finished publication scan names every allow row that exempted nothing.

WHAT WAS WRONG. A row of ``_tools/scan_allow.tsv`` whose text was gone stayed for ever without a
word, and would later excuse a match nobody had looked at.

WHAT IS PINNED. Which rows are STALE, which are not known, and that a live row is in neither list.
The judgement is made on the match before an exemption is applied. "Not known" is every row the
scan cannot answer for, above all a file missing from a plain directory: the pre-push hook scans a
directory for each commit and for each commit message. Neither the exit status nor the report
changes, and no term and no matched text is printed, also when it stands in the row itself.

Assertion prefixes follow the sibling files: CONTROL passes on the old scanner too, REPAIRED fails
on it. Terms and matches are made up, and assembled at run time because the repository's own scan
reads this file.
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCANNER = Path(__file__).resolve().parents[2] / "_tools" / "scan_gate.py"
TERM = "synthetic" + "fixture" + "person"
MAIL = "fixture.person" + "@" + "gm" + "ail.com"
PHRASE = "synthetic" + "-" + "phrase"
AWS = "AK" + "IA" + "QWERTY2345QWERTY"
CLEAN = "scan_gate: CLEAN\n"

NO_MATCH = "STALE: this scan found no such match there"
NO_IDENTITY = "STALE with this terms list: this scan found no such match there"
NO_PATH = "STALE: the index has no such path"
NO_PATTERN = "STALE: no pattern of that exact name can be exempted"
UNREAD = "not known: the content of that path was not read"
SKIPPED = "not known: this scanner does not read that path"
NO_TERMS = "not known: the terms list has no term"
ABSENT = "not known: the scanned directory has no such path"
REFUSED = "scan_gate: REFUSED allowlist-not-utf8 '_tools/scan_allow.tsv'\n"


class Tree:
    """One tree with an allow list, scanned as a checkout ("index") or as a plain directory."""

    def __init__(self, tmp_path: Path, mode: str, terms: str = TERM + "\n"):
        self.tool, self.root, self.mode = tmp_path / "tool", tmp_path / "tree", mode
        self.tool.mkdir()
        self.root.mkdir()
        shutil.copy(SCANNER, self.tool)
        (self.tool / "identity_terms.txt").write_text(terms, encoding="utf8")
        (self.tool / "owner_banned.hashes").write_text(
            "%s %d\n" % (hashlib.sha256(PHRASE.encode()).hexdigest(), len(PHRASE)), encoding="utf8")
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "LC_ALL": "C",
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        if mode == "index":
            self.git("init", "-q")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.root), *args], env=self.env, check=True)

    def write(self, rel: str, text) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf8"))

    def scan(self, *rows: str, code: int = 0) -> list:
        """The lines about allow rows, without their common start. Row 1 stands on line 1."""
        return self.scan_raw("".join(row + "\n" for row in rows), code)

    def scan_raw(self, allow, code: int) -> list:
        """The same for an allow list given as it stands in the file."""
        self.write("_tools/scan_allow.tsv", allow)
        if self.mode == "index":
            self.git("add", "-A")
        proc = subprocess.run([sys.executable, str(self.tool / "scan_gate.py"), str(self.root)],
                              env=self.env, capture_output=True, text=True, timeout=60)
        self.stdout, self.stderr = proc.stdout, proc.stderr
        assert proc.returncode == code, "CONTROL: the exit status (%s)" % (proc.stdout + proc.stderr)
        start = "scan_gate: _tools/scan_allow.tsv "
        return [ln[len(start):] for ln in proc.stdout.splitlines() if ln.startswith(start)]

    def report(self) -> str:
        return (self.root / "_reports" / "scan_report.txt").read_text(encoding="utf8")


@pytest.fixture
def index(tmp_path):
    return Tree(tmp_path, "index")


@pytest.fixture
def export(tmp_path):
    return Tree(tmp_path, "export")


@pytest.mark.parametrize("mode", ["index", "export"])
def test_a_row_whose_match_is_gone_is_named_and_a_live_row_is_not(tmp_path: Path, mode: str) -> None:
    """REPAIRED: path, pattern, surface and line of the stale row. The live row beside it, which
    differs in nothing but its file, is the control."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/live.md", "ask " + TERM + "\n")
    tree.write("docs/gone.md", "ask nobody\n")
    assert tree.scan("# a comment", "docs/live.md\towner-identity", "docs/gone.md\towner-identity") == [
        "line 3: 'docs/gone.md' 'owner-identity' content: " + NO_IDENTITY]


def test_two_rows_for_one_match_are_both_live_and_later_both_stale(index: Tree) -> None:
    """REPAIRED: judged before the exemption is applied, else the second row would look unused."""
    rows = ["docs/a.md\towner-identity", "docs/a.md\towner-identity\tcontent"]
    index.write("docs/a.md", "ask " + TERM + "\n")
    assert index.scan(*rows) == [], "CONTROL: both rows are live"
    index.write("docs/a.md", "ask nobody\n")
    assert index.scan(*rows) == ["line %d: 'docs/a.md' 'owner-identity' content: %s" % (n, NO_IDENTITY)
                                 for n in (1, 2)]


def test_a_match_on_one_surface_or_pattern_does_not_keep_another_row(index: Tree) -> None:
    """REPAIRED: a row is one path, one pattern and one surface, here as in the exemption itself."""
    index.write("docs/a.md", "ask " + TERM + "\n")
    assert index.scan("docs/a.md\towner-identity", "docs/a.md\towner-identity\tname",
                      "docs/a.md\temail") == [
        "line 2: 'docs/a.md' 'owner-identity' name: " + NO_IDENTITY,
        "line 3: 'docs/a.md' 'email' content: " + NO_MATCH]


def test_a_live_name_row_is_not_reported(index: Tree) -> None:
    """CONTROL: the name arm keeps its own rows alive, for a file with nothing in it."""
    index.write("docs/%s.md" % TERM, "nothing\n")
    assert index.scan("docs/%s.md\towner-identity\tname" % TERM,
                      "_tools/scan_allow.tsv\towner-identity") == []


@pytest.mark.parametrize("name", ["aws-key", "owner-phrase", "owner-identity ", "email-address"])
def test_a_row_for_a_pattern_that_cannot_be_exempted_is_stale(index: Tree, name: str) -> None:
    """REPAIRED: such a row exempts nothing whatever the file holds, here a key and a phrase, which
    stay hits. The misspelt name is not shown."""
    index.write("docs/a.md", AWS + "\n" + PHRASE + "\n")
    shown = "(not the name of a pattern)" if name == "email-address" else repr(name)
    assert index.scan("docs/a.md\t" + name, code=1) == [
        "line 1: 'docs/a.md' %s content: %s" % (shown, NO_PATTERN)]
    assert index.report() == ("SECRET\taws-key\tcontent\tdocs/a.md:1\n"
                              "BANNED\towner-phrase\tcontent\tdocs/a.md:2\n")


def test_a_path_missing_from_the_index_is_stale(index: Tree) -> None:
    """REPAIRED: an index lists every file, so a file missing there is gone. One that is only in the
    working tree is not in the tree that is judged."""
    rows = ["docs/gone.md\temail", "docs/untracked.md\temail\tname"]
    index.write(".gitignore", "untracked.md\n")
    index.write("docs/untracked.md", MAIL + "\n")
    assert index.scan(*rows) == ["line 1: 'docs/gone.md' 'email' content: " + NO_PATH,
                                 "line 2: 'docs/untracked.md' 'email' name: " + NO_PATH]


def test_a_path_missing_from_a_plain_directory_is_not_known(export: Tree) -> None:
    """REPAIRED: a directory may be a part of a tree, so a missing file says nothing about its row."""
    assert export.scan("docs/gone.md\temail", "docs/gone.md\temail\tname") == [
        "line 1: 'docs/gone.md' 'email' content: " + ABSENT,
        "line 2: 'docs/gone.md' 'email' name: " + ABSENT]


def test_a_message_directory_says_nothing_about_any_row(tmp_path: Path) -> None:
    """CONTROL: what the hook does with a commit message. The scanner's own list has a row, and the
    list of the scanned directory is the only one that counts."""
    tree = Tree(tmp_path, "export")
    (tree.tool / "scan_allow.tsv").write_text("docs/gone.md\temail\n", encoding="utf8")
    tree.write("commit-message.txt", "a subject\n")
    proc = subprocess.run([sys.executable, str(tree.tool / "scan_gate.py"), str(tree.root)],
                          env=tree.env, capture_output=True, text=True, timeout=60)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, CLEAN, "")


def test_content_that_was_not_read_is_not_known(export: Tree) -> None:
    """REPAIRED: a pipe is skipped unread. Its name was judged, so the row for the name is stale."""
    (export.root / "docs").mkdir()
    os.mkfifo(export.root / "docs" / "pipe")
    assert export.scan("docs/pipe\temail", "docs/pipe\temail\tname") == [
        "line 1: 'docs/pipe' 'email' content: " + UNREAD,
        "line 2: 'docs/pipe' 'email' name: " + NO_MATCH]


def test_a_tracked_path_the_scanner_skips_is_not_known(index: Tree) -> None:
    """REPAIRED: the index has the path, the scanner does not look at it. A submodule covers what is
    below it, and only that: the last row names a neighbour."""
    index.write("node_modules/x.js", MAIL + "\n")
    index.git("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",sub")
    (index.root / "sub").mkdir()                    # so that `add -A` keeps the entry
    rows = ["node_modules/x.js\temail", "sub\temail\tname", "sub/a.md\temail", "sub-a.md\temail"]
    assert index.scan(*rows) == [
        "line 1: 'node_modules/x.js' 'email' content: " + SKIPPED,
        "line 2: 'sub' 'email' name: " + SKIPPED,
        "line 3: 'sub/a.md' 'email' content: " + SKIPPED,
        "line 4: 'sub-a.md' 'email' content: " + NO_PATH]


def test_a_directory_the_walk_does_not_enter_is_not_called_absent(export: Tree) -> None:
    """REPAIRED: the directory is there and the scanner does not look into it. The last row names a
    neighbour, which is not there."""
    export.write("node_modules/x.js", MAIL + "\n")
    export.write("docs/.venv/y.py", MAIL + "\n")
    export.write("docs/a.md", "ask nobody\n")
    (export.root / "link").symlink_to("docs")
    rows = ["node_modules/x.js\temail", "docs/.venv/y.py\temail", "link/a.md\temail",
            "node_modules-x.js\temail"]
    assert export.scan(*rows) == [
        "line 1: 'node_modules/x.js' 'email' content: " + SKIPPED,
        "line 2: 'docs/.venv/y.py' 'email' content: " + SKIPPED,
        "line 3: 'link/a.md' 'email' content: " + SKIPPED,
        "line 4: 'node_modules-x.js' 'email' content: " + ABSENT]


@pytest.mark.parametrize("raw, code, line", [
    pytest.param("# left\x0b# right\nREADME.md\temail\n", 0, 2, id="vertical tab in a comment"),
    pytest.param("# x\x0bdocs/a.md\temail\n", 1, None, id="a row behind a vertical tab in a comment"),
    pytest.param("# a\u2028b\nREADME.md\temail\n", 0, 2, id="U+2028 in a comment"),
])
def test_an_index_and_an_export_read_the_same_rows(tmp_path: Path, raw: str, code: int, line) -> None:
    """REPAIRED: a checkout broke lines at characters that end no line in an export. It counted one
    line too many, took an exemption out of a comment, and refused a list the export accepted."""
    _same_in_both(tmp_path, raw, code, line)


@pytest.mark.parametrize("raw, code, line", [
    pytest.param("# rows\r\nREADME.md\temail\r\ndocs/a.md\temail\r\n", 0, 2, id="CRLF"),
    pytest.param("# rows\rREADME.md\temail\rdocs/a.md\temail\r", 0, 2, id="CR"),
    pytest.param("# rows\nREADME.md\temail\ndocs/a.md\temail", 0, 2, id="LF, none at the end"),
])
def test_the_usual_line_ends_are_read_alike(tmp_path: Path, raw: str, code: int, line) -> None:
    """CONTROL for how they are split; the stale row and its number are as old as the row lines."""
    _same_in_both(tmp_path, raw, code, line)


def _same_in_both(tmp_path: Path, raw: str, code: int, line) -> None:
    """Scan one tree as a checkout and as a directory. docs/a.md holds an address when a row for it
    is meant to count (or, with code 1, not to count); README.md holds none, so its row is stale."""
    want = [] if line is None else ["line %d: 'README.md' 'email' content: %s" % (line, NO_MATCH)]
    seen = {}
    for mode in ("index", "export"):
        (tmp_path / mode).mkdir()
        tree = Tree(tmp_path / mode, mode)
        tree.write("README.md", "ask nobody\n")
        tree.write("docs/a.md", MAIL + "\n" if "docs/a.md" in raw else "ask nobody\n")
        seen[mode] = (tree.scan_raw(raw.encode("utf8"), code), tree.report())
    assert seen["index"] == seen["export"] and seen["index"][0] == want
    found = "PERSONAL\temail\tcontent\tdocs/a.md:1\n"
    assert seen["index"][1] == (found if code else CLEAN)


@pytest.mark.parametrize("mode", ["index", "export"])
@pytest.mark.parametrize("raw", [
    pytest.param(b"# \xff\ndocs/a.md\temail\n", id="in a comment"),
    pytest.param(b"docs/\xff.md\temail\n", id="in a path"),
    pytest.param(b"no tab here\n" + b"# filler\n" * 2000 + b"\xff", id="far behind a malformed row"),
])
def test_a_list_that_is_not_utf8_refuses_alike_in_an_index_and_an_export(
        tmp_path: Path, raw: bytes, mode: str) -> None:
    """REPAIRED: an index took the bytes and finished, an export refused with "input-error None", or,
    when a malformed row stood well before the byte, with the words for that row."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/a.md", MAIL + "\n")
    tree.scan_raw(raw, code=2)
    assert (tree.stdout, tree.stderr) == ("", REFUSED)


@pytest.mark.parametrize("mode", ["index", "export"])
def test_a_valid_list_with_other_letters_than_ascii_is_read(tmp_path: Path, mode: str) -> None:
    """CONTROL: the bytes that are refused are the ones that are not UTF-8, not every byte above 127."""
    tree = Tree(tmp_path, mode)
    tree.write("docs/\u00ff.md", MAIL + "\n")
    assert tree.scan_raw("# \u2028\ndocs/\u00ff.md\temail\n", code=0) == []
    assert tree.report() == CLEAN


def test_an_empty_terms_list_leaves_identity_rows_not_known(tmp_path: Path) -> None:
    """REPAIRED: with no term the identity pattern looked for nothing. The other patterns did look."""
    tree = Tree(tmp_path, "index", terms="# no term\n")
    tree.write("docs/a.md", "ask " + TERM + "\n")
    assert tree.scan("docs/a.md\towner-identity", "docs/a.md\temail") == [
        "line 1: 'docs/a.md' 'owner-identity' content: " + NO_TERMS,
        "line 2: 'docs/a.md' 'email' content: " + NO_MATCH]


@pytest.mark.parametrize("planted", [TERM, TERM.upper(), MAIL, PHRASE, AWS],
                         ids=["term", "term in capitals", "address", "phrase", "key"])
def test_a_row_that_holds_a_term_or_a_match_does_not_print_it(export: Tree, planted: str) -> None:
    """REPAIRED: a path that a pattern matches is withheld, and a pattern cell that names no pattern.
    The list itself is scanned too; the hits it causes stand at its own path, without the text."""
    export.write("docs/a.md", "ask nobody\n")
    lines = export.scan("docs/%s.md\temail\tname" % planted, "docs/a.md\t" + planted, code=1)
    assert lines == ["line 1: (path withheld) 'email' name: " + ABSENT,
                     "line 2: 'docs/a.md' (not the name of a pattern) content: " + NO_PATTERN]
    assert planted.lower() not in (export.stdout + export.stderr + export.report()).lower()


def test_a_path_that_is_not_plain_text_is_printed_escaped(index: Tree) -> None:
    """REPAIRED: a control character does not reach the terminal, and a character that the output
    cannot encode does not turn a finished scan into a refusal."""
    index.write("_tools/scan_allow.tsv", "docs/\x1b[2J.md\temail\ndocs/a-long-name-\xff.md\temail\n")
    index.git("add", "-A")
    proc = subprocess.run([sys.executable, str(index.tool / "scan_gate.py"), str(index.root)],
                          env=dict(index.env, PYTHONIOENCODING="ascii:strict"), capture_output=True, timeout=60)
    start = b"scan_gate: _tools/scan_allow.tsv line "
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"".join([
        start + b"1: 'docs/\\x1b[2J.md' 'email' content: " + NO_PATH.encode() + b"\n",
        start + b"2: 'docs/a-long-name-\\xff.md' 'email' content: " + NO_PATH.encode() + b"\n",
        CLEAN.encode()]), b"")


def test_a_stale_row_changes_neither_the_status_nor_the_report(index: Tree) -> None:
    """REPAIRED for the line, CONTROL for the rest. The hook reads the status for every commit of a
    push, and a row in an older commit cannot be edited away."""
    row, line = "docs/gone.md\temail", "line 1: 'docs/gone.md' 'email' content: " + NO_PATH
    index.write("docs/a.md", "ask nobody\n")
    assert index.scan(row, code=0) == [line]
    assert index.stdout.endswith(CLEAN) and index.report() == CLEAN
    index.write("docs/a.md", "ask " + TERM + "\n")
    found = "PERSONAL\towner-identity\tcontent\tdocs/a.md:1\n"
    assert index.scan(row, code=1) == [line]
    assert found in index.stdout and index.report() == found


def test_a_refused_scan_judges_no_row(export: Tree) -> None:
    """CONTROL: a scan that did not finish cannot say what the rest of the tree would have matched."""
    export.write("docs/a.md", "ask nobody\n")
    (export.root / "docs" / "dangling").symlink_to("nowhere")
    assert export.scan("docs/a.md\temail", "docs/dangling\temail", code=2) == []
    assert "REFUSED unreadable-input" in export.stderr and "scan_allow" not in export.stderr
