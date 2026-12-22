"""No report line of a guard is a command to the log of a CI job.

A GitHub Actions runner reads a printed line as a command when it begins with `::error::` (or another
command name) after leading blanks, and when it holds `##[error]` anywhere. A file name can hold a line
break, so one finding could print such a line of its own, and hide or invent annotations.
"""
import ast
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "guard"))
import comms_filing  # noqa: E402
import contract_agreement  # noqa: E402
import doc_count_drift  # noqa: E402
import org_lint  # noqa: E402
import scrub_arm  # noqa: E402

COMMAND = re.compile(r"^\s*::error::|##\[error\]")
ADDRESS = ".".join(["10", "20", "30", "40"])         # assembled, so this file does not trip the scrub arm
STEMS = ["a\n::error::x", "b\r::error::x", "c\n##[error]x", "d ##[error]x"]


def run(script, *args, **env):
    p = subprocess.run([sys.executable, "-B", str(script), *map(str, args)], env={**os.environ, **env},
                       capture_output=True, timeout=60)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8")


def assert_no_command(out, *shown):
    lines = re.split(r"\r\n|\r|\n", out)              # as the runner reads them
    assert [ln for ln in lines if COMMAND.search(ln)] == [], out
    for text in shown:
        assert text in out, out


def plant(root, prefix="", suffix=".txt", body="x"):
    root.mkdir(parents=True, exist_ok=True)
    for stem in STEMS:
        (root / (prefix + stem + suffix)).write_text(body)


@pytest.mark.parametrize("git", [False, True], ids=["directory", "index"])
def test_the_scrub_arm(tmp_path, git):
    plant(tmp_path / "t", prefix=ADDRESS + " ")
    plant(tmp_path / "t", prefix="body-", body=ADDRESS)
    (tmp_path / "t/line.txt").write_text("::error::%s\n##[error]%s\n" % (ADDRESS, ADDRESS))
    if git:
        subprocess.run(["git", "init", "-q", str(tmp_path / "t")], check=True)
        subprocess.run(["git", "-C", str(tmp_path / "t"), "add", "-A"], check=True)
    rc, out = run(REPO / "guard/scrub_arm.py", "--root", tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "'%s a\\n::error::x.txt':0 " % ADDRESS, "'%s c\\n##\\x5berror]x.txt':0 " % ADDRESS,
                      "%s d ##\\x5berror]x.txt:0 " % ADDRESS, "line.txt:2 [private-material/private-address-range] "
                      "##\\x5berror]" + ADDRESS, "  ⛔ 'body-a\\n::error::x.txt':1 ", "FLAGGED — 10 hit(s)")


def test_the_scrub_arm_names_a_file_it_could_not_read(tmp_path):
    tree = tmp_path / "t"
    plant(tree)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    for path in (tree / ".git/objects").glob("??/*"):
        path.unlink()
    rc, out = run(REPO / "guard/scrub_arm.py", "--root", tree)
    assert rc == 2
    assert_no_command(out, "? 'a\\n::error::x.txt': UNREADABLE", "? d ##\\x5berror]x.txt: UNREADABLE")


def test_the_org_lint(tmp_path):
    plant(tmp_path / "t")
    (tmp_path / "t/README.md").write_text("nothing named\n")
    rc, out = run(REPO / "guard/org_lint.py", "--root", tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "STRAY: 'a\\n::error::x.txt' — not", "STRAY: d ##\\x5berror]x.txt — not", "4 stray(s)")


@pytest.mark.parametrize("fix", [(), ("--fix",)], ids=["report", "fix"])
def test_the_comms_filing_check(tmp_path, fix):
    for name in ("outbound/requests", "outbound/replies", "inbound/requests", "inbound/replies"):
        (tmp_path / "t" / name).mkdir(parents=True)
    plant(tmp_path / "t/outbound/requests", prefix="REPLY_", suffix=".md")
    if fix:
        plant(tmp_path / "t/outbound/replies", prefix="REPLY_", suffix=".md")
    rc, out = run(REPO / "guard/comms_filing.py", "--root", tmp_path / "t", *fix)
    assert rc == 1 and ("NOT MOVED" in out) == bool(fix)
    assert_no_command(out, "MISFILED  'REPLY_a\\n::error::x.md'\n", "MISFILED  REPLY_d ##\\x5berror]x.md\n")


def test_the_wall_check(tmp_path):
    plant(tmp_path / "t")
    (tmp_path / "t/_reports").mkdir()
    (tmp_path / "t/_reports/provenance.tsv").write_text("other.txt\tsomewhere\n")
    rc, out = run(REPO / "_tools/wall_check.py", tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "WALL HIT  'a\\n::error::x.txt'  ::  NO PROVENANCE", "4 hit(s)")


def test_the_contract_agreement():
    left = contract_agreement.Reading("left", "PROJECTS", frozenset(["x", *STEMS]))
    right = contract_agreement.Reading("right", "PROJECTS", frozenset(["x"]))
    for pair in ((left, right), (right, left)):
        (message,) = contract_agreement._pair_differences("PROJECTS", *pair)
        assert_no_command(message, "PROJECTS: left has 'a\\n::error::x', ", " not in right")


def test_the_documented_counts(tmp_path):
    tree = tmp_path / "t"
    plant(tree / "docs", suffix=".md")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    (tree / "docs" / (STEMS[0] + ".md")).unlink()
    name = doc_count_drift.CHECKS[0][0]
    claim = doc_count_drift.CHECKS[0][3](7)
    for stem in STEMS[1:]:
        (tree / "docs" / (stem + ".md")).write_text(claim + "\n")
    _rc, lines = doc_count_drift.check(str(tree), measured={name: (8, "")}, release=True)
    out = "\n".join(lines)
    assert_no_command(out, "UNMEASURED  document 'docs/a\\n::error::x.md': ", "'docs/c\\n##\\x5berror]x.md':1 says 7",
                      "docs/d ##\\x5berror]x.md:1 says 7")


def test_the_population_arm(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.write_text("::error::x\nb ##[error]x\n")
    checker = tmp_path / "checker.py"
    checker.write_text("import sys\nsys.stderr.write('##[error]y')\nsys.exit(3)\n")
    rc, out = run(REPO / "guard/population_arm.py", "--corpus", corpus, "--checker", "%s %s {}" % (sys.executable, checker))
    assert rc == 2
    assert_no_command(out, "  \\x3a:error::x -> exit 3  ##\\x5berror]y\n", "  b ##\\x5berror]x -> exit 3")


def test_the_leg_canary(tmp_path):
    leg = tmp_path / "home/.local/bin/kimi-cli"
    leg.parent.mkdir(parents=True)
    leg.write_text("#!/bin/sh\nprintf 'limit\\n::error::x\\n##[error]y\\n' >&2\nexit 1\n")
    leg.chmod(0o755)
    rc, out = run(REPO / "guard/leg_canary.py", "--legs", "kimi", "--state", tmp_path / "state.json",
                  HOME=str(tmp_path / "home"), PATH="/usr/bin:/bin")
    assert rc == 1
    assert_no_command(out, "rc=1  <stderr> limit\n           | ::error::x\n           | ##\\x5berror]y\n")


def test_every_copy_of_the_display_rule_is_the_same():
    """The guards are copied out one by one, so each carries the function."""
    source = (REPO / "_tools/wall_check.py").read_text(encoding="utf-8")
    copies = [inspect.getsource(m.display_value) for m in (scrub_arm, org_lint, comms_filing, contract_agreement,
                                                          doc_count_drift)]
    copies += [ast.get_source_segment(source, node) + "\n" for node in ast.parse(source).body
               if getattr(node, "name", "") == "display_value"]
    assert len(copies) == 6 and len(set(copies)) == 1


@pytest.mark.parametrize("value", ["a.txt", "dir/a b.md", "é ü 漢.md", "a::error::b", "x ## [y]", "'quoted'", "a\\nb"])
def test_control_an_ordinary_name_is_shown_as_it_is(value):
    assert scrub_arm.display_value(value) == value


def test_control_ordinary_findings_keep_their_lines(tmp_path):
    (tmp_path / "t").mkdir()
    (tmp_path / "t/README.md").write_text("\thost\t%s here  \n" % ADDRESS, encoding="utf-8")
    (tmp_path / "t/stray.txt").write_text("")
    assert "  ⛔ README.md:1 [private-material/private-address-range] host\t%s here\n" % ADDRESS in run(
        REPO / "guard/scrub_arm.py", "--root", tmp_path / "t")[1]
    assert "STRAY: stray.txt — not a tool-required anchor" in run(
        REPO / "guard/org_lint.py", "--root", tmp_path / "t")[1]
