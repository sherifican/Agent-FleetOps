"""An allow row with an empty path cell or an empty pattern cell refuses the publication scan.

WHAT WAS WRONG. ``_parse_allow`` counted the cells of a row and did not look into the first two, so
``<TAB>owner-identity<TAB>content`` was accepted. Measured before the change, in a checkout and in
an export: an empty path, an empty pattern, both, and cells of blanks exempt NOTHING, because the
comparison is exact and no file and no pattern has that name. The row widened nothing, but its
author believed in an exemption the scanner did not have, which is why a row that does not parse
refuses.

Assertion prefixes follow the sibling files: CONTROL passes on the old scanner too, REPAIRED fails
on it. The term is made up, and assembled at run time because the repository's own scan reads this
file.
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
REFUSED = "scan_gate: REFUSED allowlist-malformed-row '_tools/scan_allow.tsv'\n"
FOUND = "PERSONAL\towner-identity\tcontent\tdocs/a.md:1\n"


def scan(tmp_path: Path, row: str, mode: str, rel: str = "docs/a.md") -> tuple:
    """Exit status, error stream and report of a scan of one file with the term and one allow row."""
    tool, tree = tmp_path / "tool", tmp_path / "tree"
    tool.mkdir()
    shutil.copy(SCANNER, tool)
    (tool / "identity_terms.txt").write_text(TERM + "\n", encoding="utf8")
    (tool / "owner_banned.hashes").write_text(
        hashlib.sha256(b"synthetic-phrase").hexdigest() + " 16\n", encoding="utf8")
    for name, text in ((rel, "ask " + TERM + "\n"), ("_tools/scan_allow.tsv", "# rows\n" + row + "\n")):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text, encoding="utf8")
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "LC_ALL": "C",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    if mode == "index":
        subprocess.run(["git", "init", "-q", str(tree)], env=env, check=True)
        subprocess.run(["git", "-C", str(tree), "add", "-A"], env=env, check=True)
    proc = subprocess.run([sys.executable, str(tool / "scan_gate.py"), str(tree)],
                          env=env, capture_output=True, text=True, timeout=60)
    assert TERM not in proc.stdout + proc.stderr
    written = tree / "_reports" / "scan_report.txt"
    return proc.returncode, proc.stderr, written.read_text(encoding="utf8") if written.exists() else ""


@pytest.mark.parametrize("mode", ["index", "export"])
@pytest.mark.parametrize("row", [
    pytest.param("\towner-identity\tcontent", id="empty path"),
    pytest.param("\towner-identity", id="empty path, two cells"),
    pytest.param("\towner-identity\tname", id="empty path, name"),
    pytest.param("docs/a.md\t\tcontent", id="empty pattern"),
    pytest.param("docs/a.md\t", id="empty pattern, two cells"),
    pytest.param("\t\tcontent", id="both empty"),
    pytest.param("\t", id="both empty, two cells"),
    pytest.param("  \towner-identity\tcontent", id="path of blanks"),
    pytest.param("docs/a.md\t \tcontent", id="pattern of blanks"),
])
def test_a_row_with_an_empty_or_blank_cell_refuses_the_scan(tmp_path: Path, row: str, mode: str) -> None:
    """REPAIRED: the old scanner took the row, exempted nothing by it and said nothing about it."""
    code, stderr, written = scan(tmp_path, row, mode)
    assert (code, stderr) == (2, REFUSED), "REPAIRED: refused as any malformed row is (report %r)" % written


@pytest.mark.parametrize("row, code, findings", [
    pytest.param("docs/a.md\towner-identity\tcontent", 0, "scan_gate: CLEAN\n", id="a full row exempts"),
    pytest.param("docs/a.md\towner-identity\t content ", 0, "scan_gate: CLEAN\n",
                 id="blanks around the surface are trimmed"),
    pytest.param(" docs/a.md\towner-identity\tcontent", 1, FOUND, id="blanks around the path are kept"),
    pytest.param("docs/a.md\towner-identity \tcontent", 1, FOUND, id="blanks around the pattern are kept"),
])
def test_blanks_around_a_cell_keep_their_meaning(tmp_path: Path, row: str, code: int, findings: str) -> None:
    """CONTROL: only a cell with nothing in it refuses. The full row shows that these rows are read."""
    assert scan(tmp_path, row, "export") == (code, "", findings)


def test_a_file_name_that_begins_with_a_blank_can_be_exempted(tmp_path: Path) -> None:
    """CONTROL: the reason that a path is compared as it is written, and not trimmed."""
    row = "docs/ a.md\towner-identity\tcontent"
    assert scan(tmp_path, row, "index", rel="docs/ a.md") == (0, "", "scan_gate: CLEAN\n")
