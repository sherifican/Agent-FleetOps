"""templates/protected-paths.yml.template: the text keeps its rules and the script gives the right answer.

The workflow was never run on the hosting side. The text is checked line by line, without a YAML
parser, and the script in its run block is executed against a stand-in server on this machine.
BROKEN lists one change for each rule, and each has to be caught.
"""
import ast
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import textwrap
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "protected-paths.yml.template"
TEXT = TEMPLATE.read_text(encoding="utf-8")
RUN = "        run: |\n"
LABEL = "protected-paths-approved"
HEAD = "a" * 40
KEYS = ["name", "on", "pull_request_target", "types", "permissions", "pull-requests", "jobs",
        "protected-paths", "runs-on", "timeout-minutes", "steps", "- name", "env", "GH_TOKEN"]
EVENTS = {"opened", "synchronize", "reopened", "edited", "labeled", "unlabeled"}


# ---------------------------------------------------------------- the text

def _parts(text):
    """(the workflow lines without comments, the text of the run block, which ends the file)."""
    head, _, block = text.partition(RUN)
    return [line for line in head.split("\n") if line.strip() and not line.lstrip().startswith("#")], block


def _under(lines, key):
    """The lines below a top-level key."""
    if key not in lines:
        return None
    rest = lines[lines.index(key) + 1:]
    return rest[:next((i for i, line in enumerate(rest) if not line.startswith(" ")), len(rest))]


def _text_problems(text):
    lines, block = _parts(text)
    problems = []
    trigger = _under(lines, "on:") or []
    types = re.fullmatch(r"    types: \[([a-z, ]+)\]", trigger[1]) if len(trigger) == 2 else None
    if trigger[:1] != ["  pull_request_target:"] or not types:
        problems.append("trigger")
    elif set(types[1].split(", ")) != EVENTS:
        problems.append("events")
    if _under(lines, "permissions:") != ["  pull-requests: read"] or sum("permissions" in l for l in lines) != 1:
        problems.append("rights")
    # A list of what is there, not of what is forbidden: no action, no second step, no condition
    # that skips the job (a skipped job counts as passed), no result that is ignored.
    if [line.split(":")[0].strip() for line in lines] != KEYS:
        problems.append("keys")
    if [line.strip() for line in lines if "${{" in line] != ["GH_TOKEN: ${{ github.token }}"] or "${{" in block:
        problems.append("expression")
    shell = textwrap.dedent(block).strip("\n").split("\n")
    if shell[0] != "python3 -I - <<'PY'" or shell[-1] != "PY" or "PY" in shell[1:-1]:
        return problems + ["shell"]
    tree = ast.parse("\n".join(shell[1:-1]))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    of_os = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
             and isinstance(node.value, ast.Name) and node.value.id == "os"}
    if (imported != {"json", "os", "sys", "urllib.request"} or of_os != {"environ"}
            or any(isinstance(node, ast.ImportFrom) for node in ast.walk(tree))
            or names & {"eval", "exec", "compile", "getattr", "__import__"}):
        problems.append("executes")
    return problems


def test_the_text_keeps_every_rule():
    assert _text_problems(TEXT) == []


def test_the_template_is_not_active():
    assert TEMPLATE.suffix == ".template"
    active = [path for path in (ROOT / ".github" / "workflows").iterdir()
              if "protected-paths" in path.name or "pull_request_target" in path.read_text(encoding="utf-8")]
    assert active == []


def test_what_it_does_not_do_is_written_in_the_template_and_in_the_readme():
    comment = " ".join(line.lstrip("# ") for line in TEXT.split("\n") if line.startswith("#"))
    readme = (ROOT / "templates" / "README.md").read_text(encoding="utf-8")
    section = readme.partition("## `protected-paths.yml.template`")[2].partition("\n## ")[0]
    for text in (comment, " ".join(section.split())):
        assert "It is off until someone turns it on" in text
        assert "until it is made a required check" in text
        assert "It was never run on the hosting side" in text


# ---------------------------------------------------------------- the script

def _file(name, status="modified", **more):
    return {"filename": name, "status": status, **more}


def _many(count, *more):
    return [_file(f"docs/{i}.md") for i in range(count)] + list(more)


def _case(files, status, action="opened", set_label=None, labels=(), **server):
    return {"files": files, "status": status, "action": action, "set_label": set_label,
            "labels": labels, **server}


GUARD = [_file("guard/a.py")]
CASES = {
    # Nothing protected: passes.
    "ordinary": _case([_file("docs/a.md"), _file("tui/b.py", "added")], 0),
    "no-files": _case([], 0),
    "names-that-only-look-alike": _case([_file(n) for n in (
        "guardian/a", "docs/guard/a", "specs.md", "my_tools/a", ".github/labeler.yml")], 0),
    "ordinary-rename": _case([_file("docs/b", "renamed", previous_filename="docs/a")], 0),
    "250-ordinary-files": _case(_many(250), 0),
    # Protected: fails.
    "guard-changed": _case(GUARD, 1),
    "tools-added": _case([_file("_tools/new.py", "added")], 1),
    "workflow-changed": _case([_file(".github/workflows/a.yml")], 1),
    "specs-deleted": _case([_file("specs/a.md", "removed")], 1),
    "renamed-from": _case([_file("docs/a.py", "renamed", previous_filename="guard/a.py")], 1),
    "old-name-and-another-status": _case([_file("docs/a.py", "modified", previous_filename="guard/a.py")], 1),
    "old-name-and-no-status": _case([_file("docs/a.py", None, previous_filename="guard/a.py")], 1),
    "renamed-to": _case([_file("guard/a.py", "renamed", previous_filename="docs/a.py")], 1),
    "folder-replaced-by-a-file": _case([_file("guard", "added")], 1),
    "one-among-others": _case(_many(3, *GUARD), 1),
    "on-the-second-page": _case(_many(100, *GUARD), 1),
    "on-the-third-page": _case(_many(249, *GUARD), 1),
    # The label.
    "label-set": _case(GUARD, 0, "labeled", LABEL, [LABEL]),
    "label-set-among-others": _case(GUARD, 0, "labeled", LABEL, ["bug", LABEL]),
    "another-label-set": _case(GUARD, 1, "labeled", "bug", ["bug"]),
    "label-from-before-a-push": _case(GUARD, 1, "synchronize", None, [LABEL]),
    "label-from-before-another-label": _case(GUARD, 1, "labeled", "bug", ["bug", LABEL]),
    "label-from-before-a-new-title": _case(GUARD, 1, "edited", None, [LABEL]),
    "label-taken-off": _case(GUARD, 1, "unlabeled", LABEL, []),
    "label-set-and-taken-off-again": _case(GUARD, 1, "labeled", LABEL, []),
    # Not read, so not passed; the label does not help.
    "files-refused": _case(_many(2), 2, broken="files", answer=(403, b"{}")),
    "files-not-json": _case(_many(2), 2, broken="files", answer=(200, b"<html>")),
    "files-an-object": _case([], 2, broken="files", answer=(200, b"{}")),
    "files-cut-inside": _case(_many(2), 2, broken="files", answer=(200, b'[{"filename": "docs/a"')),
    "second-page-refused": _case(_many(100, *GUARD), 2, broken="files", page=2, answer=(500, b"")),
    "second-page-empty": _case(_many(100, *GUARD), 2, broken="files", page=2, answer=(200, b"[]")),
    "more-files-than-listed": _case(_many(2), 2, pull={"changed_files": 3}),
    "more-than-3000-files": _case(_many(3000), 2, pull={"changed_files": 3001}),
    "a-list-without-an-end": _case(_many(2), 2, broken="files", page=None,
                                   answer=(200, json.dumps(_many(100)).encode())),
    "one-file-twice-hides-another": _case([_file("docs/a"), _file("docs/a")], 2),
    "pull-request-refused": _case(_many(2), 2, broken="pull", answer=(404, b"{}")),
    "no-count": _case(_many(2), 2, pull={"changed_files": None}),
    "another-base": _case(_many(2), 2, pull={"base": {"ref": "other"}}),
    "another-base-and-the-label": _case(GUARD, 2, "labeled", LABEL, [LABEL], pull={"base": {"ref": "other"}}),
    "no-base": _case(_many(2), 2, pull={"base": None}),
    "newer-commit": _case(_many(2), 2, pull={"head": {"sha": "b" * 40}}),
    "rename-without-the-old-name": _case([_file("docs/a", "renamed")], 2),
    "rename-with-an-empty-old-name": _case([_file("docs/a", "renamed", previous_filename=None)], 2),
    "file-without-a-name": _case([{"status": "modified"}], 2),
    "file-with-an-empty-name": _case([_file("")], 2),
    "label-set-but-files-refused": _case(GUARD, 2, "labeled", LABEL, [LABEL], broken="files",
                                         answer=(403, b"{}")),
}


class _Server(ThreadingHTTPServer):
    daemon_threads = True


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        case, url = self.server.case, urlsplit(self.path)
        assert self.headers["Authorization"] == "Bearer stand-in"
        page = 1
        if url.path == "/repos/o/r/pulls/7/files":
            query = parse_qs(url.query)
            page, size = int(query.get("page", ["1"])[0]), int(query.get("per_page", ["30"])[0])
            kind, data = "files", case["files"][(page - 1) * size:page * size]
        elif url.path == "/repos/o/r/pulls/7":
            kind, data = "pull", {"head": {"sha": HEAD}, "base": {"ref": "main"},
                                  "changed_files": len(case["files"]),
                                  "labels": [{"name": name} for name in case["labels"]],
                                  **case.get("pull", {})}
        else:
            kind, data = "unknown", None
        status, body = 200, json.dumps(data).encode()
        if kind == "unknown":
            status = 404
        elif case.get("broken") == kind and case.get("page", 1) in (page, None):
            status, body = case["answer"]
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    server = _Server(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def _run(server, tmp_path, case, text=TEXT):
    """The run block as a runner starts it: a file for bash -e, and the event in a file."""
    server.case = case
    event = {"action": case["action"],
             "pull_request": {"number": 7, "head": {"sha": HEAD}, "base": {"ref": "main"}}}
    if case["set_label"]:
        event["label"] = {"name": case["set_label"]}
    (tmp_path / "event.json").write_text(json.dumps(case.get("event", event)), encoding="utf-8")
    (tmp_path / "step.sh").write_text(textwrap.dedent(_parts(text)[1]), encoding="utf-8")
    env = {name: value for name, value in os.environ.items() if not name.lower().endswith("_proxy")}
    env.update(GH_TOKEN="stand-in", GITHUB_REPOSITORY="o/r", GITHUB_EVENT_PATH=str(tmp_path / "event.json"),
               GITHUB_API_URL=f"http://127.0.0.1:{server.server_port}", no_proxy="127.0.0.1")
    return subprocess.run(["bash", "-e", str(tmp_path / "step.sh")], cwd=tmp_path, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


SAYS = {0: "PASSED", 1: "FAILED: ", 2: "NOT CHECKED, so not passed: "}


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_script_gives_the_right_answer(server, tmp_path, name):
    result = _run(server, tmp_path, CASES[name])
    assert result.returncode == CASES[name]["status"], result.stdout + result.stderr
    assert result.stderr == ""
    last = result.stdout.split("\n")[-2]
    assert last.startswith(SAYS[CASES[name]["status"]]), result.stdout


@pytest.mark.parametrize("event", [{}, [], {"action": "opened", "pull_request": None}])
def test_an_event_that_cannot_be_read_does_not_pass(server, tmp_path, event):
    result = _run(server, tmp_path, dict(CASES["ordinary"], event=event))
    assert result.returncode == 2, result.stdout + result.stderr
    assert result.stdout.startswith(SAYS[2])


def test_a_file_name_cannot_start_a_line_of_the_log(server, tmp_path):
    name = "guard/a\n::error::x\r::add-mask::y"
    result = _run(server, tmp_path, _case([_file(name)], 1))
    assert result.returncode == 1
    assert f"protected: {name!a}" in result.stdout.split("\n")
    assert not any(line.lstrip().startswith("::") for line in re.split(r"[\r\n]", result.stdout))


# ---------------------------------------------------------------- one change for each rule

CHECKOUT = "    steps:\n      - uses: actions/checkout@v4\n"
BROKEN = {  # name: (old text, new text, the text rule or the case that has to catch it)
    "runs-from-the-pull-request": ("  pull_request_target:", "  pull_request:", "trigger"),
    "a-second-trigger": ("permissions:\n", "  push:\npermissions:\n", "trigger"),
    "no-run-after-a-push": ("synchronize, ", "", "events"),
    "no-run-after-a-new-base": ("edited, ", "", "events"),
    "more-rights": ("  pull-requests: read\n", "  pull-requests: read\n  contents: write\n", "rights"),
    "write-right": ("pull-requests: read", "pull-requests: write", "rights"),
    "no-rights-stated": ("permissions:\n  pull-requests: read\n", "", "rights"),
    "rights-of-the-job": ("    timeout-minutes: 5\n", "    timeout-minutes: 5\n    permissions: write-all\n",
                          "rights"),
    "checks-out": ("    steps:\n", CHECKOUT, "keys"),
    "checks-out-in-one-line": ("    steps:\n", "    steps:\n      - {uses: actions/checkout@v4}\n", "keys"),
    "checks-out-afterwards": ("          PY\n", "          PY\n      - uses: actions/checkout@v4\n", "shell"),
    "second-run-block": ("    steps:\n", "    steps:\n      - run: git fetch\n", "keys"),
    "fetches-in-the-shell": ("          python3 -I", "          git fetch origin\n          python3 -I", "shell"),
    "title-in-the-shell": ("          python3 -I", "          echo '${{ github.event.pull_request.title }}'\n"
                           "          python3 -I", "expression"),
    "title-in-the-environment": ("        env:\n", "        env:\n          T: ${{ github.head_ref }}\n",
                                 "expression"),
    "starts-a-program": ("import json, os, sys,", "import json, os, subprocess, sys,", "executes"),
    "starts-a-shell": ("          try:\n", "          os.system('make')\n          try:\n", "executes"),
    "job-can-be-skipped": ("    timeout-minutes: 5\n", "    timeout-minutes: 5\n    if: github.actor != 'x'\n",
                           "keys"),
    "red-is-ignored": ("    timeout-minutes: 5\n", "    timeout-minutes: 5\n    continue-on-error: true\n",
                       "keys"),
    "guard-not-protected": ('"guard/", ', "", "guard-changed"),
    "tools-not-protected": ('"_tools/", ', "", "tools-added"),
    "workflows-not-protected": ('".github/workflows/", ', "", "workflow-changed"),
    "specs-not-protected": (', "specs/")', ")", "specs-deleted"),
    "too-much-protected": ('"guard/"', '"guard"', "names-that-only-look-alike"),
    "folder-itself-not-protected": ('path == name.rstrip("/") or ', "", "folder-replaced-by-a-file"),
    "old-name-not-read": ('if entry["status"] == "renamed" or entry.get("previous_filename") is not None:',
                          "if False:", "renamed-from"),
    "old-name-only-with-one-status": (' or entry.get("previous_filename") is not None', "",
                                      "old-name-and-another-status"),
    "rename-without-old-name-accepted": ('entry["status"] == "renamed" or ', "", "rename-without-the-old-name"),
    "another-base-accepted": ('now["base"]["ref"] != base', "False", "another-base-and-the-label"),
    "new-name-not-read": ("touched.update(names)", "touched.add(names[-1])", "renamed-to"),
    "deleted-not-read": ("                  for entry in entries:\n",
                         "                  for entry in entries:\n"
                         "                      if entry['status'] == 'removed':\n"
                         "                          files.add(entry['filename']); continue\n", "specs-deleted"),
    "first-page-only": ("range(1, 32)", "range(1, 2)", "250-ordinary-files"),
    "first-page-only-and-no-count": ("now = ask(pull)", "now = dict(ask(pull), changed_files=len(files))",
                                     "second-page-empty"),
    "count-not-compared": ('now["changed_files"] != len(files)', "False", "more-files-than-listed"),
    "list-shape-not-checked": ("not isinstance(entries, list)", "False", "files-an-object"),
    "empty-name-accepted": ("if not all(isinstance(name, str) and name for name in names)", "if False",
                            "file-with-an-empty-name"),
    "newer-commit-accepted": ('now["head"]["sha"] != head', "False", "newer-commit"),
    "unreadable-passes": ("sys.exit(2)", "sys.exit(0)", "files-refused"),
    "protected-passes": ("sys.exit(1)", "sys.exit(0)", "guard-changed"),
    "label-never-counts": ("if found and not approved:", "if found:", "label-set"),
    "any-label-counts": ('and event["label"]["name"] == LABEL\n', "\n", "label-from-before-another-label"),
    "old-label-counts": ('event["action"] == "labeled" and event["label"]["name"] == LABEL', "True",
                         "label-from-before-a-push"),
    "label-now-not-read": ('LABEL in [label["name"] for label in now["labels"]]', "True",
                           "label-set-and-taken-off-again"),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_a_change_that_breaks_a_rule_is_caught(server, tmp_path, name):
    old, new, catcher = BROKEN[name]
    assert TEXT.count(old) == 1, "the change does not apply to exactly one place"
    text = TEXT.replace(old, new)
    if catcher in CASES:
        result = _run(server, tmp_path, CASES[catcher], text)
        assert result.returncode != CASES[catcher]["status"], result.stdout
        # The changed script ran to an answer of its own; it did not just crash.
        assert result.stderr == "" and result.stdout.split("\n")[-2].startswith(tuple(SAYS.values()))
    else:
        assert catcher in _text_problems(text)
