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
import brief_scan  # noqa: E402
import comms_filing  # noqa: E402
import contract_agreement  # noqa: E402
import doc_count_drift  # noqa: E402
import fd_ownership_check  # noqa: E402
import org_lint  # noqa: E402
import scrub_arm  # noqa: E402
import voice_check  # noqa: E402
sys.path.insert(0, str(REPO / "_tools"))
import scan_gate  # noqa: E402
sys.path.insert(0, str(REPO))
import check_leg_contract  # noqa: E402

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


@pytest.mark.parametrize("git", [False, True], ids=["directory", "index"])
def test_the_voice_check(tmp_path, git):
    """A violation, a stale exemption, a file and a folder that are not read: each names a path."""
    tree = tmp_path / "t"
    plant(tree / "docs", suffix=".md", body="We ship.\n")
    plant(tree / "docs", prefix="nul-", suffix=".md", body="\0")
    (tree / "guard").mkdir()
    (tree / voice_check.ALLOW).write_text("gone\v ##[error]x.md\tit quotes a phrase\n")
    if git:
        subprocess.run(["git", "init", "-q", str(tree)], check=True)
        subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    else:
        for stem in STEMS:
            (tree / stem).symlink_to("docs")
    rc, lines = voice_check.check(str(tree))
    assert rc == 1
    assert_no_command("\n".join(lines), "   PLURAL  'docs/a\\n::error::x.md'\n", "   PLURAL  docs/d ##\\x5berror]x.md\n",
                      "   STALE EXEMPTION  'gone\\x0b ##\\x5berror]x.md' no longer",
                      "   NOT READ  'docs/nul-b\\r::error::x.md': it holds",
                      *([] if git else ["   NOT READ  'a\\n::error::x/': a link"]))


KEY = "AKIA" + "Z" * 16                               # assembled, like ADDRESS


@pytest.fixture
def scanner(tmp_path):
    """The scanner in a place of its own, beside a list of terms: a clone has none."""
    (tmp_path / "tool").mkdir()
    for name in ("scan_gate.py", "owner_banned.hashes"):
        (tmp_path / "tool" / name).write_bytes((REPO / "_tools" / name).read_bytes())
    (tmp_path / "tool/identity_terms.txt").write_text("synthetic" + "fixture\n")
    return tmp_path / "tool/scan_gate.py"


def test_the_publication_scanner(tmp_path, scanner):
    """On the output, and in the report: a name could add a row to it, or the line that says CLEAN."""
    plant(tmp_path / "t", body=KEY)
    plant(tmp_path / "t", prefix=KEY)
    rc, out = run(scanner, tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "SECRET\taws-key\tcontent\t'a\\n::error::x.txt':1\n", "SECRET\taws-key\tcontent\td ##\\x5berror]x.txt:1\n",
                      "SECRET\taws-key\tname\t'%sb\\r::error::x.txt':0\n" % KEY, "8 hit(s)")
    rows = (tmp_path / "t/_reports/scan_report.txt").read_bytes().decode("utf-8")
    assert len(re.split(r"[\r\n]", rows)) == 9 and "SECRET\taws-key\tcontent\t'a\\n::error::x.txt':1\n" in rows, rows
    assert "SECRET\taws-key\tcontent\td ##[error]x.txt:1\n" in rows      # a file on disk, and an ordinary name


def test_the_publication_scanner_when_it_stops(tmp_path, scanner):
    plant(tmp_path / "t", prefix="0", body=KEY)
    (tmp_path / "t/gone.txt").symlink_to("nowhere")
    (tmp_path / "t/z").mkdir()
    (tmp_path / "t/z/gone.txt").symlink_to("nowhere")
    names = os.listdir(tmp_path / "t")
    rc, out = run(scanner, tmp_path / "t")
    assert rc == 2 and "REFUSED unreadable-input" in out
    assert_no_command(out)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import scan_gate\n"
            "scan_gate._emit_unwritten_findings([(name, 1, 'SECRET', 'aws-key', 'content') for name in sys.argv[2:]])")
    p = subprocess.run([sys.executable, "-B", "-c", code, str(scanner.parent), *names], capture_output=True, timeout=60)
    assert p.returncode == 0
    assert_no_command(p.stderr.decode("utf-8"), "SECRET\taws-key\t'0a\\n::error::x.txt':1\n")


def test_a_name_that_is_not_utf8_is_printed_and_stays_as_it_is_in_the_report(tmp_path, scanner):
    """Printing it failed, and a finished scan with a finding ended as a refusal. The names are short: the
    phrase arm refuses a longer one that is not UTF-8, before and after."""
    (tmp_path / "t").mkdir()
    for name in (b"a\xff.txt", b"b\xff\nx"):
        (tmp_path / "t" / os.fsdecode(name)).write_text(KEY)
    rc, out = run(scanner, tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "SECRET\taws-key\tcontent\t'a\\udcff.txt':1\n", "SECRET\taws-key\tcontent\t'b\\udcff\\nx':1\n")
    assert sorted((tmp_path / "t/_reports/scan_report.txt").read_bytes().splitlines()) == [
        b"SECRET\taws-key\tcontent\t'b\\udcff\\nx':1", b"SECRET\taws-key\tcontent\ta\xff.txt:1"]


def _named_files(tmp_path, suffix, body):
    plant(tmp_path / "t", suffix=suffix, body=body)
    (tmp_path / "t" / ("::error::x" + suffix)).write_text(body)
    return sorted(os.listdir(tmp_path / "t"))


def test_the_brief_scan(tmp_path, monkeypatch):
    """Its line begins with the name, so a name is a command also without a line break."""
    names = _named_files(tmp_path, ".md", "We believe the cache is at fault.\n")
    monkeypatch.chdir(tmp_path / "t")
    rc, out = run(REPO / "guard/brief_scan.py", *names)
    assert rc == 1
    assert_no_command(out, "'a\\n::error::x.md':1: [", "'::error::x.md':1: [", "\nd ##\\x5berror]x.md:1: [", "FLAGGED \u2014 5 line(s)")


def test_the_leg_contract_check(tmp_path, monkeypatch):
    names = _named_files(tmp_path, ".md", "nothing\n")
    monkeypatch.chdir(tmp_path / "t")
    rc, out = run(REPO / "check_leg_contract.py", *names)
    assert rc == 1
    assert_no_command(out, "\u26a0 'a\\n::error::x.md'  (0", "\u26a0 ::error::x.md  (0", "\u26a0 d ##\\x5berror]x.md  (0")


def test_the_descriptor_check(tmp_path, monkeypatch):
    names = _named_files(tmp_path, ".py", "import os\n\ndef f(p):\n    fd = os.open(p, 0)\n    return 1\n")
    monkeypatch.chdir(tmp_path / "t")
    rc, out = run(REPO / "guard/fd_ownership_check.py", *names)
    assert rc == 1
    assert_no_command(out, " 'a\\n::error::x.py':4 ", " ::error::x.py:4 ", " d ##\\x5berror]x.py:4 ")


def test_control_an_ordinary_name_begins_its_line_as_before():
    assert [h.split(" ")[:3] for name in ("a.md", "d/\u00fc b.md") for h in brief_scan.scan_text("We believe it.", name)] == [
        ["a.md:1:", "[dispatcher-belief]", "We"], ["d/\u00fc", "b.md:1:", "[dispatcher-belief]"]]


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
                                                          doc_count_drift, voice_check, scan_gate, brief_scan,
                                                          fd_ownership_check, check_leg_contract)]
    copies += [ast.get_source_segment(source, node) + "\n" for node in ast.parse(source).body
               if getattr(node, "name", "") == "display_value"]
    assert len(copies) == 11 and len(set(copies)) == 1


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
