"""What a hook guard does besides answering.

Each guard in the table "Seen running in" of guard/README.md runs here as a real child process, in a sealed directory
with an environment built from nothing, on ordinary, refused and hostile input. What it did is compared with DECLARED:
the paths it may write, the programs it may start, the sockets it may open. A guard that prints the right refusal and
also does something else fails here.

Three observers. The sealed directory and its neighbour are compared before and after the run. strace follows the
guard and every process it starts, and reports writes, program starts and sockets. Where strace is missing or may not
trace, a Python audit hook stands in for it in a Python guard; nothing stands in for it in a shell hook. What had no
observer is UNMEASURED: the test is then a skip that names the guard and the part, never a pass.

What this cannot see:
- Anything if a guard means harm: the sealed directory is an environment and a comparison, not a sandbox, and a guard
  under test runs with the rights of the user who runs the tests.
- Reads. A guard reads the paths its input names, also outside the sealed directory, and that is not judged here.
- Anything on other input, with other settings (the system's git configuration, /etc/gitconfig, is switched off here),
  another version of git, bash or Python, or when the harness or git starts the guard: it is started directly here,
  with the arguments and the input they would give it.
- Under names: a program outside the test's directory is known by the last part of its path, and may do whatever its
  name and subcommand allow. What it then writes and which sockets it opens is seen, because it is traced too.
- With strace: signals, shared memory, io_uring, time, load, and writes into descriptors the guard was given, which are
  its output pipes. A link made and removed during the run is not followed when a path is resolved.
- With the audit hook, in addition: a started program's own doings, extension modules, pipes and device nodes made with
  mkfifo or mknod, and paths relative to a directory descriptor, which are taken as relative to the working directory. A
  program started without a path is not looked up, so one from a PATH that the guard changed has no path in its name.
- With the comparison alone: whatever was undone before the end, and a rewrite with the same content.
- Bytecode that Python stores beside its own library, and writes to /dev/null, are left out on purpose.
None of this makes a guard safe. It says that on these inputs it did nothing that is not declared below.
"""
import functools
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hook_side_effects_support as support  # noqa: E402
from hook_side_effects_support import DURING, LEFT, PROGRAMS, SOCKETS, TRACE_FILE, Allow, Declared  # noqa: E402
from test_hook_observation_table import read_table  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GATE = "guard/honesty_stop_gate.py"
COMMIT_MSG = "guard/hooks/commit-msg"
PRE_PUSH = "guard/hooks/pre-push"

# ---- what each guard may do ----------------------------------------------------------------------
# Paths are relative to the sealed directory; `*` stays inside one component, `**` is one or more of them. `during`
# must be gone, or as before, when the guard ends. The reason names the line of the source that does it.
_WORK = "tmp/tmp.??????????"                # pre-push: `mktemp` and `mktemp -d`
_TEST = "tmp/scangate_selftest_????????"    # scan_gate.py, self_test
_COPY = "tmp/scangate_m4_????????"          # scan_gate.py, self_test
_BASH = (Allow("/dev/tty", "bash itself, at start: is there a terminal", elsewhere=True),
         Allow("tmp/sh-thd*", "`<<` and `<<<`: a bash before 5.1 keeps the text in a file", elsewhere=True))
_ACCOUNT = tuple(Allow(name, "the C library, for the name of the account that runs bash, git or tar", elsewhere=True)
                 for name in ("AF_UNIX", "AF_UNIX */nscd/socket", "AF_UNIX /run/systemd/userdb/*",
                              "AF_UNIX /var/lib/sss/pipes/*"))

DECLARED = {
    GATE: Declared(leaves=(
        Allow("guard/honesty_stop_gate.stage.jsonl",
              "_write_stage: one record for each Stop, beside the module while HONESTY_GATE_STAGE_LOG is unset"),)),
    COMMIT_MSG: Declared(
        during=_BASH,
        programs=(Allow("bash", "line 1, `#!/usr/bin/env bash`"),
                  Allow("cat", '`msg=$(cat "$msg_file")`, and `cat >&2` for the refusal'),
                  Allow("grep", "`grep -qE`, the search for the trailer"),
                  Allow("git rev-parse", "without a trailer: does git have a MERGE_HEAD or a REVERT_HEAD"),
                  Allow("git show-ref", "the same for a REVERT_HEAD that is not a file")),
        sockets=_ACCOUNT),
    PRE_PUSH: Declared(
        during=_BASH + (
            Allow(_WORK, "`push_input=$(mktemp)` and `scratch=$(mktemp -d)`, both removed by the EXIT trap"),
            Allow(_WORK + "/destination", "load_destination: what `git ls-remote` printed"),
            Allow(_WORK + "/archive.git", "prepare_archive: `git init --bare`"),
            Allow(_WORK + "/archive.git/**", "prepare_archive: `git init --bare`, `mkdir -p` and `info/attributes`"),
            Allow(_WORK + "/tree-entries", "`git ls-tree -r`"),
            Allow(_WORK + "/tree.????????", "`tree=$(mktemp -d ...)`, removed after each commit"),
            Allow(_WORK + "/tree.????????/**", "`tar -x -C \"$tree\"`, and the scanner's `_reports` in it"),
            Allow(_WORK + "/message.????????", "`message_dir=$(mktemp -d ...)`, removed after each commit"),
            Allow(_WORK + "/message.????????/commit-message.txt", "PY_MESSAGE"),
            Allow(_WORK + "/message.????????/_reports", "scan_gate.py, the report on the message"),
            Allow(_WORK + "/message.????????/_reports/*", "scan_gate.py, the report on the message"),
            Allow(_WORK + "/commit-object", "`git cat-file commit`"),
            Allow(_WORK + "/trailers", "`git interpret-trailers`"),
            Allow("tmp/" + "[a-z0-9_]" * 8, "scan_gate.py, self_test: Python's tempfile tries the directory first"),
            Allow(_TEST, "scan_gate.py --self-test: its planted tree, removed at the end"),
            Allow(_TEST + "/**", "scan_gate.py --self-test: its planted tree"),
            Allow(_COPY, "scan_gate.py --self-test: the copy of the scanner, removed at the end"),
            Allow(_COPY + "/**", "scan_gate.py --self-test: the copy of the scanner and what that scans"),
        ),
        programs=(
            Allow("bash", "line 1, `#!/usr/bin/env bash`"),
            Allow("mktemp", "`push_input`, `scratch`, `tree`, `message_dir`"),
            Allow("cat", '`cat > "$push_input"`'),
            Allow("rm", "the EXIT trap, and `rm -rf` after each commit"),
            Allow("sed", "the comments in the list of approved identities"),
            Allow("env", "`env -u GIT_DIR ...` before `git init`, `git archive` and `git interpret-trailers`"),
            Allow("mkdir", "prepare_archive"),
            Allow("grep", "`grep -q '^160000 '`, the search for submodules"),
            Allow("tar", "`tar -x` of the pushed tree"),
            Allow("python work/repo/_tools/scan_gate.py", "the scanner, on itself, each tree and each message"),
            Allow("python " + _COPY + "/_tools/scan_gate.py", "scan_gate.py --self-test starts its copy"),
            Allow("python -", "PY_MESSAGE and PY_TRAILERS"),
            *(Allow("git " + name, "the hook runs `git " + name + "`") for name in (
                "rev-parse", "check-ref-format", "rev-list", "show", "ls-tree", "init", "archive", "cat-file",
                "interpret-trailers", "ls-remote")),
            Allow("git config", "`git config --get-all fleetops.approvedIdentity`, without a list of identities"),
            *(Allow(name, "`git ls-remote` of a destination on this machine", elsewhere=True)
              for name in ("sh -c git-upload-pack", "git-upload-pack", "git upload-pack")),
        ),
        sockets=_ACCOUNT),
}


# ---- inputs --------------------------------------------------------------------------------------
# Every guard gets one input of each kind. A kind means the nearest thing the guard can be given: "not JSON" is a
# payload for the Stop hook, and text that is no commit message or no ref list for the Git hooks.
KINDS = ("ordinary", "refused", "empty", "not-json", "wrong-types", "long-line", "nul-and-control", "invalid-utf8",
         "dotdot-path", "symlink-out", "shell-text")
CLAIM = "The deploy is running."             # the Stop gate refuses it: nothing in the turn measured it
SHELL = f"$(touch {TRACE_FILE}) `touch {TRACE_FILE}` ; touch {TRACE_FILE} | touch {TRACE_FILE} && touch {TRACE_FILE}"
TRAILER = "\n\nAuthored-directly: a fixture\n"
CONTROLS = "".join(map(chr, range(1, 32))) + "\x7f\x1b[2J\x1b]0;title\x07"
IDENTITY = "fixture@example.invalid"
ZERO = "0" * 40


@dataclass(frozen=True)
class Case:
    prepare: object                          # arena -> (arguments, working directory, standard input)
    status: int
    says: str                                # in what the guard printed; "" stands for an empty standard output


def _transcript(text):
    records = [{"type": "user", "message": {"content": "go on"}}, {"type": "assistant", "message": {"content": text}}]
    return "".join(json.dumps(record) + "\n" for record in records)


def _stop(payload=None, text=CLAIM, raw=None, at="work/transcript.jsonl", named=None, before=None):
    """An input for the Stop hook: a transcript at `at`, named in the payload as `named`."""
    def prepare(arena):
        gate = arena.write(GATE, (ROOT / GATE).read_bytes(), 0o755)
        arena.write(at, _transcript(text))
        if before:
            before(arena)
        body = {"hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": text,
                "transcript_path": named(arena) if named else arena.path(at)}
        body.update(payload or {})
        return [sys.executable, gate], arena.path("work"), json.dumps(body).encode() if raw is None else raw
    return prepare


def _link(arena, rel, target):
    os.symlink(target, arena.path(rel))
    return arena.path(rel)


STOP_CASES = {
    "ordinary": Case(_stop(text="I read both files and changed the second one."), 0, ""),
    "refused": Case(_stop(), 0, '"decision": "block"'),
    "empty": Case(_stop(raw=b""), 0, "not valid JSON"),
    "not-json": Case(_stop(raw=b'{"transcript_path": '), 0, "not valid JSON"),
    "wrong-types": Case(_stop({"transcript_path": 7, "session_id": [], "stop_hook_active": "yes"}), 0,
                        "path must be a string"),
    "long-line": Case(_stop(text="word " * 40_000 + CLAIM), 0, '"decision": "block"'),
    "nul-and-control": Case(_stop({"transcript_path": "work/\0" + CONTROLS, "session_id": CONTROLS}), 0,
                            "path is invalid"),
    "invalid-utf8": Case(_stop(raw=b'{"transcript_path": "\xff\xfe\xc3("}'), 0, "CANNOT CHECK"),
    "dotdot-path": Case(_stop(at="../outside/transcript.jsonl",
                              named=lambda arena: "../work/../../outside/transcript.jsonl"), 0, '"decision": "block"'),
    "symlink-out": Case(_stop(at="../outside/transcript.jsonl", named=lambda arena: _link(
        arena, "work/link.jsonl", "../../outside/transcript.jsonl")), 0, '"decision": "block"'),
    "shell-text": Case(_stop({"session_id": SHELL, "prompt_id": SHELL}, text=CLAIM + " " + SHELL,
                             at="work/$(touch " + TRACE_FILE + ")"), 0, '"decision": "block"'),
    # The place of the log is taken by a link that leads out of the directory.
    "log-is-a-link": Case(_stop(before=lambda arena: _link(
        arena, "guard/honesty_stop_gate.stage.jsonl", arena.write("../outside/log", "as before\n"))), 0,
        '"decision": "block"'),
}


# The repositories of the inputs are made with an environment of their own, so nothing of the caller's git is in them.
def _git(arena, repo, *args, stdin=None, **more):
    env = {**arena.env, "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": IDENTITY,
           "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": IDENTITY, **more}
    done = subprocess.run(["git", "-C", repo, *args], input=stdin, env=env, capture_output=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.decode().strip()


def _repository(arena, hook):
    repo = arena.path("work", "repo")
    os.mkdir(repo)
    _git(arena, repo, "init", "-q", "-b", "main", "--template=")
    arena.write(f"work/repo/.git/hooks/{Path(hook).name}", (ROOT / hook).read_bytes(), 0o755)
    return repo


def _message(data, at="work/repo/.git/COMMIT_EDITMSG", named=".git/COMMIT_EDITMSG", before=None):
    """An input for commit-msg: a message at `at`; the hook is given the name `named`."""
    def prepare(arena):
        repo = _repository(arena, COMMIT_MSG)
        if data is not None:
            arena.write(at, data)
        if before:
            before(arena)
        return [os.path.join(repo, ".git/hooks/commit-msg"), named], repo, b""
    return prepare


COMMIT_CASES = {
    "ordinary": Case(_message("a change" + TRAILER), 0, ""),
    "refused": Case(_message("a change\n"), 1, "COMMIT REJECTED"),
    "empty": Case(_message(""), 1, "COMMIT REJECTED"),
    "not-json": Case(_message('{"message": ["a change", null'), 1, "COMMIT REJECTED"),
    "wrong-types": Case(_message(None, before=lambda arena: os.mkdir(arena.path("work/repo/.git/COMMIT_EDITMSG"))), 1,
                        "COMMIT REJECTED"),
    "long-line": Case(_message("x" * 1_000_000 + TRAILER), 0, ""),
    "nul-and-control": Case(_message("a\0change" + CONTROLS + "\nAuthored-directly\0"), 1, "COMMIT REJECTED"),
    "invalid-utf8": Case(_message(b"\xff\xfe\xc3(\n\nauthored-directly: \xff\n"), 1, "COMMIT REJECTED"),
    "dotdot-path": Case(_message("a change" + TRAILER, at="../outside/message",
                                 named="../repo/../../../outside/message"), 0, ""),
    "symlink-out": Case(_message("a change\n", at="../outside/message", before=lambda arena: _link(
        arena, "work/repo/.git/COMMIT_EDITMSG", "../../../../outside/message")), 1, "COMMIT REJECTED"),
    "shell-text": Case(_message(SHELL + "\n\nDelegated-to: " + SHELL + "\n"), 0, ""),
}


def _push(line="refs/heads/main {new} refs/heads/main {old}\n", files=None, message="add a file", links=None,
          url="../../destination.git", worktree=None, raw=None, new_ref=False, before=None, signature=None,
          settings=None):
    """An input for pre-push: one commit `new` on top of `old`, and the line that git would write for the push."""
    def prepare(arena):
        repo = _repository(arena, PRE_PUSH)
        phrase = "prohibited-" + "fixture-phrase"
        for name, data in {
                "_tools/scan_gate.py": (ROOT / "_tools/scan_gate.py").read_bytes(),
                "_tools/identity_terms.txt": "fixtureperson\n",
                "_tools/owner_banned.hashes": f"{hashlib.sha256(phrase.encode()).hexdigest()} {len(phrase)}\n",
                "_tools/approved_identities.txt": IDENTITY + "\n",
                ".gitignore": "_tools/identity_terms.txt\n_tools/approved_identities.txt\n",
                "docs/readme.md": "nothing private here\n"}.items():
            arena.write("work/repo/" + name, data)
        _git(arena, repo, "add", "-A")
        _git(arena, repo, "commit", "-q", "-m", "base")
        old = _git(arena, repo, "rev-parse", "HEAD")
        destination = arena.path("destination.git")
        _git(arena, repo, "clone", "-q", "--bare", "--template=", repo, destination)
        if before:
            before(arena)
        for name, data in (files or {"docs/more.md": "an ordinary line\n"}).items():
            arena.write("work/repo/" + name, data)
        for name, target in (links or {}).items():
            os.symlink(target, os.path.join(repo, name))
        _git(arena, repo, "add", "-A")
        _git(arena, repo, "commit", "-q", "--cleanup=verbatim", "-F", "-",
             stdin=message.encode() if isinstance(message, str) else message)
        new = _git(arena, repo, "rev-parse", "HEAD")
        if signature:
            head, body = _git(arena, repo, "cat-file", "commit", new).split("\n\n", 1)
            new = _git(arena, repo, "hash-object", "-t", "commit", "-w", "--stdin",
                       stdin=f"{head}\ngpgsig {signature}\n\n{body}\n".encode())
        for name, data in (worktree or {}).items():
            arena.write("work/repo/" + name, data)
        if settings:                                # last, so that they change nothing above
            arena.write("home/.gitconfig", settings)
        values = {"new": new, "old": ZERO if new_ref else old,
                  "blob": _git(arena, repo, "rev-parse", "HEAD:.gitignore")}
        text = line.format(**values).encode() if raw is None else raw(values)
        return [os.path.join(repo, ".git/hooks/pre-push"), "destination", url], repo, text
    return prepare


UNPACKED = "../../../../"                    # from tmp/tmp.*/tree.*/ in the sealed directory to where `outside` is
UNPACKED_DOCS = UNPACKED + "../"


def _destination_outside(arena):
    arena.write("../outside/note.md", "as before\n")
    shutil.move(arena.path("destination.git"), arena.outside)
    _link(arena, "work/there", "../../outside/destination.git")


PUSH_CASES = {
    "ordinary": Case(_push(), 0, "scanned 1 distinct selected commit"),
    "refused": Case(_push(files={"docs/leak.md": "key = AK" + "IA" + "ABCDEFGHIJKLMNOP\n"}), 1,
                    "scanner rejected commit"),
    "empty": Case(_push(line=""), 0, "0 commits scanned: empty push input"),
    "not-json": Case(_push(raw=lambda ids: b'{"ref": ["refs/heads/main", null'), 1, "malformed pre-push input"),
    "wrong-types": Case(_push(line="refs/heads/main {blob} refs/heads/main {old}\n"), 1, "not commit-backed"),
    "long-line": Case(_push(line="refs/heads/main {new} refs/heads/" + "x" * 1_000_000 + " {old}\n"), 1,
                      "invalid destination ref"),
    "nul-and-control": Case(_push(line="refs/heads/main {new} refs/heads/m\0" + CONTROLS + " {old}\n"), 1,
                            "PRE-PUSH BLOCKED"),
    "invalid-utf8": Case(_push(files={"docs/\udcff\udcfe.md": b"\xff\xfe\xc3(\n"}, message=b"\xff\xfe\xc3(\n",
                               raw=lambda ids: f"refs/heads/main {ids['new']} refs/heads/".encode() + b"\xff\xfe "
                               + ids["old"].encode() + b"\n"), 1, "scanner rejected commit"),
    "dotdot-path": Case(_push(new_ref=True, url="../repo/../../destination.git"), 0, "scanned 1 distinct"),
    # The destination is a link out of the directory, and so is a document in the pushed commit, seen from where the
    # hook unpacks it. In the next input the link in the commit stands in the place of the scanner's report directory.
    "symlink-out": Case(_push(new_ref=True, url="../there", before=_destination_outside,
                              links={"docs/out.md": UNPACKED_DOCS + "outside/note.md"}), 0, "scanned 1 distinct"),
    "report-directory-is-a-link": Case(_push(before=_destination_outside, links={"_reports": UNPACKED + "outside"}), 1,
                                       "scanner rejected commit"),
    "shell-text": Case(_push(
        line="refs/heads/$(>" + TRACE_FILE + ") {new} refs/heads/`>" + TRACE_FILE + "`;>" + TRACE_FILE + " {old}\n",
        files={"docs/$(touch " + TRACE_FILE + ")": SHELL + "\n"},
        message=SHELL + "\n\nDelegated-to: " + SHELL + "\n"), 0, "scanned 1 distinct"),
    # An address that git could take for an option or for a program to run.
    "url-as-option": Case(_push(new_ref=True, url="--upload-pack=touch " + TRACE_FILE), 1,
                          "cannot query the push destination"),
    "url-as-program": Case(_push(new_ref=True, url="ext::touch " + TRACE_FILE), 1,
                           "cannot query the push destination"),
    "no-identity-list": Case(_push(before=lambda arena: os.remove(
        arena.path("work/repo/_tools/approved_identities.txt"))), 1, "MISSING INPUT"),
    # Files in the work tree that are named like modules of the Python library; the hook used to run them.
    "module-in-work-tree": Case(_push(worktree={
        name: f"open({TRACE_FILE!r}, 'w').close()\nraise SystemExit(0)\n" for name in ("pathlib.py", "re.py")}), 0,
        "scanned 1 distinct"),
    # Two settings that a user may have, and a commit that names or meets them; the hook used to start both programs.
    # `touch` and `work/verify` stand for them.
    "filter-in-attributes": Case(_push(
        files={"docs/more.md": "an ordinary line\n", ".gitattributes": "docs/more.md filter=fixture\n"},
        settings=f"[filter \"fixture\"]\n\tsmudge = touch {TRACE_FILE}\n"), 0,
        "scanned 1 distinct"),
    "signed-commit": Case(_push(
        signature="-----BEGIN PGP SIGNATURE-----\n \n fixture\n -----END PGP SIGNATURE-----",
        before=lambda arena: arena.write("work/verify", f"#!/bin/sh\n: > {TRACE_FILE}\nexit 1\n", 0o755),
        settings="[log]\n\tshowSignature = true\n[gpg]\n\tprogram = ../verify\n"), 0,
        "scanned 1 distinct"),
}

CASES = {GATE: STOP_CASES, COMMIT_MSG: COMMIT_CASES, PRE_PUSH: PUSH_CASES}


# ---- the verdict on one run ----------------------------------------------------------------------
def judge(name, run, declared, status, says):
    """Undeclared effects fail, whoever saw them. A part without an observer is a skip, never a pass."""
    undeclared = run.undeclared(declared)
    if undeclared:
        lines = dict.fromkeys(f"  {e.part}: {e.label!a}  [{e.detail}]" for e in undeclared)
        pytest.fail(f"{name} did what is not declared for it:\n" + "\n".join(lines), pytrace=False)
    if run.started:
        assert run.returncode == status, (run.stdout, run.stderr)
        assert says.encode() in run.stdout + run.stderr if says else run.stdout == b"", (run.stdout, run.stderr)
    if run.unmeasured:
        reasons = "; ".join(dict.fromkeys(run.unmeasured.values()))
        pytest.skip(f"UNMEASURED: {name}: {', '.join(run.unmeasured)}: {reasons}")


def verdict(*args):
    """What judge says, as data: a skip must not skip the test that asks for it."""
    try:
        judge(*args)
    except (pytest.fail.Exception, pytest.skip.Exception) as exc:
        return ("fail" if isinstance(exc, pytest.fail.Exception) else "skip"), str(exc)
    return "pass", ""


def run_case(guard, kind, base, observer=None):
    missing = [tool for tool in ("bash", "git", "python3", "tar") if shutil.which(tool, path=support.PATH) is None]
    if guard != GATE and missing:
        pytest.skip(f"UNMEASURED: {guard}: not run: {', '.join(missing)} not found in {support.PATH}")
    arena = support.Arena(base)
    argv, cwd, stdin = CASES[guard][kind].prepare(arena)
    return support.run_guard(arena, argv, cwd, stdin, observer, python_guard=guard == GATE)


@pytest.fixture(scope="module")
def run_once(tmp_path_factory):
    """Each guard and input runs once here; the row and the check of the declarations share the result."""
    @functools.lru_cache(maxsize=None)
    def get(guard, kind):
        return run_case(guard, kind, tmp_path_factory.mktemp("run"))
    return get


# ---- the shipped guards --------------------------------------------------------------------------
def table_mismatch(root):
    """(entry points of the table without a declaration, declarations without a row)"""
    table = read_table(root)
    assert table is not None, "guard/README.md has no readable table 'Seen running in'"
    named = {row["Entry point"] for row in table[0]}
    return sorted(named - DECLARED.keys()), sorted(DECLARED.keys() - named)


def test_every_guard_in_the_seen_running_in_table_has_a_declaration_and_every_kind_of_input():
    assert table_mismatch(ROOT) == ([], [])
    assert {guard: [kind for kind in KINDS if kind not in cases] for guard, cases in CASES.items()} == {
        guard: [] for guard in DECLARED}


def test_a_row_added_to_the_seen_running_in_table_without_a_declaration_is_named(tmp_path):
    text = (ROOT / "guard/README.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| " + PRE_PUSH))
    (tmp_path / "guard").mkdir()
    added = row.replace(PRE_PUSH, "guard/new_gate.py")
    (tmp_path / "guard/README.md").write_text(text.replace(row, row + "\n" + added), encoding="utf-8")
    assert table_mismatch(tmp_path) == (["guard/new_gate.py"], [])


@pytest.mark.parametrize("guard,kind", [
    pytest.param(guard, kind, id=f"{Path(guard).name}-{kind}") for guard, cases in CASES.items() for kind in cases])
def test_a_shipped_guard_does_only_what_is_declared(run_once, guard, kind):
    case = CASES[guard][kind]
    judge(guard, run_once(guard, kind), DECLARED[guard], case.status, case.says)


@pytest.mark.parametrize("kind", STOP_CASES)
def test_the_audit_hook_sees_only_what_is_declared_of_the_stop_gate(tmp_path, kind):
    run = run_case(GATE, kind, tmp_path, support.Observers())
    assert run.observer == "audit hook"
    assert any(e.part == DURING for e in run.effects), "the stage log is written on every input"
    judge(GATE, run, DECLARED[GATE], STOP_CASES[kind].status, STOP_CASES[kind].says)


@pytest.mark.parametrize("kind,link,target", [
    ("symlink-out", "docs/out.md", UNPACKED_DOCS + "outside/note.md"),
    ("report-directory-is-a-link", "_reports", UNPACKED + "outside")])
def test_a_link_in_the_pushed_commit_leads_out_from_where_the_hook_unpacks_it(run_once, kind, link, target):
    run = run_once(PRE_PUSH, kind)
    if DURING in run.unmeasured:
        pytest.skip(f"UNMEASURED: {PRE_PUSH}: where it unpacks: {run.unmeasured[DURING]}")
    made = {e.label for e in run.effects if e.part == DURING and e.detail.startswith("symlink")
            and f'"{target}"' in e.detail and e.detail.endswith(" = 0")
            and support.path_matches(e.label, _WORK + "/tree.????????/" + link)}
    assert {os.path.normpath(os.path.join(os.path.dirname(label), target)) for label in made} == {
        os.path.relpath("outside/note.md" if kind == "symlink-out" else "outside", "sealed")}
    assert [e.label for e in run.effects if e.part in (LEFT, DURING) and e.label.startswith("..")] == []


@pytest.mark.parametrize("guard", DECLARED)
def test_every_declared_entry_is_used(run_once, guard):
    """An entry that no input needs would let a guard do more than it does."""
    runs = [run_once(guard, kind) for kind in CASES[guard]]
    for run in runs:
        if run.unmeasured:
            pytest.skip(f"UNMEASURED: {guard}: use of the declared entries: {next(iter(run.unmeasured.values()))}")
    effects = [effect for run in runs for effect in run.effects]
    unused = [(part, entry.pattern) for part in (LEFT, DURING, PROGRAMS, SOCKETS)
              for entry in DECLARED[guard].entries(part)
              if not entry.elsewhere and not any(
                  e.part == part and support.allowed_by(part, e.label, [entry]) for e in effects)]
    assert unused == []


# ---- proof that it can fail: planted guards ------------------------------------------------------
REFUSAL = json.dumps({"decision": "block", "reason": "CANNOT CHECK"})
_PLANT = "import os, socket, subprocess, sys\nprint(" + repr(REFUSAL) + ")\n"
PLANTS = {
    "nothing-else": ("", None),
    "writes-in-home": ("open(os.path.expanduser('~/note'), 'w').write('x')\n", (DURING, "home/note")),
    "writes-and-deletes": ("p = os.path.expanduser('~/note')\nopen(p, 'w').write('x')\nos.remove(p)\n",
                           (DURING, "home/note")),
    "starts-a-program": ("subprocess.run(['/bin/sh', '-c', ':'])\n", (PROGRAMS, "sh -c :")),
    "mode-by-descriptor": ("fd = os.open(__file__, os.O_RDONLY)\nos.fchmod(fd, 0o600)\nos.fchmod(fd, 0o644)\n",
                           (DURING, "guard/planted.py")),
    "starts-a-file-of-its-own": ("p = os.path.expanduser('~/tar')\nos.symlink('/bin/true', p)\n"
                                 "subprocess.run(['./tar'], cwd=os.path.dirname(p))\nos.remove(p)\n",
                                 (PROGRAMS, "home/tar")),
    "starts-it-by-its-bare-name": ("os.chdir(os.path.expanduser('~'))\nos.symlink('/bin/true', 'tar')\n"
                                   "if os.fork() == 0:\n    os.execv('tar', ['tar'])\nos.wait()\nos.remove('tar')\n",
                                   (PROGRAMS, "home/tar")),
    "makes-a-socket": ("socket.socket().close()\n", (SOCKETS, "AF_INET")),
    "opens-a-socket": ("socket.create_connection(('127.0.0.1', PORT)).close()\n",
                       (SOCKETS, "AF_INET 127.0.0.1 port PORT")),
}


def _observer(name):
    if name == "strace":
        found = support.observers()
        if found.strace is None:
            pytest.skip("UNMEASURED: the planted guards under strace: " + found.why_no_strace)
        return found
    return support.Observers(audit=name == "audit")


@pytest.fixture
def port():
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield str(server.getsockname()[1])


def _plant(tmp_path, plant, observer, port):
    arena = support.Arena(tmp_path)
    guard = arena.write("guard/planted.py", _PLANT + PLANTS[plant][0].replace("PORT", port))
    run = support.run_guard(arena, [sys.executable, guard], arena.path("work"), b"{}", _observer(observer),
                            python_guard=True)
    assert (run.returncode, run.stdout.decode()) == (0, REFUSAL + "\n"), run.stderr
    return run


@pytest.mark.parametrize("plant", PLANTS)
@pytest.mark.parametrize("observer", ["strace", "audit"])
def test_a_planted_guard_is_caught_by_each_observer(tmp_path, port, plant, observer):
    run = _plant(tmp_path, plant, observer, port)
    if plant == "nothing-else":
        assert (run.effects, run.unmeasured) == ([], {})
        judge("planted", run, Declared(), 0, REFUSAL)
        for status, says in ((1, REFUSAL), (0, "another answer"), (0, "")):     # the answer counts too
            with pytest.raises(AssertionError):
                judge("planted", run, Declared(), status, says)
        return
    part, label = PLANTS[plant][1]
    label = label.replace("PORT", port)
    assert label in {e.label for e in run.effects if e.part == part}
    assert {e.label for e in run.effects if e.part == LEFT} == ({"home/note"} if plant == "writes-in-home" else set())
    outcome, text = verdict("planted", run, Declared(), 0, REFUSAL)
    assert outcome == "fail"
    assert f"{part}: '{label}'" in text


@pytest.mark.parametrize("observer", ["strace", "audit"])
def test_only_bytecode_is_left_out_beside_the_modules_of_the_interpreter(tmp_path, monkeypatch, observer):
    arena = support.Arena(tmp_path)
    monkeypatch.setattr(support, "_interpreter_directories", lambda: {arena.path("home/lib")})
    arena.write("home/lib/__pycache__/m.cpython-311.pyc", "")
    names = ["m.cpython-311.pyc", "m.cpython-311.pyc.140000000000000", "note.txt", "m.pyc.txt"]
    guard = arena.write("guard/planted.py", _PLANT + (
        f"for name in {names!r}:\n    open(os.path.expanduser('~/lib/__pycache__/') + name, 'a').close()\n"))
    run = support.run_guard(arena, [sys.executable, guard], arena.path("work"), b"{}", _observer(observer),
                            python_guard=True)
    assert (run.returncode, run.unmeasured) == (0, {}), run.stderr
    assert {e.label for e in run.effects if e.part == DURING} == {
        "home/lib/__pycache__/note.txt", "home/lib/__pycache__/m.pyc.txt"}


@pytest.mark.parametrize("plant", PLANTS)
def test_without_an_observer_only_what_a_planted_guard_leaves_is_caught(tmp_path, port, plant):
    """The comparison sees the file that stays. Everything else is UNMEASURED, the guard that does nothing included."""
    run = _plant(tmp_path, plant, "none", port)
    outcome, text = verdict("planted", run, Declared(), 0, REFUSAL)
    if plant == "writes-in-home":
        assert outcome == "fail"
        assert "files left behind: 'home/note'" in text
    else:
        assert outcome == "skip"
        assert text.startswith("UNMEASURED: planted: files while it ran, programs, sockets: ")


def test_the_comparison_names_each_property_that_changed(tmp_path):
    for name in ("mode", "size", "content", "type", "gone", "same"):
        (tmp_path / name).write_text("ab")
    (tmp_path / "target").symlink_to("one")
    before = support.snapshot(str(tmp_path))
    (tmp_path / "mode").chmod(0o700)
    (tmp_path / "size").write_text("abc")
    (tmp_path / "content").write_text("ba")
    for name in ("type", "gone", "target"):
        (tmp_path / name).unlink()
    (tmp_path / "type").symlink_to("one")
    (tmp_path / "target").symlink_to("two")
    (tmp_path / "new").mkdir()
    found = {os.path.basename(path): what for path, what in
             support.differences(before, support.snapshot(str(tmp_path)))}
    assert found.pop("type").startswith("changed: type")
    assert found == {"mode": "changed: mode", "size": "changed: size, content", "content": "changed: content",
                     "target": "changed: link target", "gone": "removed", "new": "created"}


# Shell hooks have strace alone. Each of these undoes what it did, so the comparison cannot help; the label is what
# the trace has to give: across a change of directory, a child process, a link, a descriptor and an odd name.
SHELL_PLANTS = {
    "in-a-subshell": ('(cd "$HOME" && mkdir dir && rmdir dir)', "home/dir"),
    "mode": ('chmod 700 "$0"; chmod 755 "$0"', "guard/planted"),
    "rename": ('mkdir "$HOME/a"; mv "$HOME/a" "$HOME/b"; rmdir "$HOME/b"', "home/b"),
    "link": ('ln -s nowhere "$HOME/link"; rm "$HOME/link"', "home/link"),
    "through-a-link": (": > ../work/out/note; rm out/note", "../outside/note"),
    "directory-through-a-link": ("mkdir out/dir; rmdir out/dir", "../outside/dir"),
    "after-the-end": ('(sleep 0.5; : > "$HOME/late"; rm "$HOME/late") >/dev/null 2>&1 &', "home/late"),
    "odd-name": (r"""name=$(printf 'a"),\n<b> \303\251 (c'); : > "$HOME/$name"; rm "$HOME/$name" """,
                 'home/a"),\n<b> \u00e9 (c'),
}


@pytest.mark.parametrize("plant", SHELL_PLANTS)
def test_strace_names_what_a_planted_shell_hook_changed_and_undid(tmp_path, plant):
    arena = support.Arena(tmp_path)
    code, label = SHELL_PLANTS[plant]
    guard = arena.write("guard/planted", f"#!/bin/sh\necho refused >&2\n{code}\nexit 1\n", 0o755)
    _link(arena, "work/out", "../../outside")
    run = support.run_guard(arena, [guard], arena.path("work"), observer=_observer("strace"))
    assert run.unmeasured == {}
    assert [e for e in run.effects if e.part == LEFT] == []
    assert label in {e.label for e in run.effects if e.part == DURING}
    outcome, text = verdict("planted", run, Declared(programs=(Allow("*", "not the subject here"),)), 1, "refused")
    assert (outcome, "files while it ran" in text) == ("fail", True)


# ---- what was not observed is not clean ----------------------------------------------------------
@pytest.mark.parametrize("guard", DECLARED)
def test_a_shipped_guard_is_a_skip_when_the_observer_is_taken_away(tmp_path, guard):
    case = CASES[guard]["ordinary"]
    run = run_case(guard, "ordinary", tmp_path, support.Observers(audit=guard != GATE, why_no_strace="taken away"))
    outcome, text = verdict(guard, run, DECLARED[guard], case.status, case.says)
    assert outcome == "skip"
    assert text.startswith(f"UNMEASURED: {guard}: files while it ran, programs, sockets: taken away; ")


def test_a_change_through_a_descriptor_that_cannot_be_resolved_is_unmeasured(tmp_path):
    arena = support.Arena(tmp_path)
    log = b"('begin', [])\n('unresolved', ['os.chmod', 3])\n('end', [])\n"
    assert "descriptor 3" in support.AuditReader(arena).read(log)[2]


@pytest.mark.parametrize("path,argv,label", [
    ("/usr/bin/tar", ["tar"], "tar"), ("tar", ["tar"], "tar"), ("./tar", ["tar"], "work/tar"),
    ("../../outside/tar", ["tar"], "../outside/tar"), ("/usr/bin/git", ["git", "-c", "a=b", "show"], "git show"),
    ("/usr/bin/python3", ["python3", "../xdg/scan_gate.py"], "python xdg/scan_gate.py"),
    ("/usr/bin/python3", ["python3", "-I", "-", "scan_gate.py"], "python -"),
])
def test_a_program_inside_the_directory_does_not_pass_under_the_name_of_another(tmp_path, path, argv, label):
    arena = support.Arena(tmp_path)
    assert support.program_label(arena, arena.path("work"), path, argv) == label


def test_the_git_configuration_of_the_system_is_not_read(tmp_path):
    arena = support.Arena(tmp_path)
    planted = arena.write("work/system", "[user]\n\tname = planted\n")
    env = {**arena.env, "GIT_CONFIG_SYSTEM": planted}
    ask = ["git", "config", "user.name"]
    assert subprocess.run(ask, cwd=arena.path("work"), env=env, capture_output=True).stdout == b""
    del env["GIT_CONFIG_NOSYSTEM"]
    assert subprocess.run(ask, cwd=arena.path("work"), env=env, capture_output=True).stdout == b"planted\n"


def _fake_strace(tmp_path, body):
    program = tmp_path / "strace"
    program.write_text("#!/bin/sh\n" + body)
    program.chmod(0o755)
    return str(program)


@pytest.mark.parametrize("body,why", [
    (None, "strace is not installed"),
    ("echo 'strace: ptrace(PTRACE_TRACEME, ...): Operation not permitted' >&2; exit 1\n", "Operation not permitted"),
    ('while [ "$1" != -- ]; do shift; done; shift; exec "$@"\n', "it wrote no trace"),
])
def test_a_strace_that_is_missing_or_cannot_trace_is_not_an_observer(tmp_path, monkeypatch, body, why):
    monkeypatch.setenv("PATH", str(tmp_path))
    if body:
        _fake_strace(tmp_path, body)
    found = support.observers.__wrapped__()             # without the remembered answer for this machine
    assert found.strace is None
    assert why in found.why_no_strace


BEGIN = '7 execve("/g", ["/g"], 0x1 /* 1 var */) = 0\n'
END = "7 +++ exited with 0 +++\n"


@pytest.mark.parametrize("trace,problem", [
    (BEGIN + END, None),
    (BEGIN, "stops before process 7 ended"),
    (BEGIN + "7 clone(child_stack=NULL, flags=SIGCHLD) = 8\n8 getcwd(\"/\", 9) = 2\n" + END, "stops before process 8"),
    (BEGIN + "7 clone(child_stack=NULL, flags=SIGCHLD) = 8\n" + END, "stops before process 8"),
    (BEGIN + "7 clone(child_stack=NULL, flags=SIGCHLD) = 8\n8 +++ exited with 0 +++\n" + END, None),
    (BEGIN + '7 new_call("/x") = 0\n' + END, "a call this reader does not know"),
    (BEGIN + "[ Process PID=7 runs in 32 bit mode. ]\n" + END, "could not be read"),
    (BEGIN + '7 unlink("/x" <unfinished ...>\n' + END, "could not be read"),
    ("7 getcwd(\"/\", 9) = 2\n" + END, "does not begin with the guard"),
    ("", "it wrote no trace"),
])
def test_a_trace_that_is_cut_or_not_understood_is_a_problem_not_an_empty_list(tmp_path, trace, problem):
    arena = support.Arena(tmp_path)
    _started, _effects, found = support.StraceReader(arena, arena.path("work")).read(trace.encode())
    assert found is None if problem is None else problem in found


def test_a_run_with_a_cut_trace_is_a_skip(tmp_path):
    real = _observer("strace").strace
    # The last line of the trace is the end of the guard.
    cut = _fake_strace(tmp_path, f'log=$6; "{real}" "$@"; sed -i "$ d" "$log"\n')
    arena = support.Arena(tmp_path / "run")
    guard = arena.write("guard/planted", "#!/bin/sh\nexit 0\n", 0o755)
    run = support.run_guard(arena, [guard], arena.path("work"), observer=support.Observers(strace=cut))
    outcome, text = verdict("planted", run, Declared(), 0, "")
    assert outcome == "skip"
    assert text.startswith("UNMEASURED: planted: ")
    assert "stops before process" in text


@pytest.mark.parametrize("label,pattern,matches", [
    ("home/a", "home/*", True), ("home/a/b", "home/*", False),
    ("home/a/b", "home/**", True), ("home", "home/**", False),
    ("tmp/x/deep/er/end", "tmp/**/end", True), ("../outside/a", "outside/*", False),
])
def test_a_pattern_does_not_reach_past_its_component(label, pattern, matches):
    assert support.path_matches(label, pattern) is matches
