"""An exemption that hid a match is said out loud, by the scanner and by the push hook.

WHAT WAS WRONG. A row of ``_tools/scan_allow.tsv`` that excused a match was the one row a scan did not
mention: it printed CLEAN. Only the rows that did nothing were named. The push hook threw all of the
scanner's output away.

WHAT IS PINNED. The scanner's line for such a row: its number, path, pattern and surface, and how many
lines it hid. The hook passes on these lines, once for each different row, and no other word of the
scanner, whatever a pushed file is called. Neither the exit status, the report nor the last line changes.

Assertion prefixes follow the sibling files: CONTROL passes on the old code too, REPAIRED fails on it.
Terms and matches are made up, and assembled at run time because the repository's own scan reads this file.
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TERM = "synthetic" + "fixture" + "person"
MAIL = "fixture.person" + "@" + "gm" + "ail.com"
ADDRESS = "10." + "1.2.3"
PHRASE = "synthetic" + "-" + "phrase"
AWS = "AK" + "IA" + "QWERTY2345QWERTY"
APPROVED = "fixture@example.invalid"
CLEAN = "scan_gate: CLEAN\n"
LIST = "_tools/scan_allow.tsv"
USED = "scan_gate: exempted by _tools/scan_allow.tsv line "
STALE = "scan_gate: _tools/scan_allow.tsv line "
BLOCKED = "PRE-PUSH BLOCKED: scanner rejected commit %s's archived tree (content violation or scanner error)."


class Tree:
    """A directory with the scanner's three private or policy files, and its git."""

    def __init__(self, tmp_path: Path, tool: Path, root: Path):
        self.tool, self.root = tool, root
        tool.mkdir(parents=True)
        root.mkdir(exist_ok=True)
        shutil.copy(REPO / "_tools" / "scan_gate.py", tool)
        (tool / "identity_terms.txt").write_text(TERM + "\n", encoding="utf8")
        (tool / "owner_banned.hashes").write_text(
            "%s %d\n" % (hashlib.sha256(PHRASE.encode()).hexdigest(), len(PHRASE)), encoding="utf8")
        (tmp_path / "scratch").mkdir()
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "LC_ALL": "C",
                    "TMPDIR": str(tmp_path / "scratch"), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                    "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": APPROVED,
                    "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": APPROVED}

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, rel: str, text) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf8"))

    def rows(self, *rows: str) -> None:
        self.write(LIST, "".join(row + "\n" for row in rows))


# ---- the scanner ---------------------------------------------------------------------------------
class Scanned(Tree):
    def __init__(self, tmp_path: Path, mode: str):
        super().__init__(tmp_path, tmp_path / "tool", tmp_path / "tree")
        self.mode = mode
        if mode == "index":
            self.git("init", "-q")

    def scan(self, code: int = 0) -> str:
        """Standard output. The report is compared with what the output says about findings."""
        if self.mode == "index":
            self.git("add", "-A")
        proc = subprocess.run([sys.executable, str(self.tool / "scan_gate.py"), str(self.root)],
                              env=self.env, capture_output=True, encoding="utf8", timeout=60)
        self.stderr = proc.stderr
        assert proc.returncode == code, "CONTROL: the exit status (%s)" % (proc.stdout + proc.stderr)
        if code != 2:
            findings = [ln for ln in proc.stdout.splitlines(True) if not ln.startswith("scan_gate: ")]
            assert self.report() == ("".join(findings) or CLEAN), "CONTROL: the report"
        return proc.stdout

    def report(self) -> str:
        return (self.root / "_reports" / "scan_report.txt").read_text(encoding="utf8")


@pytest.fixture(params=["index", "export"])
def tree(tmp_path, request):
    return Scanned(tmp_path, request.param)


def test_a_row_that_hid_one_match_is_named(tree: Scanned) -> None:
    """REPAIRED: the number of the row in the list, comments counted. The last line is CLEAN as before."""
    tree.write("docs/a.md", "write to %s\n" % MAIL)
    tree.rows("# a comment", "", "docs/a.md\temail")
    assert tree.scan() == USED + "3: 'docs/a.md' 'email' content: hid 1 matching line\n" + CLEAN
    assert tree.stderr == ""


def test_lines_are_counted_and_not_matches(tree: Scanned) -> None:
    """REPAIRED: three lines with four addresses are the three findings that stand there without the row."""
    tree.write("docs/a.md", "{0}\nnobody\n{0} {0}\n{0}\n".format(MAIL))
    tree.rows("# no row")
    assert tree.scan(code=1).count("PERSONAL\temail\tcontent\tdocs/a.md:") == 3, "CONTROL"
    tree.rows("docs/a.md\temail\tcontent")
    assert tree.scan() == USED + "1: 'docs/a.md' 'email' content: hid 3 matching lines\n" + CLEAN


def test_wide_text_is_counted_once(tree: Scanned) -> None:
    """REPAIRED: the scanner reads such a file in several decodings. A line is one line in all of them: the
    first line of the third file holds an address as UTF-8 and another one as UTF-16."""
    tree.write("docs/a.txt", (MAIL + "\n" + MAIL + "\n").encode("utf-16-le"))
    tree.write("docs/b.txt", "﻿{0}\n{0}\n".format(MAIL).encode("utf-16-be"))
    tree.write("docs/c.txt", (MAIL + "   \n").encode() + ("other." + MAIL).encode("utf-16-le"))
    tree.rows("docs/a.txt\temail", "docs/b.txt\temail", "docs/c.txt\temail")
    assert tree.scan() == (USED + "1: 'docs/a.txt' 'email' content: hid 2 matching lines\n"
                           + USED + "2: 'docs/b.txt' 'email' content: hid 2 matching lines\n"
                           + USED + "3: 'docs/c.txt' 'email' content: hid 1 matching line\n" + CLEAN)


def test_two_rows_for_one_path_are_two_lines(tree: Scanned) -> None:
    """REPAIRED: two patterns, and one match with two rows, either of which excuses it alone."""
    tree.write("docs/a.md", "%s\n%s\n%s\n" % (MAIL, ADDRESS, ADDRESS))
    tree.rows("docs/a.md\temail", "docs/a.md\trfc1918-ip", "docs/a.md\temail\tcontent")
    assert tree.scan() == (USED + "1: 'docs/a.md' 'email' content: hid 1 matching line\n"
                           + USED + "2: 'docs/a.md' 'rfc1918-ip' content: hid 2 matching lines\n"
                           + USED + "3: 'docs/a.md' 'email' content: hid 1 matching line\n" + CLEAN)


def test_a_row_for_a_name_does_not_print_the_name(tree: Scanned) -> None:
    """REPAIRED: the name is what the row excuses, so it is withheld, as in the lines about stale rows. In
    the list it is a finding of its own, excused by a row that has nothing to hide."""
    tree.write("docs/%s.md" % TERM, "nothing\n")
    tree.rows("docs/%s.md\towner-identity\tname" % TERM, LIST + "\towner-identity")
    out = tree.scan()
    assert out == (USED + "1: (path withheld) 'owner-identity' name: hid 1 matching path\n"
                   + USED + "2: '_tools/scan_allow.tsv' 'owner-identity' content: hid 1 matching line\n" + CLEAN)
    assert TERM not in out + tree.stderr + tree.report()


@pytest.mark.parametrize("planted", [TERM.upper(), MAIL, PHRASE, AWS], ids=["term", "address", "phrase", "key"])
def test_a_private_path_of_a_content_row_is_withheld(tree: Scanned, planted: str) -> None:
    """REPAIRED: whatever pattern matches the path. The path is a finding too, which this row does not excuse."""
    tree.write("docs/%s.md" % planted, ADDRESS + "\n")
    tree.rows("docs/%s.md\trfc1918-ip" % planted)
    lines = [ln for ln in tree.scan(code=1).splitlines() if ln.startswith("scan_gate: ")]
    assert lines[0] == USED + "1: (path withheld) 'rfc1918-ip' content: hid 1 matching line"
    assert lines[1].endswith("batch NOT publishable") and len(lines) == 2


def test_a_row_that_hides_nothing_has_only_its_old_line(tree: Scanned) -> None:
    """CONTROL for the first scan, byte for byte. REPAIRED for the second: both kinds, in the order of the list."""
    tree.write("docs/a.md", "ask nobody\n")
    tree.rows("docs/a.md\temail")
    stale = STALE + "%d: 'docs/a.md' 'email' content: STALE: this scan found no such match there\n"
    assert tree.scan() == stale % 1 + CLEAN
    tree.write("docs/b.md", ADDRESS + "\n")
    tree.rows("docs/b.md\trfc1918-ip", "docs/a.md\temail")
    assert tree.scan() == (USED + "1: 'docs/b.md' 'rfc1918-ip' content: hid 1 matching line\n" + stale % 2 + CLEAN)


def test_an_exemption_beside_a_finding(tree: Scanned) -> None:
    """REPAIRED for the line. CONTROL: status 1, the finding, the last line, and a report without the row. A
    secret in the exempted file is a finding, which no row can excuse."""
    tree.write("docs/a.md", "%s\n%s\n" % (MAIL, AWS))
    tree.write("docs/b.md", MAIL + "\n")
    tree.rows("docs/a.md\temail")
    first, *findings, last = tree.scan(code=1).splitlines()
    assert [first, *sorted(findings), last] == [            # an export is walked in no fixed order
        USED + "1: 'docs/a.md' 'email' content: hid 1 matching line",
        "PERSONAL\temail\tcontent\tdocs/b.md:1", "SECRET\taws-key\tcontent\tdocs/a.md:2",
        "scan_gate: 2 hit(s) — see _reports/scan_report.txt — batch NOT publishable"]


def test_a_refused_scan_names_no_row(tree: Scanned) -> None:
    """CONTROL: the exempted file is read before the one that is refused, and the count could be short."""
    tree.write("docs/a.md", MAIL + "\n")
    tree.write("docs/b.md", b"\xff\xfe\x00")
    tree.rows("docs/a.md\temail")
    assert tree.scan(code=2) == ""
    assert "REFUSED invalid-wide-encoding" in tree.stderr and "exempted" not in tree.stderr


def test_a_path_cannot_leave_its_place_in_the_line(tree: Scanned) -> None:
    """REPAIRED: the row is untrusted text. A character that does not print, or a command of a CI log, is
    shown escaped, and a path with the text of such a line stays between its quotes."""
    forged = USED.replace("/", " ") + "9: 'x' 'email' content: hid 9 matching lines"
    paths = ["docs/\x1b[2J  .md", "docs/##[error]x.md", "docs/" + forged]
    for path in paths:
        tree.write(path, MAIL + "\n")
    tree.rows(*(path + "\temail" for path in paths))
    end = " 'email' content: hid 1 matching line\n"
    assert tree.scan() == (USED + "1: 'docs/\\x1b[2J \\u2028.md'" + end
                           + USED + "2: 'docs/##\\x5berror]x.md'" + end
                           + USED + '3: "docs/' + forged + '"' + end + CLEAN)


# ---- the push hook -------------------------------------------------------------------------------
class Pushed(Tree):
    """A repository with the scanner and the hook in it. Its list of exemptions is tracked, as in this one."""

    def __init__(self, tmp_path: Path):
        super().__init__(tmp_path, tmp_path / "clone" / "_tools", tmp_path / "clone")
        self.remote = tmp_path / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], env=self.env, check=True)
        (self.tool / "approved_identities.txt").write_text(APPROVED + "\n", encoding="utf8")
        self.write(".gitignore", "_tools/identity_terms.txt\n_tools/approved_identities.txt\n")
        self.git("init", "-q", "-b", "main")
        self.base = self.commit("base")

    def commit(self, message: str = "an ordinary message") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)
        return self.git("rev-parse", "HEAD")

    def hook(self, code: int = 0, limit: str = "unlimited", **env: str) -> list:
        """All that the hook prints for a push of everything after the base. LIMIT: the size of a file it may write."""
        proc = subprocess.run(
            ["bash", "-c", 'ulimit -f "$0" && exec bash "$@"', limit, str(REPO / "guard/hooks/pre-push"), "origin", str(self.remote)], cwd=self.root,
            input="refs/heads/main %s refs/heads/main %s\n" % (self.git("rev-parse", "HEAD"), self.base),
            env=dict(self.env, **env), capture_output=True, encoding="utf8", timeout=120)
        assert proc.returncode == code, "CONTROL: the exit status (%s)" % (proc.stdout + proc.stderr)
        assert proc.stderr == "" and os.listdir(self.env["TMPDIR"]) == []
        return proc.stdout.splitlines()


def used(line: int, commit: str, what: str, commits: int) -> str:
    return "pre-push gate: exempted by _tools/scan_allow.tsv line %d of commit %s: %s; row used in %d scanned commit(s)" % (
        line, commit, what, commits)


def verdict(commits: int) -> str:
    return ("pre-push gate: CLEAN — scanned %d distinct selected commit tree(s) and their full message(s); author/"
            "committer and Co-authored-by/Signed-off-by trailer emails approved; deleted refs=0; identical-tip "
            "no-ops=0." % commits)


@pytest.fixture
def clone(tmp_path):
    return Pushed(tmp_path)


ONE = "'docs/a.md' 'email' content: hid 1 matching line"


def test_a_push_of_one_commit_shows_the_row_of_that_commit(clone: Pushed) -> None:
    """REPAIRED: the list is the pushed commit's. In the work tree the row stands on another line, and a
    row that is only there excuses nothing (CONTROL)."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.write("docs/b.md", "ask nobody\n")
    clone.rows("# a comment", "docs/a.md\temail", "docs/b.md\temail")
    head = clone.commit()
    clone.rows("# a", "# b", "# c", "docs/a.md\temail")
    assert clone.hook() == [used(2, head, ONE, 1), verdict(1)]
    clone.git("checkout", "-q", LIST)
    clone.write("docs/c.md", MAIL + "\n")
    dirty = clone.commit()
    clone.rows("docs/a.md\temail", "docs/c.md\temail")
    assert clone.hook(code=1) == [BLOCKED % dirty, used(2, dirty, ONE, 2)]


def test_one_row_in_three_commits_is_one_line(clone: Pushed) -> None:
    """REPAIRED: although the row moves down the list, is written in another way, and hides more each time. Its
    number and its count are those of the commit that is named, the first one scanned."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail")
    clone.commit()
    clone.write("docs/a.md", (MAIL + "\n") * 2)
    clone.write(LIST, "# a comment\r\ndocs/a.md\temail\tcontent\r\n")
    clone.commit()
    clone.write("docs/a.md", (MAIL + "\n") * 3)
    clone.write(LIST, "# one\x0b# still one\r# two\rdocs/a.md\temail\t content \r")
    head = clone.commit()
    clone.git("commit", "-q", "--allow-empty", "-m", "fourth, the same tree")
    head = clone.git("rev-parse", "HEAD")
    assert clone.hook() == [used(3, head, "'docs/a.md' 'email' content: hid 3 matching lines", 4), verdict(4)]


def test_different_rows_are_different_lines(clone: Pushed) -> None:
    """REPAIRED: each with its own number of commits. The first row stands twice in the list of one commit,
    which is one use of it."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail")
    clone.commit()
    clone.write("docs/b.md", ADDRESS + "\n")
    clone.rows("docs/a.md\temail", "docs/b.md\trfc1918-ip", "docs/a.md\temail")
    head = clone.commit()
    assert clone.hook() == [
        used(1, head, ONE, 2), used(2, head, "'docs/b.md' 'rfc1918-ip' content: hid 1 matching line", 1), verdict(2)]


def marked(commits: int) -> str:
    return "; in %d of them with a byte order mark at the start of the row" % commits


@pytest.mark.parametrize("lists, line, commits, note", [
    pytest.param([["docs/a.md\temail"], ["\ufeffdocs/a.md\temail"]], 1, 2, marked(1), id="REPAIRED the newer commit"),
    pytest.param([["\ufeffdocs/a.md\temail"], ["docs/a.md\temail"]], 1, 2, marked(1), id="REPAIRED the older commit"),
    pytest.param([["docs/a.md\temail"], ["# one", "\ufeff\ufeffdocs/a.md\temail\tcontent"]], 2, 2, marked(1),
                 id="REPAIRED two marks, another line, with the surface"),
    pytest.param([["docs/a.md\temail", "\ufeffdocs/a.md\temail"]], 1, 1, marked(1), id="REPAIRED both in one list"),
    pytest.param([["\ufeffdocs/a.md\temail", "docs/a.md\temail"]], 1, 1, marked(1), id="REPAIRED both, the marked one first"),
    pytest.param([["\ufeffdocs/a.md\temail"], ["\ufeffdocs/a.md\temail"]], 1, 2, marked(2),
                 id="REPAIRED marked in each, for the note"),
    pytest.param([["docs/a.md\temail"], ["docs/a.md\temail"]], 1, 2, "", id="CONTROL no mark"),
    pytest.param([["docs/a.md\temail"], ["\ufeff# a comment", "docs/a.md\temail", "\ufeffdocs/b.md\temail"]], 2, 2, "",
                 id="CONTROL a mark before a comment and before a row that hid nothing"),
])
def test_a_byte_order_mark_makes_no_second_row(clone: Pushed, lists, line: int, commits: int, note: str) -> None:
    """The scanner takes the marks off a row. The hook read the list itself and kept them, so one row was two."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.write("docs/b.md", "ask nobody\n")
    for rows in lists:
        clone.rows(*rows)
        head = clone.commit()
    assert clone.hook() == [used(line, head, ONE, commits) + note, verdict(commits)]


def test_the_mark_is_said_of_its_own_row(clone: Pushed) -> None:
    """REPAIRED for the first line. The other row differs in a mark that is not at its start: another path, another row."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.write("docs/\ufeffa.md", MAIL + "\n")
    clone.rows("\ufeffdocs/a.md\temail", "docs/\ufeffa.md\temail")
    head = clone.commit()
    other = "'docs/\\ufeffa.md' 'email' content: hid 1 matching line"
    assert clone.hook() == [used(1, head, ONE, 1) + marked(1), used(2, head, other, 1), verdict(1)]


def test_two_patterns_for_one_path_and_surface_are_two_lines(clone: Pushed) -> None:
    """REPAIRED: the pattern is a part of what makes a row."""
    clone.write("docs/a.md", "%s\n%s\n%s\n" % (MAIL, ADDRESS, ADDRESS))
    clone.rows("docs/a.md\temail", "docs/a.md\trfc1918-ip")
    head = clone.commit()
    assert clone.hook() == [
        used(1, head, ONE, 1), used(2, head, "'docs/a.md' 'rfc1918-ip' content: hid 2 matching lines", 1), verdict(1)]


def test_two_rows_with_private_paths_stay_two_rows(clone: Pushed) -> None:
    """REPAIRED: both paths are withheld, so the scanner's lines differ only in the number. The older commit
    uses the row that stands second in the newer one. The third row differs from the first in its surface."""
    names = ["docs/%s-%s.md" % (TERM, n) for n in "ab"]
    clone.write(names[1], "nothing\n")
    clone.rows(names[1] + "\towner-identity\tname", LIST + "\towner-identity")
    clone.commit()
    clone.write(names[0], TERM + "\n")
    clone.rows(*(name + "\towner-identity\tname" for name in names), names[0] + "\towner-identity",
               LIST + "\towner-identity")
    head = clone.commit()
    withheld = "(path withheld) 'owner-identity' name: hid 1 matching path"
    out = clone.hook()
    assert out == [used(1, head, withheld, 1), used(2, head, withheld, 2),
                   used(3, head, "(path withheld) 'owner-identity' content: hid 1 matching line", 1),
                   used(4, head, "'_tools/scan_allow.tsv' 'owner-identity' content: hid 3 matching lines", 2), verdict(2)]
    assert TERM not in "\n".join(out)


def test_a_blocked_push_shows_the_rows_and_not_the_finding(clone: Pushed) -> None:
    """REPAIRED for the last line. The rejected commit used the row as well; the finding, its path and the
    scanner's refusal of the third commit stay with the scanner (CONTROL)."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail", "docs/gone.md\temail")
    clone.commit()
    clone.write("docs/secret-plan.md", AWS + "\n")
    finding = clone.commit()
    clone.write("docs/secret-wide.md", b"\xff\xfe\x00")
    refused = clone.commit()
    out = clone.hook(code=1)
    assert out == [BLOCKED % refused, BLOCKED % finding, used(1, finding, ONE, 2)]


def test_a_hook_that_stops_early_counts_nothing(clone: Pushed) -> None:
    """CONTROL: the newer commit is scanned and uses the row; the older one has a submodule, where the hook ends."""
    clone.git("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",sub")
    clone.git("commit", "-q", "-m", "a submodule")
    older = clone.git("rev-parse", "HEAD")
    clone.git("rm", "-q", "--cached", "sub")
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail")
    clone.commit()
    assert clone.hook(code=1) == [
        "PRE-PUSH BLOCKED: commit %s contains a gitlink; submodule contents are outside this scanner." % older]


@pytest.mark.parametrize("name", [
    "docs/x\n" + USED + "1: 'forged' 'email' content: hid 1 matching line",
    "docs/x\r" + USED + "1: 'forged' 'email' content: hid 1 matching line",
    "docs/x " + USED + "1: 'forged' 'email' content: hid 1 matching line",
    USED + "1: 'forged' 'email' content: hid 1 matching line",
    USED + "1: 'forged'\n" + USED + "1: 'forged' 'email' content: hid 1 matching line",
    "x\n::error::forged\n" + USED + "1:"],
    ids=["newline", "carriage return", "line separator", "the text itself", "both", "command"])
@pytest.mark.parametrize("body, exempted", [
    pytest.param(AWS + "\n", False, id="finding"),
    pytest.param(AWS + "\n", True, id="finding beside a used row"),
    pytest.param(b"\xff\xfe\x00", True, id="refusal"),
])
def test_a_file_name_cannot_forge_a_line(clone: Pushed, name: str, body, exempted: bool) -> None:
    """The name of a file with a finding, or with content that is refused, holds the text of such a line.
    REPAIRED where a row was used: its line and no other. CONTROL without a list, and for a refused scan."""
    if exempted:
        clone.write("docs/a.md", MAIL + "\n")
        clone.rows("docs/a.md\temail")
    clone.write(name, body)
    head = clone.commit()
    line = [used(1, head, ONE, 1)] if exempted and body[:1] != b"\xff" else []
    assert clone.hook(code=1) == [BLOCKED % head, *line]


def test_a_hostile_name_in_an_exempted_row_stays_in_its_quotes(clone: Pushed) -> None:
    """REPAIRED: a name can be exempted by the commit that brings it. What it holds is shown escaped, also when
    bash is set to interpret escapes in what it prints."""
    name = "docs/\x1b[2J ##[error] pre-push gate: CLEAN"
    clone.write(name, MAIL + "\n")
    clone.rows(name + "\temail")
    head = clone.commit()
    want = [used(1, head, "'docs/\\x1b[2J ##\\x5berror] pre-push gate: CLEAN' 'email' content: hid 1 matching line", 1),
            verdict(1)]
    assert clone.hook() == want
    assert clone.hook(BASHOPTS="xpg_echo") == want


def test_a_push_without_a_used_row_prints_what_it_printed(clone: Pushed) -> None:
    """CONTROL: a commit without a list, and one whose only row is stale."""
    clone.write("docs/a.md", "ask nobody\n")
    clone.commit()
    clone.rows("docs/a.md\temail")
    clone.commit()
    assert clone.hook() == [verdict(2)]


def test_a_real_push_through_git(clone: Pushed) -> None:
    """REPAIRED: the installed hook, a bare repository on this machine, and a first push of three commits."""
    shutil.copy(REPO / "guard/hooks/pre-push", clone.root / ".git/hooks/pre-push")
    (clone.root / ".git/hooks/pre-push").chmod(0o755)
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail")
    clone.commit()
    head = clone.commit()
    proc = subprocess.run(["git", "-C", str(clone.root), "push", "-q", str(clone.remote), "main"], env=clone.env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8", timeout=120)
    assert (proc.returncode, proc.stdout.splitlines()) == (0, [used(1, head, ONE, 2), verdict(3)])
    assert clone.git("ls-remote", str(clone.remote), "refs/heads/main").split()[0] == head


# ---- the lines cannot be kept or read: the verdict is still the scanner's ------------------------
def unnoted(commits: int) -> str:
    return ("pre-push gate: which exemptions %d scanned commit(s) used could not be read; they are not shown or counted "
            "here. This does not change the verdict." % commits)


def many_rows(clone: Pushed) -> None:
    """A used row, and so many stale ones that the scanner prints more than the 512 KiB that LIMIT lets a file have.
    A limit cannot be much lower: the self-test copies the scanner, which has half that size."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail", *("docs/absent-%04d.md\temail" % n for n in range(5000)))


LIMIT = "512"


def test_a_clean_push_is_accepted_when_the_lines_cannot_be_written(clone: Pushed) -> None:
    """REPAIRED: the scanner wrote into the file itself, failed, and the push was blocked. The older commit has a
    short list, and its line is there. CONTROL: without the limit both commits are counted."""
    clone.write("docs/a.md", MAIL + "\n")
    clone.rows("docs/a.md\temail")
    older = clone.commit()
    many_rows(clone)
    head = clone.commit()
    assert clone.hook() == [used(1, head, ONE, 2), verdict(2)]
    assert clone.hook(limit=LIMIT) == [used(1, older, ONE, 1), unnoted(1), verdict(2)]


@pytest.mark.parametrize("body", [AWS + "\n", b"\xff\xfe\x00"], ids=["finding", "refusal"])
def test_a_rejected_push_stays_blocked_when_the_lines_cannot_be_written(clone: Pushed, body) -> None:
    """CONTROL for the status and the first line; REPAIRED for the last one. A finding is printed after the lines
    about the rows, so it is behind the place where the file ends. A refused scan prints nothing: nothing is missing."""
    many_rows(clone)
    clone.write("docs/b.md", body)
    head = clone.commit()
    assert clone.hook(code=1, limit=LIMIT) == [BLOCKED % head, *([] if body[:1] == b"\xff" else [unnoted(1)])]


LISTS = """import os, runpy, sys
if "message." in sys.argv[1]:
    with open(os.environ["SEEN"], "a") as seen:
        print(*sorted(os.listdir(os.path.dirname(sys.argv[1]))), file=seen)
runpy.run_path(__file__ + ".real", run_name="__main__")
"""


@pytest.mark.parametrize("limit", ["unlimited", LIMIT])
def test_what_the_scanner_printed_is_gone_before_the_next_scan(clone: Pushed, limit: str) -> None:
    """REPAIRED: on a disk that is nearly full it took the space for the tree of the next commit, and the push was
    blocked. The scanner is wrapped here: at the scan of a message it lists what the hook keeps beside it."""
    scanner = clone.tool / "scan_gate.py"
    scanner.rename(clone.tool / "scan_gate.py.real")
    scanner.write_text(LISTS, encoding="utf8")
    many_rows(clone)
    clone.commit()
    seen = clone.root.parent / "seen"
    clone.hook(limit=limit, SEEN=str(seen))
    names = {name.split(".")[0] if name.startswith("message.") else name for name in seen.read_text().split()}
    assert names == {"archive.git", "commit-object", "message", "tree-entries",
                     *(["exemptions"] if limit == "unlimited" else [])}


GARBLES = """import pathlib, subprocess, sys
code = subprocess.run([sys.executable, __file__ + ".real", *sys.argv[1:]]).returncode
rows = pathlib.Path(sys.argv[1], "_tools", "scan_allow.tsv")
if rows.exists() and rows.read_bytes().startswith(b"# garble"):
    rows.write_bytes(b"\\xff")
sys.exit(code)
"""


@pytest.mark.parametrize("code", [0, 1])
def test_a_list_that_the_hook_cannot_read_does_not_change_the_verdict(clone: Pushed, code: int) -> None:
    """REPAIRED: the hook stopped with a block of its own. The scanner of the work tree is wrapped here: it does its
    scan, and leaves the list of the older commit unreadable. Nothing of the list or of an error is printed."""
    scanner = clone.tool / "scan_gate.py"
    scanner.rename(clone.tool / "scan_gate.py.real")
    scanner.write_text(GARBLES, encoding="utf8")
    clone.write("docs/a.md", MAIL + "\n")
    if code:
        clone.write("docs/b.md", AWS + "\n")
    clone.rows("# garble", "docs/a.md\temail")
    older = clone.commit()
    (clone.root / "docs/b.md").unlink(missing_ok=True)
    clone.rows("docs/a.md\temail")
    head = clone.commit()
    assert clone.hook(code=code) == [
        *([BLOCKED % older] if code else []), used(1, head, ONE, 1), unnoted(1), *([] if code else [verdict(2)])]
