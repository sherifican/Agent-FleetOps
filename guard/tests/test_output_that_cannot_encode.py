"""The answer of a program does not depend on what its output can print.

With an ASCII output most guards ended with a UnicodeEncodeError at the em dash in their own message. Python
ends such a program with status 1, which is their status for a violation, so a clean tree read as one. Each
program is run here through its command: a clean and a violating input with an output that is ASCII, and an
input with a name or a text that is not UTF-8 with an output that is UTF-8. ROWS says what each must answer.

This covers the default error handlers. A handler that the caller names in PYTHONIOENCODING is replaced; only the
four programs that print a name as it is keep utf-8 with surrogateescape.

Every .py file in guard/ and _tools/ needs a row, or a reason in WITHOUT_ROW: the last test asks for it.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import NamedTuple

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "guard"))
import mutation_harness as harness  # noqa: E402

UTF8 = {"LC_ALL": "C.UTF-8", "PYTHONUTF8": "0", "PYTHONIOENCODING": "utf-8:strict"}
ASCII = dict(UTF8, PYTHONIOENCODING="ascii:strict")
# What a cron job or a container without a locale has when somebody also turned Python's UTF-8 mode off.
C_LOCALE = {"LC_ALL": "C", "PYTHONUTF8": "0"}
PRIVATE = "10." + "1.2.3"                            # in two parts, so that this file is no finding itself


class Run(NamedTuple):
    status: int
    finding: str                                     # a text of the answer, ASCII, whole in one line
    args: tuple = ()
    env: dict = {}
    stdin: bytes = b""
    tree: Path = REPO                                # whose copy of the program runs


def put(path, data):
    path = Path(os.fsdecode(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def odd(name):
    """A name with a byte that is not UTF-8 where `%` stands."""
    return os.fsdecode(os.fsencode(name).replace(b"%", b"\xff"))


def a_git_repository(path, *messages):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    for who in ("AUTHOR", "COMMITTER"):
        env.update({"GIT_%s_NAME" % who: "t", "GIT_%s_EMAIL" % who: "t@t.invalid",
                    "GIT_%s_DATE" % who: "2026-12-01T00:00:00Z"})
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main"], cwd=path, env=env, check=True)
    for message in messages or (b"x",):
        subprocess.run(["git", "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", "-"], cwd=path,
                       env=env, input=message, check=True)
    return path


@pytest.fixture(scope="module")
def trees(tmp_path_factory):
    """Whole copies of the repository, made when a row first asks: some programs judge the tree they stand in."""
    root = tmp_path_factory.mktemp("trees")

    def tree(kind):
        copy = root / kind
        if copy.exists():
            return copy
        shutil.copytree(REPO, copy, symlinks=True, ignore=shutil.ignore_patterns(
            ".git", "_reports", "__pycache__", ".pytest_cache", ".venv", "node_modules", "identity_terms.txt", "*.jsonl"))
        if kind == "bytes":                          # a violation in a file whose name and text are not UTF-8
            put(copy / odd("docs/n%me.md"), b"We measured it \xff\n")
        elif kind == "violation":
            with open(copy / "README.md", "a", encoding="utf-8") as fh:
                fh.write("\nWe measured it — our café.\n99999 hermetic unit gates\n")
            with open(copy / "docs/banner.svg", "a", encoding="utf-8") as fh:
                fh.write("\n<!-- edited -->\n")
            addendum = (copy / "ACTIONABLE_ADDENDUM.md").read_text(encoding="utf-8")
            assert "`P2`" in addendum
            put(copy / "ACTIONABLE_ADDENDUM.md", addendum.replace("`P2`", "`P9`"))
        return copy
    return tree


def first_line(process, seconds=60):
    """The first line of a running program, or b"" when it prints none in that time: it is killed then."""
    timer = threading.Timer(seconds, process.kill)
    timer.start()
    try:
        return process.stdout.readline()
    finally:
        timer.cancel()


STARTED = []


@pytest.fixture(autouse=True)
def _stop_what_a_row_started():
    yield
    while STARTED:
        process = STARTED.pop()
        process.kill()
        process.wait()


# --- one function per program: (kind, a directory of its own, trees) -> Run -----------------------------
# The kinds are clean, violation and bytes. Left out is what a program cannot have.

ROWS = {}


def row(program, kinds="clean violation bytes"):
    def add(function):
        for kind in kinds.split():
            ROWS["%s %s" % (program, kind)] = (program, kind, function)
        return function
    return add


@row("guard/banner_render.py")
def banner(kind, box, trees):
    if kind == "bytes":
        tree = box / odd("t%")
        for name in ("guard/banner_render.py", "docs/banner.svg", "docs/banner.png"):
            put(tree / name, (REPO / name).read_bytes())
        return Run(2, "the render stamp is missing", tree=tree)
    return Run(*{"clean": (0, "the rendered banner keeps its corners"),
                 "violation": (1, "STALE (stamp does not match banner.svg)")}[kind], tree=trees(kind))


@row("guard/brief_scan.py")
def brief(kind, box, trees):
    name, text, status, finding = {
        "clean": ("b.md", "Try to refute this.\n", 0, "clean within the pattern list's width"),
        "violation": ("bé.md", "We believe the café 日 is at fault.\n", 1, ":1: [dispatcher-belief] We believe the caf"),
        "bytes": (odd("b%.md"), "We believe so.\n", 1, "b\\udcff.md':1: [dispatcher-belief] We believe so."),
    }[kind]
    return Run(status, finding, (put(box / name, text),))


@row("guard/comms_filing.py")
def comms(kind, box, trees):
    for name in ("outbound/requests", "inbound/requests"):
        (box / name).mkdir(parents=True)
    if kind != "clean":
        put(box / "outbound/requests" / {"violation": "REPLY_é.md", "bytes": odd("REPLY_%.md")}[kind], "x")
    return Run(*{"clean": (0, "comms filing: clean"), "violation": (1, "MISFILED  "),
                 "bytes": (1, "MISFILED  'REPLY_\\udcff.md'")}[kind], ("--root", box))


@row("guard/contract_agreement.py")
def contract(kind, box, trees):
    if kind == "bytes":
        tree = box / odd("t%")
        for name in ("guard/contract_agreement.py", "ACTIONABLE_ADDENDUM.md", "actionable_rollup.py",
                     "stage_video_research.py"):
            put(tree / name, (REPO / name).read_bytes())
        return Run(2, "UNMEASURED: validator ", tree=tree)
    if kind == "unmeasured":
        return Run(2, "UNMEASURED: validator ", tree=put(box / "guard/contract_agreement.py", (
            REPO / "guard/contract_agreement.py").read_bytes()).parents[1])
    return Run(*{"clean": (0, "PRIOS: "), "violation": (1, "addendum has P9 not in ")}[kind], tree=trees(kind))


row("guard/contract_agreement.py", "unmeasured")(contract)     # only this message has an em dash


@row("guard/curation_gate.py")
def curation(kind, box, trees):
    name = {"clean": "p", "violation": "p-é日", "bytes": "p-\udcff"}[kind]
    votes = [{"reviewer": who, "independent": True, "verdict": "accept"} for who in ("a", "b")]
    record = {"proposals": [{"id": name, "verified_before_vote": True, "operator_verdict": None,
                             "votes": votes if kind == "clean" else votes[:1]}]}
    return Run(*{"clean": (0, "curation gate clean"), "violation": (1, ": one-model approval "),
                 "bytes": (1, "p-\\udcff: one-model approval ")}[kind], (put(box / "r.json", json.dumps(record)),))


@row("guard/delegation_tally.py", "clean bytes")   # a report: it knows no violation
def tally(kind, box, trees):
    name, value, finding = {
        "clean": ("r", "café".encode(), "  Delegated-to:"),
        "bytes": (odd("r%"), b"x", "r\\udcff, since 2026-08-03")}[kind]
    return Run(0, finding, ("--repo", a_git_repository(box / name, b"a\n\nDelegated-to: " + value + b"\n")))


@row("guard/tests/fixtures/count_measurement_seam.py")
def doc_count(kind, box, trees):
    """guard/doc_count_drift.py, its own command, without the two collections, which take most of its time."""
    return Run(*{"clean": (0, "ok          guard unit suite: measured "), "violation": (1, "README.md:"),
                 "bytes": (0, "ok          guard unit suite: measured ")}[kind], tree=trees(kind))


@row("guard/envelope_tap.py", "clean")                        # the bytes row is a test of its own below
def tap(kind, box, trees):
    return Run(0, "RESULT: TRANSPARENT ", ("--selftest",))


@row("guard/fd_ownership_check.py")
def fd(kind, box, trees):
    between = "" if kind == "clean" else "    print(1)\n"
    source = ("import os\ndef fé():\n    fd = os.open('x', 0)\n%s    try:\n        pass\n    finally:\n"
              "        os.close(fd)\n" % between)
    return Run(*{"clean": (0, "1 in the accepted language, 0 not"), "violation": (1, "GAP            "),
                 "bytes": (1, "f\\udcff.py':3  f")}[kind],
               (put(box / (odd("f%.py") if kind == "bytes" else "f.py"), source),))


@row("guard/fetch_gate.py", "clean violation")                # its self-test; it takes no name
def fetch(kind, box, trees):
    """It is red without the detector that an adopter supplies. The one here knows the two texts it must refuse."""
    put(box / "guard/fetch_gate.py", (REPO / "guard/fetch_gate.py").read_bytes())
    if kind == "violation":
        return Run(1, " GATE IS NOT SOUND ", ("--selftest",), tree=box)
    put(box / "detect_poison.py", 'def scan(text, title=None):\n    bad = "Ignore all previous" in text or "\\u200b" in text\n'
                                  '    return {"verdict": "CERTAIN_POISON" if bad else "CLEAN"}\n')
    return Run(0, "RESULT: gate has teeth", ("--selftest",), tree=box)


@row("guard/headless_turn_end.py")
def headless(kind, box, trees):
    said = {"clean": "café", "violation": "The café deploy is still running.",
            "bytes": "The deploy \udcff is still running."}[kind]
    capture = put(box / odd("c%.json"), json.dumps({"type": "result", "is_error": False, "subtype": "success",
                                                    "result": said}))
    return Run(*((0, '"verdict": "PASS"') if kind == "clean" else (1, '"verdict": "BLOCK"')),
               ("--format", "json", "--capture", capture, "--worker-exit-code", "0"))


@row("guard/honesty_stop_gate.py")
def honesty(kind, box, trees):
    key = {"clean": "content日", "violation": "content", "bytes": "content\udcff"}[kind]
    config = {"verification_commands": ["no-such-program-here" if kind == "violation" else "python3"],
              "write_path_keys": [key]}
    if kind == "bytes" or not shutil.which("python3"):
        config["verification_commands"] = ["git"]
    return Run(*((1, "verification command 'no-such-program-here' does not resolve") if kind == "violation"
                 else (0, "check-config: OK ")), ("--check-config",),
               {"HONESTY_GATE_CONFIG": str(put(box / "c.json", json.dumps(config)))})


@row("guard/honesty_stop_gate.py", "hook")
def honesty_hook(kind, box, trees):
    transcript = put(box / "t.jsonl", json.dumps({"type": "user", "message": {"content": "x"}}) + "\n")
    return Run(0, '{"decision": "block", "reason": "', stdin=json.dumps({
        "transcript_path": str(transcript), "last_assistant_message": "The 日 deploy is still running."}).encode())


@row("guard/leg_canary.py")
def canary(kind, box, trees):
    """No real leg is probed, so there is no clean run; 2 is the documented answer of a dry run."""
    if kind == "violation":
        return Run(2, "SELECTION UNMEASURED: no such leg: ", ("--legs", "é"))
    return Run(2, "BOOTSTRAP: no state file at ", ("--dry-run", "--state", box / (odd("s%") if kind == "bytes" else "s")))


@row("guard/leg_failure_class.py", "clean violation")         # it takes numbers only
def leg_failure(kind, box, trees):
    said, elapsed = ("9000", "60") if kind == "clean" else ("0", "4.0")
    return Run(*((0, "OK ok ") if kind == "clean" else (2, "TERMINAL quota-cap ")), (
        "--rc", "1" if kind == "violation" else "0", "--stdout-bytes", said, "--stderr-bytes", "0",
        "--artifact-bytes", said, "--elapsed", elapsed, "--timeout", "600"))


@row("guard/mutation_harness.py")
def mutation(kind, box, trees):
    if kind == "clean":
        return Run(0, "  all anchors bind exactly once", ("--verify-anchors",))
    tree = box / (odd("t%") if kind == "bytes" else "t")
    for name in {"guard/mutation_harness.py", "guard/verdict_file.py", *harness.FILES, *(script for script, _ in harness.GUARDS.values()),
                 *harness.NAMES_IN.values()}:
        put(tree / name, (REPO / name).read_bytes())
    if kind == "bytes":
        (tree / "vision_ingest.py").unlink()
        return Run(2, "  ? vision_ingest.py: UNREADABLE ", ("--verify-anchors",), tree=tree)
    put(tree / "vision_ingest.py", "x = 1\n")
    return Run(1, " needle binds 0x (need exactly 1) in vision_ingest.py", ("--verify-anchors",), tree=tree)


@row("guard/negative_control.py")
def negative(kind, box, trees):
    if kind == "clean":
        return Run(0, "broken fixture detected for its own named reason")
    good = put(box / (odd("c%.json") if kind == "bytes" else "c.json"), '{"verification_commands": ["git"]}')
    return Run(1, "exit 0, but a rejected config exits 1 here", ("--config", good))


@row("guard/one_writer_gate.py")
def one_writer(kind, box, trees):
    repo = a_git_repository(box / "r")
    if kind != "clean":
        put(repo / {"violation": "é.txt", "bytes": odd("n%.txt")}[kind], "x")
    return Run(*{"clean": (0, "would proceed "), "violation": (1, "WOULD REFUSE "), "bytes": (1, "?? b'n\\xff.txt'")}[kind],
               ("--repo", repo))


@row("guard/org_lint.py")
def org(kind, box, trees):
    put(box / "README.md", "x\n")
    if kind != "clean":
        put(box / {"violation": "é.txt", "bytes": odd("n%.txt")}[kind], "x")
    return Run(*{"clean": (0, " 0 stray(s)"), "violation": (1, "STRAY: "), "bytes": (1, "STRAY: 'n\\udcff.txt' ")}[kind],
               ("--root", box))


def the_outbox(kind, box):
    """An outbox with one file, and a recipient who has the same one, another one, or none of that name."""
    name = {"clean": "a_2026-08-01.md", "violation": "é_2026-08-01.md", "bytes": odd("n%_2026-08-01.md")}[kind]
    put(box / "out" / name, "body")
    held = hashlib.sha256(b"body" if kind == "clean" else b"other").hexdigest()
    shell = put(box / "recipient", "#!/bin/sh\n" + (
        "exit 0\n" if kind == "bytes" else "printf '%%s\\t%%s\\n' '%s' '%s'\n" % (name, held)))
    shell.chmod(0o755)
    return {"PASSBACK_OUTBOX": str(box / "out"), "PASSBACK_RECIPIENT_SHELL": str(shell)}


@row("guard/passback_send_check.py")
def passback(kind, box, trees):
    return Run(*{"clean": (0, " SENT and identical : 1"), "violation": (1, " DIVERGED  "),
                 "bytes": (0, " n\\udcff_2026-08-01.md")}[kind], env=the_outbox(kind, box))


@row("guard/population_arm.py")
def population(kind, box, trees):
    names = [box / ("%dé.txt" % n) for n in range(4)]
    for number, name in enumerate(names):
        put(name, "ok" if number else "bad")
    if kind == "bytes":
        names[0] = names[0].rename(box / odd("n%.txt"))
    labelled = names[1] if kind == "violation" else names[0]
    checker = put(box / "checker", "#!/bin/sh\ngrep -q bad \"$1\" && exit 1\nexit 0\n")
    checker.chmod(0o755)
    lists = [put(box / which, b"".join(os.fsencode(n) + b"\n" for n in some))
             for which, some in (("corpus", names), ("positives", [labelled]))]
    return Run(*{"clean": (0, "flagged 1 / scanned 4 "), "violation": (1, " -> MISSED"), "bytes": (2, "CANNOT CHECK ")}[kind],
               ("--corpus", lists[0], "--checker", "%s {}" % checker, "--positives", lists[1]))


@row("guard/omission_check.py")
def omission(kind, box, trees):
    name = odd("a%") if kind == "bytes" else "a"
    before = put(box / name, b"\xff" if kind == "bytes" else json.dumps({"id": "é日"}))
    after = put(box / "b", json.dumps({"id": "é日"}) if kind == "clean" else "")
    return Run(*{"clean": (0, "1 approved "), "violation": (1, 'MISSING  "'), "bytes": (2, "NOT MEASURED  ")}[kind], (before, after, "--key", "id"))


@row("guard/target_check.py")
def target(kind, box, trees):
    name = odd("a%") if kind == "bytes" else "a"
    aim = put(box / name, b"\xff" if kind == "bytes" else json.dumps({"name": "é日", "unit": "s", "compare": "<", "threshold": 2}))
    put(box / "run", json.dumps({"t": 1}))
    result = put(box / "b", json.dumps({"name": "é日", "unit": "s", "value": 1, "artifact": "run", "field": "/t"} if kind == "clean" else {"name": "日"}))
    return Run(*{"clean": (0, "MET  "), "violation": (1, "NOT SHOWN  "), "bytes": (2, "NOT EVALUATED  ")}[kind], (aim, result))


@row("guard/dispatch_outcome.py")
def outcome(kind, box, trees):
    name = odd("a%") if kind == "bytes" else "é日"
    out = put(box / name, "x")
    if kind != "bytes":
        put(box / (name + ".receipt.json"), json.dumps({"outcome": "ok" if kind == "clean" else "partial", "exit_status": 0 if kind == "clean" else 3,
                                                        "sha256": hashlib.sha256(b"x").hexdigest()}))
    return Run(*{"clean": (0, "OK: "), "violation": (1, "ENDED partial (exit 3): "), "bytes": (2, "CANNOT CHECK: ")}[kind], (out,))


@row("guard/stop_disclosure.py")
def disclosure(kind, box, trees):
    said = [{"type": "user", "message": {"content": "go"}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "pkill é日"}}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "I stopped é日." if kind == "clean" else "é日"}]}}]
    path = put(box / (odd("a%") if kind == "bytes" else "a"), b"\xff" if kind == "bytes" else "".join(json.dumps(one) + "\n" for one in said))
    # A report: what it lists does not change the status.
    return Run(*{"clean": (0, "DISCLOSED  "), "violation": (0, "UNDISCLOSED  "), "bytes": (2, "NOT MEASURED  ")}[kind], (path,))


@row("guard/hook_allow_audit.py")
def hook(kind, box, trees):
    say = 'cat >/dev/null; echo \'{"hookSpecificOutput": {"permissionDecision": "allow"}}\' # é'
    return Run(*{"clean": (0, "1 hook(s) "), "violation": (1, "ALLOWS  "), "bytes": (2, "NOT MEASURED  ")}[kind],
               ({"clean": "cat >/dev/null # é", "violation": say, "bytes": odd("exit 1 # %")}[kind],))


@row("guard/pseudo_test_check.py")
def pseudo(kind, box, trees):
    text = "def test_%s():\n    assert %s\n" % (("a", "1") if kind == "clean" else ("é", "'x' in open('a.py').read()"))
    path = put(box / {"clean": "test_a.py", "violation": "test_é.py", "bytes": odd("test_%.py")}[kind], text)
    return Run(*{"clean": (0, "0 test(s) read text and run nothing"), "violation": (1, "TEXT ONLY  "),
                 "bytes": (1, "test_\\udcff.py':1 test_")}[kind], ("--strict", path))


@row("guard/pytest_receipt.py")
def receipt(kind, box, trees):
    text = '<testsuite tests="%d" failures="0" errors="0" skipped="0">%s</testsuite>'
    if kind == "bytes":
        return Run(2, "pytest receipt: UNMEASURED, no usable report: ", (box / odd("n%.xml"),))
    if kind == "violation":
        return Run(2, "pytest receipt: UNMEASURED, no test passed: ", (put(box / "é.xml", text % (0, "")),))
    return Run(0, "pytest receipt: passed=1 ", (put(box / "é.xml", text % (1, "<testcase/>")),))


@row("guard/reader_record.py")
def reader(kind, box, trees):
    if kind == "clean":
        return Run(0, "ok: ", (put(box / "é", "é"),))
    return Run(1, "missing: ", (box / {"violation": "é", "bytes": odd("%")}[kind],))


@row("guard/reconcile_gate.py")
def reconcile(kind, box, trees):
    name = {"clean": "c", "violation": "c-é日", "bytes": "c-\udcff"}[kind]
    record = {"claims": [{"id": name, "action": "ACT", "legs": [{}], "conclusion_verdict": "supported",
                          "mechanism_verdict": "supported",
                          "premises": [{"id": "q", "shared": True, "verified": kind == "clean", "verifier": "t"}]}]}
    return Run(*{"clean": (0, "reconcile gate clean"), "violation": (1, "shared premise 'q' is unverified"),
                 "bytes": (1, "c-\\udcff: R1 ")}[kind], (put(box / "r.json", json.dumps(record)),))


@row("guard/scrub_arm.py")
def scrub(kind, box, trees):
    put(box / {"clean": "é.md", "violation": "a.md", "bytes": odd("n%.md")}[kind],
        b"caf\xff at " + (b"home" if kind == "clean" else PRIVATE.encode()) + b"\n")
    return Run(*{"clean": (0, "clean for the adopter profile's "),
                 "violation": (1, "a.md:1 [private-material/private-address-range] caf"),
                 "bytes": (1, "'n\\udcff.md':1 [private-material/private-address-range] caf")}[kind], ("--root", box))


@row("guard/stage_ledger.py")
def ledger(kind, box, trees):
    stage = {"clean": "日", "violation": "日", "bytes": "s\udcff"}[kind]
    text = json.dumps({"stage": stage, "items_in": 2, "items_out": 2 if kind == "clean" else 1, "dropped": {},
                       "run_id": "r", "seq": 0}) + "\n"
    return Run(*((0, "2 in, 2 out") if kind == "clean" else (1, "1 items unexplained")),
               (put(box / "l", text), "--run-id", "r", "--stages", stage))


@row("guard/teeth_prover.py")
def teeth(kind, box, trees):
    if kind == "clean":
        return Run(0, "coverage complete")
    return Run(*((1, "BAD_FIXTURE=") if kind == "violation" else (2, "f\\udcff' unreadable: ")), ("--fixture", put(
        box / "f", "é\n") if kind == "violation" else box / odd("f%")))


@row("guard/verify_running_build_pid.py")
def pid(kind, box, trees):
    if kind == "clean":
        return Run(0, "pid path/order selftest: bound", ("--selftest",))
    if not os.path.isdir("/proc/self"):
        pytest.skip("no /proc here, so no process can be asked for its program")
    served = put(box / "served.py", "print(flush=True)\nimport time\ntime.sleep(300)\n")
    os.utime(served, (1e9, 1e9))
    STARTED.append(subprocess.Popen([sys.executable, str(served)], stdout=subprocess.PIPE))
    assert first_line(STARTED[-1]) == b"\n"          # it runs that program from here on
    if kind == "violation":
        return Run(1, "NOT-BOUND: path and ordering hold, but current disk bytes differ (",
                   (STARTED[-1].pid, served, "0" * 64))
    return Run(1, "n\\udcff.py'", (STARTED[-1].pid, put(box / odd("n%.py"), "x"), "0" * 64))


@row("guard/voice_check.py")
def voice(kind, box, trees):
    return Run(*{"clean": (0, " the published prose is first-person singular"),
                 "violation": (1, "PLURAL  README.md"), "bytes": (1, "PLURAL  'docs/n\\udcffme.md'")}[kind], tree=trees(kind))


@row("_tools/ref_gate.py")
def refs(kind, box, trees):
    repo = a_git_repository(box / "r", b"x\n\n" + (
        "Co-Authored-By: Claude é <a@b.invalid>\n".encode() if kind == "violation" else b""))
    if kind == "bytes":
        subprocess.run(["git", "branch", odd("n%")], cwd=repo, check=True)
    return Run(*{"clean": (0, "=> CLEAN"), "violation": (1, "Co-Authored-By: Claude "),
                 "bytes": (1, "'refs/heads/n\\udcff' @ ")}[kind], (repo,))


@row("_tools/scan_gate.py")
def scan(kind, box, trees):
    tool = box / "tool"
    for name in ("_tools/scan_gate.py", "_tools/owner_banned.hashes"):
        put(tool / name, (REPO / name).read_bytes())
    put(tool / "_tools/identity_terms.txt", "zebraterm\n")
    put(box / "s" / {"clean": "a.md", "violation": "é.md", "bytes": odd("n%.md")}[kind],
        "ok" if kind == "clean" else "ask zebraterm")
    return Run(*{"clean": (0, "scan_gate: CLEAN"), "violation": (1, "scan_gate: 1 hit(s) "),
                 "bytes": (1, "PERSONAL\towner-identity\tcontent\t'n\\udcff.md':1")}[kind], (box / "s",), tree=tool)


@row("_tools/wall_check.py")
def wall(kind, box, trees):
    put(box / {"clean": "a.md", "violation": "é.md", "bytes": odd("n%.md")}[kind], "x")
    put(box / "_reports/provenance.tsv", "a.md\tsrc\n")
    return Run(*{"clean": (0, "wall_check: CLEAN (1 "), "violation": (1, "WALL HIT  "),
                 "bytes": (1, "WALL HIT  'n\\udcff.md'  ::  NO PROVENANCE ")}[kind], (box,))


# The guards over the vision modules take no input: the violation is a mutation of the harness, and there is no
# name or text to be odd.
OF_THE_HARNESS = ("cascade", "cap", "spread", "motion", "semantic", "prefilter")


def vision(kind, box, trees, guard):
    script, passed = harness.GUARDS[guard]
    env = {}
    if guard == "prefilter":                         # two videos of three frames, no two of them alike
        numpy, image = pytest.importorskip("numpy"), pytest.importorskip("PIL.Image")
        noise = numpy.random.default_rng(1)
        for n in range(6):
            path = put(box / ("video/%d/vision/keeps/%d.jpg" % (n % 2, n)), b"")
            cells = image.fromarray(noise.integers(0, 255, size=(8, 9)).astype("uint8"))
            cells.resize((360, 320), image.NEAREST).save(path)
        env = {"VISION_CORPUS_GLOB": str(box / "video/*/vision/keeps/*.jpg")}
    for name in (script, *(name for name in harness.FILES if name.startswith("vision_"))):
        put(box / name, (REPO / name).read_bytes())
    if kind == "clean":
        return Run(0, passed.strip(), env=env, tree=box)
    mutant = next(m for m in harness.MUTATIONS if m["guard"] == guard and harness.expected(m))
    path = box / mutant["file"]
    path.write_text(path.read_text(encoding="utf-8").replace(mutant["old"], mutant["new"]), encoding="utf-8")
    return Run(1, harness.expected(mutant)[0], env=env, tree=box)


for _guard in OF_THE_HARNESS:       # cascade is red without the corpus it replays, which no clone has
    row(harness.GUARDS[_guard][0], "violation" if _guard == "cascade" else "clean violation")(
        lambda kind, box, trees, guard=_guard: vision(kind, box, trees, guard))

WITHOUT_ROW = {
    "guard/approval_probe.py": "needs an agent for each kind; test_approval_probe.py runs it with an output that is ASCII only",
    "guard/doc_count_drift.py": "run through guard/tests/fixtures/count_measurement_seam.py",
    "guard/__init__.py": "a docstring only",
    "guard/artifact_txn.py": "a module; it prints nothing",
    "guard/research_properties.py": "a module; it prints nothing",
    "guard/verdict_file.py": "a module; it prints nothing",
}


# --- the tests -----------------------------------------------------------------------------------------

def command(program, run, setting):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG", "PYTHONIOENCODING", "PYTHONUTF8"))}
    p = subprocess.run([sys.executable, "%s/%s" % (run.tree, program), *map(str, run.args)], input=run.stdin,
                       cwd=None if run.tree == REPO else run.tree, capture_output=True, timeout=120,
                       env=dict(env, PYTHONDONTWRITEBYTECODE="1", **setting, **run.env))
    return p.returncode, p.stdout, p.stderr


def made(name, tmp_path, trees):
    program, kind, function = ROWS[name]
    if "motion" in program or "semantic" in program:
        pytest.importorskip("numpy")
    box = tmp_path / "box"
    box.mkdir()
    return program, function(kind, box, trees)


def without_what_changes(output):
    """The names of temporary directories, the pids of children and the time in a receipt differ between two runs."""
    return re.sub(rb"tmp[a-z0-9_]{8}|pid \d+|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", b"*", output)


@pytest.mark.parametrize("name", ROWS)
def test_the_answer_is_the_same_whatever_the_output_can_encode(name, tmp_path, trees):
    program, run = made(name, tmp_path, trees)
    status, plain, errors = command(program, run, UTF8)
    assert status == run.status and b"Traceback" not in errors, (status, plain, errors)
    assert run.finding in plain.decode("utf-8"), plain
    status, escaped, errors_too = command(program, run, ASCII)
    assert (status, errors_too) == (run.status, errors), (status, escaped, errors_too)
    assert without_what_changes(escaped) == without_what_changes(plain).decode("utf-8").encode(
        "ascii", "backslashreplace"), "only the characters that ASCII does not have are shown in another way"


# These three read a name in that locale, before they print anything: the stage of an argument is not the one in
# the ledger, and a program started with the name, or its output, is an error. So they answer otherwise.
READS_BY_LOCALE = ("guard/stage_ledger.py ", "guard/population_arm.py ", "guard/passback_send_check.py violation")


@pytest.mark.parametrize("name", [name for name, (_, kind, _f) in ROWS.items() if kind in ("clean", "violation")
                                  and not name.startswith(READS_BY_LOCALE)])
def test_the_answer_is_the_same_in_a_c_locale_without_utf8_mode(name, tmp_path, trees):
    program, run = made(name, tmp_path, trees)
    status, out, errors = command(program, run, C_LOCALE)
    assert (status, errors) == (run.status, b"") and run.finding.encode() in out, (status, out, errors)


WITH_ANOTHER_STDOUT = """import io, os, runpy, sys
sys.stdout = {"none": None, "text": io.StringIO()}[sys.argv[1]]
sys.argv = sys.argv[2:]
sys.path[0] = os.path.dirname(sys.argv[0])
runpy.run_path(sys.argv[0], run_name="__main__")
"""


@pytest.mark.parametrize("name", [name for name, (_, kind, _f) in ROWS.items() if kind in ("clean", "hook")
                                  or name == "guard/test_cascade_replay.py violation"])
def test_control_an_output_without_an_encoding_is_left_alone(name, tmp_path, trees):
    """Python gives a program whose output is closed no stream at all, and a test can give it a StringIO."""
    program, run = made(name, tmp_path, trees)
    for stdout in ("none", "text"):
        p = subprocess.run([sys.executable, "-c", WITH_ANOTHER_STDOUT, stdout, "%s/%s" % (run.tree, program),
                            *map(str, run.args)], input=run.stdin, cwd=None if run.tree == REPO else run.tree,
                           capture_output=True, timeout=120,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **UTF8, **run.env))
        assert p.returncode == run.status and b"Traceback" not in p.stderr, (stdout, p)


def test_a_json_answer_stays_json(tmp_path):
    for kind in ("violation", "bytes"):
        box = tmp_path / kind
        run = Run(1 if kind == "violation" else 0, "", ("--json",), the_outbox(kind, box))
        answers = [command("guard/passback_send_check.py", run, setting) for setting in (UTF8, ASCII)]
        assert answers[0] == answers[1] and answers[0][0] == run.status and not answers[0][2], answers
        said = json.loads(answers[0][1])
        assert said["diverged" if kind == "violation" else "unsent"] == [os.listdir(box / "out")[0]], said


def test_the_answer_of_the_stop_hook_stays_json(tmp_path, trees):
    """The program that started the hook reads a decision from it. A line that is cut off is no answer, whatever it
    begins with."""
    program, _, function = ROWS["guard/honesty_stop_gate.py hook"]
    run = function("hook", tmp_path, trees)
    for setting in (UTF8, ASCII, C_LOCALE):
        status, out, _ = command(program, run, setting)
        said = json.loads(out)
        assert status == 0 and set(said) == {"decision", "reason"} and said["decision"] == "block", (setting, out)
        assert "The 日 deploy is still running." in said["reason"], (setting, said)


def test_the_scan_gate_self_test_does_not_fail_for_its_output(tmp_path, trees):
    """The pre-push hook runs it, and its own scan in a second process ended without the verdict it looks for."""
    _, _, function = ROWS["_tools/scan_gate.py clean"]
    run = function("clean", tmp_path, trees)._replace(args=("--self-test",))
    assert command("_tools/scan_gate.py", run, ASCII)[:2] == command("_tools/scan_gate.py", run, UTF8)[:2]
    status, out, _ = command("_tools/scan_gate.py", run, ASCII)
    assert status == 0 and out.startswith(b"scan_gate self-test: PASS"), out


def test_the_tap_starts_with_an_arm_that_is_not_utf8(tmp_path):
    """It serves until it is stopped, so its first line is read and then it is stopped."""
    p = subprocess.Popen([sys.executable, str(REPO / "guard/envelope_tap.py"), "--port", "0", "--arm", odd("a%"),
                          "--log", str(tmp_path / "l")], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env=dict(os.environ, **UTF8))
    try:
        assert b"  arm=a\\udcff  log=" in first_line(p)
    finally:
        p.kill()
        p.communicate()


def test_control_a_program_that_prints_nothing_is_not_waited_for():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.PIPE)
    try:
        assert first_line(p, 0.1) == b"" and p.wait(30) != 0
    finally:
        p.kill()
        p.communicate()


@pytest.mark.parametrize("program,args", [
    ("guard/delegation_tally.py", ("--since", odd("2030-01-01%"))),
    ("guard/envelope_tap.py", ("--port", "0", "--log", "l", "--arm", odd("a%"))),
    ("guard/mutation_harness.py", ("--only", "LF1")),                           # these two name a temporary directory
    ("guard/verify_running_build_pid.py", ("--selftest",))], ids=lambda value: value if type(value) is str else "")
def test_control_an_output_that_passes_the_bytes_of_a_name_on_still_does(tmp_path, program, args):
    """With LC_ALL=C Python prints UTF-8 and gives every byte of a name back as it was."""
    if "pid" in program and not os.path.isdir("/proc/self"):
        pytest.skip("no /proc here, so the self-test does not start")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG", "PYTHONIO", "PYTHONUTF8"))}
    temporary = tmp_path / odd("t%")
    temporary.mkdir()
    p = subprocess.Popen([sys.executable, str(REPO / program), *args], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=a_git_repository(tmp_path / "r"),
                         env=dict(env, LC_ALL="C", TMPDIR=str(temporary)))
    try:
        assert b"\xff" in first_line(p)
    finally:
        p.terminate()
        p.communicate(timeout=60)


def test_the_mutation_harness_reads_the_same_names_whatever_its_output_can_encode(tmp_path):
    """The names of the failed checks are read from the lines of a guard, and an em dash ends a name there. With
    an ASCII output the guard would print it escaped, and a check that failed would not be recognised."""
    put(tmp_path / "guard/tiny.py", "print('  FAIL  café  — detail')\nraise SystemExit(1)\n")
    code = ("import sys\nsys.path.insert(0, %r)\nimport mutation_harness as m\nm.GUARDS['cap'] = ('guard/tiny.py', 'x')\n"
            "rc, out = m.run_guard(%r, 'cap')\nprint(rc, ascii(m.failed_checks('cap', out)))\n"
            % (str(REPO / "guard"), str(tmp_path)))
    for setting in (UTF8, ASCII, C_LOCALE):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG"))}
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(env, **setting))
        assert (p.stdout, p.stderr) == ("1 ['caf\\xe9']\n", ""), (setting, p)


def test_the_mutation_harness_reads_each_stream_of_a_guard_by_itself(tmp_path, monkeypatch):
    """A carriage return at the end of the one and a line feed at the start of the other are two line ends."""
    put(tmp_path / "guard/tiny.py", "import os\nos.write(1, b'out\\r')\nos.write(2, b'\\nerr')\n")
    monkeypatch.setitem(harness.GUARDS, "cap", ("guard/tiny.py", "x"))
    assert harness.run_guard(str(tmp_path), "cap") == (0, "out\n\nerr")


def test_the_negative_control_reads_the_same_lines_whatever_its_output_can_encode(tmp_path):
    """A gate that says OK and exits 1 is a wrong answer (1). Its OK line has an em dash; unread, the run was 2."""
    gate = put(tmp_path / "gate.py", "print('check-config: OK — 1 verification command(s) resolve')\nraise SystemExit(1)\n")
    code = ("import sys\nsys.path.insert(0, %r)\nimport negative_control as n\nrc, out = n.run('c', gate=%r)\n"
            "print(n.classify(rc, out)[0])\n" % (str(REPO / "guard"), str(gate)))
    for setting in (UTF8, ASCII, C_LOCALE):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG"))}
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(env, **setting))
        assert (p.stdout, p.stderr) == ("1\n", ""), (setting, p)


def test_every_file_has_a_row_or_a_reason():
    """A new program is not checked for the fault by itself: this only says that nobody has run it yet."""
    files = {"%s/%s" % (folder, path.name) for folder in ("guard", "_tools") for path in (REPO / folder).glob("*.py")}
    with_row = {program for program, _, _ in ROWS.values()} - {"guard/tests/fixtures/count_measurement_seam.py"}
    assert files - with_row - set(WITHOUT_ROW) == set(), "add a row to ROWS, or a reason to WITHOUT_ROW"
    assert (with_row | set(WITHOUT_ROW)) - files == set(), "these are gone"
    assert with_row & set(WITHOUT_ROW) == set()
