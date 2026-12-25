"""A link to a range of lines still shows the text the sentence beside it is about.

`file.md#L13-L17` names a place, not a text: a line added above moves the text away, the link still
opens, and nobody is told. Two links from docs/diagrams/README.md to the section on failure handling
of the research protocol had come to end just where that section begins. A section now has a link to
its heading, which moves with it. For every other link LINES holds what its lines say: the words the
first line begins with and words of the last one, so that a shift by one line is seen, and between
them what the sentence is about. Named limit: this holds what a range says, not that the sentence
beside the link chose the right one, so one range of LINES in place of another is not noticed.
Links are found with patterns, not with a Markdown reader. The check for missing files passes over a target
with nested or escaped parentheses, a title in parentheses, a title in single quotes that holds an apostrophe and
a link that runs over two lines. The check for headings passes over a target with parentheses and a reference definition.
The check for lines reports both forms as links it cannot read. These two checks also read code examples.

When a test here is red because a source moved: read the sentence, find its evidence in the source
again, and set the link. Change LINES only when the evidence itself was reworded.
"""
import os
import re
import subprocess
from urllib.parse import unquote

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCUMENT = (".md", ".md.template")
MENTION = re.compile(r"#L\d")
LINE_LINK = re.compile(r"\[(?P<label>[^\]]*)\]\((?P<path>[^)#\s]*)#L(?P<first>\d+)(?:-L(?P<last>\d+))?\)")
HEADING_LINK = re.compile(r"\]\((?P<path>[^)#\s:]*)#(?P<anchor>(?!L\d)[^)\s]+)\)")
FILE_LINK = re.compile(r"(?<!\\)\[(?:\\.|[^\]\\])*\]\(\s*(?:<([^>#]+)>|((?:[^\s()#]|\([^\s()#]*\))+))"
                       r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
FILE_REFERENCE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*(?:<([^>#]+)>|([^\s#]+))(?=\s|$)")

LINES = {
    "guard/specs/SPEC_artifact_txn.md:15-19": (
        "stage to <file>.dl.tmp", "atomic replace", "restore every already-committed file", "in the common case."),
    "guard/specs/SPEC_artifact_txn.md:49-61": (
        "**commit()**", "atomic within a filesystem", "**rollback()**", "Rollback must be safe to call twice."),
    "skills/agent-memory-ops/SKILL.md:8-17": (
        "## Memory tiers", "authoritative tier", "Episodic tier", "search for an existing entry", "pointers only",
        "unless a cross-session decision needs explanation."),
    "skills/brain-consistency-auditor/SKILL.md:70": ("**Check 4 — Memory dual-path parity",),
    "skills/brain-consistency-auditor/SKILL.md:147": ("1. **Content-drift disposition:**",),
    "skills/brain-consistency-auditor/SKILL.md:155": (
        "5. **Don't change the dual-path arrangement without owner direction.**",),
    "skills/generate-review-fix-loop/SKILL.md:12-20": (
        "1. Give the generator", "different reviewer", "do not have the generator self-review",
        "Prefer a more thorough reviewer"),
    "skills/local-model-onboarding/SKILL.md:14": ("3. Honor project-level protected-code, approval",),
    "skills/local-model-onboarding/SKILL.md:19-23": (
        "## Operating map", "Treat the current project documentation as the",
        "Treating a historical transcript as a current rule source."),
    "skills/multi-agent-code-workflow/SKILL.md:9-21": (
        "Use this workflow for a code change that will be shipped.", "separate roles", "not a functional check",
        "must not be the only reviewer", "Preserve the command output as evidence."),
    "skills/multi-agent-code-workflow/SKILL.md:27-33": (
        "- Reporting a test result that was not run against the final revision.", "its output retained",
        "distinguishes verified facts"),
    "specs/curation-loop-architecture.md:67-79": (
        "6. **Approval for application binds to the exact input the applier consumes.**", "it is re-audited",
        "that the applier never reads."),
    "specs/curation-loop-architecture.md:102-110": (
        "12. **Rule-base changes are panel-reviewed", "runs BEFORE the vote", "FILTERS",
        "a disagreement without an operator verdict"),
    "specs/research-team-protocol.md:13-15": (
        "| Research leg |", "do not treat agreement as verification", "ground truth or HOLD",
        "| Independent verifier |"),
    "specs/rigor-spectrum.md:11": ("**A note on two names used throughout — `REFUSED` and `CANNOT_CHECK`.**",),
    "specs/rigor-spectrum.md:34": ("| Acceptance | Prove the guard can fail. Reject unknowns",),
    "specs/rigor-spectrum.md:79-89": (
        "### 4. Pin what will be committed, not what is on disk", "never what is on disk",
        "### 5. Twin-file divergence", "Kills two copies of a release-critical file drifting"),
}


def _documents(root):
    """The documents git tracks or would add, so nothing installed or built inside the clone."""
    listed = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True)
    assert listed.returncode == 0, listed.stderr
    names = sorted(set(os.fsdecode(listed.stdout).split("\0")))
    return [name for name in names if name.endswith(DOCUMENT) and os.path.isfile(os.path.join(root, name))]


def _read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as fh:
        return fh.read()


def _target(document, path):
    """The file a link in `document` leads to, from the root; the document itself for a bare `#...`."""
    return os.path.normpath(os.path.join(os.path.dirname(document), path)).replace(os.sep, "/") if path else document


def problems(root, held):
    """What is wrong with the links to lines in the documents below `root`, one string for each."""
    found, seen = [], set()
    for document in _documents(root):
        text = _read(root, document)
        if document.split("/", 1)[0] in {"skills", "adopt", "templates"}:
            found.extend(_missing_files(root, document, text))
        links = list(LINE_LINK.finditer(text))
        inside = [range(*link.span()) for link in links]
        for mention in MENTION.finditer(text):
            if not any(mention.start() in span for span in inside):
                found.append("%s:%d: a link to lines in a form this test does not read"
                             % (document, text.count("\n", 0, mention.start()) + 1))
        for link in links:
            first, last = int(link["first"]), int(link["last"] or link["first"])
            name = "%s:%s" % (_target(document, link["path"]), "-".join(filter(None, link.group("first", "last"))))
            say = "%s:%d: %s " % (document, text.count("\n", 0, link.start()) + 1, name)
            seen.add(name)
            if link["label"] != name:
                found.append(say + "is called %r" % link["label"])
            path = os.path.join(root, _target(document, link["path"]))
            if not os.path.isfile(path):
                found.append(say + "is in no file")
                continue
            lines = _read(root, path).splitlines()
            if not 1 <= first <= last <= len(lines):
                found.append(say + "is not in the file, which has %d lines" % len(lines))
                continue
            if name not in held:
                found.append(say + "is not in LINES: add what it says")
                continue
            lines, words = lines[first - 1:last], held[name]
            if not lines[0].lstrip().startswith(words[0]):
                found.append(say + "begins with %r" % lines[0][:60])
            if words[-1] not in lines[-1]:
                found.append(say + "ends with %r" % lines[-1][:60])
            found += [say + "does not hold %r" % word for word in words[1:-1] if word not in "\n".join(lines)]
    return found + ["LINES has %s, and no document links to it" % name for name in held if name not in seen]


def test_every_link_to_lines_shows_the_text_it_stands_for():
    assert problems(REPO, LINES) == []


def _outside_fences(text):
    fence = ""
    for number, line in enumerate(text.splitlines(), 1):
        # A mark stands at most three blanks from the left; further in it is text.
        if fence:       # it ends with its own character, at least as many, and nothing after them
            if re.fullmatch(r" {0,3}%s{%d,}[ \t]*" % (fence[0], len(fence)), line):
                fence = ""
            continue
        opened = re.match(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})", line)
        if opened:
            fence = opened[1]
        else:
            yield number, line


def _missing_files(root, document, text):
    for number, line in _outside_fences(text):
        if line.startswith(("    ", "\t")):
            continue
        line = CODE_SPAN.sub(lambda span: "`" * len(span[0]), line)     # an example, not a link
        for link in (*FILE_LINK.finditer(line), *FILE_REFERENCE.finditer(line)):
            path = (link[1] or link[2]).split("?", 1)[0]
            if not path or path.startswith("/") or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", path):
                continue
            target = _target(document, unquote(path))
            if not os.path.exists(os.path.join(root, target)):
                yield f"{document}:{number}: {path} is missing"


def _anchors(text):
    """The anchors a Markdown page gives its headings."""
    found, times = set(), {}
    for _, line in _outside_fences(text):
        heading = re.match(r"#{1,6} +(.*?)[ #]*$", line)
        if heading:
            words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading[1])
            anchor = re.sub(r"[^\w\- ]", "", words.lower()).replace(" ", "-")
            times[anchor] = times.get(anchor, -1) + 1
            found.add(anchor + ("-%d" % times[anchor] if times[anchor] else ""))
    return found


def test_control_a_heading_inside_a_fence_has_no_anchor():
    """A fence is not closed by the other character, by fewer of its own, by a line that says more,
    or by one that is indented like code."""
    text = "\n".join(["# One", "~~~", "```", "# in tildes", "```", "~~~", "# Two", "````sh", "~~~~", "```", "# in backticks",
                      "```` more", "# still", "    ````", "# and still", "   `````", "## One", "```inline``` text",
                      "# Three", "    ````", "    ```", "# Four"])
    assert _anchors(text) == {"one", "two", "one-1", "three", "four"}


def test_every_link_to_a_heading_has_one():
    """What a range is traded for: a heading that is reworded must not break the link silently."""
    checked, missing = 0, []
    for document in _documents(REPO):
        for link in HEADING_LINK.finditer(_read(REPO, document)):
            target = _target(document, link["path"])
            checked += 1
            if not os.path.isfile(os.path.join(REPO, target)) or link["anchor"] not in _anchors(_read(REPO, target)):
                missing.append((document, link[0]))
    assert checked and not missing, missing


SOURCE = "one\ntwo\nthree\nfour\n"
HELD = {"docs/source.md:2-3": ("two", "three")}
LINK = "[docs/source.md:2-3](source.md#L2-L3)"


@pytest.mark.parametrize("page,source,said", [
    (LINK, SOURCE, None),
    (LINK, "new\n" + SOURCE, "begins with 'one'"),
    (LINK, SOURCE.replace("two\n", ""), "begins with 'three'"),
    (LINK, SOURCE.replace("three", "3"), "ends with '3'"),
    (LINK, "one\ntwo\n", "is not in the file, which has 2 lines"),
    (LINK, None, "is in no file"),
    (LINK + "[docs/source.md:2](source.md#L2)", SOURCE, "source.md:2 is not in LINES"),
    ("[the source](source.md#L2-L3)", SOURCE, "is called 'the source'"),
    (LINK + "\n[a]: source.md#L2-L3", SOURCE, "docs/page.md:2: a link to lines in a form"),
    ("nothing", SOURCE, "no document links to it"),
])
def test_a_link_that_went_wrong_is_named(tmp_path, page, source, said):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "page.md").write_text(page + "\n")
    if source is not None:
        (tmp_path / "docs" / "source.md").write_text(source)
    found = problems(str(tmp_path), HELD)
    assert not found if said is None else any(said in line for line in found), found


@pytest.mark.parametrize("directory,suffix", [
    ("skills", ".md"), ("adopt", ".md"), ("templates", ".md.template"),
])
def test_relative_file_links_in_instructions(tmp_path, directory, suffix):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    folder = tmp_path / directory
    folder.mkdir()
    (folder / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (folder / ("page" + suffix)).write_text(
        "[guide](guide.md)\n"
        "   ~~~md\n[example](fenced.md)\n   ~~~\n"
        "    [example](indented.md)\n\n"
        "[web](https://example.invalid/missing.md)\n"
        "[missing](missing.md)\n"
        "`[example](in_code.md)` and ``[a ` b](in_code.md)``\n"
        "[a guide](guide(v2).md) [titled](gone.md \"owner's guide\")\n"
        "[named]: lost.md\n",
        encoding="utf-8",
    )
    assert problems(str(tmp_path), {}) == [
        f"{directory}/page{suffix}:{line}: {name} is missing"
        for line, name in ((8, "missing.md"), (10, "guide(v2).md"), (10, "gone.md"), (11, "lost.md"))]
