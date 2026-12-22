"""The guards take a name from git as the bytes it is, and no name ends one of them in a traceback.

Read as text, a carriage return in a name became a line feed, so the file of that name was not there, and
a name that is not UTF-8 ended the guard in a traceback with status 1, the status of a violation.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUARD))
import doc_count_drift  # noqa: E402
import scrub_arm  # noqa: E402
import voice_check  # noqa: E402

ADDRESS = ".".join(["10", "20", "30", "40"])         # assembled, so this file does not trip the scrub arm
CLAIM = doc_count_drift.CHECKS[0][3]
NAMES = pytest.mark.parametrize("name", [
    pytest.param(b"a\rb.md", id="CR"), pytest.param(b"a\r\nb.md", id="CRLF"), pytest.param(b"a\nb.md", id="LF"),
    pytest.param(b"a\xffb.md", id="not UTF-8"), pytest.param(b"a\xe2\x82.md", id="half a character"),
    pytest.param("a ü .md".encode(), id="U+2028"),
])
ORDINARY = pytest.mark.parametrize("name", [b"ab.md", "a ü 漢.md".encode()], ids=["plain", "umlaut and blanks"])


def tree(tmp_path, name, text):
    root = tmp_path / "t"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / os.fsdecode(name)).write_text(text, encoding="utf-8")
    for args in (("init", "-q"), ("add", "-A")):
        subprocess.run(["git", *args], cwd=root, check=True)
    return root, "docs/" + os.fsdecode(name)


def shown(rel):
    return rel if rel.isprintable() else repr(rel)


def voice(root, rel):
    code, report = voice_check.check(str(root))
    assert (code, report[1:3]) == (1, ["   scanned 1 text file(s) \u00b7 0 declared exemption(s)", "   PLURAL  " + shown(rel)])


def counts(root, rel):
    with pytest.MonkeyPatch.context() as only:             # the other checks find no claim here, which is a 2
        only.setattr(doc_count_drift, "CHECKS", doc_count_drift.CHECKS[:1])
        code, report = doc_count_drift.check(str(root), measured={doc_count_drift.CHECKS[0][0]: (8, "")})
    assert code == 1, report
    assert "                  %s:2 says 7" % shown(rel) in report, report
    assert not [ln for ln in report if "document " in ln], report


def scrub(root, rel):
    run = subprocess.run([sys.executable, "-B", str(GUARD / "scrub_arm.py"), "--root", str(root)],
                         capture_output=True, timeout=60)
    assert (run.returncode, run.stderr) == (1, b"")
    assert "  \u26d4 %s:1 [private-material/private-address-range] We ship" % shown(rel) in run.stdout.decode("utf-8")
    assert [entry[0] for entry in scrub_arm.corpus(str(root))[0]] == [rel]


GUARDS = pytest.mark.parametrize("finds", [voice, counts, scrub])
TEXT = "We ship %s.\n%s\n" % (ADDRESS, CLAIM(7))


@GUARDS
@NAMES
def test_a_file_of_any_name_is_read_and_its_finding_named(tmp_path, name, finds):
    finds(*tree(tmp_path, name, TEXT))


@GUARDS
@ORDINARY
def test_control_a_file_of_an_ordinary_name_is_read_as_before(tmp_path, name, finds):
    finds(*tree(tmp_path, name, TEXT))


@NAMES
def test_the_voice_check_prints_any_name_and_ends_with_its_status(tmp_path, name):
    """The entry point, with git and then without: the walk always had the bytes, and printing them failed."""
    root, rel = tree(tmp_path, name, "We ship.\n")
    (root / "guard").mkdir()
    for script in ("voice_check.py", "verdict_file.py"):
        (root / "guard" / script).write_bytes((GUARD / script).read_bytes())
    for _ in range(2):
        run = subprocess.run([sys.executable, "-B", "guard/voice_check.py"], cwd=root, capture_output=True, timeout=60)
        assert (run.returncode, run.stderr) == (1, b"")
        assert run.stdout.decode("utf-8").split("\n")[2:4] == ["   PLURAL  " + shown(rel), "             1: We ship."]
        (root / ".git").exists() and (root / ".git").rename(tmp_path / "git")


@pytest.mark.parametrize("overlay, code, says", [
    pytest.param("no-such-word\n", 0, "clean for the maintainer profile's", id="in order"),
    pytest.param("# only a comment\n", 2, "compiles to ZERO rules", id="without a rule"),
    pytest.param(None, 2, "it resolves inside the scanned tree", id="inside the tree"),
])
def test_an_overlay_below_a_folder_that_is_not_utf8(tmp_path, overlay, code, says):
    """git repeats the path in its error text, and that was read as text too."""
    top = tmp_path / os.fsdecode(b"o\xff")
    root = top / "t"
    root.mkdir(parents=True)
    (root / "README.md").write_text("It ships.\n", encoding="utf-8")
    path = (root if overlay is None else top) / "overlay.txt"
    path.write_text(overlay or "no-such-word\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=top, check=True)
    run = subprocess.run([sys.executable, "-B", str(GUARD / "scrub_arm.py"), "--root", str(root), "--profile", "maintainer",
                          "--overlay", str(path)], capture_output=True, timeout=60)
    assert (run.returncode, run.stderr) == (code, b"") and says in run.stdout.decode("utf-8"), run
