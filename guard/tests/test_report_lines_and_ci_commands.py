"""No report line of a guard is a command to the log of a CI job.

A GitHub Actions runner reads a printed line as a command when it begins with `::error::` (or another
command name) after leading blanks, and when it holds `##[error]` anywhere. `##vso[` is the same for Azure
Pipelines. A file name can hold a line break, so one finding could print such a line of its own, and hide
or invent annotations.
"""
import ast
import importlib.util
import json
import os
import re
import shutil
import socket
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
import negative_control  # noqa: E402
import one_writer_gate  # noqa: E402
import org_lint  # noqa: E402
import scrub_arm  # noqa: E402
import voice_check  # noqa: E402
sys.path.insert(0, str(REPO / "_tools"))
import scan_gate  # noqa: E402
sys.path.insert(0, str(REPO))
import check_leg_contract  # noqa: E402

COMMAND = re.compile(r"^\s*::|(?ai:##(?:vso)?\[)")   # any command, not only `error`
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


@pytest.mark.parametrize("line", ["x ##[group]y", "  ::warning::y", "::add-mask::y", "x ##vso[task.debug]y", "##VSO[x"])
def test_control_a_command_is_seen(line):
    with pytest.raises(AssertionError):
        assert_no_command("one\n%s\n" % line)
    assert_no_command("one x::warning::y\n## [group]\n")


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
    (tmp_path / "t/guard").mkdir()
    (tmp_path / "t/guard/org_anchors.txt").write_text("gone ##[error]x: a reason\n")
    rc, out = run(REPO / "guard/org_lint.py", "--root", tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "org_anchors.txt:1 — anchor declaration 'gone ##\\x5berror]x' names a file", "5 stray(s)")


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
    (tree / "::error::x.md").write_text("")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    (tree / "docs" / (STEMS[0] + ".md")).unlink()
    name = doc_count_drift.CHECKS[0][0]
    claim = doc_count_drift.CHECKS[0][3](7)
    for stem in STEMS[1:]:
        (tree / "docs" / (stem + ".md")).write_text(claim + "\n")
    (tree / "::error::x.md").write_text(claim + "\n")
    _rc, lines = doc_count_drift.check(str(tree), measured={name: (8, "")}, release=True)
    out = "\n".join(lines)
    assert_no_command(out, "UNMEASURED  document 'docs/a\\n::error::x.md': ", "'docs/c\\n##\\x5berror]x.md':1 says 7",
                      "docs/d ##\\x5berror]x.md:1 says 7", " '::error::x.md':1 says 7")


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


def git(tree, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(tree), "-c", "user.name=x", "-c", "user.email=x", *args], check=True, env=env,
                   capture_output=True)


def test_the_ref_gate(tmp_path):
    """A file name and a line of a commit message, both chosen by whoever wrote the commit."""
    tree = tmp_path / "t"
    plant(tree, suffix=".pyc")
    subprocess.run(["git", "init", "-q", "-b", "main", str(tree)], check=True)
    git(tree, "add", "-A")
    trailer = "Co-Authored-By: " + "Cla" + "ude ##[error]x"
    git(tree, "commit", "-q", "--no-verify", "-m", "x\n\n" + trailer)
    rc, out = run(REPO / "_tools/ref_gate.py", tree)
    assert rc == 1
    assert_no_command(out, "4 never-publish name(s)", "  'a\\n::error::x.pyc'\n", "  d ##\\x5berror]x.pyc\n",
                      "1 AI-attribution trailer(s)", "ude ##\\x5berror]x\n")


@pytest.fixture
def outbox(tmp_path):
    """An outbox and a stand-in for the recipient, which holds another version of one file."""
    plant(tmp_path / "out", prefix="2026-09-01 ")
    (tmp_path / "recipient").write_text("#!/bin/sh\nprintf '2026-09-01 d ##[error]x.txt\\t%064d\\n' 0\n")
    (tmp_path / "recipient").chmod(0o755)
    return dict(PASSBACK_OUTBOX=str(tmp_path / "out"), PASSBACK_RECIPIENT_SHELL=str(tmp_path / "recipient"))


def test_the_send_check(tmp_path, outbox):
    rc, out = run(REPO / "guard/passback_send_check.py", **outbox)
    assert rc == 1
    assert_no_command(out, "DIVERGED  2026-09-01 d ##\\x5berror]x.txt  ", "· 2026-09-01 c\\n##\\x5berror]x.txt\n")


def test_the_send_check_as_json_keeps_the_exact_names(tmp_path, outbox):
    rc, out = run(REPO / "guard/passback_send_check.py", "--json", **outbox)
    assert rc == 1
    assert_no_command(out)
    report = json.loads(out)
    assert sorted(report["unsent"] + report["diverged"]) == sorted(os.listdir(outbox["PASSBACK_OUTBOX"]))


def test_a_quoted_line_of_a_file(tmp_path):
    """The voice check, the brief scan and the leg contract check quote the line itself."""
    (tmp_path / "t").mkdir()
    page = tmp_path / "t/page.md"
    page.write_text("We believe ##[error]x\nRELEVANCE: Memory = ##[error]x\n")
    rc, lines = voice_check.check(str(page.parent))
    assert rc == 1
    assert_no_command("\n".join(lines), "             1: We believe ##\\x5berror]x")
    rc, out = run(REPO / "guard/brief_scan.py", page)
    assert rc == 1
    assert_no_command(out, "[dispatcher-belief] We believe ##\\x5berror]x\n")
    rc, out = run(REPO / "check_leg_contract.py", page)
    assert rc == 1
    assert_no_command(out, "RELEVANCE Memory: '##\\x5bERROR]X' is not")
    rc, out = run(REPO / "guard/teeth_prover.py", "--fixture", page)
    assert rc == 1
    assert_no_command(out, "##\\x5berror]x")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file of mode 000")
def test_an_overlay_that_cannot_be_opened(tmp_path):
    (tmp_path / "t").mkdir()
    for stem in STEMS:
        overlay = tmp_path / ("overlay " + stem)
        overlay.write_text("x\n")
        overlay.chmod(0)
        rc, out = run(REPO / "guard/scrub_arm.py", "--root", tmp_path / "t", "--profile", "maintainer", "--overlay", overlay)
        assert rc == 2
        assert_no_command(out, "CANNOT_CHECK — the overlay at " + scrub_arm.display_value(str(overlay)) +
                          " could not be read: Permission denied. exit 2.\n")


RECORDS = {"guard/reconcile_gate.py": '{"claims": [{"id": %s, "action": "ACT", "legs": [], "premises": [], '
                                      '"conclusion_verdict": "refuted", "mechanism_verdict": "supported"}]}',
           "guard/curation_gate.py": '{"proposals": [{"id": %s, "verified_before_vote": true, '
                                     '"votes": [{"reviewer": "a", "independent": true, "verdict": "accept"}]}]}'}


@pytest.mark.parametrize("script", RECORDS)
@pytest.mark.parametrize("name", ["::error::x", *STEMS])
def test_an_id_in_a_record_that_is_refused(tmp_path, script, name):
    (tmp_path / "record.json").write_text(RECORDS[script] % json.dumps(name))
    rc, out = run(REPO / script, tmp_path / "record.json")
    assert rc == 1, out
    assert_no_command(out, "x: ")


PLACE = "p ##[error]q\n::error::x"


@pytest.mark.parametrize("script,args,status,shown", [
    ("guard/teeth_prover.py", ["--fixture", PLACE], 2, "UNMEASURED  --fixture 'p ##\\x5berror]q\\n::error::x' unreadable: No such"),
    ("guard/reconcile_gate.py", [PLACE], 2, "CANNOT CHECK — unreadable record: "),
    ("guard/curation_gate.py", [PLACE], 2, "CANNOT CHECK — unreadable record: "),
    ("guard/brief_scan.py", [PLACE], 2, "CANNOT CHECK — unreadable brief: "),
    ("guard/org_lint.py", ["--root", PLACE], 2, "no readable README.md at 'p ##\\x5berror]q\\n::error::x'; "),
    ("guard/comms_filing.py", ["--root", PLACE], 2, "UNMEASURED: 'p ##\\x5berror]q\\n::error::x/outbound' — "),
    ("guard/leg_canary.py", ["--dry-run", "--state", PLACE], 2, "BOOTSTRAP: no state file at 'p ##\\x5berror]q\\n::error::x' — "),
    ("guard/leg_canary.py", ["--legs", PLACE], 2, "no such leg: 'p ##\\x5berror]q\\n::error::x' -> "),
    ("guard/reader_record.py", [PLACE], 1, "missing: "),
    ("guard/pytest_receipt.py", [PLACE], 2, "UNMEASURED, no usable report: "),
    ("guard/one_writer_gate.py", ["--repo", PLACE], 2, "CANNOT CHECK — "),
    ("guard/one_writer_gate.py", ["--repo", PLACE, "--status"], 2, "CANNOT CHECK — "),
    ("guard/population_arm.py", ["--corpus", PLACE, "--checker", "true"], 2, "manifest could not be read: p ##\\x5berror]q\\n::"),
    ("guard/population_arm.py", ["--corpus", os.devnull, "--checker", "true", "--positives", PLACE], 2,
     "manifest could not be read: p ##\\x5berror]q\\n::"),
    ("guard/scrub_arm.py", ["--selftest", "--plant", PLACE], 2, "plant fixture 'p ##\\x5berror]q\\n::error::x' unreadable: No such"),
    ("_tools/ref_gate.py", [PLACE], 2, "ref_gate: 'p ##\\x5berror]q\\n::error::x' is not a git repo"),
])
def test_a_path_that_is_not_there(tmp_path, monkeypatch, script, args, status, shown):
    monkeypatch.chdir(tmp_path)
    rc, out = run(REPO / script, *args)
    assert rc == status, out
    assert_no_command(out, shown)


@pytest.mark.parametrize("script,args,status", [
    ("guard/contract_agreement.py", [], 2),
    ("guard/mutation_harness.py", ["--verify-anchors"], 2), ("guard/mutation_harness.py", [], 2)])
def test_a_script_in_a_directory_with_such_a_name_whose_files_are_missing(tmp_path, script, args, status):
    tree = tmp_path / "##[error]x"
    (tree / "guard").mkdir(parents=True)
    for name in {script, "guard/verdict_file.py"}:
        (tree / name).write_bytes((REPO / name).read_bytes())
    (tree / ".git").write_text("gitdir: ##[error]x\n")                  # git names it in its message
    rc, out = run(tree / script, *args)
    assert rc == status, out
    assert_no_command(out, "UNMEASURED", "##\\x5berror]x")


def test_a_banner_whose_error_text_quotes_the_file(tmp_path):
    for name in ("guard/banner_render.py", "docs/banner.svg", "docs/banner.png"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes((REPO / name).read_bytes())
    svg = tmp_path / "docs/banner.svg"
    svg.write_text(re.sub(r'viewBox="[^"]*"', 'viewBox="0 0 ##[error]x 5"', svg.read_text(encoding="utf-8"), count=1), encoding="utf-8")
    rc, out = run(tmp_path / "guard/banner_render.py")
    assert rc == 2
    assert_no_command(out, "banner render — UNMEASURED: ", "##\\x5berror]x")


def test_a_file_that_is_loaded_by_a_process_with_such_a_name(tmp_path):
    program = tmp_path / "p ##[error]q\n::error::x.py"
    program.write_text("input()\n")
    proc = subprocess.Popen([sys.executable, str(program)], stdin=subprocess.PIPE)
    try:
        rc, out = run(REPO / "guard/verify_running_build_pid.py", proc.pid, tmp_path / "other ##[error]", "0" * 64)
    finally:
        proc.kill()
        proc.wait()
    if rc == 2:
        pytest.skip("this system does not show what a process has loaded")
    assert rc == 1
    assert_no_command(out, "NOT-BOUND: 'pid ")


def test_the_changed_files_that_the_one_writer_gate_names(tmp_path):
    tree = tmp_path / "t"
    plant(tree)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    rc, out = run(REPO / "guard/one_writer_gate.py", "--repo", tree)
    assert rc == 1
    assert_no_command(out, "??  d ##\\x5berror]x.txt\n", "?? b'c\\n##\\x5berror]x.txt'\n")


@pytest.mark.parametrize("args,count", [((), 1), (("--status",), 2)], ids=["preflight", "status"])
def test_a_tree_that_the_one_writer_gate_cannot_check(tmp_path, args, count):
    """The path stands in the gate's own sentence, and again in the reason that git gives."""
    rc, out = run(REPO / "guard/one_writer_gate.py", "--repo", tmp_path / "p ##[error]q", *args)
    assert rc == 2 and out.startswith("CANNOT CHECK")
    assert_no_command(out, "p ##\\x5berror]q")
    assert out.count("p ##\\x5berror]q") == count, out


def test_the_negative_control_and_the_configuration_it_quotes(tmp_path):
    config = tmp_path / "gate.json"
    config.write_text(json.dumps({"##[error]x": 1, "subjects": []}))
    rc, out = run(REPO / "guard/honesty_stop_gate.py", "--check-config", HONESTY_GATE_CONFIG=str(config))
    assert rc == 1
    assert_no_command(out, "unknown configuration key '##\\x5berror]x'")
    code = ("import sys; sys.path.insert(0, %r); import negative_control as n\n"
            "n.run = lambda config: (%%d, 'x ##[error]y'); print(n.main([]))" % str(REPO / "guard"))
    for status in (0, 1):
        p = subprocess.run([sys.executable, "-B", "-c", code % status], capture_output=True, text=True, timeout=60)
        assert_no_command(p.stdout, "   | x ##\\x5berror]y\n")


def test_the_verb_that_a_contract_bans(monkeypatch, capsys):
    monkeypatch.setattr(contract_agreement, "compare", lambda _readings: ["addendum prescribes banned verb 'A##[error]B'"])
    assert contract_agreement.main() == 1
    assert_no_command(capsys.readouterr().out, "verb 'A##\\x5berror]B'\n")


def test_a_row_of_the_scanners_exemptions_that_exempts_nothing(tmp_path, scanner):
    (tmp_path / "t/_tools").mkdir(parents=True)
    (tmp_path / "t/a.txt").write_text("x\n")
    (tmp_path / "t/_tools/scan_allow.tsv").write_text("gone ##[error]x.txt\taws-key\tcontent\n")
    rc, out = run(scanner, tmp_path / "t")
    assert rc == 0
    assert_no_command(out, "'gone ##\\x5berror]x.txt'")


COPIES = ["_tools/ref_gate.py", "_tools/scan_gate.py", "_tools/wall_check.py", "bench/device_split_bench.py", "bench/gpu_bench.py", "bench/stale_note_trial.py",
          "check_leg_contract.py"] + [
    "guard/%s.py" % name for name in (
        "approval_probe", "brief_scan", "comms_filing", "contract_agreement", "curation_gate", "delegation_tally", "dispatch_outcome", "doc_count_drift",
        "envelope_tap", "fd_ownership_check", "hook_allow_audit",
        "leg_canary", "leg_failure_class", "omission_check", "org_lint", "pseudo_test_check", "reconcile_gate", "scrub_arm", "stage_ledger", "stop_disclosure", "target_check", "teeth_prover",
        "verify_running_build_pid", "voice_check")] + ["video_backlog_diff.py", "vision_ingest.py"]


def test_every_copy_of_the_display_rule_is_the_same():
    """The guards are copied out one by one, so each carries the function."""
    copies = {}
    for path in [*REPO.glob("*.py"), *REPO.glob("_tools/*.py"), *REPO.glob("guard/*.py"), *REPO.glob("bench/*.py")]:
        source = path.read_text(encoding="utf-8")
        for node in ast.parse(source).body:
            if getattr(node, "name", "") == "display_value":
                copies[path.relative_to(REPO).as_posix()] = ast.get_source_segment(source, node)
    assert sorted(copies) == COPIES and len(set(copies.values())) == 1


@pytest.fixture
def copy(request, monkeypatch):
    """The function of one guard, from the module as Python loads it."""
    spec = importlib.util.spec_from_file_location("a_copy_of_the_display_rule", REPO / request.param)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec.loader.exec_module(module)
    return module.display_value


@pytest.mark.parametrize("copy", COPIES, indirect=True)
def test_every_copy_escapes_both_prefixes_in_any_letter_case(copy):
    assert copy("a ##[error]b") == "a ##\\x5berror]b"                                   # CONTROL: as before
    assert copy("a ##vso[task.debug]b") == "a ##vso\\x5btask.debug]b"
    assert copy("##VSO[x ##Vso[y ##[z") == "##VSO\\x5bx ##Vso\\x5by ##\\x5bz"           # the letters stay
    assert copy("a\n##vso[b\\1") == "'a\\n##vso\\x5bb\\\\1'"
    # CONTROL: no command. The last two hold U+017F, which is an s to a pattern that ignores case outside ASCII too.
    for value in ("vso[x", "#vso[x", "##vso", "##vso x[y", "##vs[x", "## vso[x", "##v\u017fo[x", "##V\u017fO[x"):
        assert copy(value) == value


def test_a_file_name_with_a_command_of_azure_pipelines(tmp_path):
    plant(tmp_path / "t")
    (tmp_path / "t" / (ADDRESS + " ##vso[task.x]y.txt")).write_text("x")
    (tmp_path / "t" / (ADDRESS + " z\n##VSO[task.x]y.txt")).write_text("x")
    rc, out = run(REPO / "guard/scrub_arm.py", "--root", tmp_path / "t")
    assert rc == 1
    assert_no_command(out, "%s ##vso\\x5btask.x]y.txt:0 " % ADDRESS, "'%s z\\n##VSO\\x5btask.x]y.txt':0 " % ADDRESS)


# ---- the text that a guard quotes, and the rule written once -------------------------------------
RULE = r"(?ai)(##(?:vso)?)\["                          # the pattern of display_value


def other_spellings(source):
    """The lines of a program with a text, docstrings and comments left out, that holds `##[`, or both `##` and `vso`, and
    is not RULE. A backslash does not count. Not seen: a prefix that is put together while the program runs, `"##" + "vso["`
    for example, and a pattern that finds it without naming it, `#{2}\\[` for example."""
    tree = ast.parse(source)
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    texts = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) and id(n) not in docs]
    return sorted({n.lineno for n in texts if n.value != RULE
                   and re.search(r"(?ais)##\[|##.*vso|vso.*##", str(n.value).replace("\\", ""))})


@pytest.mark.parametrize("line, found", [
    ('print(x.replace("##[", "##\\\\x5b"))', [2]), ("y = f'{x}'.replace('##[', '')", [2]), ('re.sub(r"##\\[", "", x)', [2]),
    ('x.replace("##vso[", "")', [2]), ('re.sub(r"(##(?:vso)?)\\[", "", x)', [2]), ('x.replace(b"##[", b"")', [2]),
    ('x.replace("##VSO[", "")', [2]), ('x.replace("##" "vso[", "")', [2]), ('re.sub(r"(?i)(##(?:vso)?)\\[", "", x)', [2]),
    ("re.sub(%r, '', x)" % RULE, []), ('x = "DevSouth"', []), ('x = "# DevSouth, vso[1]"', []), ('x = "##" + "vso["', []), ("x.replace('## [', '')", []), ("pass  # ##[error]", []), ("'a docstring: ##[error]'", [])])
def test_control_the_old_rule_is_seen_and_a_comment_is_not(line, found):
    assert other_spellings("import re\n%s\n" % line) == found


def test_no_program_writes_the_rule_in_a_way_of_its_own():
    """REPAIRED: 34 places in 18 files replaced `##[` by themselves, and each of them printed `##vso[`. Files that git does
    not track yet are read too, on purpose: a new program is to be seen before it is committed."""
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.py"],
                            capture_output=True, text=True)
    if listed.returncode:
        pytest.skip("this tree is no git repository, so its programs are not known")
    sources = {n: (REPO / n).read_text(encoding="utf-8") for n in listed.stdout.split("\0")
               if n and "tests" not in n.split("/") and (REPO / n).is_file()}
    assert {n: lines for n, source in sources.items() if (lines := other_spellings(source))} == {}
    assert set(COPIES) < {n for n, source in sources.items() if RULE in source}                      # CONTROL


AZURE, HARMLESS = "##VsO[task.x]y", "##VsO\\x5btask.x]y"


def test_a_quoted_line_with_a_command_of_azure_pipelines(tmp_path):
    page = tmp_path / "t/page.md"
    page.parent.mkdir()
    page.write_text("We believe\t%s %s\nRELEVANCE: Memory = %s\n" % (ADDRESS, AZURE, AZURE))
    rc, lines = voice_check.check(str(page.parent))
    assert rc == 1
    assert_no_command("\n".join(lines), " 1: We believe\t%s %s" % (ADDRESS, HARMLESS))                 # the tab stays a tab
    for script, args, shown in (
            ("guard/brief_scan.py", [page], "[dispatcher-belief] We believe\t%s %s\n" % (ADDRESS, HARMLESS)),
            ("guard/scrub_arm.py", ["--root", page.parent], "We believe\t%s %s\n" % (ADDRESS, HARMLESS)),
            ("check_leg_contract.py", [page], "RELEVANCE Memory: '##VSO\\x5bTASK.X]Y' is not")):      # it shows capitals
        rc, out = run(REPO / script, *args)
        assert rc == 1, out
        assert_no_command(out, shown)


@pytest.mark.parametrize("script,args,status,shown", [
    ("guard/reader_record.py", [AZURE], 1, HARMLESS), ("guard/pytest_receipt.py", [AZURE], 2, HARMLESS),
    ("guard/one_writer_gate.py", ["--repo", AZURE], 2, HARMLESS),
    ("guard/population_arm.py", ["--corpus", AZURE, "--checker", "true"], 2, HARMLESS),
    ("guard/fetch_gate.py", ["--file", AZURE], 2, "unreadable page '##VsO%5Btask.x]y'")])
def test_a_missing_path_with_a_command_of_azure_pipelines(tmp_path, monkeypatch, script, args, status, shown):
    monkeypatch.chdir(tmp_path)
    rc, out = run(REPO / script, *args)
    assert rc == status, out
    assert_no_command(out, shown)


def test_the_places_that_quote_a_message_with_a_command_of_azure_pipelines(tmp_path, monkeypatch, capsys, scanner):
    """git's message, a configuration, an anchor, a verb, a leg's answer, a row of the scanner, an SVG."""
    tree = tmp_path / AZURE
    for name in ("guard/mutation_harness.py", "guard/verdict_file.py", "guard/banner_render.py", "docs/banner.svg", "docs/banner.png"):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_bytes((REPO / name).read_bytes())
    (tree / ".git").write_text("gitdir: %s\n" % AZURE)
    svg = tree / "docs/banner.svg"
    svg.write_text(re.sub(r'viewBox="[^"]*"', 'viewBox="0 0 %s 5"' % AZURE, svg.read_text(encoding="utf-8"), count=1), encoding="utf-8")
    config = tmp_path / "gate.json"
    config.write_text(json.dumps({AZURE: 1, "subjects": []}))
    (tmp_path / "o/guard").mkdir(parents=True)
    (tmp_path / "o/README.md").write_text("x\n")
    (tmp_path / "o/guard/org_anchors.txt").write_text("gone %s: a reason\n" % AZURE)
    (tmp_path / "s/_tools").mkdir(parents=True)
    (tmp_path / "s/_tools/scan_allow.tsv").write_text("gone %s.txt\taws-key\tcontent\n" % AZURE)
    leg = tmp_path / "home/.local/bin/kimi-cli"
    leg.parent.mkdir(parents=True)
    leg.write_text("#!/bin/sh\necho 'limit %s' >&2\nexit 1\n" % AZURE)
    leg.chmod(0o755)
    home = dict(HOME=str(tmp_path / "home"), PATH="/usr/bin:/bin")
    for script, args, env, status, shown in (
            (tree / "guard/mutation_harness.py", ["--verify-anchors"], {}, 2, HARMLESS),
            (tree / "guard/mutation_harness.py", [], {}, 2, HARMLESS), (tree / "guard/banner_render.py", [], {}, 2, HARMLESS),
            (REPO / "guard/honesty_stop_gate.py", ["--check-config"], dict(HONESTY_GATE_CONFIG=str(config)), 1, "key '%s'" % HARMLESS),
            (REPO / "guard/org_lint.py", ["--root", tmp_path / "o"], {}, 1, "declaration 'gone %s' names" % HARMLESS),
            (scanner, [tmp_path / "s"], {}, 0, "'gone %s.txt'" % HARMLESS),
            (REPO / "guard/leg_canary.py", ["--legs", "kimi", "--state", tmp_path / "state"], home, 1, "limit " + HARMLESS)):
        rc, out = run(script, *args, **env)
        assert rc == status, out
        assert_no_command(out, shown)
    monkeypatch.setattr(contract_agreement, "compare", lambda _readings: ["banned verb '%s'" % AZURE])
    assert contract_agreement.main() == 1
    assert_no_command(capsys.readouterr().out, "banned verb '%s'\n" % HARMLESS)
    monkeypatch.setattr(negative_control, "run", lambda _config: (0, "x " + AZURE))
    assert negative_control.main([]) != 0
    assert_no_command(capsys.readouterr().out, "   | x %s\n" % HARMLESS)


def test_the_send_check_with_a_command_of_azure_pipelines(tmp_path, outbox):
    name = "2026-09-01 %s.txt" % AZURE
    (Path(outbox["PASSBACK_OUTBOX"]) / name).write_text("x")
    rc, out = run(REPO / "guard/passback_send_check.py", **outbox)
    assert rc == 1
    assert_no_command(out, "2026-09-01 %s.txt\n" % HARMLESS)
    rc, out = run(REPO / "guard/passback_send_check.py", "--json", **outbox)
    assert rc == 1
    assert_no_command(out, "##VsO\\u005btask.x]y.txt")
    assert name in json.loads(out)["unsent"]


# ---- each place by itself: one test goes red when the escape is taken away there ------------------
def test_the_scanner_when_it_refuses_a_name(tmp_path, scanner):
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / AZURE).symlink_to("nowhere")
    rc, out = run(scanner, tmp_path / "t")
    assert rc == 2
    assert_no_command(out, "scan_gate: REFUSED unreadable-input '%s'\n" % HARMLESS)


def test_the_scanner_when_the_system_refuses_a_name(tmp_path, scanner):
    """No tree is known that ends here: the scan turns the errors it meets into refusals of its own. So one is made."""
    (tmp_path / "t").mkdir()
    code = ("import os, runpy, sys\n"
            "def walk(*a, **k): raise PermissionError(13, 'Permission denied', %r)\n"
            "os.walk = walk; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')\n" % AZURE)
    p = subprocess.run([sys.executable, "-B", "-c", code, str(scanner), str(tmp_path / "t")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2
    assert_no_command(p.stderr, "scan_gate: REFUSED input-error '%s'\n" % HARMLESS)


def test_a_report_that_the_leg_contract_check_cannot_read(tmp_path):
    rc, out = run(REPO / "check_leg_contract.py", tmp_path / AZURE)
    assert rc == 2
    assert_no_command(out, "? %s  — NOT CHECKED, unreadable: " % HARMLESS, "/%s'\n" % HARMLESS)


def test_a_tool_name_in_the_configuration_of_the_honesty_gate(tmp_path):
    """The notice that the names differ from the default, and the line that lists them."""
    config = tmp_path / "gate.json"
    config.write_text(json.dumps({"write_tools": {AZURE: ["content"]}}))
    _rc, out = run(REPO / "guard/honesty_stop_gate.py", "--check-config", HONESTY_GATE_CONFIG=str(config))
    assert_no_command(out, "NOTICE — write_tools differs from the default (", "file scan — tools ['%s'] (" % HARMLESS)
    assert out.count(HARMLESS) >= 2, out


def test_the_selftest_of_the_scrub_arm_quotes_its_plant(tmp_path):
    plant_file = tmp_path / "plant"
    plant_file.write_text("no plant %s\nPLANT: [private-material/private-address-range] none %s\nCLEAN: %s %s\n"
                          % (AZURE, AZURE, ADDRESS, AZURE))
    rc, out = run(REPO / "guard/scrub_arm.py", "--selftest", "--plant", plant_file)
    assert rc == 1
    assert_no_command(out, "with a baseline rule: no plant %s\n" % HARMLESS, "line 2: PLANT: [private-material/private-address-range] "
                      "none %s\n" % HARMLESS, "too wide: CLEAN: %s %s\n" % (ADDRESS, HARMLESS))


@pytest.fixture
def lock(tmp_path):
    """The one-writer gate on a repository whose folder has such a name."""
    tree = tmp_path / AZURE
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    return tree, lambda *args: run(REPO / "guard/one_writer_gate.py", "--repo", tree, *args)


def test_the_lines_of_the_one_writer_gate_that_name_the_holder(lock):
    """Taken, shown, not given to another, not broken while the holder runs."""
    _tree, gate = lock
    pid = str(os.getpid())
    for args, status, shown in (
            (["--acquire", "--owner", AZURE, "--pid", pid], 0, "proceed — lock held by '%s'; " % HARMLESS),
            (["--status"], 1, "one-writer lock held by '%s' (pid %s" % (HARMLESS, pid)),
            (["--release", "--owner", "x"], 1, "NOT released — the lock is held by '%s', not 'x'" % HARMLESS),
            (["--break-stale"], 1, "NOT cleared — the holder (pid %s, owner '%s') is still running" % (pid, HARMLESS))):
        rc, out = gate(*args)
        assert rc == status, out
        assert_no_command(out, shown)


def test_a_lock_that_the_one_writer_gate_cannot_read(lock):
    tree, gate = lock
    (tree / ".git" / one_writer_gate.LOCK_NAME).mkdir()
    rc, out = gate("--status")
    assert rc == 2
    assert_no_command(out, "CANNOT CHECK — the one-writer lock is there and could not be read: ", "/%s/.git/" % HARMLESS)


def test_a_name_in_a_sentence_of_the_one_writer_gate():
    """Asked directly: the program escapes the whole text once more when it prints it."""
    assert one_writer_gate.quoted(AZURE) == "'%s'" % HARMLESS
    assert one_writer_gate.quoted("a\n" + AZURE) == "b'a\\n%s'" % HARMLESS


# ---- the same for the calls of display_value ------------------------------------------------------------------
ODD, SHOWN = "p\n::error::x " + AZURE, "'p\\n::error::x " + HARMLESS               # a name, and how it begins when it is shown
REF, REF_SHOWN = "refs/heads/x\u2028y", "'refs/heads/x\\u2028y'"                  # git takes no `[` in a ref


def ref_tree(box, *config):
    subprocess.run(["git", "init", "-q", "-b", "main", str(box / ODD)], check=True)
    git(box / ODD, "commit", "-q", "--no-verify", "--allow-empty", "-m", "x")
    if config:
        git(box / ODD, "config", *config)
    return box / ODD


def shallow(box):
    subprocess.run(["git", "clone", "-q", "--depth", "1", ref_tree(box / "source").as_uri(), str(box / ODD)], check=True)


@pytest.mark.parametrize("make, status, shown", [
    (ref_tree, 0, "ref_gate: %s'\n" % SHOWN),
    (shallow, 2, "ref_gate: %s' is a shallow clone" % SHOWN),
    (lambda box: ref_tree(box, "core.repositoryformatversion", AZURE), 2,
     "whether %s' is shallow: fatal: bad numeric config value '%s' " % (SHOWN, HARMLESS)),
    (lambda box: (ref_tree(box) / ".git/packed-refs").write_text(AZURE + "\n"), 2, "packed-refs: %s \u2014 refusing" % HARMLESS),
    (lambda box: ref_tree(box, "fleetops.publishRef", "refs/heads/" + AZURE), 1, "check-ref-format 'refs/heads/%s'" % HARMLESS),
    (lambda box: git(ref_tree(box, "fleetops.publishRef", REF), "tag", "v1"), 2, "publishing ref %s is absent (" % REF_SHOWN),
    (lambda box: git(ref_tree(box, "fleetops.publishRef", REF), "update-ref", "refs/remotes/origin/x\u2028y", "HEAD"), 1,
     "  anchor: 'refs/remotes/origin/x\\u2028y' (local %s absent" % REF_SHOWN)],
    ids=["the tree", "a shallow clone", "shallow or not is unknown", "refs that git cannot read", "a ref that is refused",
         "no such ref", "the anchor"])
def test_the_names_and_messages_in_the_lines_of_the_ref_gate(tmp_path, monkeypatch, make, status, shown):
    make(tmp_path)
    monkeypatch.chdir(tmp_path)
    rc, out = run(REPO / "_tools/ref_gate.py", ODD, GIT_TRACE=str(int("check-ref" in shown)))         # traced, git names a ref it refuses
    assert rc == status, out
    assert_no_command(out, shown)


def test_a_folder_that_is_a_link_and_a_source_behind_the_wall(tmp_path):
    tree = tmp_path / "t"
    (tree / "_reports").mkdir(parents=True)
    (tree / "_reports/provenance.tsv").write_text("README.md\t/x/memory/ %s\n" % AZURE)
    (tree / "README.md").write_text("x\n")
    (tree / ODD).symlink_to("_reports")
    for script, args, status, shown in (
            ("_tools/wall_check.py", [tree], 1, ["NOT READ  %s/'  ::  a link" % SHOWN, "(from /x/memory/ %s)\n" % HARMLESS]),
            ("guard/scrub_arm.py", ["--root", tree], 2, ["  ? %s/': NOT READ \u2014 a link" % SHOWN])):
        rc, out = run(REPO / script, *args)
        assert rc == status, out
        assert_no_command(out, *shown)
    _rc, lines = doc_count_drift.check(str(tree), measured={doc_count_drift.CHECKS[0][0]: (8, "")})
    assert_no_command("\n".join(lines), "UNMEASURED  directory %s/': a link" % SHOWN)


def test_the_files_that_the_leg_canary_names(tmp_path, monkeypatch):
    """No leg is there: HOME and PATH are an empty folder."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty").mkdir()
    Path(ODD + ".last-run").write_text('{"last_run_seq": 1}')
    _rc, out = run(REPO / "guard/leg_canary.py", "--dry-run", "--state", ODD)
    assert_no_command(out, "no state file at %s', but %s.last-run' records an" % (SHOWN, SHOWN))
    Path(ODD).write_text("{")
    _rc, out = run(REPO / "guard/leg_canary.py", "--legs", "kimi", "--state", ODD, HOME=str(tmp_path / "empty"), PATH=str(tmp_path / "empty"))
    assert_no_command(out, "bytes preserved at %s.corrupt-" % SHOWN)


OVERLAY = ["--profile", "maintainer", "--overlay", ODD + "/o.txt", "--root"]


@pytest.mark.parametrize("script, args, shown", [
    ("guard/org_lint.py", ["--root", ODD], "CANNOT CHECK \u2014 at %s', README.md is not valid UTF-8" % SHOWN),
    ("guard/scrub_arm.py", [*OVERLAY, ODD], "p\\n::error::x %s')\n" % HARMLESS),
    ("guard/scrub_arm.py", [*OVERLAY, "other"], "the overlay at %s/o.txt' compiles to ZERO rules" % SHOWN)],
    ids=["the tree of the org lint", "an overlay inside the tree", "an overlay without a rule"])
def test_a_folder_that_a_refusal_names(tmp_path, monkeypatch, script, args, shown):
    monkeypatch.chdir(tmp_path)
    for name, body in ((ODD + "/README.md", b"\xff"), (ODD + "/o.txt", b"# no rule\n"), ("other/a.md", b"x\n")):
        Path(name).parent.mkdir(exist_ok=True)
        Path(name).write_bytes(body)
    rc, out = run(REPO / script, *args)
    assert rc == 2, out
    assert_no_command(out, shown)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file of mode 000")
@pytest.mark.parametrize("script, args, name, shown", [
    ("guard/comms_filing.py", ["--root", ODD], ODD + "/outbound/requests/", "UNMEASURED: %s/outbound/requests' \u2014 Permission" % SHOWN),
    ("guard/scrub_arm.py", ["--root", "t"], "t/" + AZURE, "UNREADABLE \u2014 [Errno 13] Permission denied: 't/%s'\n" % HARMLESS),
    ("guard/pseudo_test_check.py", ["t"], "t/test_%s.py" % AZURE,
     "NOT MEASURED  t/test_{0}.py \u2014 PermissionError: [Errno 13] Permission denied: 't/test_{0}.py'\n".format(HARMLESS))],
    ids=["comms_filing", "scrub_arm", "pseudo_test_check"])
def test_a_message_of_the_system_that_repeats_the_name(tmp_path, monkeypatch, script, args, name, shown):
    monkeypatch.chdir(tmp_path)
    path = Path(name)
    path.parent.mkdir(parents=True)
    path.mkdir() if name.endswith("/") else path.write_text("x")
    path.chmod(0)
    try:
        rc, out = run(REPO / script, *args)
    finally:
        path.chmod(0o700)
    assert rc == 2, out
    assert_no_command(out, shown)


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


# ---- programs that had no rule at all -------------------------------------------------------------------------
def ledger(path, *records):
    path.write_text("".join(json.dumps({"items_in": 1, "items_out": 1, "dropped": {}, "run_id": "r", **r}) + "\n" for r in records))
    return path


def stages(path, names, run_id="r"):
    return run(REPO / "guard/stage_ledger.py", path, "--run-id", run_id, "--stages", names)


@pytest.mark.parametrize("name, shown", [
    (AZURE, "%s: 1 in, 1 out\n" % HARMLESS), ("x ##[error]y", "x ##\\x5berror]y: 1 in, 1 out\n"),
    ("::error::x", "\\x3a:error::x: 1 in, 1 out\n"), ("x\n::error::y", "x\\n::error::y"),
    ("a::b", "a::b: 1 in, 1 out\n"), ("## [x]", "## [x]: 1 in, 1 out\n")])                       # the last two are CONTROLS
def test_the_stage_ledger_on_a_clean_run(tmp_path, name, shown):
    """Its line begins with the name of the stage."""
    rc, out = stages(ledger(tmp_path / "l", {"stage": name}), name)
    assert rc == 0, out
    assert_no_command(out, shown)


def test_what_the_stage_ledger_finds(tmp_path):
    """A stage, a reason, a run, a repeated key, and the file itself."""
    path = ledger(tmp_path / "l", {"stage": AZURE, "items_in": 5, "dropped": {AZURE: -1}}, {"stage": AZURE})
    path.write_text(path.read_text() + '{"stage": "x", "%s": 1, "%s": 2}\n' % (AZURE, AZURE))
    rc, out = stages(path, AZURE)
    assert rc == 1, out
    assert_no_command(out, "Duplicate record for (run_id, stage) = (r, %s): " % HARMLESS, "%s: 5 in, 1 out + " % HARMLESS)
    assert len([line for line in out.splitlines() if HARMLESS in line]) == len(out.splitlines()), out
    rc, out = stages(path, AZURE, run_id=AZURE)
    assert rc == 2
    assert_no_command(out, "UNMEASURED: %s " % HARMLESS)
    rc, out = stages(tmp_path / (AZURE + "\n::error::x"), "a")
    assert rc == 2
    assert_no_command(out, "UNMEASURED: the ledger cannot be read - ", HARMLESS + "\\n::error::x'\n")


LEG = ["--rc", "1", "--stdout-bytes", "0", "--stderr-bytes", "0", "--artifact-bytes", "0", "--elapsed", "1", "--timeout", "9"]


def test_a_stop_reason_that_the_failure_classifier_prints(tmp_path):
    rc, out = run(REPO / "guard/leg_failure_class.py", *LEG, "--stop-reason", ODD)
    assert rc == 2 and out.startswith("TERMINAL quota-cap rc=1")
    assert_no_command(out, "stop reason %s' is not one" % SHOWN)
    rc, control = run(REPO / "guard/leg_failure_class.py", *LEG, "--stop-reason", "p [x]")                       # CONTROL
    assert rc == 2 and control == out.replace(SHOWN, "'p [x]")


def test_the_line_of_a_failure_classifier_that_crashed(monkeypatch, capsys):
    """No argument is known that makes it crash. So one is made."""
    import leg_failure_class

    def broken(*_args, **_kwargs):
        raise ValueError(ODD)
    monkeypatch.setattr(leg_failure_class, "classify", broken)
    assert leg_failure_class.main(LEG) == 1
    out = capsys.readouterr().out
    assert out.startswith("CRASHED ValueError ")
    assert_no_command(out, HARMLESS)


def test_the_receipt_of_the_headless_check_keeps_its_values(tmp_path):
    """The path, the lane, a quoted claim and a key of the configuration: JSON text, and the same text to its reader."""
    capture = tmp_path / AZURE
    capture.write_text(json.dumps({"type": "result", "is_error": False, "subtype": "success", "result": "The deploy ##[error]x is running and healthy."}))
    config = tmp_path / "gate.json"
    config.write_text(json.dumps({AZURE: 1}))
    args = ["--format", "json", "--capture", capture, "--worker-exit-code", "0", "--lane", ODD]
    rc, out = run(REPO / "guard/headless_turn_end.py", *args)
    assert rc == 1, out
    assert_no_command(out, "##VsO\\u005btask.x]y", "##\\u005berror]x")
    receipt = json.loads(out)
    assert (receipt["artifact_path"], receipt["lane"]) == (str(capture), ODD)
    assert "##[error]x" in json.dumps(receipt["turn_end"]["findings"])
    rc, out = run(REPO / "guard/headless_turn_end.py", *args, HONESTY_GATE_CONFIG=str(config))
    assert rc == 2, out
    assert_no_command(out)
    assert AZURE in json.dumps(json.loads(out)["turn_end"]["config_refusals"])


@pytest.mark.parametrize("label", ["--file", "source"])
@pytest.mark.parametrize("detector, verdict", [("return {'verdict': 'CERTAIN_POISON'}", "CERTAIN_POISON"), ("raise OSError(title)", "scan-error:OSError")])
@pytest.mark.parametrize("wrap", [[], ["--no-wrap"]], ids=["wrapped", "bare"])
def test_what_the_fetch_gate_says_in_place_of_a_page(tmp_path, monkeypatch, label, detector, verdict, wrap):
    (tmp_path / "detect_poison.py").write_text("def scan(text, title=''):\n    %s\n" % detector)
    (tmp_path / AZURE).write_text("the page")
    monkeypatch.chdir(tmp_path)
    p = subprocess.run([sys.executable, "-B", str(REPO / "guard/fetch_gate.py"), *(["--file"] if label == "--file" else []), AZURE, *wrap],
                       input="the page", capture_output=True, text=True, timeout=60)
    assert p.returncode == 3, p.stderr
    assert_no_command(p.stdout + p.stderr, "<<CONTENT WITHHELD: fetch-gate verdict=%s for ##VsO%%5Btask.x]y. " % verdict)
    assert p.stdout.count("##VsO%5Btask.x]y") == (1 if wrap else 3) and "the page" not in p.stdout


@pytest.mark.parametrize("wrap", [[], ["--no-wrap"]], ids=["wrapped", "bare"])
def test_control_a_page_with_such_a_command_is_handed_on_as_it_is(tmp_path, monkeypatch, wrap):
    """The page is what the program is for: its docstring says not to show stdout in a CI log."""
    (tmp_path / "detect_poison.py").write_text("def scan(text, title=''):\n    return {'verdict': 'CLEAN'}\n")
    page = "a ##[error]b\n::error::c\n%s\n" % AZURE
    (tmp_path / "page").write_text(page)
    monkeypatch.chdir(tmp_path)
    rc, out = run(REPO / "guard/fetch_gate.py", "--file", "page", *wrap)
    assert rc == 0 and page in out


TYPED = {"guard/leg_failure_class.py": ("--rc", 1), "guard/leg_canary.py": ("--max-age-hours", 2), "guard/envelope_tap.py": ("--port", 2),
         "guard/population_arm.py": ("--max-share", 2), "guard/scrub_arm.py": ("--profile", 2), "guard/one_writer_gate.py": ("--pid", 2),
         "guard/hook_allow_audit.py": ("--timeout", 2),
         "vision_ingest.py": ("--sample", 2), "bench/gpu_bench.py": ("--backend", 2), "bench/device_split_bench.py": ("--reps", 2)}
PARSERS = ["actionable_rollup.py", "video_backlog_diff.py", "vision_ingest.py", "bench/gpu_bench.py", "bench/device_split_bench.py", "bench/stale_note_trial.py"] + ["guard/%s.py" % name for name in (
    "approval_probe", "brief_scan", "comms_filing", "curation_gate", "dispatch_outcome", "envelope_tap", "hook_allow_audit", "leg_canary", "leg_failure_class", "mutation_harness", "negative_control",
    "omission_check", "one_writer_gate", "org_lint", "population_arm", "pseudo_test_check", "reconcile_gate", "scrub_arm", "stage_ledger", "stop_disclosure", "target_check", "teeth_prover")]
NEEDED = {"guard/approval_probe.py": ["--question", "q"], "guard/brief_scan.py": ["x"], "guard/hook_allow_audit.py": ["x"], "guard/omission_check.py": ["a", "b", "--key", "k"], "guard/stop_disclosure.py": ["t"], "guard/target_check.py": ["t", "r"], "guard/dispatch_outcome.py": ["o"], "guard/pseudo_test_check.py": ["x"], "guard/leg_failure_class.py": LEG,
          "guard/stage_ledger.py": ["l", "--run-id", "r", "--stages", "a"],
          "video_backlog_diff.py": ["--known", "k", "--source", "s"], "vision_ingest.py": ["gemma", "r"],
          "bench/device_split_bench.py": ["m"],
          "bench/gpu_bench.py": ["--backend", "amd", "--model", "m", "--label", "l", "--prompt-file", "p", "--host", "h"]}


@pytest.mark.parametrize("script", PARSERS)
@pytest.mark.parametrize("value", ["p\n::error::x" + AZURE, "\n::error::x", AZURE], ids=["both", "a line", "azure"])
def test_an_argument_that_a_program_does_not_know(tmp_path, monkeypatch, script, value):
    """argparse prints it back, and a line break in it began a line. With a blank in it, it would be no option."""
    monkeypatch.chdir(tmp_path)
    args = [*NEEDED.get(script, []), "--" + value]
    rc, out = run(REPO / script, *args)
    assert rc == (1 if script == "guard/leg_failure_class.py" else 2), out
    assert_no_command(out, "unrecognized arguments: ", HARMLESS if AZURE in value else "\\n::error::x")
    if script in TYPED:
        rc, out = run(REPO / script, *NEEDED.get(script, []), TYPED[script][0], value)
        assert rc == TYPED[script][1], out
        assert_no_command(out, "argument %s: invalid " % TYPED[script][0])


@pytest.mark.parametrize("script", PARSERS)
def test_control_an_ordinary_wrong_argument_is_named_as_argparse_does(tmp_path, monkeypatch, script):
    monkeypatch.chdir(tmp_path)
    _rc, out = run(REPO / script, *NEEDED.get(script, []), "--no-such=[x]é::y")
    assert out.endswith(": error: unrecognized arguments: --no-such=[x]é::y\n"), out


@pytest.mark.parametrize("name, shown", [
    ("t " + AZURE + "##[error]x.py", "t " + HARMLESS + "##\\x5berror]x.py"), ("p\n::error::x##[error]y.py", "p\\n::error::x##\\x5berror]y.py"),
    ("::error::x.py", "\\x3a:error::x.py"), ("ordinary (1) [x].py", "ordinary (1) [x].py")], ids=["text", "a line break", "a line", "CONTROL"])
@pytest.mark.parametrize("script", [*(p for p in PARSERS if p != "bench/gpu_bench.py"), "guard/headless_turn_end.py"])
def test_the_name_of_a_program_in_its_usage(tmp_path, script, name, shown):
    """argparse prints the name of the file, and the line of an error begins with it. gpu_bench gives argparse a fixed name."""
    (tmp_path / "guard").mkdir()
    (tmp_path / "bench").mkdir()
    for path in [*REPO.glob("*.py"), *REPO.glob("guard/*.py")]:
        (tmp_path / path.relative_to(REPO)).symlink_to(path)
    program = (tmp_path / script).parent / name
    try:
        program.write_bytes((REPO / script).read_bytes())
    except OSError as error:
        pytest.skip("this file system takes no such name: %s" % error.strerror)
    _rc, out = run(program, "--help")
    assert out.startswith("usage: "), out
    assert_no_command(out, shown)
    _rc, out = run(program, "--no-such")
    assert_no_command(out)
    if "headless" not in script:                                                                       # that one answers in JSON
        assert ": error: " in out and out.count(shown) == 2, out


def programs():
    """Root, guard, _tools and bench .py files, tracked or not yet. Elsewhere too, check tracked
    files without that suffix for a Python shebang. Tests print for their readers and stay out."""
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "guard/*.py",
                             "_tools/*.py", ":(glob)*.py", "bench/*.py"], capture_output=True, text=True)
    if listed.returncode:
        pytest.skip("this tree is no git repository, so its programs are not known")
    tracked = subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-z", "--", ":!*.py"])
    sources = {}
    for n in sorted(set(listed.stdout.split("\0")) | set(os.fsdecode(tracked).split("\0"))):
        path = REPO / n
        if not n or "tests" in n.split("/") or path.name.startswith("test_") or not path.is_file():
            continue
        if not n.endswith(".py"):
            if path.is_symlink():
                continue
            with path.open("rb") as f:
                if not re.match(rb"^#!\s*(?:\S*/)?(?:env\s+(?:-S\s+)?)?python(?:\d+(?:\.\d+)*)?(?:\s|$)", f.readline(256)):
                    continue
        sources[n] = path.read_text(encoding="utf-8")
    return sources


def test_every_program_that_reads_arguments_with_argparse_is_in_the_two_tests_above():
    """One more is not: the headless check has a parser of its own that prints no message at all."""
    assert {n for n, source in programs().items() if "argparse.ArgumentParser" in source} == {*PARSERS, "guard/headless_turn_end.py"}


# ---- an error that no program catches: Python prints its text, and the paths in the traceback --------------------
CRASHES = {
    "actionable_rollup.py": (["--out", "%s/x"], {"VIDEO_ROOT": "."}),
    "bench/device_split_bench.py": (["m"], {"PATH": "empty"}),
    "bench/gpu_bench.py": ([*NEEDED["bench/gpu_bench.py"], "--prompt-file", "%s", "--dry"], {}),
    "guard/comms_filing.py": (["--root", "%s", "--fix"], {}),
    "guard/doc_count_drift.py": None,
    "guard/leg_canary.py": (["--legs", "kimi", "--state", "state"], {"GUARD_VERDICT_FILE": "%s/x"}),
    "guard/mutation_harness.py": (["--verify-anchors"], {"GUARD_VERDICT_FILE": "%s/x"}),
    "guard/org_lint.py": (["--root", "%s"], {}),
    "guard/scrub_arm.py": (["--root", "empty"], {"GUARD_VERDICT_FILE": "%s/x"}),
    "guard/verify_running_build_pid.py": (["%s", "a", "b"], {}),
    "guard/voice_check.py": ([], {"GUARD_VERDICT_FILE": "%s/x"}),
    "video_backlog_diff.py": (["--known", "k", "--source", "k", "--out", "%s/x"], {}),
    "vision_ingest.py": (["gemma", "%s"], {})}


def crash(tmp_path, script, name):
    """What the program prints when it meets an error of the system that it does not catch, about `name`."""
    for folder in ("research/results", "video", "empty"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    if script == "guard/comms_filing.py":
        for folder in ("outbound/requests", "inbound/requests", "inbound/replies"):
            (tmp_path / name / folder).mkdir(parents=True)
        (tmp_path / name / "outbound/requests/REPLY_x.md").write_text("x")
        (tmp_path / name / "outbound/replies").write_text("a file")
    (tmp_path / "k").write_text("")
    if script == "bench/gpu_bench.py":
        (tmp_path / name).write_text("x")
        (tmp_path / name).chmod(0)
    if script == "guard/org_lint.py":
        (tmp_path / name).mkdir()
        (tmp_path / name / "README.md").write_text("x")
        (tmp_path / name).chmod(0o300)
    args, env = CRASHES[script] or ([], {})
    code = REPO / script
    if not CRASHES[script]:                                   # a tree of its own, and one of its folders is closed
        code = tmp_path / name / script
        code.parent.mkdir(parents=True)
        code.write_bytes((REPO / script).read_bytes())
        (tmp_path / name / "specs").mkdir(mode=0)
        (tmp_path / name / "guard/verdict_file.py").write_bytes((REPO / "guard/verdict_file.py").read_bytes())
    if script == "bench/device_split_bench.py":               # it stops at an ollama that is not there, before any request
        code = tmp_path / name / "x.py"
        code.parent.mkdir()
        code.write_bytes((REPO / script).read_bytes())
    env = {"HOME": str(tmp_path / "empty"), "PATH": "%s:/usr/bin:/bin" % (tmp_path / "empty"), **{k: v.replace("%s", name) for k, v in env.items()}}
    try:
        p = subprocess.run([sys.executable, "-B", str(code), *(a.replace("%s", name) for a in args)], cwd=tmp_path, capture_output=True,
                           text=True, timeout=120, env={**os.environ, **env})
    finally:
        for folder in (tmp_path / name, tmp_path / name / "specs"):
            if folder.is_dir():
                folder.chmod(0o700)
    return p


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a folder of mode 000")
@pytest.mark.parametrize("script", CRASHES)
def test_the_traceback_of_a_program_that_meets_an_odd_name(tmp_path, script):
    p = crash(tmp_path, script, ODD)
    assert p.returncode == 1 and "Traceback (most recent call last):\n" in p.stderr, p.stdout + p.stderr
    assert_no_command(p.stdout + p.stderr, HARMLESS)


@pytest.mark.parametrize("script", [s for s in CRASHES if s != "guard/mutation_harness.py"] + ["guard/envelope_tap.py", "guard/mutation_harness.py"])
def test_control_an_ordinary_traceback_is_printed_as_python_prints_it(script):
    """Each copy, on an error with a cause, a note, a text of two lines and a syntax error with its marker."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import %s as m\n"
            "sys.excepthook = getattr(m, sys.argv[2]) if sys.argv[2] else sys.__excepthook__\n"
            "try: compile('x = [::', 'a [b].py', 'exec')\n"
            "except SyntaxError as cause:\n"
            "    e = OSError(2, 'a: [x]\\nb::c é'); e.add_note('a note'); raise e from cause\n" % Path(script).stem)
    hooked, plain = (subprocess.run([sys.executable, "-B", "-c", code, str((REPO / script).parent), hook], capture_output=True, timeout=60)
                     for hook in ("show_crash", ""))
    assert hooked.returncode == plain.returncode == 1 and b"a note" in plain.stderr
    assert hooked.stderr == plain.stderr


HOOKS = [*CRASHES, "guard/envelope_tap.py", "tui/fleet_tui/fleet_cli/__init__.py"]
FRAME_HOOKS = ["bench/make_charts.py", "stage_video_research.py", "vision_semantic.py"]


def crash_hook(script, body, limit=60):
    code = "import sys; sys.path.insert(0, sys.argv[1]); import %s as m\nsys.excepthook = m.show_crash\n%s" % (Path(script).stem, body)
    return subprocess.run([sys.executable, "-B", "-c", code, str((REPO / script).parent)], capture_output=True, text=True, timeout=limit)


@pytest.mark.parametrize("script", HOOKS)
def test_a_traceback_with_very_many_line_breaks(script):
    """The time grew with their square, 0.7 seconds for 16,000, when no command came after them. A line that is a command is seen after any kind of line end, and
    after blanks."""
    p = crash_hook(script, "raise ValueError('a' + '\\n' * 100000 + 'b\\n' + ' \\t::error::b\\r::error::c\\r\\n::error::d\\n \\n\\n::error::e')", limit=10)
    assert p.returncode == 1 and p.stderr.startswith("Traceback (most recent call last):\n")
    assert_no_command(p.stderr, *("\\x3a:error::" + end for end in "bcde"))


def test_a_warning_with_very_many_line_breaks():
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import contract_agreement as m\n"
            "print(m.format_warning('\\n' * 100000 + 'b\\n \\t::error::b\\r\\n\\n::error::c', UserWarning, 'p', 1, 'x'))")
    p = subprocess.run([sys.executable, "-B", "-c", code, str(REPO / "guard")], capture_output=True, text=True, timeout=10)
    assert p.returncode == 0
    assert_no_command(p.stdout, "\\x3a:error::b", "\\x3a:error::c")


HIDDEN = """import collections.abc
class Notes(collections.abc.Sequence):
    def __len__(self): return 1
    def __getitem__(self, i): raise RuntimeError("##[error]x\\n::error::y")
"""
FAILS = {"notes": (HIDDEN + "e = ValueError('##[error]z'); e.__notes__ = Notes(); raise e", ": ValueError\n"),
         "a type with an odd name": (HIDDEN + "e = type('##[error]z', (Exception,), {})(); e.__notes__ = Notes(); raise e", "\n"),
         "an output that takes no such character": ("sys.stderr.reconfigure(encoding='ascii', errors='strict'); raise ValueError('\\xe9 ##[error]z')",
                                                    ": ValueError\n")}


@pytest.mark.parametrize("case", FAILS)
@pytest.mark.parametrize("script", HOOKS)
def test_a_traceback_that_cannot_be_shown(script, case):
    """Python prints both errors as they are when a hook fails. The runner must still know the line as the one of a crash."""
    body, end = FAILS[case]
    p = crash_hook(script, body)
    assert (p.returncode, p.stderr) == (1, "Traceback (most recent call last) could not be shown" + end)
    (pattern,) = re.findall(r"^crash='(.*)'$", (REPO / "guard/run_guards.sh").read_text(encoding="utf-8"), re.M)
    assert subprocess.run(["grep", "-qE", pattern], input=p.stderr, text=True).returncode == 0


@pytest.mark.parametrize("script", HOOKS)
def test_a_traceback_without_an_output_for_it(script):
    """Whatever writing raises, nothing comes out of the hook, and the exit code is the one of a crash."""
    broken = "class Broken:\n    def write(self, text): raise OSError('##[error]z')\n    def flush(self): pass\n"
    body = "import io\n" + broken + "for sys.stderr in (None, Broken(), Broken()):\n    m.show_crash(ValueError, ValueError('x'), None)\nprint('quiet')\nraise ValueError('x')"
    p = crash_hook(script, body)
    assert (p.returncode, p.stdout, p.stderr) == (1, "quiet\n", "")


def test_every_copy_of_the_traceback_rule_is_the_same():
    copies = {}
    for path in [*REPO.glob("*.py"), *REPO.glob("_tools/*.py"), *REPO.glob("guard/*.py"), *REPO.glob("bench/*.py"),
                 *REPO.glob("tui/fleet_tui/fleet_cli/*.py")]:
        source = path.read_text(encoding="utf-8")
        for node in ast.parse(source).body:
            if getattr(node, "name", "") == "show_crash":
                copies[path.relative_to(REPO).as_posix()] = ast.get_source_segment(source, node)
    assert set(copies) == {*HOOKS, *FRAME_HOOKS}
    assert len(set(copies.values())) == 1


@pytest.mark.parametrize("script", HOOKS)
@pytest.mark.parametrize("name, shown", [("a [b]", "a [b]"), ("a\n::error::b\rc ##[d]", r"a\n::error::b\rc ##\x5bd]")],
                         ids=["ordinary", "breaks"])
def test_frame_name_in_a_nested_traceback(script, name, shown):
    body = ("try: exec(compile('raise ValueError(42)', %r, 'exec'))\n"
            "except ValueError as e: raise ExceptionGroup('group', [e]) from None" % name)
    p = crash_hook(script, body)
    assert p.returncode == 1 and "ValueError: 42" in p.stderr, p.stderr
    assert_no_command(p.stderr, 'File "%s", line 1, in <module>' % shown)


def test_a_warning_of_python_about_a_surface_of_the_contract(tmp_path):
    """It quotes the path of the file and the line: both stay, but neither is a command."""
    tree = tmp_path / ("a\n::error::b " + AZURE)
    for name in ("guard/contract_agreement.py", "guard/verdict_file.py", "check_leg_contract.py", "actionable_rollup.py"):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_bytes((REPO / name).read_bytes())
    roll = tree / "actionable_rollup.py"
    roll.write_text(roll.read_text(encoding="utf-8").replace("import re, os", 'x = "\\#", "##[error]"\nimport re, os', 1), encoding="utf-8")
    rc, out = run(tree / "guard/contract_agreement.py")
    assert_no_command(out, "SyntaxWarning: ", "\\x3a:error::b " + HARMLESS, 'x = "\\#", "##\\x5berror]"')


# ---- the other lines that these programs print -----------------------------------------------------------------
def test_a_profile_from_the_environment(tmp_path):
    """It is refused like a wrong --profile, and named."""
    (tmp_path / "t").mkdir()
    (tmp_path / "t/a.txt").write_text(ADDRESS)
    (tmp_path / "c").mkdir()
    for args in (["--root", tmp_path / "t"], ["--root", tmp_path / "c"], ["--root", tmp_path / "c", "--overlay", "x"]):
        rc, out = run(REPO / "guard/scrub_arm.py", *args, SCRUB_PROFILE=ODD)
        assert rc == 2, out
        assert_no_command(out, "variable SCRUB_PROFILE: invalid choice: ", HARMLESS)


def test_a_folder_or_a_list_that_the_programs_of_the_root_do_not_find(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc, out = run(REPO / "video_backlog_diff.py", "--known", ODD, "--source", "s")
    assert (rc, out) == (1, "error: missing input file: %s'\n" % SHOWN)
    rc, out = run(REPO / "video_backlog_diff.py", "--known", "a (1) [x]", "--source", "s")
    assert (rc, out) == (1, "error: missing input file: a (1) [x]\n")                                    # CONTROL
    for command, says in (("transcript", "transcript: no .vtt in %s'/source/\n"), ("extract", "extract: no video in %s'/source/\n"),
                          ("reprune", "reprune: no keeps in %s/vision/keeps'\n")):
        rc, out = run(REPO / "vision_ingest.py", command, ODD)
        assert_no_command(out, says % SHOWN)
    (tmp_path / ODD / "vision/_temp").mkdir(parents=True)
    (tmp_path / ODD / "vision/_temp/records.jsonl").write_text("")
    rc, out = run(REPO / "vision_ingest.py", "assemble", ODD)
    assert rc == 0, out
    assert_no_command(out, "assemble: -> %s/" % SHOWN)


def test_a_title_of_the_video_list(tmp_path, monkeypatch):
    """On the screen it is no command. The file of --out is what the next program reads, and it keeps the title."""
    monkeypatch.chdir(tmp_path)
    rows = "abcdefghijk|a %s \U0001f468\u200d\U0001f469 ::error::x\nABCDEFGHIJK|b [x] \u00a0c::d\n" % AZURE
    Path("k").write_text("")
    Path("s").write_text(rows, encoding="utf-8")
    assert run(REPO / "video_backlog_diff.py", "--known", "k", "--source", "s") == (0, rows.replace(AZURE, HARMLESS))
    assert run(REPO / "video_backlog_diff.py", "--known", "k", "--source", "s", "--out", "o") == (0, "")
    assert Path("o").read_text(encoding="utf-8") == rows


def test_a_setting_of_the_video_program(tmp_path):
    """It is read before the program reads its arguments, and Python prints the error."""
    rc, out = run(REPO / "vision_ingest.py", "gc", tmp_path, VI_FLOOR_SECS=ODD)
    assert rc == 1
    assert_no_command(out, "Traceback (most recent call last):\n", "ValueError: ", HARMLESS)


SAID = "p\n::error::x " + AZURE + "\n  a [b] c::d"                 # what a model or another program says: the lines stay
QUOTED = "p\n\\x3a:error::x " + HARMLESS + "\n  a [b] c::d"


@pytest.fixture
def video(tmp_path, monkeypatch):
    """vision_ingest as a module, a folder of a video with one frame, and models that say SAID."""
    monkeypatch.syspath_prepend(str(REPO))
    import vision_ingest as v
    root = tmp_path / "v\n::error::v"                         # no bracket: glob would read it
    for folder in ("vision/_temp", "vision/keeps", "source"):
        (root / folder).mkdir(parents=True)
    record = {"idx": 1, "tc": "00:01", "ts": 1, "frame": "f.jpg", "src": "scene", "on_screen": SAID, "keep": True, "companion_score": 9}
    (root / "vision/_temp/f.jpg").write_bytes(b"x")
    (root / "vision/_temp/manifest.json").write_text(json.dumps([record]))
    (root / "vision/_temp/records.jsonl").write_text(json.dumps(record) + "\n")
    (root / "source/transcript_clean.txt").write_text("x")
    answer = json.dumps({"on_screen": SAID, "verbatim": "", "correct": True, "keep": True, "keep_reason": SAID, "note": SAID, "companion_score": 8, "verdict": "suspicious",
                         "topical_coherence": SAID, "injected_segments": [{"quote": "q " + AZURE, "why": SAID}]})
    for call in ("_gemma_call", "_ollama_text_call", "_ollama_audit_call"):
        monkeypatch.setattr(v, call, lambda *a: answer)
    return v, root


@pytest.mark.parametrize("stage, shown", [
    ("gemma", ["KEEP | " + QUOTED + "\n", "gemma: 1 frames -> '", "/v\\n::error::v/vision/_temp/records.jsonl'  ("]), ("audit", [" · " + QUOTED + "\n"]), ("gc", ["score 9 — " + QUOTED + "\n"]),
    ("reprune", ["  KEEP %s.jpg': %s\n" % (SHOWN, QUOTED)]),
    ("crossmodal", ["verdict=suspicious · topical_coherence=" + QUOTED, "'q %s' — %s\n" % (HARMLESS, QUOTED)])])
def test_what_a_model_says_of_a_video(video, capsys, stage, shown):
    v, root = video
    (root / "vision/keeps" / (ODD + ".jpg")).write_bytes(b"x")
    getattr(v, stage)(str(root))
    assert_no_command(capsys.readouterr().out, *shown)


def test_what_another_program_says_of_a_video(video, capsys, monkeypatch):
    v, root = video
    (root / "source/a.mp4").write_bytes(b"x")
    made = []

    def other(cmd, **_kw):
        for name in made if cmd[0] == "ffmpeg" else made[1:]:
            (root / "source" / name).write_text("x")
        return subprocess.CompletedProcess(cmd, 1, "", SAID)
    monkeypatch.setattr(v, "_sh", other)
    monkeypatch.setattr(v, "WHISPERX_MODEL", ODD)
    for made[:], says in (([], "audio extract failed: " + QUOTED), (["_wx_audio.wav"], "FAILED (rc=1) — " + QUOTED),
                          (["_wx_audio.wav", "_wx_audio.vtt"], "whisperx_local.vtt (%s')" % SHOWN)):
        v.whisperx(str(root))
        assert_no_command(capsys.readouterr().out, says + "\n")
    (root / "source/whisperx_local.vtt").rename(root / "source" / ("auto_" + ODD + ".vtt"))
    v.transcript(str(root))
    assert_no_command(capsys.readouterr().out, "source = 'auto_%s.vtt' (auto/ASR)\n" % SHOWN[1:])


def test_the_frames_of_a_video(video, capsys, monkeypatch):
    v, root = video
    (root / "source/a.mp4").write_bytes(b"x")

    def ffmpeg(cmd, **_kw):
        Path(cmd[-1] % 1).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "pts_time:%d" % (90 if "_floor" in cmd[-1] else 1))
    monkeypatch.setattr(v, "_sh", ffmpeg)
    monkeypatch.setattr(v, "_dhash", lambda _path: None)
    v.extract(str(root))
    assert_no_command(capsys.readouterr().out, "extract: 2 frames (1 scene + 1 floor) -> '", "/v\\n::error::v/vision/_temp/manifest.json'\n")


def test_the_archive_of_a_video(video, capsys, monkeypatch, tmp_path):
    v, root = video
    keep, there = root / "vision/keeps" / (ODD + ".jpg"), tmp_path / "b" / ODD / root.name / "companions" / (ODD + ".jpg")
    monkeypatch.setattr(v, "BACKUP_MOUNT", str(tmp_path / "b"))
    monkeypatch.setattr(v, "BACKUP_ROOT", str(tmp_path / "b" / ODD))
    monkeypatch.setattr(v.os.path, "ismount", lambda _p: True)
    keep.write_bytes(b"x")
    (root / "vision/companions.json").write_text('[{"tc": "00:01"}]')
    there.mkdir(parents=True)
    v.archive(str(root))
    assert_no_command(capsys.readouterr().out, "configured mount for %s.jpg' — KEPT" % SHOWN, "/%s/v\\n::error::v/companions' (verified)" % SHOWN[1:])
    there.rmdir()
    monkeypatch.setattr(v.shutil, "copy2", lambda _a, b: Path(b).write_text("other"))
    v.archive(str(root))
    assert_no_command(capsys.readouterr().out, "backup drive?) for %s.jpg' — KEPT" % SHOWN)


@pytest.fixture
def ollama():
    """A server of this test on a free port. Below /bad it answers with an error that quotes the model."""
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            good = dict.fromkeys(("prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration"), 1)
            body = json.dumps({"error": SAID} if self.path.startswith("/bad") else {"response": "x", **good}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield "http://127.0.0.1:%d" % server.server_port
        server.shutdown()


def test_the_lines_of_the_gpu_benchmark(tmp_path, monkeypatch, ollama):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "bin").mkdir()
    smi = tmp_path / "bin/nvidia-smi"
    smi.write_text("#!/bin/sh\necho '0, 100, 100, 50, 180, 40, 30, 90, 0x0'\n")
    smi.chmod(0o755)
    (tmp_path / "p").write_text("x")

    def bench(*args, label=ODD, host=ollama, backend="nvidia"):
        return run(REPO / "bench/gpu_bench.py", "--backend", backend, "--model", "m", "--label", label, "--prompt-file", "p", "--host", host,
                   "--repeats", "1", "--warmup", "0", "--out", "r", *args, PATH="%s:/usr/bin:/bin" % (tmp_path / "bin"))
    rc, out = bench("--dry")
    assert rc == 0
    assert_no_command(out, "'plan backend=nvidia model=m label=%s prompt=p " % SHOWN[1:])
    rc, out = bench("--dry", label="a (1) [x] c::d")
    assert out.startswith("plan backend=nvidia model=m label=a (1) [x] c::d prompt=p sha="), out                      # CONTROL
    rc, out = bench("--prompt-file", ODD)
    assert (rc, out) == (2, "prompt file not found: %s'\n" % SHOWN)
    rc, out = bench("--sysfs-card", ODD, backend="amd")
    assert (rc, out) == (2, "missing telemetry file: '/sys/class/drm/%s/device/pp_dpm_sclk'\n" % SHOWN[1:])
    rc, out = bench(host=ollama + "/bad")
    assert (rc, out) == (1, "ollama error: " + QUOTED + "\n")
    rc, out = bench(label=SAID)
    assert rc == 0, out
    assert_no_command(out, QUOTED + " · m · n=1 · ")
    assert (tmp_path / "r.summary.md").read_text(encoding="utf-8").startswith(SAID + " · m · n=1 · ")             # the record stays
    smi.write_text("#!/bin/sh\nprintf 'p\\n::error::x %s' >&2\nexit 1\n" % AZURE)
    rc, out = bench()
    assert (rc, out) == (2, "p\n\\x3a:error::x %s\n" % HARMLESS)


@pytest.mark.parametrize("answer, says", [({"eval_count": 1, "eval_duration": 10**9}, ": decode [1.0, 1.0] tok/s | mean 1.0\n"), ({}, ": WARMUP FAILED\n")])
def test_the_lines_of_the_device_benchmark(monkeypatch, capsys, answer, says):
    """In this process, with no request and no program: its address is the one of a real server."""
    monkeypatch.syspath_prepend(str(REPO / "bench"))
    import device_split_bench as bench
    monkeypatch.setattr(bench, "post", lambda *_a: answer)
    monkeypatch.setattr(bench, "unload", lambda _model: None)
    monkeypatch.setattr(sys, "argv", ["x", ODD, "::error::m", "m:1b [x]"])
    bench.main()
    out, err = capsys.readouterr()
    assert err == ""
    assert_no_command(out, "\\x3a:error::x %s@dgpu-b%s" % (HARMLESS, says), "\n\\x3a:error::m@igpu" + says, "\nm:1b [x]@igpu" + says)
    assert list(json.loads(out.split("\nJSON ")[1])) == [ODD, "::error::m", "m:1b [x]"], "the same text to a JSON reader"


@pytest.mark.parametrize("reps", ["0", "-1"])
def test_the_device_benchmark_without_a_repetition(tmp_path, reps):
    """It began, and ended with a division by zero and 1. There is no ollama on this PATH, so nothing is asked of a server."""
    p = subprocess.run([sys.executable, "-B", str(REPO / "bench/device_split_bench.py"), "m", "--reps", reps], capture_output=True,
                       text=True, timeout=60, env={**os.environ, "PATH": str(tmp_path)})
    assert (p.returncode, p.stdout) == (2, "") and p.stderr.endswith(": error: argument --reps: it must be 1 or more, not %s\n" % reps), p.stderr


def test_the_folder_and_the_date_of_the_delegation_tally(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path / ODD)], check=True)
    git(tmp_path / ODD, "commit", "-q", "--no-verify", "--allow-empty", "-m", "x")
    rc, out = run(REPO / "guard/delegation_tally.py", "--repo", tmp_path / ODD, "--since", "2000-01-01 00:00\n" + AZURE)
    assert rc == 0, out
    assert_no_command(out, "D20 delegation measurement — %s, since 2000-01-01 00:00\\n%s\n" % (SHOWN[1:], HARMLESS))
    rc, out = run(REPO / "guard/delegation_tally.py", "--repo", tmp_path / ODD, "--since", "2099-01-01 " + AZURE)
    assert rc == 0
    assert_no_command(out, "no commits since 2099-01-01 %s — nothing" % HARMLESS)


def test_the_envelope_tap(tmp_path):
    """Its first line, and what the server prints about a request that fails: here a length that is no number."""
    p = subprocess.Popen([sys.executable, "-B", "-u", str(REPO / "guard/envelope_tap.py"), "--port", "0", "--arm", ODD, "--log", str(tmp_path / AZURE),
                          "--upstream", "http://127.0.0.1:9/" + AZURE], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        first = p.stdout.readline()
        port = [line.split()[1].split(":")[1] for line in Path("/proc/%d/net/tcp" % p.pid).read_text().splitlines()[1:]
                if os.path.exists("/proc/%d/fd" % p.pid) and "socket:[%s]" % line.split()[9] in {
                    os.readlink(f) for f in Path("/proc/%d/fd" % p.pid).iterdir()}]
        with socket.create_connection(("127.0.0.1", int(port[0], 16)), 10) as s:
            s.sendall(b"POST /x HTTP/1.1\r\nHost: a\r\nContent-Length: ##[error]x\r\n\r\n")
            s.settimeout(10)
            s.recv(500)
    finally:
        p.terminate()
        _out, err = p.communicate(timeout=30)
    assert_no_command(first, "/%s  arm=%s  log=" % (HARMLESS, SHOWN[1:]), "/%s\n" % HARMLESS)
    assert err.startswith("-" * 40 + "\nException occurred during processing of request from ('127.0.0.1', ") and err.endswith("\n" + "-" * 40 + "\n")
    assert_no_command(err, "ValueError: ", "##\\x5berror]x")


def test_control_an_ordinary_error_of_the_tap_is_printed_as_the_server_prints_it(capsys):
    import socketserver
    import envelope_tap
    tap = object.__new__(envelope_tap.Server)
    shown = []
    for handle in (tap.handle_error, lambda *a: socketserver.BaseServer.handle_error(tap, *a)):
        try:
            raise ValueError("a [b]\n c::d")
        except ValueError:
            handle(None, ("127.0.0.1", 5))
        shown.append(re.sub(r"line \d+", "", capsys.readouterr().err))
    assert shown[0] == shown[1] and "c::d" in shown[0]


@pytest.fixture
def harness(tmp_path):
    """The mutation harness in a tree of its own whose name is such a command. One of its guards fails at once."""
    tree = tmp_path / ("t " + AZURE)
    shutil.copytree(REPO, tree, ignore=shutil.ignore_patterns(".git", "tui", "bench", "docs", "__pycache__"))
    (tree / "guard/tests/test_reader_record.py").write_text("raise SystemExit(3)\n")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    (tmp_path / AZURE).mkdir()
    return tree, lambda *args: run(tree / "guard/mutation_harness.py", *args, TMPDIR=str(tmp_path / AZURE))


def test_an_id_that_the_mutation_harness_does_not_know(harness):
    rc, out = harness[1]("--only", AZURE)
    assert rc == 2
    assert_no_command(out, "unknown mutation IDs: ['%s']\n" % HARMLESS)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a file of mode 000")
def test_a_source_that_the_mutation_harness_cannot_read_and_its_sandbox(harness):
    tree, start = harness
    rc, out = start("--only", "RR1")
    assert rc != 0 and "sandbox: " in out, out
    assert_no_command(out, "/%s/mutation_harness_" % HARMLESS)
    (tree / "guard/reader_record.py").chmod(0)
    rc, out = start("--only", "RR1")
    assert rc == 2
    assert_no_command(out, "guard/reader_record.py: UNREADABLE — [Errno 13] ", "/t %s/guard/reader_record.py'\n" % HARMLESS)


def test_the_checks_that_the_mutation_harness_names():
    """They are the names that a guard printed, a test name for example."""
    import mutation_harness
    assert mutation_harness.shown(["a[%s]" % AZURE, "b", "c", "d"]) == "a[%s] | b | c | and 1 more" % HARMLESS
    assert mutation_harness.shown(["a\n::error::x", "b\r\n##[error]"]) == "a\\n::error::x | b\\r\\n##\\x5berror]"
    assert mutation_harness.shown(["a[x]", "b"]) == "a[x] | b"                                                       # CONTROL


def test_what_the_honesty_gate_says_to_its_harness(tmp_path):
    """A decision, as JSON on stdout: its reader gets the same text. And a refused key, on stderr."""
    said = "The deploy ##[error]x is running and healthy."
    (tmp_path / "t.jsonl").write_text(json.dumps({"type": "assistant", "sessionId": "s", "message": {"content": said}}) + "\n")
    (tmp_path / "gate.json").write_text(json.dumps({AZURE: 1}))
    claim, refused = [
        subprocess.run([sys.executable, "-B", str(REPO / "guard/honesty_stop_gate.py")], capture_output=True, text=True, timeout=60,
                       input=json.dumps({"transcript_path": str(tmp_path / "t.jsonl"), "last_assistant_message": said}),
                       env={**os.environ, "HOME": str(tmp_path), "HONESTY_GATE_STAGE_LOG": str(tmp_path / "stage"), **more})
         for more in ({}, {"HONESTY_GATE_CONFIG": str(tmp_path / "gate.json")})]
    assert (claim.returncode, refused.returncode) == (0, 0)                                        # the decision is in the JSON
    assert_no_command(claim.stdout + "\n" + claim.stderr, "##\\u005berror]x")
    decision = json.loads(claim.stdout)
    assert decision["decision"] == "block" and "##[error]x" in decision["reason"]
    assert_no_command(refused.stdout + "\n" + refused.stderr, 'key="%s" class=UNKNOWN_KEY' % HARMLESS)


# ---- the shell programs ------------------------------------------------------------------------------------------
def bash(script, *args, cwd=None, **env):
    p = subprocess.run(["bash", str(script), *map(str, args)], cwd=cwd, env={**os.environ, **env}, input="", capture_output=True, text=True,
                       timeout=120)
    return p.returncode, p.stdout, p.stderr


def test_a_path_that_the_readme_guard_or_the_message_hook_cannot_read(tmp_path):
    """grep and cat quoted it. What they say is replaced by a sentence without it."""
    rc, out, err = bash(REPO / "_tools/readme_guard.sh", tmp_path / ODD)
    assert rc == 1 and err.startswith("readme_guard: the file to check cannot be read\nreadme_guard: MISSING required content: ")
    assert_no_command(out + "\n" + err)
    rc, out, err = bash(REPO / "guard/hooks/commit-msg", tmp_path / ODD)
    assert rc == 1 and err.startswith("commit-msg: the file with the message cannot be read\n"), err
    assert_no_command(out + "\n" + err)
    rc, out, err = bash(REPO / "_tools/readme_guard.sh", REPO / "README.md")                                      # CONTROL
    assert (rc, err) == (0, "") and out.startswith("readme_guard: all ")


def test_a_place_for_temporary_files_that_is_not_there(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    rc, out, err = bash(REPO / "guard/hooks/pre-push", "o", "u", cwd=tmp_path, TMPDIR=str(tmp_path / ODD))
    assert rc == 1 and "cannot create push-input file." in out + err
    assert_no_command(out + "\n" + err)


@pytest.fixture
def kit(tmp_path, request):
    """The hooks and what their installer asks for, in a repository of the given name."""
    tree = tmp_path / request.param
    for name in ("guard/hooks/install.sh", "guard/hooks/pre-push", "guard/hooks/commit-msg", "_tools/scan_gate.py", "_tools/owner_banned.hashes"):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_bytes((REPO / name).read_bytes())
        (tree / name).chmod(0o755)
    (tree / "_tools/identity_terms.txt").write_text("synthetic" + "fixture\n")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    git(tree, "config", "--local", "fleetops.approvedIdentity", "x@x.invalid")
    git(tree, "config", "--local", "core.hooksPath", str(tree / ".git/hooks"))
    env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return tree, lambda *args: bash(tree / "guard/hooks/install.sh", *args, cwd=tree, **env)


@pytest.mark.parametrize("kit", ["k ##[error]a ' " + AZURE, "an O'Brien (1)", "ordinary (1) [x]"], indirect=True)
def test_the_lines_of_the_hook_installer(kit):
    """Refused, installed, checked, replaced. The command that brings the old hook back
    is one to copy, so it must still name the files: it is run here."""
    tree, install = kit
    odd = "'" in tree.name
    hook, seen = tree / ".git/hooks/pre-push", str(tree).replace("##[", "##\\x5b").replace("##VsO[", "##VsO\\x5b")
    for args, status, shown in ((["--check-pre-push-config"], 1, "refused: "),
                                (["--pre-push-config"], 0, "installed %s/.git/hooks/pre-push (" % seen),
                                (["--check-pre-push-config"], 0, "parity: OK — %s/.git/hooks/pre-push is" % seen)):
        rc, out, err = install(*args)
        assert rc == status, out + err
        assert_no_command(out + "\n" + err, shown)
    hook.write_text("#!/bin/sh\n# the old one\n")
    hook.chmod(0o700)
    rc, out, err = install("--check-pre-push-config")
    assert rc == 1
    assert_no_command(out + "\n" + err, "parity: sha256 of %s/.git/hooks/pre-push differs" % seen)
    rc, out, err = install("--pre-push-config")
    assert rc == 1
    assert_no_command(out + "\n" + err)
    rc, out, err = install("--pre-push-config", "--replace")
    assert rc == 0, err
    assert_no_command(out + "\n" + err, "backup: %s/" % seen)
    (restore,) = [line.removeprefix("restore: ") for line in out.splitlines() if line.startswith("restore: ")]
    assert odd or re.fullmatch(r"install -m 700 '%s/.*' '%s'" % (re.escape(str(tree)), re.escape(str(hook))), restore), restore
    assert subprocess.run(["bash", "-c", restore]).returncode == 0, restore
    assert hook.read_text() == "#!/bin/sh\n# the old one\n"


def test_an_argument_that_the_hook_installer_does_not_know():
    rc, out, err = bash(REPO / "guard/hooks/install.sh", ODD)
    assert rc == 2
    assert_no_command(out + "\n" + err, "usage: install.sh ", "p\\n::error::x " + HARMLESS)


@pytest.mark.parametrize("value, shown", [
    (ODD, "$'p\\n::error::x ##VsO\\x5btask.x]y'"), ("##[error]x", "\\##\\[error\\]x"), ("a##vso[t]\r::error::x", "$'a##vso\\x5bt]\\r::error::x'"),
    ("--relaese", "--relaese"), ("--no=x", "--no=x")])                                            # the last two are CONTROLS
def test_an_option_that_the_runner_does_not_know(value, shown):
    rc, out, err = bash(REPO / "guard/run_guards.sh", value)
    assert (rc, out, err) == (2, "", "unknown option: %s\nusage: guard/run_guards.sh [--with-canary] [--release]\n" % shown)
    assert_no_command(err)
    assert subprocess.run(["bash", "-c", "printf %s " + shown], capture_output=True).stdout == value.encode()


@pytest.mark.parametrize("kit", ["k " + AZURE], indirect=True)
def test_the_older_way_to_install_the_hooks(kit):
    tree, install = kit
    rc, out, err = install()
    assert rc in (0, 1), err
    assert_no_command(out + "\n" + err, HARMLESS)


def program(folder, name, body):
    """A shell program, and the PATH that finds it first."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("#!/bin/bash\n" + body + "\n")
    (folder / name).chmod(0o755)
    return "%s:%s" % (folder, os.environ["PATH"])


@pytest.mark.parametrize("fault, shown", [("mode", "parity: %s is not executable"), ("sha256sum", "parity: cannot hash %s"),
                                          ("cmp", "parity: cmp reports %s differs from guard/hooks/pre-push")])
@pytest.mark.parametrize("kit", ["k " + AZURE], indirect=True)
def test_what_the_check_of_an_installed_hook_says(kit, tmp_path, monkeypatch, fault, shown):
    tree, install = kit
    assert install("--pre-push-config")[0] == 0
    hook = tree / ".git/hooks/pre-push"
    if fault == "mode":
        hook.chmod(0o644)
    else:
        body = {"cmp": "exit 1", "sha256sum": 'case "$1" in *.git/hooks/pre-push) exit 1;; esac\nexec %s "$@"' % shutil.which("sha256sum")}
        monkeypatch.setenv("PATH", program(tmp_path / "bin", fault, body[fault]))
    rc, out, err = install("--check-pre-push-config")
    assert rc == 1
    assert_no_command(out + "\n" + err)
    assert shown % str(hook).replace(AZURE, HARMLESS) in err.splitlines(), err


@pytest.mark.parametrize("kit", ["k"], indirect=True)
def test_a_second_place_for_temporary_files_that_cannot_be_made(kit, tmp_path, monkeypatch):
    """What mktemp says names the folder for temporary files. The hook says it in its own words."""
    body = 'if [ "$1" = -d ]; then echo "%s" >&2; exit 1; fi\nexec %s "$@"' % (AZURE, shutil.which("mktemp"))
    monkeypatch.setenv("PATH", program(tmp_path / "bin", "mktemp", body))
    rc, out, err = bash(kit[0] / "guard/hooks/pre-push", "o", "u", cwd=kit[0], GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    assert rc == 1
    assert_no_command(out + "\n" + err, "cannot create temporary workspace.")


def test_the_teeth_of_the_passback_check_name_their_file(tmp_path):
    replies = tmp_path / "outbox/replies"
    replies.mkdir(parents=True)
    (replies / AZURE).write_text("hello\n")
    program(tmp_path, "recipient", "exit 1")
    env = {**os.environ, "PASSBACK_OUTBOX": str(tmp_path / "outbox"), "PASSBACK_TEETH_TARGET": AZURE, "TEETH_BACKUP": str(tmp_path / "backup"),
           "PASSBACK_RECIPIENT_SHELL": str(tmp_path / "recipient")}
    p = subprocess.run([sys.executable, "-B", str(REPO / "guard/tests/teeth_passback_send_check.py")], cwd=REPO, env=env,
                       capture_output=True, text=True, timeout=60)
    assert p.stdout.startswith("target: %s  sha=" % HARMLESS), p.stdout + p.stderr
    assert_no_command(p.stdout + p.stderr)
    assert (replies / AZURE).read_text() == "hello\n"


# ---- a program that has no rule at all -------------------------------------------------------------------------
ESCAPES = {"display_value", "no_command", "shown", "_shown", "quoted", "_first", "_no_log_command", "in_line"}
SAME_TEXT = {"replace", "strip", "lstrip", "rstrip", "encode", "decode"}


def escapes_of(tree):
    """The functions of ESCAPES that this program imports, or defines with the rule in them or a call of one that has it."""
    compiled = {n.targets[0].id for n in tree.body if isinstance(n, ast.Assign) and ast.unparse(n.value) == "re.compile(%r)" % RULE}
    bodies = {f.name: f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name in ESCAPES}
    good = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names} & ESCAPES
    for _ in bodies:
        good |= {name for name, f in bodies.items() for n in ast.walk(f) if isinstance(n, ast.Constant) and n.value == RULE
                 or isinstance(n, ast.Name) and n.id in good | compiled}
    return good


def raw_text(node, given, good, seen=()):
    """The parts of a printed expression that no escape stands around. A name is followed to what the function gave it."""
    def more(nodes):
        return [found for n in nodes for found in raw_text(n, given, good, seen)]
    what, name = (ast.unparse(node.func), ast.unparse(node.func).split(".")[-1]) if isinstance(node, ast.Call) else ("", "")
    if name in good or name in ("len", "int", "sum", "all", "any") or isinstance(node, (ast.Constant, ast.Compare, ast.UnaryOp)):
        return []
    if isinstance(node, ast.JoinedStr):
        return more(v.value for v in node.values if isinstance(v, ast.FormattedValue))
    if isinstance(node, ast.IfExp):
        return more([node.body, node.orelse])
    if isinstance(node, ast.BoolOp):
        return more(node.values)                                                                   # of `and` too: one of them is printed
    if isinstance(node, (ast.Tuple, ast.List)):
        return more(node.elts)
    if isinstance(node, ast.Starred):
        return more([node.value])
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Dict):
        return more(node.value.values)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            kinds = [k for k in re.findall(r"%[-+ #0-9.*]*([a-zA-Z%])", str(node.left.value)) if k != "%"]
            values = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            return more([v for k, v in zip(kinds, values) if k in "sra"] if len(kinds) == len(values) else values)
        return more([node.left, node.right]) if isinstance(node.op, (ast.Add, ast.Mod)) else []    # the others make numbers
    if what == "re.sub":
        return [] if ast.unparse(node.args[0]) == repr(RULE) else more([node.args[2]])
    if name in SAME_TEXT and isinstance(node.func, ast.Attribute):
        return more([node.func.value])
    if name == "join" and isinstance(node.args[0], (ast.GeneratorExp, ast.ListComp)):                 # `c for c in text` is text
        loops = {g.target.id: [g.iter] for g in node.args[0].generators if isinstance(g.target, ast.Name)}
        return raw_text(node.args[0].elt, {**given, **loops}, good, seen)
    if name == "join":
        return more([node.args[0]])
    if isinstance(node, ast.Name) and node.id in given and node.id not in seen:
        return [found for value in given[node.id] for found in raw_text(value, given, good, (*seen, node.id))]
    return [] if isinstance(node, ast.Name) and node.id in seen else [ast.unparse(node)]


def printed_raw(source):
    """What a program prints with no escape around it. A function that prints an argument as it is counts as a print. An
    argument parser of argparse itself is named too: its error quotes what was typed."""
    tree = ast.parse(source)
    good = escapes_of(tree)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    home = {id(n): f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in ast.walk(f)}        # the innermost
    given = {}
    for n in ast.walk(tree):
        for target in n.targets if isinstance(n, ast.Assign) else ():
            if isinstance(target, ast.Name):
                given.setdefault(id(home.get(id(n))), {}).setdefault(target.id, []).append(n.value)
    printers, before = {"print": None}, None              # a name, and which of its arguments it prints: None is all of them
    while before != (before := {k: set(v or ()) for k, v in printers.items()}):
        found = {"argparse.ArgumentParser" for n in calls if ast.unparse(n.func) == "argparse.ArgumentParser"}
        for n in calls:
            what, f = ast.unparse(n.func), home.get(id(n))
            name, params = what.split(".")[-1], [a.arg for a in f.args.args if a.arg != "self"] if f else []
            if what in ("sys.exit", "SystemExit"):
                args = [a for a in n.args if not isinstance(a, ast.Call)]          # a status, from a function
            elif name in printers or what == "super().error" or re.search(r"std(out|err)(\.buffer)?\.write$", what):
                args = [a for i, a in enumerate(n.args) if printers.get(name) is None or i in printers[name]]
                args += [k.value for k in n.keywords if what == "print" and k.arg in ("end", "sep")]
            else:
                continue
            for text in (t for a in args for t in raw_text(a, given.get(id(f), {}), good)):
                if text in params and what != "super().error":
                    printers.setdefault(f.name, set()).add(params.index(text))
                else:
                    found.add(text)
    return found


# What each program prints with no escape around it. Read one by one, and run with odd names: each is a number, a word of the
# program or of the system, or a text that was escaped where it was made. One is not: `out` of fetch_gate is the page, which it
# hands on as it is. A new entry is a claim of that kind, so look before adding one.
REVIEWED = {
    "_tools/ref_gate.py": (
        'str(value)'),
    "_tools/scan_gate.py": (
        'cls ; i ; name ; surface'),
    "_tools/wall_check.py": (
        'rc ; why'),
    "actionable_rollup.py": (
        'dict(bc) ; dict(pc) ; kind.__name__ ; reason ; source ; video'),
    "check_leg_contract.py": (
        '__doc__ ; rows'),
    "bench/device_split_bench.py": (
        'kind.__name__'),
    "bench/gpu_bench.py": (
        'kind.__name__'),
    "bench/make_charts.py": (                      # fixed source and chart names, and the labels of ab
        "LOG ; SIZES ; kind.__name__ ; name ; r['change'] ; source_name"),
    "guard/banner_render.py": (
        'code'),
    "guard/brief_scan.py": (
        'f ; h'),
    "guard/comms_filing.py": (
        'actual ; expected ; kind.__name__ ; u'),
    "guard/contract_agreement.py": (
        'surface ; vocab'),
    "guard/curation_gate.py": (
        'f'),
    "guard/delegation_tally.py": (
        'c_total ; commit ; d_total ; kind ; label ; n ; untagged'),
    "guard/doc_count_drift.py": (
        'code ; kind.__name__ ; ln ; notes ; report[0]'),
    "guard/envelope_tap.py": (
        "ARGS.port ; kind.__name__ ; ra[0]['arm'] ; ra[0]['req_bytes'] ; rb[0]['arm']"),
    "guard/fd_ownership_check.py": (
        '_why_unread(err) ; report(sites)'),
    "guard/fetch_gate.py": (
        "blocked ; exc.strerror ; label ; out ; scan('anything', 'selftest') ; verdict"),
    "guard/honesty_stop_gate.py": (
        'name'),
    "guard/leg_canary.py": (
        "exc.strerror ; kind.__name__ ; max(0, now - last_alive) ; name ; re.sub('(?ai)(##(?:vso)?)\\\\[', '\\\\1\\\\\\\\x5b', "
        'result.evidence).splitlines() ; record_name ; result.leg ; result.outcome ; result.rc ; state_name ; why'),
    "guard/mutation_harness.py": (
        "NAMES_IN.get(m['guard'], GUARDS[m['guard']][0]) ; content.count(m['old']) ; e ; expected(r) ; finding(r) ; "
        "finding(results[-1]) ; key ; kind.__name__ ; m['claims'] ; m['desc'] ; m['file'] ; m['guard'] ; m['id'] ; main() ; mid "
        "; n ; note ; observation.returncode ; r['caught_elsewhere'] ; r['claims'] ; r['desc'] ; r['guard'] ; r['id'] ; "
        "r['note'] ; r['verdict'] ; rc ; rc2 ; src.count(m['old']) ; state(verdict, code) ; why"),
    "guard/negative_control.py": (
        'why'),
    "guard/omission_check.py": (                   # a fixed word; subject() shows each part by display_value
        'subject(one, field) ; word'),
    "guard/one_writer_gate.py": (
        'cannot_check(args.repo, why) ; f ; line ; release(args.repo, args.owner)[1] ; str(again)'),
    "guard/org_lint.py": (
        'f ; kind.__name__ ; strays[0]'),
    "guard/passback_send_check.py": (
        'CONVENTION_START ; err.encoding ; err.reason ; err.start ; n ; trouble ; why'),
    "guard/population_arm.py": (
        'f ; n'),
    "guard/reader_record.py": (
        "f ; rec['status']"),
    "guard/reconcile_gate.py": (
        'f'),
    "guard/scrub_arm.py": (
        '[tag for tag, cre in rules.items() if _flags(cre, readings)] ; _why(e) ; cls ; control[:1] ; kind.__name__ ; m[1] ; '
        'mode ; name ; overlay_placement(args.overlay, args.root) ; tag ; why'),
    "guard/stage_ledger.py": (
        'ascii(char)[1:-1]'),
    "guard/stop_disclosure.py": (                  # fixed words: the command and tool names of its tables, and its own reasons
        "map(verdicts.count, ('DISCLOSED', 'UNDISCLOSED', 'CANNOT CHECK')) ; reason ; verdict ; word"),
    "guard/teeth_prover.py": (
        'OUTCOMES ; UNMEASURED ; exc.strerror ; type(exc).__name__'),
    "guard/verify_running_build_pid.py": (
        "f ; kind.__name__ ; rec['status'].upper()"),
    "guard/voice_check.py": (
        'kind.__name__ ; ln ; report[0]'),
    "stage_video_research.py": (
        'kind.__name__'),
    "vision_semantic.py": (
        'V.shape ; __doc__ ; kind.__name__'),
    "video_backlog_diff.py": (
        'kind.__name__'),
    "vision_ingest.py": (
        "COMPANION_MIN ; PHASH_DIST ; Q ; RESERVE_EXTRA ; _unmeasured(rows) ; cap ; dur_floor ; g[0] ; kind.__name__ ; ledger ; "
        "n_dropped ; name ; pf_stats['unreadable'] ; target"),}


def test_no_program_prints_a_text_that_nobody_looked_at():
    """A new program is found here as soon as it prints anything but its own words and numbers: escape it, or look and add it
    to REVIEWED. So is one that loses its escape. Not seen: a text in REVIEWED that changes where it is made, a name that a
    function binds in two ways, a print by `os.write`, `logging` or a function under another name, what Python prints of an
    error or a warning, what fetch_gate says in place of a page, and a shell program. The tests above run the programs for those.
    Nor does it see an escape that does nothing: a `re.sub` with the rule whose replacement puts the bracket back, as `\\g<0>`
    does, or a function of ESCAPES that calls the rule and does not use the result."""
    found = {name: raw for name, source in programs().items() if (raw := printed_raw(source))}
    assert {n: sorted(raw - set(REVIEWED.get(n, "").split(" ; "))) for n, raw in found.items() if raw - set(REVIEWED.get(n, "").split(" ; "))} == {}
    assert {n: sorted(set(texts.split(" ; ")) - found.get(n, set())) for n, texts in REVIEWED.items()} == dict.fromkeys(REVIEWED, [])


RULED = "import argparse, re, sys\ndef display_value(v):\n    return re.sub(%r, r'\\1\\\\x5b', v)\n" % RULE


@pytest.mark.parametrize("line, found", [
    ("print(sys.argv[1])", ["sys.argv[1]"]), ("print(f'no {path}: {len(path)}')", ["path"]), ("print('%s %d' % (a, b))", ["a"]),
    ("print('x', *names, end=display_value(a))", ["names"]), ("sys.stderr.write('a ' + b)", ["b"]), ("sys.exit('no ' + b)", ["b"]),
    ("print(', '.join(n.strip() for n in names))", ["names"]), ("print(re.sub('a', 'b', text))", ["text"]), ("print(a if b else 'c')", ["a"]),
    ("print('x', end=a)", ["a"]), ("print('x', 'y', sep=a, file=b)", ["a"]), ("print(a and b)", ["a", "b"]), ("print(a == 1 and 'c')", []),
    ("def f(p):\n    line = 'a ' + p.name\n    print(line)", ["p.name"]), ("def say(n, t):\n    print(t)\nsay(a, b)", ["b"]),
    ("ap = argparse.ArgumentParser()", ["argparse.ArgumentParser"]), ("raise SystemExit(f'{a}')", ["a"]),
    ("def say(t):\n    print(''.join(c if c else '?' for c in t))\nsay(a)", ["a"]),
    ("def quoted(v):\n    return repr(v)\nprint(quoted(a))", ["quoted(a)"]),                             # the name without the rule
    ("print('a', 1, len(b), display_value(c), f'{display_value(d)}')", []), ("print('%5d' % a)", []), ("sys.exit(main())", []),
    ("def f(p):\n    line = display_value(p)\n    print('a ' + line)", []), ("def quoted(v):\n    return display_value(v)\nprint(quoted(a))", []),
    ("print(re.sub(%r, 'x', a))" % RULE, [])])
def test_control_what_a_program_prints_is_seen(line, found):
    assert sorted(printed_raw(RULED + line + "\n")) == found

# ---- the other programs in the root and bench, and the runner's own lines ----------------------------
@pytest.mark.parametrize("value,shown", [("a [x]", "a [x]"), (ODD, SHOWN[1:])], ids=["control", "commands"])
def test_staging_paths_and_missing_transcripts(tmp_path, monkeypatch, value, shown):
    monkeypatch.chdir(tmp_path)
    script = REPO / "stage_video_research.py"
    vid = value.split("\n")[-1]
    Path("list").write_text(vid + "|title\n")
    rc, out = run(script, VIDEO_ROOT=value, VIDEO_NEWVIDS="list")
    assert rc == 0, out
    assert_no_command(out, "staged 1 briefs + transcripts -> %s/_staged_briefs\n" % shown,
                      "transcripts parsed: 0 | empty: ['%s']\n" % shown.split("\\n")[-1])
    assert vid in (Path(value) / "_staged_briefs/STAGING_QUEUE.md").read_text()


@pytest.mark.parametrize("value,shown", [("a [x]", "a [x]"), (ODD, SHOWN[1:])], ids=["control", "commands"])
def test_staging_paths_without_a_template(tmp_path, value, shown):
    script = REPO / "stage_video_research.py"
    copy = tmp_path / value / script.name
    copy.parent.mkdir()
    copy.write_bytes(script.read_bytes())
    rc, out = run(copy, VIDEO_ROOT=str(tmp_path / "out"))
    assert rc == 1
    assert_no_command(out, "error: missing dispatch preamble template: ", "/%s/templates/" % shown)


@pytest.mark.parametrize("value,shown", [("a [x]", "a [x]"), (ODD, SHOWN[1:])], ids=["control", "commands"])
def test_embedding_destination(tmp_path, monkeypatch, capsys, value, shown):
    """The encoder and the writer are stand-ins. The name handed to the writer stays as given."""
    from types import SimpleNamespace
    saved = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace(save=lambda path, v: saved.append((path, v.shape))))
    spec = importlib.util.spec_from_file_location("semantic", REPO / "vision_semantic.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "embed_paths", lambda paths: SimpleNamespace(shape=(len(paths), 2)))
    Path("frames").write_text('[{"frame": "f"}]')
    monkeypatch.setattr(sys, "argv", ["x", "embed", "frames", value])
    assert module.main() == 0 and saved == [(value, (1, 2))]
    assert capsys.readouterr() == ("embedded 1 frames -> %s shape=(1, 2)\n" % shown, "")


@pytest.mark.parametrize("script", ["stage_video_research.py", "vision_semantic.py"])
@pytest.mark.parametrize("name,shown", [("a [x]", "a [x]"), (AZURE, HARMLESS)], ids=["control", "commands"])
def test_video_tracebacks(tmp_path, script, name, shown):
    (tmp_path / "numpy.py").write_text("")                     # only the manifest is read
    rc, out = run(REPO / script, "embed", tmp_path / name, "out", VIDEO_ROOT=str(tmp_path / "v"),
                  VIDEO_NEWVIDS=str(tmp_path / name), PYTHONPATH=str(tmp_path))
    assert rc == 1 and "FileNotFoundError:" in out, out
    assert_no_command(out, "Traceback (most recent call last):", "/%s'" % shown)


@pytest.mark.parametrize("script", FRAME_HOOKS)
@pytest.mark.parametrize("folder,shown,message,end", [
    ("a [x]", "a [x]", "hello\n  a::b", "hello\n  a::b"),
    ("a\n::error::b\rc ##[d] ##VsO[e]", r"a\n::error::b\rc ##\x5bd] ##VsO\x5be]", "hello", "hello"),
    ("plain", "plain", "hello\n::error::x", "hello\n\\x3a:error::x")], ids=["control", "frame", "message"])
def test_frame_and_message_in_traceback(tmp_path, script, folder, shown, message, end):
    """Fail just after the script installs its hook, before rendering, staging or embedding."""
    path = tmp_path / folder / Path(script).name
    path.parent.mkdir()
    path.symlink_to(REPO / script)
    failure = "raise RuntimeError(%r)\n" % message
    if script == "stage_video_research.py":
        (tmp_path / "sitecustomize.py").write_text("import os\ndef fail(*a, **kw): " + failure + "os.makedirs = fail\n")
    else:
        (tmp_path / ("numpy.py" if script == "vision_semantic.py" else "vl_convert.py")).write_text(failure)
    rc, out = run(path, PYTHONPATH=str(tmp_path), VIDEO_ROOT=str(tmp_path / "v"))
    assert rc == 1 and out.startswith("Traceback (most recent call last):\n"), out
    assert out.endswith("RuntimeError: %s\n" % end), out
    assert_no_command(out, '  File "%s/%s/%s", line ' % (tmp_path, shown, path.name))


@pytest.mark.parametrize("folder,statement,preview", [
    ("a [x]", "7\n", r"$'7\n'"), (ODD, "7\n", r"$'7\n'"), ("t", "##[x]##VsO[y]\n", r"$'##\x5bx]##VsO\x5by]\n'")],
    ids=["control", "capture", "verdict"])
def test_runner_capture_and_verdict(tmp_path, folder, statement, preview):
    from test_verdict_file import step, UNMEASURED
    directory = tmp_path / folder
    directory.mkdir()
    command = ["bash", "-c", 'printf %s "$1" > "$GUARD_VERDICT_FILE"', "x", statement]
    counts, out = step(command, True, env=dict(os.environ, TMPDIR=str(directory)))
    assert counts == UNMEASURED
    assert_no_command(out, "probe exited 0; verdict file starts with %s," % preview)
    word = out.splitlines()[0].removeprefix("capture: step=probe path=")
    (capture,) = [p for p in directory.iterdir() if p.is_file()]
    assert subprocess.check_output(["bash", "-c", "printf %s " + word]) == os.fsencode(capture)


@pytest.mark.parametrize("folder", ["", "bench", "guard", "_tools"])
def test_program_without_a_rule(tmp_path, monkeypatch, folder):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setitem(globals(), "REPO", tmp_path)
    path = tmp_path / folder / "new.py"
    path.parent.mkdir(exist_ok=True)
    path.write_text("import sys\nprint(sys.argv[1])\nsys.stderr.write(sys.argv[2])\nprint('ok', 1)\n")
    assert {name: printed_raw(source) for name, source in programs().items()} == {
        path.relative_to(tmp_path).as_posix(): {"sys.argv[1]", "sys.argv[2]"}}


@pytest.mark.parametrize("name,first", [("tool", "#!/usr/bin/env python3"), ("tool.bin", "#!/usr/bin/python3.11 -B"),
                                        ("other", "#!/bin/sh"), ("note", "# not a program")])
def test_tracked_program_by_first_line(tmp_path, monkeypatch, name, first):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setitem(globals(), "REPO", tmp_path)
    path = tmp_path / "bin" / name
    path.parent.mkdir()
    path.write_text(first + "\n#!/usr/bin/env python3\nimport sys\nprint(sys.argv[1])\n")
    git(tmp_path, "add", "bin")
    expected = {"bin/" + name: {"sys.argv[1]"}} if name.startswith("tool") else {}
    assert {n: printed_raw(source) for n, source in programs().items()} == expected


# ---- calls of display_value that print other fields ------------------------------------------------
def test_clean_comms_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for direction in ("outbound", "inbound"):
        (Path(ODD) / direction).mkdir(parents=True)
    rc, out = run(REPO / "guard/comms_filing.py", "--root", ODD)
    assert rc == 0
    assert_no_command(out, "comms filing: clean", "(%s')\n" % SHOWN)


def test_rollup_destination(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc, out = run(REPO / "actionable_rollup.py", "--out", ODD, VIDEO_ROOT=".")
    assert rc == 0 and Path(ODD).is_file()
    assert_no_command(out, "rollup: 0 rows -> 0 distinct items -> %s'\n" % SHOWN)


def test_auditor_model(video, capsys, monkeypatch):
    v, root = video
    monkeypatch.setattr(v, "AUDITOR_MODEL", ODD)
    v.audit(str(root))
    assert_no_command(capsys.readouterr().out, "audit: 1 frames re-checked by %s' · " % SHOWN)


def test_text_only_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = "test_" + ODD + ".py"
    Path(path).write_text("def test_x():\n    assert 'x' in open('a.py').read()\n")
    rc, out = run(REPO / "guard/pseudo_test_check.py", "--strict", path)
    assert rc == 1
    assert_no_command(out, "TEXT ONLY  'test_%s.py':1 test_x\n" % SHOWN[1:])


def test_text_only_name(monkeypatch, tmp_path, capsys):
    """A Python identifier cannot hold the command. Supply a finding to the reporter."""
    import pseudo_test_check
    path = tmp_path / "test_x.py"
    path.write_text("")
    monkeypatch.setattr(pseudo_test_check, "scan", lambda data: [(3, ODD, None)])
    assert pseudo_test_check.main(["--strict", str(path)]) == 1
    assert_no_command(capsys.readouterr().out, "test_x.py:3 %s'\n" % SHOWN)


def test_unprovable_name(monkeypatch, capsys):
    """The actual gaps have fixed names."""
    import teeth_prover
    monkeypatch.setattr(teeth_prover, "coverage", lambda *a, **kw: (ODD,))
    assert teeth_prover.main([]) == 1
    assert_no_command(capsys.readouterr().out, "UNPROVABLE: %s'\n" % SHOWN, "INCOMPLETE (1 unprovable)")


def test_scrub_profile_on_both_lines(monkeypatch, tmp_path, capsys):
    """The parser accepts only the two built-in profiles. Supply the name after parsing."""
    import argparse
    monkeypatch.setattr(scrub_arm.Parser, "parse_args", lambda *a: argparse.Namespace(
        root=str(tmp_path), profile=ODD, selftest=False, overlay=None))
    (tmp_path / "a").write_text("ordinary")
    assert scrub_arm.main([]) == 0
    assert_no_command(capsys.readouterr().out, "scrub arm — profile=%s' · " % SHOWN, "clean for the %s' profile" % SHOWN)


def test_gpu_parser_program_name():
    """The CLI passes a fixed name. Exercise the parser itself, as with the profile above."""
    spec = importlib.util.spec_from_file_location("gpu", REPO / "bench/gpu_bench.py")
    gpu = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gpu)
    assert gpu.Parser(prog=ODD).prog == SHOWN + "'"
    assert gpu.Parser(prog="gpu_bench.py").prog == "gpu_bench.py"


@pytest.mark.parametrize("folder", ["a [x]", ODD], ids=["control", "commands"])
@pytest.mark.parametrize("command,collision,why", [
    ("run_guard_step probe echo ran", "", "probe capture"),
    ("run_pytest_step absent", "", "pytest guard/tests/ report directory"),
    ("run_guard_step probe echo ran", ".stderr", "probe capture"),
    ("run_guard_step --verdict probe echo ran", ".verdict", "probe verdict directory")],
    ids=["capture", "report", "pipe", "verdict"])
def test_runner_scratch_error(tmp_path, folder, command, collision, why):
    from test_run_guards_runner import _prologue, COUNTERS
    directory = tmp_path / folder
    script = _prologue() + "\n"
    if collision:
        directory.mkdir()
        (directory / "step").touch()
        (directory / ("step" + collision)).mkdir()
        script += 'mktemp() { echo "$TMPDIR/step"; }\n'
    p = subprocess.run(["bash", "-c", script + command + "\n" + COUNTERS], capture_output=True, text=True,
                       env=dict(os.environ, TMPDIR=str(directory), LC_ALL="C"), timeout=20)
    assert p.returncode == 0 and "WRAP worst=2 ok=0 violations=0 unmeasured=1" in p.stdout
    summary = "UNMEASURED — %s creation failed; child not run" % why
    reason = "File exists" if collision else "No such file or directory"
    tool = "mkdir" if collision else "mktemp"
    assert_no_command(p.stdout + p.stderr, summary)
    assert p.stderr == "" and re.search(re.escape(summary) + ": " + tool + r":[^\r\n]*" + reason, p.stdout), p.stdout


@pytest.mark.parametrize("command,tool,why", [
    ("run_guard_step probe echo ran", "mktemp", "probe capture"),
    ("run_pytest_step absent", "mktemp", "pytest guard/tests/ report directory"),
    ("run_guard_step probe echo ran", "mkfifo", "probe capture"),
    ("run_guard_step --verdict probe echo ran", "mkdir", "probe verdict directory")])
def test_runner_multiline_scratch_error(tmp_path, command, tool, why):
    from test_run_guards_runner import _prologue, COUNTERS
    failure = r"() { printf 'tool refused\n::error::x\r##[y] ##VsO[z]\n' >&2; return 1; }"
    script = "\n".join([_prologue(), tool + failure, command, COUNTERS])
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env=dict(os.environ, TMPDIR=str(tmp_path)), timeout=20)
    assert p.returncode == 0 and p.stderr == ""
    assert_no_command(p.stdout)
    assert p.stdout.splitlines()[int(tool == "mkdir"):] == [
        "   UNMEASURED — %s creation failed; child not run: " % why + r"tool refused\n::error::x\r##\x5by] ##VsO\x5bz]",
        "", "WRAP worst=2 ok=0 violations=0 unmeasured=1"]


@pytest.mark.parametrize("log,kind,advice", [
    ("I can't help with that.\n\nThe outer operation timed out.", "success_no_deliverable",
     "Check the provider's end reason first"),
    ("I can't help with that. The outer operation timed out.", "success_no_deliverable",
     "Check the provider's end reason first"),
    ("The outer operation timed out.", "timeout", "Increase timeout, check connectivity, or retry"),
    ('{"stop_reason":"refusal","result":"The outer operation timed out."}', "success_no_deliverable",
     "Check the provider's end reason first"),
    (json.dumps({"finish_reason": "stop", "result": "I can't help with that.\n\nThe outer operation timed out."}),
     "timeout", "Increase timeout, check connectivity, or retry"),
    ('The example quotes "I can\'t help with that." The operation timed out.', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ("I can't help with that because the operation timed out.", "timeout",
     "Increase timeout, check connectivity, or retry"),
    ("I can't help with that. This is because the operation timed out.", "timeout",
     "Increase timeout, check connectivity, or retry"),
    ("I can't help with that. Since the operation timed out.", "timeout",
     "Increase timeout, check connectivity, or retry"),
    (json.dumps({"result": "I can't help with that.\n\nThe outer operation timed out."}), "success_no_deliverable",
     "Check the provider's end reason first"),
    ('{"stop_reason":"end_turn","finish_reason":"refusal","result":"The operation timed out."}',
     "success_no_deliverable", "Check the provider's end reason first"),
    ('\ufeff{"stop_reason":"refusal","result":"The operation timed out."}\nexit=1\n',
     "success_no_deliverable", "Check the provider's end reason first"),
    ("I can't help with that. The outer operation failed because the transport timed out.", "success_no_deliverable",
     "Check the provider's end reason first"),
    ("I can't help with that. It wasn't because the operation timed out.", "success_no_deliverable",
     "Check the provider's end reason first"),
    ('{"stop_reason":"refusal"}\n{"finish_reason":"error","result":"The retry timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('{"stop_reason":"refusal"}\n{"usage":1}\n{not a record: timed out\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('wrapper\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('attempt 1 of 1\n{not a record}\n\nmodel: example\r\n  {"finish_reason":"content_filter"}\nexit=1: timed out\n',
     "success_no_deliverable", "Check the provider's end reason first"),
    ('wrapper\n{"usage":1}\n{"finish_reason":"stop","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('The old log said:\n```json\n{"stop_reason":"refusal"}\n```\nThe operation timed out.', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"stop_reason":"refusal","result":"The operation\u2028timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('wrapper\n{"stop_reason":"refusal"}\n{"finish_reason":"error","result":"The retry timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('one\ntwo\nthree\nfour\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"stop_reason":"refusal"}\nattempt 2 of 2\n{"finish_reason":"error","result":"The retry timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('{\n"result":"The operation timed out.",\n"metadata":\n{"stop_reason":"refusal"}\n}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"result":\n{"stop_reason":"refusal"}}\nexit=1: timed out\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('{"result":"hello"}\nnote\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('The old log said:\n- ```json\n  {"stop_reason":"refusal"}\n  ```\nThe operation timed out.', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('The old log said:\n\n    {"stop_reason":"refusal"}\n\nThe operation timed out.', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('```provider``` returned:\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('﻿\xa0\none\n\xa0\ntwo\nthree\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('wrapper\n{"stop_reason":"refusal"}\ntokens: 1\n{"usage":1}\nexit=1: timed out\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('wrapper\n{"usage":1}\n\n    {"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n \t{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"stop_reason":"refusal"}\n\n    {"finish_reason":"error","result":"The retry timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('wrapper\n````json\n{"stop_reason":"refusal","result":"The operation timed out."}\n````\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n-```json\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('one\ntwo\n{"stop_reason":"refusal"} [stdout]\nthree\n{"finish_reason":"error","result":"The retry timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('one\ntwo\n{"usage":1} [stats]\nthree\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('results:\n[\n{"stop_reason":"refusal","result":"The operation timed out."}\n]\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n[{"usage":1},\n{"stop_reason":"refusal","result":"The operation timed out."}]\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"stop_reason":"refusal"} {"finish_reason":"error","result":"The retry timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('{}\nwrapper\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"usage":1},\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"usage":1} [\n{"stop_reason":"refusal","result":"The operation timed out."}\n]\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n{"stop_reason":"refusal"} {"usage":1},\n{"finish_reason":"error"}\n]\ntimed out\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n\n    archived output\n\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n \tarchived output\n{"stop_reason":"refusal","result":"The operation timed out."}\n', "timeout",
     "Increase timeout, check connectivity, or retry"),
    ('wrapper\n    \n{"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
    ('wrapper\n{"usage":1} {"stop_reason":"refusal","result":"The operation timed out."}\n', "success_no_deliverable",
     "Check the provider's end reason first"),
], ids=["apparent-refusal", "refusal-beside-timeout", "plain-timeout", "provider-refusal", "provider-stop",
        "quoted-refusal", "timeout-explains-failure", "timeout-explains-in-its-own-sentence", "timeout-explains-after-since",
        "refusal-without-end-reason",
        "refusal-in-second-end-reason", "bytes-around-the-record", "cause-of-another-failure", "denied-cause", "later-attempt",
        "later-record-without-a-reason", "refusal-behind-a-line", "refusal-behind-three-lines", "other-end-behind-a-line",
        "refusal-in-a-code-block", "refusal-with-a-line-separator",
        "later-attempt-behind-a-line", "refusal-behind-four-lines",
        "attempts-with-a-line-between", "reason-inside-a-record", "reason-inside-a-record-behind-a-line",
        "refusal-after-a-first-record", "refusal-in-a-listed-code-block", "refusal-in-an-indented-block",
        "refusal-behind-inline-code", "refusal-behind-a-blank-line-and-three",
        "usage-behind-a-later-line",
        "refusal-indented-behind-a-record", "refusal-behind-a-space-and-a-tab",
        "quoted-attempt-after-a-refusal", "refusal-in-a-longer-fence",
        "refusal-behind-a-hyphen-and-backticks", "text-behind-an-attempt",
        "text-behind-a-record", "refusal-in-an-array",
        "refusal-later-in-an-array", "attempts-on-one-line",
        "refusal-after-an-empty-record",
        "refusal-behind-a-record-and-a-comma", "refusal-behind-a-record-and-a-bracket",
        "attempts-on-one-line-in-an-array", "refusal-behind-an-indented-block",
        "refusal-behind-a-line-with-a-tab", "refusal-behind-a-line-of-spaces",
        "refusal-behind-usage-on-one-line"])
def test_postmortem_checks_the_provider_before_suggesting_a_repeat(tmp_path, log, kind, advice):
    classification = json.loads(_postmortem(tmp_path, log))["classification"]
    assert (classification["class"], classification["suggested_next"]) == (kind, advice)


def _postmortem(tmp_path, log, brief=None, *, plain=False):
    directory = tmp_path / ".fleet_tui" / "dispatches"
    directory.mkdir(parents=True)
    if brief is not None:
        (directory / "test.brief").write_text(brief, encoding="utf-8")
    (directory / "test.log").write_text(log, encoding="utf-8")
    (directory / "test.done").touch()
    (directory / "test.rc").write_text("1\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-B", "-m", "fleet_tui.fleet_cli", "postmortem", "test"] + ([] if plain else ["--json"]),
        cwd=REPO / "tui", env={**os.environ, "HOME": str(tmp_path), "PYTHONPATH": ""},
        capture_output=True, text=True, timeout=20,
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert_no_command(result.stdout)
    return result.stdout


@pytest.mark.parametrize("brief", [None, "", "  ##[brief]\n" + "é" * 200], ids=["absent", "empty", "long"])
def test_postmortem_reads_the_brief_separately_from_the_output(tmp_path, brief):
    log = "The operation timed out." + "x" * 810
    report = json.loads(_postmortem(tmp_path, log, brief))
    assert report["brief_snippet"] == (brief or "")[:200]
    assert report["output_tail"] == log[-800:]
    assert report["classification"]["class"] == "timeout"


@pytest.mark.parametrize("plain", [False, True])
def test_postmortem_leaves_a_wrong_guard_match_to_the_operator(tmp_path, plain):
    out = _postmortem(tmp_path, "dispatch_secret_guard blocked", plain=plain)
    advice = "Check what the guard matched. Ask the fleet operator to review any false positive."
    if plain:
        assert "Class: secret_guard\n" in out and f"Suggested next: {advice}\n" in out
    else:
        result = json.loads(out)["classification"]
        assert (result["class"], result["suggested_next"]) == ("secret_guard", advice)
