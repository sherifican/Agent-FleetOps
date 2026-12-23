"""The text of an annotated tag is published text: the ref gate holds it to the secret scan.

Every planted value is made of two parts, so that this file is not a finding itself.
"""
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zlib

import pytest

ROOT = Path(__file__).resolve().parents[2]
TRAILER = "Co-Authored-By: Claude <noreply@anthropic.com>"
KEY = "sk-ant-" + "x1" * 12
VALUES = {
    "anthropic-key": KEY,
    "openai-style-key": "sk-" + "A1" * 12,
    "openai-segmented-key": "sk-" + "proj-" + "b2" * 12,
    "github-token": "ghp_" + "C3" * 12,
    "generic-key-assign": "api_key" + " = '" + "d4" * 8 + "'",
    "aws-key": "AKIA" + "E5" * 8,
    "private-key-block": "-----BEGIN RSA " + "PRIVATE KEY-----",
}


@pytest.fixture(autouse=True)
def _hermetic_git(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _load(name, path=None):
    spec = importlib.util.spec_from_file_location(name, path or ROOT / "_tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "r"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "commit", "-q", "--allow-empty", "-m", "A")
    return path


def _git(repo, *args):
    identity = ["-c", "user.name=fixture", "-c", "user.email=fixture" + "@" + "example.invalid"]
    return subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True,
                          text=True).stdout.strip()


def _tag(repo, name, text, target="HEAD"):
    _git(repo, "tag", "-a", name, target, "-m", text)
    return "tag " + _git(repo, "rev-parse", f"refs/tags/{name}")[:9]


def _raw_tag(repo, name, text, separator=b"\n\n"):
    """A tag object with exactly these bytes as its text; git tag would clean them."""
    head = _git(repo, "rev-parse", "HEAD")
    body = (f"object {head}\ntype commit\ntag {name}\ntagger t <t> 0 +0000").encode() + separator + text
    data = b"tag %d\0" % len(body) + body
    sha = hashlib.sha1(data).hexdigest()
    path = repo / ".git" / "objects" / sha[:2] / sha[2:]
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(zlib.compress(data))
    _git(repo, "update-ref", f"refs/tags/{name}", sha)
    return "tag " + sha[:9]


def _check(repo, capsys, gate=None):
    capsys.readouterr()
    status = (gate or _load("ref_gate")).check(str(repo))
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def _findings(out):
    """The lines under the heading of the secret rule."""
    lines = out.split("\n")
    heads = [i for i, line in enumerate(lines) if "secret(s) in the text of annotated tags" in line]
    assert len(heads) == 1, out
    body = []
    for line in lines[heads[0] + 1:]:
        if not line.startswith("         "):
            break
        body.append(line.strip())
    return body


@pytest.mark.parametrize("name", sorted(VALUES))
def test_a_secret_in_a_tag_is_a_finding_and_is_not_printed(repo, capsys, name):
    tag = _tag(repo, "v1", f"release\n\nnotes\nvalue {VALUES[name]} end")
    status, out, err = _check(repo, capsys)
    assert status == 1, out + err
    assert _findings(out) == [f"{tag}:4  SECRET  {name}"]
    assert VALUES[name] not in out + err
    assert "=> VIOLATIONS" in out


def _nested(repo):
    tag = _tag(repo, "inner", KEY)
    _tag(repo, "outer", "outer", "refs/tags/inner")
    _git(repo, "tag", "-d", "inner")
    return tag


def _outside_tags(repo):
    tag = _tag(repo, "x", KEY)
    _git(repo, "update-ref", "refs/remotes/origin/x", "refs/tags/x")
    _git(repo, "tag", "-d", "x")
    return tag


PLACES = {
    "subject": lambda repo: _tag(repo, "v1", KEY),
    "nested-inner-tag": _nested,
    "ref-outside-refs-tags": _outside_tags,
    "utf-16-without-bom": lambda repo: _raw_tag(repo, "v1", KEY.encode("utf-16-le")),
    "utf-16-with-bom": lambda repo: _raw_tag(repo, "v1", b"\xff\xfe" + KEY.encode("utf-16-le")),
    "invalid-utf-8-inside": lambda repo: _raw_tag(repo, "v1", KEY[:12].encode() + b"\xff" + KEY[12:].encode()),
}


@pytest.mark.parametrize("place", sorted(PLACES))
def test_a_secret_is_found_wherever_a_tag_can_hold_it(repo, capsys, place):
    tag = PLACES[place](repo)
    status, out, err = _check(repo, capsys)
    assert status == 1, out + err
    assert _findings(out) == [f"{tag}:1  SECRET  anthropic-key"]


def test_a_tag_object_without_a_blank_line_is_scanned_whole(repo, capsys):
    tag = _raw_tag(repo, "v1", KEY.encode() + b"\n", separator=b"\nnote ")
    status, out, _ = _check(repo, capsys)
    assert status == 1, out
    assert _findings(out) == [f"{tag}:5  SECRET  anthropic-key"]


def _headed_tag(repo, name=b"v1", tagger=b"t <t> 0 +0000", ref="v1"):
    """A tag object with these bytes as its name and its tagger, and a clean text."""
    body = f"object {_git(repo, 'rev-parse', 'HEAD')}\ntype commit\n".encode()
    body += b"tag " + name + b"\n" + (b"tagger " + tagger + b"\n" if tagger else b"") + b"\nrelease\n"
    data = b"tag %d\0" % len(body) + body
    sha = hashlib.sha1(data).hexdigest()
    path = repo / ".git" / "objects" / sha[:2] / sha[2:]
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(zlib.compress(data))
    _git(repo, "update-ref", f"refs/tags/{ref}", sha)
    return "tag " + sha[:9]


HEADED = {
    "name": (dict(name=KEY.encode()), "name"),
    "name-without-a-tagger": (dict(name=KEY.encode(), tagger=b""), "name"),
    "name-in-utf-16": (dict(name=KEY.encode("utf-16-le")), "name"),
    "tagger": (dict(tagger=KEY.encode() + b" <t> 0 +0000"), "tagger"),
}


@pytest.mark.parametrize("case", sorted(HEADED))
def test_a_secret_in_the_name_or_the_tagger_line_is_a_finding_and_is_not_printed(repo, capsys, case):
    fields, part = HEADED[case]
    tag = _headed_tag(repo, **fields)
    status, out, err = _check(repo, capsys)
    assert status == 1, out + err
    assert _findings(out) == [f"{tag}:{part}  SECRET  anthropic-key"]
    assert KEY not in out + err


def test_a_secret_in_the_name_is_not_printed_with_a_stray_ref_either(repo, capsys):
    _git(repo, "checkout", "-q", "--orphan", "side")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "S")
    tag = _headed_tag(repo, name=KEY.encode(), ref=KEY)
    _git(repo, "checkout", "-q", "main")
    status, out, err = _check(repo, capsys)
    assert status == 1 and _findings(out) == [f"{tag}:name  SECRET  anthropic-key"]
    assert "(not shown: the name of this tag holds a secret) @ " + tag[4:] in out and "refs/heads/side @ " in out
    assert KEY not in out + err


AWS = VALUES["aws-key"]
DOC = "sk-ant-" + "x1" * 5 + "-192.0.2.7-" + "x1" * 5


def _orphan(repo):
    return _git(repo, "commit-tree", _git(repo, "write-tree"), "-m", "orphan")


def _stray(repo, name, header=None, tagger="t"):
    """A ref on an unpublished commit; with HEADER it is an annotated tag with that name inside. Its short id."""
    sha = _orphan(repo)
    if header is not None:
        body = f"object {sha}\ntype commit\ntag {header}\ntagger {tagger} <t> 1700000000 +0000\n\nbody\n"
        sha = subprocess.run(["git", "hash-object", "-t", "tag", "-w", "--stdin"], cwd=repo, input=body, text=True,
                             check=True, capture_output=True).stdout.strip()
    _git(repo, "update-ref", name, sha)
    return sha[:9]


STRAYS = {
    "annotated-tag-key-in-the-tagger-too": ("refs/tags/" + AWS, "v1", AWS + " x"),
    "annotated-tag-clean-header": ("refs/tags/" + AWS, "v1", "t"),
    "lightweight-tag": ("refs/tags/" + AWS, None, None),
    "branch": ("refs/heads/" + AWS, None, None),
    "rewrite-leftover": ("refs/original/refs/heads/" + AWS, None, None),
    "inside-a-longer-name": ("refs/heads/fix/" + KEY + "/x", None, None),
    # As in a file: the address is taken out before the search, and what stands around it is one text.
    "around-a-documentation-address": ("refs/heads/" + DOC, None, None),
}


@pytest.mark.parametrize("case", sorted(STRAYS))
def test_a_stray_ref_whose_own_name_holds_a_secret_is_shown_without_it(repo, capsys, case):
    """The header of the tag was all that decided, and a branch or a lightweight tag has none."""
    sha = _stray(repo, *STRAYS[case])
    status, out, err = _check(repo, capsys)
    assert (status, err) == (1, ""), out + err
    assert f"         (not shown: the name of this ref holds a secret) @ {sha}" in out.split("\n")
    assert AWS not in out and KEY not in out and DOC not in out


def _allowed_tag(repo, name, how):
    """A tag on the publishing ref. HOW "header" has the name inside the object as well."""
    if how == "lightweight":
        _git(repo, "tag", name)
        return _git(repo, "rev-parse", "HEAD")[:9]
    return _headed_tag(repo, name=name.encode() if how == "header" else b"v1", ref=name)[4:]


NAMES = {"alone": AWS, "inside-a-longer-name": "release/" + KEY + "/x", "around-a-documentation-address": DOC}


@pytest.mark.parametrize("how", ["lightweight", "annotated"])
@pytest.mark.parametrize("case", sorted(NAMES))
def test_a_tag_on_published_history_whose_name_holds_a_secret_is_a_finding(repo, capsys, case, how):
    """Rule 1 lets the tag pass, so nothing read its name, and a push publishes that name."""
    _git(repo, "tag", "v0.1")
    sha = _allowed_tag(repo, NAMES[case], how)
    status, out, err = _check(repo, capsys)
    assert (status, err) == (1, ""), out + err
    lines = out.split("\n")
    head = lines.index("  [FAIL] 1 tag(s) on published history whose name holds a secret:")
    assert lines[head + 1:] == [f"         (not shown: the name of this ref holds a secret) @ {sha}",
                                "  => VIOLATIONS", ""]
    assert "  [OK]   no stray publishable refs" in lines
    assert AWS not in out and KEY not in out and DOC not in out and "v0.1" not in out


def test_the_name_of_a_tag_and_the_name_in_its_object_are_two_findings(repo, capsys):
    sha = _allowed_tag(repo, AWS, "header")
    status, out, _ = _check(repo, capsys)
    assert status == 1 and _findings(out) == [f"tag {sha}:name  SECRET  aws-key"]
    assert f"         (not shown: the name of this ref holds a secret) @ {sha}" in out.split("\n")


def test_a_name_with_a_secret_is_found_beside_a_stray_ref(repo, capsys):
    """Only the tag that passes is under the new heading; the stray one stays under rule 1."""
    sha, stray = _allowed_tag(repo, AWS, "lightweight"), _stray(repo, "refs/tags/" + KEY)
    status, out, _ = _check(repo, capsys)
    assert status == 1
    assert [line for line in out.split("\n") if "FAIL" in line or " @ " in line] == [
        line for line in out.split("\n") if line.startswith("  [FAIL] 1 ref(s) outside the allow-list")] + [
        f"         (not shown: the name of this ref holds a secret) @ {stray}",
        "  [FAIL] 1 tag(s) on published history whose name holds a secret:",
        f"         (not shown: the name of this ref holds a secret) @ {sha}"]


def test_a_long_list_of_names_is_cut_and_says_so(repo, capsys):
    for number in range(22):
        _git(repo, "tag", f"{AWS}/{number}")
    status, out, _ = _check(repo, capsys)
    assert status == 1 and "  [FAIL] 22 tag(s) on published history whose name holds a secret:" in out
    assert out.count("the name of this ref holds a secret) @ ") == 20 and "         … and 2 more" in out


@pytest.mark.parametrize("ref", ["refs/heads/" + AWS, "refs/tags/" + AWS])
def test_a_publishing_ref_whose_name_holds_a_secret_is_refused_without_it(repo, capsys, ref):
    """The report names the publishing ref, so it is looked at before the first line."""
    _git(repo, "update-ref", ref, "HEAD")
    _git(repo, "config", "fleetops.publishRef", ref)
    assert _check(repo, capsys) == (1, "ref_gate: REFUSED fleetops.publishRef holds a secret, so it is not shown\n", "")


def test_control_a_configured_publishing_ref_passes(repo, capsys):
    _git(repo, "branch", "-m", "main", "release")
    _git(repo, "config", "fleetops.publishRef", "refs/heads/release")
    _git(repo, "tag", "sk-ant-short")
    status, out, err = _check(repo, capsys)
    assert (status, err) == (0, "") and "publishable allow-list: ['refs/heads/release']" in out


def test_control_a_clean_stray_name_is_shown_as_before(repo, capsys):
    names = ["refs/heads/side", "refs/tags/v9", "refs/heads/sk-ant-short", "refs/original/refs/heads/192.0.2.7"]
    lines = [f"         {name} @ {_stray(repo, name)}" for name in names]
    tag = f"         refs/tags/v8 @ {_stray(repo, 'refs/tags/v8', 'v8')}"
    status, out, err = _check(repo, capsys)
    assert (status, err) == (1, "") and "[FAIL] 5 ref(s) outside the allow-list" in out
    assert set([*lines, tag]) <= set(out.split("\n")) and "not shown" not in out


def test_a_message_of_git_that_names_a_ref_is_printed_without_a_secret(repo, capsys):
    """A ref whose object is gone: git names it in its error, and the gate passed that on."""
    for name, told in ((AWS, "(not shown: the message of git holds a secret)"), ("side", "refs/heads/side")):
        path = repo / ".git" / "refs" / "heads" / name
        path.write_text("1" * 40 + "\n", encoding="utf-8")
        status, out, err = _check(repo, capsys)
        assert status == 2 and told in err and "refusing to emit a verdict" in err, out + err
        assert AWS not in out + err
        path.unlink()


@pytest.mark.parametrize("fields", [dict(name=TRAILER.encode()), dict(tagger=TRAILER.encode() + b" 0 +0000")],
                         ids=["name", "tagger"])
def test_a_trailer_in_the_name_or_the_tagger_line_is_a_finding(repo, capsys, fields):
    tag = _headed_tag(repo, **fields)
    status, out, _ = _check(repo, capsys)
    assert status == 1 and "1 AI-attribution trailer(s)" in out
    assert [line for line in out.split("\n") if tag in line and "Co-Authored-By: Claude" in line]


def test_control_a_clean_name_and_tagger_line_pass(repo, capsys):
    _headed_tag(repo, name=b"v1.2-rc", tagger=b"A Person <person> 1700000000 +0100")
    status, out, _ = _check(repo, capsys)
    assert status == 0 and "[OK]   no secret in the text of 1 annotated tag(s)" in out


def test_a_trailer_line_that_holds_a_secret_is_not_printed(repo, capsys):
    tag = _tag(repo, "v1", f"release\n\n{TRAILER} {KEY}")
    status, out, err = _check(repo, capsys)
    assert status == 1
    assert "1 AI-attribution trailer(s)" in out
    assert _findings(out) == [f"{tag}:3  SECRET  anthropic-key"]
    assert KEY not in out + err


NOT_SHOWN = "(not shown: the text of this tag holds a secret)"
LINE = f"{TRAILER} {KEY}\n".encode()
UNCLEAR = {  # bytes after the last header line, whether git itself accepts the object, the line of the secret
    "empty-line-is-cr-lf": (b"\n\r\nrelease\r\n" + LINE + b"\nlater\n", True, 2),
    # Git finds no end of this header: all of the object counts, so its header lines count too.
    "empty-line-is-cr-lf-and-no-other": (b"\n\r\nrelease\r\n" + LINE, True, 7),
    "empty-line-is-cr": (b"\n\rrelease\n" + LINE + b"\nlater\n", False, 2),
    "cr-inside-a-header-line": (b"\r" + LINE + b"\nlater\n", False, 1),
    "a-line-git-does-not-write": (b"\nnote x\n" + LINE + b"\nlater\n", False, 2),
}


@pytest.mark.parametrize("case", sorted(UNCLEAR))
def test_an_unclear_end_of_the_header_hides_nothing(repo, capsys, case):
    rest, accepted, number = UNCLEAR[case]
    if accepted:
        head = _git(repo, "rev-parse", "HEAD")
        body = f"object {head}\ntype commit\ntag v1\ntagger t <t@example.invalid> 0 +0000".encode() + rest
        sha = subprocess.run(["git", "hash-object", "-t", "tag", "-w", "--stdin"], cwd=repo, input=body,
                             check=True, capture_output=True).stdout.decode().strip()
        _git(repo, "update-ref", "refs/tags/v1", sha)
        tag = "tag " + sha[:9]
    else:
        tag = _raw_tag(repo, "v1", rest, separator=b"")
    status, out, err = _check(repo, capsys)
    assert status == 1, out + err
    assert _findings(out) == [f"{tag}:{number}  SECRET  anthropic-key"]
    assert "1 AI-attribution trailer(s)" in out and f"         {tag}  {NOT_SHOWN}" in out.split("\n")
    assert KEY[7:15] not in out + err


@pytest.mark.parametrize("between,number", [(b"note xy\n\n", 3), (b"note x\n\r\n", 7), (b"aa\r\nb\r\n\r\n", 8)])
def test_wide_text_after_a_line_git_does_not_write_is_found(repo, capsys, between, number):
    """An odd number of bytes stands before the text, so only its own first byte decodes it.

    Without an LF LF anywhere the four header lines count too.
    """
    assert len(between) % 2
    tag = _raw_tag(repo, "v1", KEY.encode("utf-16-le"), separator=b"\n" + between)
    status, out, _ = _check(repo, capsys)
    assert status == 1, out
    assert _findings(out) == [f"{tag}:{number}  SECRET  anthropic-key"]


def test_a_tag_that_git_made_has_one_start_of_its_text(repo):
    gate = _load("ref_gate")
    _tag(repo, "v1", "release\n\nnotes\r\n\r\nmore")
    raw = gate.git_bytes(["cat-file", "tag", "refs/tags/v1"], str(repo))
    assert [raw[start:start + 7] for start in gate.tag_text_starts(raw)] == [b"release"]


def test_both_checks_judge_one_read_of_a_tag(repo, monkeypatch, capsys):
    tag = _outside_tags(repo)            # not under refs/tags, so rule 1 does not read it
    gate = _load("ref_gate")
    real, reads = gate.git_bytes, []

    def once(args, cwd, **kwargs):
        if args[:2] == ["cat-file", "tag"]:
            reads.append(args[2])
        return real(args, cwd, **kwargs)

    monkeypatch.setattr(gate, "git_bytes", once)
    assert _check(repo, capsys, gate)[0] == 1
    assert ["tag " + sha[:9] for sha in reads] == [tag]


def test_the_readme_names_what_stands_in_place_of_the_line():
    assert NOT_SHOWN in (ROOT / "guard" / "README.md").read_text(encoding="utf-8")


def test_an_annotated_tag_without_a_secret_passes(repo, capsys):
    _tag(repo, "v1", "release\n\nask-antelope, token: none, sk-ant-short")
    status, out, _ = _check(repo, capsys)
    assert status == 0, out
    assert "  [OK]   no secret in the text of 1 annotated tag(s)" in out.split("\n")


def test_a_lightweight_tag_passes_with_the_report_it_had(repo, capsys):
    _git(repo, "tag", "v1")
    status, out, err = _check(repo, capsys)
    assert (status, err) == (0, "")
    assert out.split("\n") == [
        f"ref_gate: {repo}", "  publishable allow-list: ['refs/heads/main']",
        "  [OK]   no stray publishable refs", "  [OK]   no never-publish names reachable",
        "  [OK]   no AI-attribution trailers", "  => CLEAN", ""]


def _drop_object(repo):
    sha = _git(repo, "rev-parse", "refs/tags/v1")
    (repo / ".git" / "objects" / sha[:2] / sha[2:]).unlink()


UNREADABLE = {
    "object-missing": lambda repo: (_tag(repo, "v1", "release"), _drop_object(repo)),
    "declared-utf-16-that-is-not": lambda repo: _raw_tag(repo, "v1", b"\xff\xfeabc"),
}


@pytest.mark.parametrize("case", sorted(UNREADABLE))
def test_a_tag_that_cannot_be_read_is_not_clean(repo, capsys, case):
    UNREADABLE[case](repo)
    status, out, err = _check(repo, capsys)
    assert status == 2, out + err
    assert "refusing to emit a verdict" in err
    assert "CLEAN" not in out


SCANNERS = {  # what stands in scan_gate.py
    "missing": None,
    "not-python": "def (\n",
    "only-a-docstring": '"""nothing"""\n',
    "no-patterns": "import re\nDOC_IP = re.compile('x')\nScanRefused = ValueError\nSECRET_PATTERNS = []\n"
                   "def _text_views(raw, rel):\n    return [raw.decode()]\n",
    "leaves-with-0": "import sys\nsys.exit(0)\n",
    "leaves-with-0-at-work": "import re, sys\nDOC_IP = re.compile('x')\nScanRefused = ValueError\n"
                             "SECRET_PATTERNS = [('a', DOC_IP)]\ndef _text_views(raw, rel):\n    sys.exit(0)\n",
    "fails-at-work": "import re\nDOC_IP = re.compile('x')\nScanRefused = ValueError\nSECRET_PATTERNS = [('a', DOC_IP)]\n"
                     "def _text_views(raw):\n    return [raw.decode()]\n",
}


@pytest.mark.parametrize("broken", sorted(SCANNERS))
def test_a_gate_without_its_scanner_refuses_only_when_there_is_text_to_scan(repo, tmp_path, capsys, broken):
    tools = tmp_path / "tools"
    tools.mkdir()
    shutil.copy(ROOT / "_tools" / "ref_gate.py", tools)
    if SCANNERS[broken] is not None:
        (tools / "scan_gate.py").write_text(SCANNERS[broken], encoding="utf-8")
    gate = _load("ref_gate", tools / "ref_gate.py")
    assert _check(repo, capsys, gate)[0] == 0
    _git(repo, "tag", "light")
    status, out, err = _check(repo, capsys, gate)
    assert status == 2 and "CLEAN" not in out, out + err
    assert "the names of the tags were not scanned" in err and "refusing to emit a verdict" in err
    _tag(repo, "v1", "release")
    status, out, err = _check(repo, capsys, gate)
    assert status == 2, out + err
    assert "the text of the tags was not scanned" in err and "refusing to emit a verdict" in err


@pytest.mark.parametrize("broken", sorted(SCANNERS))
def test_a_gate_without_its_scanner_names_no_stray_ref_and_still_refuses_it(repo, tmp_path, capsys, broken):
    tools = tmp_path / "tools"
    tools.mkdir()
    shutil.copy(ROOT / "_tools" / "ref_gate.py", tools)
    if SCANNERS[broken] is not None:
        (tools / "scan_gate.py").write_text(SCANNERS[broken], encoding="utf-8")
    shas = _stray(repo, "refs/heads/" + AWS), _stray(repo, "refs/tags/side")
    status, out, err = _check(repo, capsys, _load("ref_gate", tools / "ref_gate.py"))
    assert (status, err) == (1, ""), out + err
    lines = out.split("\n")
    assert [line for line in lines if line.startswith("         no name is shown: ")
            and line.endswith(", so the names of these refs were not scanned")]
    assert all(f"         (name not shown) @ {sha}" in lines for sha in shas)
    assert AWS not in out and "refs/tags/side" not in out


TEXTS = {
    "each-pattern": "\n".join(VALUES.values()).encode(),
    "documentation-address-inside": ("sk-ant-" + "x1" * 5 + "-192.0.2.7-" + "x1" * 5).encode(),
    "carriage-returns": ("a\r" + KEY + "\r\nb\r\n" + VALUES["aws-key"]).encode(),
    "assignment-over-a-carriage-return": ("token:" + "\r'" + "d4" * 8 + "'").encode(),
    "utf-16-be": ("a\n" + KEY).encode("utf-16-be"),
    "utf-32-with-bom": b"\xff\xfe\x00\x00" + ("a\n" + KEY).encode("utf-32-le"),
    "clean": b"nothing here\n",
}


@pytest.mark.parametrize("case", sorted(TEXTS))
def test_a_tag_and_a_file_with_the_same_bytes_get_the_same_findings(repo, tmp_path, monkeypatch, case):
    scanner = _load("scan_gate")
    monkeypatch.setattr(scanner, "personal_patterns", lambda: [])
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "text").write_bytes(TEXTS[case])
    as_file = sorted((line, name) for _, line, cls, name, _ in scanner.scan(str(tree)) if cls == "SECRET")
    assert bool(as_file) == (case != "clean")
    _raw_tag(repo, "v1", TEXTS[case])
    count, hits = _load("ref_gate").tag_secrets(str(repo))
    assert count == 1
    assert sorted((line, name) for _, line, name in hits) == as_file


def test_the_command_line_refuses_a_repository_with_a_secret_in_a_tag(repo):
    tag = _tag(repo, "v1", KEY)
    result = subprocess.run([sys.executable, str(ROOT / "_tools" / "ref_gate.py"), str(repo)],
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"{tag}:1  SECRET  anthropic-key" in result.stdout


@pytest.mark.parametrize("broken", ["missing", "not-python"])
def test_without_a_tag_only_a_configured_publishing_ref_needs_the_scanner(repo, tmp_path, broken):
    tools = tmp_path / "tools"
    tools.mkdir()
    shutil.copy(ROOT / "_tools" / "ref_gate.py", tools)
    if SCANNERS[broken] is not None:
        (tools / "scan_gate.py").write_text(SCANNERS[broken], encoding="utf-8")

    def run():
        return subprocess.run([sys.executable, str(tools / "ref_gate.py"), str(repo)],
                              capture_output=True, text=True, encoding="utf-8")

    for args in ((), ("config", "fleetops.publishRef", "refs/heads/main")):
        if args:
            _git(repo, *args)
        result = run()
        assert (result.returncode, result.stderr) == (0, "") and "  => CLEAN" in result.stdout, result.stderr
    _git(repo, "branch", "-m", "main", "release")
    _git(repo, "config", "fleetops.publishRef", "refs/heads/release")
    result = run()
    assert result.returncode == 2 and "CLEAN" not in result.stdout + result.stderr, result.stdout + result.stderr
    assert "so the name of the publishing ref was not scanned" in result.stderr


def test_who_needs_the_scanner_is_written_where_the_check_is_described():
    for text in (_load("ref_gate").__doc__, (ROOT / "guard" / "README.md").read_text(encoding="utf-8")):
        assert "the default branch" in text and "needs no scanner" in " ".join(text.split())


def test_both_limits_are_written_where_the_check_is_described():
    for text in (_load("ref_gate").__doc__, (ROOT / "guard" / "README.md").read_text(encoding="utf-8")):
        text = " ".join(text.split())
        assert "The tags of this repository are lightweight today" in text
        assert "only a tag is pushed" in text
