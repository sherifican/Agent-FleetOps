#!/usr/bin/env python3
"""
ref_gate.py — the publishing gate's REF layer.

The content gates (wall_check.py, scan_gate.py) answer "is the working tree safe to
publish?". Neither can answer "what would a push actually publish?" — because a push
publishes REFS, not a worktree: `git push --all` publishes every local branch and
`git push --mirror` every local ref, including ones a history rewrite left behind.

This is not hypothetical. After this repo's history rewrite, `refs/heads/main` was clean
(0 AI-attribution trailers, 0 `__pycache__` blobs) while `refs/original/refs/heads/main`
and a `pre-rewrite-backup` branch both still carried 10 trailers and 40 `__pycache__`
paths. The remote held only `main`, so nothing had leaked — but one `push --all` would
have re-published the backup branch, one `push --mirror` both leftovers, and no gate here
was looking.
A rewrite is only true of the branch you rewrote.

Rules enforced:
  1. PUBLISHABLE REFS ONLY — every ref in a pushable namespace must be allow-listed.
     A `filter-branch` leftover (`refs/original/*`) or a rewrite backup branch is a
     FAIL, not a warning: it is one flag away from being published.
     A tag is exempt only when its annotation chain ends at a commit that is an ancestor of
     (or equal to) the publishing ref's commit; a tag on unpublished history, or on a tree or
     blob, fails like any stray ref.
  2. NO NEVER-PUBLISH CONTENT ON ANY REACHABLE REF — every entry name of every tree
     reachable from `--all`, not just the checked-out tree, and not only the one name
     rev-list prints for an object that sits under several names.
  3. NO AI CO-AUTHOR TRAILERS (Co-Authored-By naming a model, a model vendor or an
     assistant, as a word, versioned spellings such as Qwen3-Coder included) on any reachable commit or in any tag annotation
     reachable from any ref, nested annotations included.
     The names are a fixed list of model, vendor and assistant names, so a model the list does not name is not caught.
     Names are matched as words; a following or preceding combining mark continues
     the word, except the default-ignorable marks in DEFAULT_IGNORABLE_MARK_RANGES,
     so a person whose name is also a model's name
     (Gemma, Kimi) is refused too; the report shows the whole line, unless the line stands in a
     tag whose text holds a secret (rule 4).
     A name split by an invisible character inside it (a default-ignorable mark such as
     U+FE00, or a format character such as U+200B), and a trailer that begins after a
     Unicode line separator (U+2028) rather than a line break, are not caught: a trailer
     is one line of git's output, read with universal newlines (an LF, a CR or a CRLF
     ends it; U+2028 does not), matched as a contiguous name.
  4. NO SECRET IN THE TEXT, THE NAME OR THE TAGGER LINE OF AN ANNOTATED TAG, nested annotations
     included. The text goes through the SECRET patterns of scan_gate.py, line by line and in the
     same decodings as a file there; so do the name and the tagger line, which rule 3 reads too. A
     finding prints the tag, the line number ("name" or "tagger" for those two) and the name of the
     pattern, never the text. A tag, or a scanner, that cannot be read makes the gate refuse with 2.
     The full name of every ref that rule 1 reports (a branch, a lightweight or an annotated tag,
     refs/original/) goes through the same patterns before it is printed: if one matches, or if the
     scanner does not work, the report shows a fixed text and the short id in place of the name. The
     exit status does not depend on that, the ref is a violation anyway. A message of git, which can
     name a ref, is treated the same way. The full name of a tag that rule 1 lets pass, lightweight or
     annotated, goes through these patterns too, because a push publishes it: a match is a violation, and
     the report shows the fixed text and the short id. If the scanner does not work the gate refuses with
     2. A publishing ref from the configuration whose name holds a secret is refused with 1. In a
     repository without tags the default branch therefore needs no scanner, but a configured publishing
     ref with another name does: without a working one the gate refuses with 2. The PERSONAL
     class of scan_gate.py is not applied: its list of terms is private and a CI checkout does
     not have it. Nor is the owner-phrase list. Commit messages are not scanned here; the
     pre-push hook does that. Where it is unclear at which line the header of a tag ends, both
     this rule and rule 3 read more of the tag, not less.
     Two limits. The tags of this repository are lightweight today: they have no text and name
     nobody, so this rule has only their names to read, and who made a tag is not checked. And the workflow
     that runs this gate starts on a push to main and on a pull request, not when only a tag is
     pushed: the text and the name of such a tag are read by the next run, after they were published.

fleetops.publishRef loses git config's one final LF, then ASCII space and tab
are trimmed from both ends; every other character stays. An absent or empty value defaults to refs/heads/main.
A configured value must start with refs/ and pass
git check-ref-format. Invalid values refuse with one message and status 1.
refs/original/ is reserved for rewrite leftovers and cannot be configured for publication.
Tags are judged against the publishing ref's commit. When that branch is absent locally
(a pull-request checkout has only refs/remotes/origin/*), its refs/remotes/origin counterpart
is the anchor; with neither present, any ref under refs/tags/ makes the gate refuse with 2.
A configured publishing ref that does not point at a commit is refused with 1. Every git call
runs with --no-replace-objects: a push publishes real objects, so a local replace ref cannot
stand in for them (objects that only a replace ref reaches are still scanned).

Note rule 2 and 3 deliberately query the OBJECT layer (tree entries via
`cat-file --batch`, `log --format=%B`) rather than grepping rendered `git log` output: a text search over a
log matches the log's own prose about a thing (a commit *subject* saying "untrack root
__pycache__" is not a path), which produces confident false positives in both directions.

Mutation proof (run: `ref_gate.py --self-test`): builds a throwaway repo, plants a stray
ref carrying a banned blob and a banned trailer, and asserts the gate goes RED on each
rule. A gate that cannot be made to fail is indistinguishable from a gate that passes.

Exit: 0 = clean · 1 = violations · 2 = refused to run (cannot produce a trustworthy verdict)
A shallow clone refuses with 2: missing history can hide violations and makes tag ancestry unjudgeable.
"""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unicodedata

# Refs that are legitimately publishable. Anything else in a pushable namespace fails.
DEFAULT_PUBLISH_REF = "refs/heads/main"

# Namespaces this gate judges: what a branch or tag push (`--all`, `--tags`) sends, plus
# refs/original/ as a refusal target for rewrite leftovers, never an allowance.
# `push --mirror` also sends refs/remotes/* and every other namespace; this gate does not
# judge a mirror push.
PUSHABLE_PREFIXES = ("refs/heads/", "refs/tags/", "refs/original/")

TREE_BATCH = 1000

# Category-M Default_Ignorable_Code_Point ranges from Unicode 18.0.0
# DerivedCoreProperties.txt (inclusive endpoints).
DEFAULT_IGNORABLE_MARK_RANGES = (
    (0x034F, 0x034F), (0x17B4, 0x17B5), (0x180B, 0x180D),
    (0x180F, 0x180F), (0xFE00, 0xFE0F), (0xE0100, 0xE01EF),
)

BANNED_PATH = re.compile(r"(^|/)__pycache__(/|\Z)|\.pyc\Z|\.pyo\Z")
BANNED_TRAILER = re.compile(
    r"(?im)^co-authored-by:[^\n]*?"
    r"(?:\b(?:claude(?:code)?|anthropic|chatgpt|gpt|openai|codex|gemini|gemma|grok|xai|qwen|deepseek"
    r"|llama|mistral|kimi|moonshot|glm|copilot|assistant|cursor|ornith)(?![^\W\d_])|\bx\.ai\b|\b(?-i:AI)\b)[^\n]*"
)

GIT = ["git", "--no-replace-objects"]


def git(args, cwd):
    """Run a git command, returning stdout. Never masks a failure behind a pipe."""
    p = subprocess.run(
        GIT + args, cwd=cwd, capture_output=True, encoding="utf-8", errors="surrogateescape"
    )
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed rc={p.returncode}: {git_message(p.stderr)}")
    return p.stdout


def git_bytes(args, cwd, input=None):
    """Run a git command on bytes (tree bodies and file names are not text)."""
    p = subprocess.run(GIT + args, cwd=cwd, capture_output=True, input=input)
    if p.returncode != 0:
        stderr = p.stderr.decode(errors='replace') if isinstance(p.stderr, bytes) else p.stderr
        raise RuntimeError(
            f"git {' '.join(args)} failed rc={p.returncode}: "
            f"{git_message(stderr)}")
    return p.stdout


def publishable_refs(repo):
    """An adopter may select one publishing ref; absent config preserves the CI default."""
    result = subprocess.run(GIT + ["config", "--get", "fleetops.publishRef"],
                            cwd=repo, capture_output=True)
    if result.returncode == 1:
        return {DEFAULT_PUBLISH_REF}
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace") if isinstance(result.stderr, bytes) else result.stderr
        raise RuntimeError(f"cannot read fleetops.publishRef: {stderr.strip()}")
    ref = result.stdout.removesuffix(b"\n").strip(b" \t").decode("utf-8", "surrogateescape")
    if not ref:
        return {DEFAULT_PUBLISH_REF}
    if not ref.startswith("refs/"):
        raise RuntimeError("fleetops.publishRef must name a full ref beginning with refs/")
    if ref.startswith("refs/original/"):
        raise RuntimeError("fleetops.publishRef must name a full publishing ref outside refs/original/")
    result = subprocess.run(GIT + ["check-ref-format", ref], cwd=repo,
                            capture_output=True)
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace") if isinstance(result.stderr, bytes) else result.stderr
        detail = f": {stderr.strip()}" if stderr.strip() else ""
        raise RuntimeError(f"fleetops.publishRef must name a valid full ref{detail}")
    return {ref}


def publish_commit(repo, ref):
    """Resolve a ref to its commit sha.

    Returns (sha or None, reason) where reason is "ok", "absent", or "not-a-commit".
    Raises RuntimeError on unexpected git failures.
    """
    out = git(["for-each-ref", "--format=%(refname) %(objectname)", ref], repo)
    sha = None
    for line in out.split("\n"):
        name, _, objectname = line.partition(" ")
        if name == ref:
            sha = objectname.strip()
            break
    if sha is None:
        return None, "absent"
    final, kind, _ = tag_chain(repo, sha)
    if kind == "commit":
        return final, "ok"
    return None, "not-a-commit"


def publish_anchor(repo, ref):
    """Determine the anchor ref and commit for tag ancestry checks.

    Returns (anchor_ref or None, commit_sha or None, reason).
    """
    sha, reason = publish_commit(repo, ref)
    if reason == "ok":
        return ref, sha, "ok"
    if reason == "not-a-commit":
        return ref, None, "not-a-commit"
    # absent locally: a pull-request checkout has no local branches, only refs/remotes/origin/*
    if ref.startswith("refs/heads/"):
        remote = "refs/remotes/origin/" + ref[len("refs/heads/"):]
        rsha, rreason = publish_commit(repo, remote)
        if rreason == "ok":
            return remote, rsha, "remote"
    return None, None, "absent"


# The header lines git writes, and the empty line after them, however that line ends.
TAG_HEADER = re.compile(rb"object [^\r\n]*\ntype [^\r\n]*\ntag (?P<name>[^\r\n]*)\n(?:tagger (?P<tagger>[^\r\n]*)\n)?(?:\r\n|\r|\n)?")
EMPTY_LINE = re.compile(rb"(?:\r\n|\r(?!\n)|\n){2}")


def tag_text_starts(raw):
    """Every offset at which the text of this tag object may begin, the earliest first.

    THE ONE PLACE THAT DECIDES WHERE A TAG'S HEADER ENDS. Git ends it at the first LF LF, but it
    also accepts a tag whose empty line is CR LF: the text then looks like more header, or git
    finds no end at all. A header line that git does not write is unclear in the same way. So the
    trailer check reads from the earliest of these offsets, and the secret scan reads from each of
    them, because text in a wide encoding is only found from its own first byte. In a tag that git
    tag made they are all the same offset.
    """
    known, empty, end = TAG_HEADER.match(raw), EMPTY_LINE.search(raw), raw.find(b"\n\n")
    starts = {known.end() if known else 0, end + 2 if end != -1 else 0}
    if empty:
        starts.add(empty.end())
    return sorted(starts)


def tag_header_values(raw):
    """[("name" or "tagger", its bytes), ...] of a header that git writes. Any other header is read as text,
    see tag_text_starts. The object and the type are not here: git takes nothing but an id and a type there."""
    known = TAG_HEADER.match(raw)
    return [(part, value) for part, value in known.groupdict().items() if value] if known else []


def tag_chain(repo, sha):
    """Follow an annotated-tag chain to its final object.

    Returns (final_object_sha, final_object_type, [(tag_sha, tag_object_bytes), ...]).
    """
    obj = sha
    messages = []
    seen = set()
    while True:
        kind = git(["cat-file", "-t", obj], repo).strip()
        if kind != "tag":
            return obj, kind, messages
        if obj in seen:
            raise RuntimeError(f"tag chain loops at {sha}")
        seen.add(obj)
        raw = git_bytes(["cat-file", "tag", obj], repo)
        messages.append((obj, raw))
        first = re.match(rb"object ([0-9a-f]+)\r?\n", raw)
        obj = first and first[1].decode()
        if obj is None:
            raise RuntimeError(f"tag chain malformed at {sha}")


def stray_refs(repo, allowed=None, target=None):
    """Rule 1 — every ref a push could carry must be allow-listed."""
    if allowed is None:
        allowed = publishable_refs(repo)
        ref = next(iter(allowed))
        _, target, reason = publish_anchor(repo, ref)
        if reason not in ("ok", "remote"):
            target = None
    out = git(["for-each-ref", "--format=%(refname) %(objectname)"], repo)
    strays = []
    for line in out.split("\n"):
        if not line.strip():
            continue
        name, _, sha = line.partition(" ")
        if not name.startswith(PUSHABLE_PREFIXES):
            continue  # refs/remotes/* etc — not publishable
        if name in allowed:
            continue
        if name.startswith("refs/tags/"):
            final, kind, _ = tag_chain(repo, sha)
            if kind == "commit" and target is not None:
                mb = subprocess.run(
                    GIT + ["merge-base", "--is-ancestor", final, target],
                    cwd=repo, capture_output=True, encoding="utf-8", errors="surrogateescape"
                )
                if mb.returncode == 0:
                    continue  # exempt: tag peels to a published commit
                elif mb.returncode == 1:
                    pass  # not an ancestor -> stray
                else:
                    raise RuntimeError(f"merge-base failed rc={mb.returncode}: {git_message(mb.stderr)}")
        strays.append((name, sha[:9]))
    return strays


def passed_names_with_a_secret(repo, strays, allowed):
    """Rule 4 — the short id of every tag that rule 1 lets pass and whose own name holds a secret.

    A push publishes the name as well. A lightweight tag has nothing else to read. The publishing ref
    is looked at before, in check(), because the report names it.
    """
    out = git(["for-each-ref", "--format=%(refname) %(objectname)", *PUSHABLE_PREFIXES], repo)
    refs = [line.partition(" ")[::2] for line in out.split("\n") if line.strip()]
    judged = allowed | {name for name, _ in strays}
    passed = [(name, sha[:9]) for name, sha in refs if name not in judged]
    if not passed:
        return []
    found = texts_with_a_secret([name for name, _ in passed], "the names of the tags were")
    return [sha for name, sha in passed if name in found]


def banned_objects(repo):
    """Rule 2 — never-publish names in any tree reachable from ANY ref.

    Every entry of every reachable tree is read, because rev-list names each object
    only once and a banned name can share its object with an allowed one.
    """
    out = git(["rev-list", "--all", "--objects", "--no-object-names"], repo)
    ids = [line.strip() for line in out.split("\n") if line.strip()]
    if not ids:
        return []
    fmt = git(["rev-parse", "--show-object-format"], repo).strip()
    if fmt == "sha1": hash_len = 20
    elif fmt == "sha256": hash_len = 32
    else: raise RuntimeError(f"unknown object format {fmt!r}")

    checks = git_bytes(["cat-file", "--batch-check=%(objectname) %(objecttype)"], repo,
                       input=("\n".join(ids) + "\n").encode())
    lines = checks.decode("utf-8", "surrogateescape").split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) != len(ids):
        raise RuntimeError("object type batch truncated")
    trees = []
    for obj, line in zip(ids, lines):
        parts = line.split(" ")
        if (len(parts) != 2 or parts[0] != obj or
                parts[1] not in ("commit", "tree", "blob", "tag")):
            raise RuntimeError(f"cannot read object type: {line!r}")
        if parts[1] == "tree":
            trees.append(parts[0])
    if not trees:
        return []

    hits = []
    seen = set()
    for start in range(0, len(trees), TREE_BATCH):
        chunk = trees[start:start + TREE_BATCH]
        body = git_bytes(["cat-file", "--batch"], repo,
                         input=("\n".join(chunk) + "\n").encode())
        pos = 0
        for tree in chunk:
            header_end = body.find(b"\n", pos)
            if header_end == -1:
                raise RuntimeError("tree batch truncated")
            header = body[pos:header_end].decode("utf-8", "surrogateescape").split(" ")
            if len(header) != 3 or header[:2] != [tree, "tree"]:
                raise RuntimeError(f"unexpected batch header {header!r}")
            try:
                size = int(header[2])
            except ValueError:
                raise RuntimeError(f"unexpected batch header {header!r}") from None
            if size < 0:
                raise RuntimeError(f"unexpected batch header {header!r}")
            content = body[header_end + 1:header_end + 1 + size]
            if len(content) != size:
                raise RuntimeError("tree batch truncated")
            pos = header_end + 1 + size
            if body[pos:pos + 1] != b"\n":
                raise RuntimeError("tree batch truncated")
            pos += 1
            i = 0
            while i < len(content):
                space = content.find(b" ", i)
                nul = content.find(b"\0", space + 1) if space != -1 else -1
                if space == -1 or nul == -1 or nul + 1 + hash_len > len(content):
                    raise RuntimeError(f"tree {tree[:9]} malformed")
                name = os.fsdecode(content[space + 1:nul])
                i = nul + 1 + hash_len
                if BANNED_PATH.search(name) and (tree, name) not in seen:
                    seen.add((tree, name))
                    hits.append((tree[:9], name))
        if pos != len(body):
            raise RuntimeError("unexpected trailing tree batch data")
    return hits


def trailer_matches(body):
    """Extend word boundaries with non-ignorable category-M marks in this message.

    Python's re has no Unicode category escape. Inspect only this message's unique
    characters, avoiding a full Unicode table on every module import.
    """
    marks = "".join(sorted(
        c for c in set(body)
        if unicodedata.category(c).startswith("M")
        and not any(low <= ord(c) <= high for low, high in DEFAULT_IGNORABLE_MARK_RANGES)
    ))
    pattern = BANNED_TRAILER
    if marks:
        escaped = re.escape(marks)
        guard = rf"(?![^\W\d_]|[{escaped}])"
        boundary = rf"(?<![{escaped}])\b(?![{escaped}])"
        pattern = re.compile(BANNED_TRAILER.pattern
                             .replace(r"(?![^\W\d_])", guard)
                             .replace(r"\b", boundary))
    return pattern.finditer(body)


def annotated_tags(repo):
    """Every annotation reachable from EVERY ref, not only refs/tags/: [(sha, object bytes), ...]."""
    seen = {}
    for line in git(["for-each-ref", "--format=%(objecttype) %(objectname)"], repo).split("\n"):
        objtype, _, sha = line.partition(" ")
        if objtype == "tag":
            seen.update(tag_chain(repo, sha)[2])
    return list(seen.items())


def _load_scan_gate(unread="the text of the tags was"):
    """The scanner beside this file, by path: this gate is also loaded by path, without _tools on sys.path."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scan_gate.py")
    spec = importlib.util.spec_from_file_location("scan_gate", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        if not module.SECRET_PATTERNS:   # a scanner with no pattern cannot say "clean"
            raise ValueError("no pattern")
    except (Exception, SystemExit) as error:
        raise RuntimeError(f"cannot load the secret scan of _tools/scan_gate.py ({type(error).__name__}), "
                           f"so {unread} not scanned") from None
    return module


def secret_lines(scanner, raw, label):
    """(line number, pattern name) for every secret in these bytes: THE ONE PLACE THAT SEARCHES. It reads as
    scan_gate.py reads a file: in the same decodings, line by line, without the documentation addresses."""
    for view in scanner._text_views(raw, label):
        for number, line in enumerate(view.split("\n"), 1):
            probe = scanner.DOC_IP.sub("", line)
            for name, pattern in scanner.SECRET_PATTERNS:
                if pattern.search(probe):
                    yield number, name


def texts_with_a_secret(texts, what):
    """The texts of git that hold a secret. RuntimeError when the scanner cannot tell."""
    scanner = _load_scan_gate(what)
    try:
        return {text for text in texts
                if any(secret_lines(scanner, text.encode("utf-8", "surrogateescape"), "a text of git"))}
    except (Exception, SystemExit) as error:
        raise RuntimeError(f"the secret scan of _tools/scan_gate.py failed ({type(error).__name__}), "
                           f"so {what} not scanned") from None


def git_message(stderr):
    """An error message of git as it may be printed. It can name a ref, and the name can be a secret."""
    text = stderr.strip()
    if not text:
        return text
    try:
        return "(not shown: the message of git holds a secret)" if texts_with_a_secret([text], "it was") else text
    except RuntimeError as error:
        return f"(the message of git is not shown: {error})"


def tag_secrets(repo, tags=None):
    """Rule 4 — secrets in the text of an annotated tag.

    Returns (number of annotated tags read, [(tag, line number, pattern name), ...]). A caller
    that has read the tags already passes them. Lines count from the earliest start of the text;
    a finding in the header has "name" or "tagger" in place of the line number.
    """
    if tags is None:
        tags = annotated_tags(repo)
    if not tags:
        return 0, []
    scanner = _load_scan_gate()
    hits = {}
    for sha, raw in tags:
        tag = "tag " + sha[:9]
        starts = tag_text_starts(raw)
        parts = [(None, raw.count(b"\n", starts[0], start), raw[start:]) for start in starts]
        for part, before, text in [(part, 0, value) for part, value in tag_header_values(raw)] + parts:
            try:
                hits.update(((tag, part or before + number, name), None)
                            for number, name in secret_lines(scanner, text, tag))
            except (Exception, SystemExit) as error:
                # The scanner's own refusal has a reason; of any other failure only the type is shown.
                reason = getattr(error, "reason_class", type(error).__name__)
                raise RuntimeError(f"cannot read the text of {tag} ({reason}), "
                                   "so the text of the tags was not scanned") from None
    return len(tags), list(hits)


def banned_trailers(repo, tags=None):
    """Rule 3 — AI-attribution trailers on any reachable commit or tag message.

    A caller that has read the annotated tags already passes them.
    """
    out = git(["log", "--all", "--format=%H%x00%B%x00%x00"], repo)
    hits = []
    for rec in out.split("\x00\x00"):
        if not rec.strip():
            continue
        sha, _, body = rec.partition("\x00")
        for m in trailer_matches(body):
            hits.append((sha.strip()[:9], m.group(0).strip()))

    for tag_sha, raw in annotated_tags(repo) if tags is None else tags:
        for text in [value for _, value in tag_header_values(raw)] + [raw[tag_text_starts(raw)[0]:]]:
            # Universal newlines, as for the output of git log above.
            text = text.decode("utf-8", "surrogateescape")
            for m in trailer_matches(text.replace("\r\n", "\n").replace("\r", "\n")):
                hits.append(("tag " + tag_sha[:9], m.group(0).strip()))

    return hits


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


def _stdout(*a):
    """Write a report line, escaping characters the stdout encoding cannot hold."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    line = " ".join(str(value) for value in a)
    print(line.encode(encoding, errors="backslashreplace").decode(encoding))


def check(repo, quiet=False):
    def say(*a):
        if not quiet:
            _stdout(*a)

    if not os.path.isdir(os.path.join(repo, ".git")):
        sys.stderr.write(f"ref_gate: {display_value(repo)} is not a git repo — refusing to emit a verdict\n")
        return 2

    shallow_result = subprocess.run(
        GIT + ["rev-parse", "--is-shallow-repository"],
        cwd=repo, capture_output=True, encoding="utf-8", errors="surrogateescape"
    )
    if shallow_result.returncode != 0:
        stderr = shallow_result.stderr.decode(errors="replace") if isinstance(shallow_result.stderr, bytes) else shallow_result.stderr
        sys.stderr.write(f"ref_gate: cannot tell whether {display_value(repo)} is shallow: {display_value(stderr.strip())} — refusing to emit a verdict\n")
        return 2
    if shallow_result.stdout.strip() == "true":
        sys.stderr.write(f"ref_gate: {display_value(repo)} is a shallow clone — history is incomplete, so ancestry and reachable-object checks cannot be judged; fetch full history (git fetch --unshallow; in GitHub Actions, checkout with fetch-depth: 0) — refusing to emit a verdict\n")
        return 2

    try:
        allowed = publishable_refs(repo)
    except RuntimeError as error:
        say(f"ref_gate: REFUSED {display_value(str(error))}")
        return 1

    ref = next(iter(allowed))

    try:
        if ref != DEFAULT_PUBLISH_REF and texts_with_a_secret([ref], "the name of the publishing ref was"):
            say("ref_gate: REFUSED fleetops.publishRef holds a secret, so it is not shown")
            return 1

        anchor_ref, target, reason = publish_anchor(repo, ref)

        if reason == "not-a-commit":
            say(f"ref_gate: REFUSED fleetops.publishRef {display_value(ref)} does not point at a commit")
            return 1

        if reason == "absent":
            tags_out = git(["for-each-ref", "--format=%(refname)", "refs/tags/"], repo)
            if tags_out.strip():
                sys.stderr.write(f"ref_gate: publishing ref {display_value(ref)} is absent (and no refs/remotes/origin counterpart) — tags cannot be judged; refusing to emit a verdict\n")
                return 2
            say(f"  publishing ref {display_value(ref)} absent; no tags to judge")

        if reason == "remote":
            say(f"  anchor: {display_value(anchor_ref)} (local {display_value(ref)} absent, as in a pull-request checkout)")

        strays = stray_refs(repo, allowed=allowed, target=target)
        objs = banned_objects(repo)
        tags = annotated_tags(repo)      # read once: both checks judge the same bytes
        trailers = banned_trailers(repo, tags=tags)
        tags_read, secrets = tag_secrets(repo, tags)
        secret_names = passed_names_with_a_secret(repo, strays, allowed)
    except RuntimeError as error:
        sys.stderr.write(f"ref_gate: {display_value(str(error))} — refusing to emit a verdict\n")
        return 2

    say(f"ref_gate: {display_value(repo)}")
    say(f"  publishable allow-list: {sorted(allowed)}")

    if strays:
        say(f"  [FAIL] {len(strays)} ref(s) outside the allow-list — pushing them would publish them (push --all sends branches, push --tags sends tags, push --mirror sends every ref):")
        named = {tag for tag, part, _ in secrets if part == "name"}
        try:
            secret_refs = texts_with_a_secret([name for name, _ in strays], "the names of these refs were")
        except RuntimeError as error:
            secret_refs = None
            say(f"         no name is shown: {error}")
        for name, sha in strays:
            shown = ("(not shown: the name of this tag holds a secret)" if "tag " + sha in named
                     else "(name not shown)" if secret_refs is None
                     else "(not shown: the name of this ref holds a secret)" if name in secret_refs
                     else display_value(name))
            say(f"         {shown} @ {sha}")
    else:
        say("  [OK]   no stray publishable refs")

    if objs:
        say(f"  [FAIL] {len(objs)} never-publish name(s) reachable from --all:")
        for sha, path in objs[:20]:
            name = display_value(path)
            say(f"         {sha}  {name}")
        if len(objs) > 20:
            say(f"         … and {len(objs) - 20} more")
    else:
        say("  [OK]   no never-publish names reachable")

    if trailers:
        say(f"  [FAIL] {len(trailers)} AI-attribution trailer(s) in reachable history:")
        withheld = {tag for tag, _, _ in secrets}
        for sha, t in trailers[:20]:
            say(f"         {sha}  {'(not shown: the text of this tag holds a secret)' if sha in withheld else display_value(t)}")
    else:
        say("  [OK]   no AI-attribution trailers")

    if secrets:
        say(f"  [FAIL] {len(secrets)} secret(s) in the text of annotated tags (tag:line, tag:name or tag:tagger, class, pattern; the text is not shown):")
        for tag, number, name in secrets[:20]:
            say(f"         {tag}:{number}  SECRET  {name}")
        if len(secrets) > 20:
            say(f"         … and {len(secrets) - 20} more")
    elif tags_read:
        say(f"  [OK]   no secret in the text of {tags_read} annotated tag(s)")

    if secret_names:
        say(f"  [FAIL] {len(secret_names)} tag(s) on published history whose name holds a secret:")
        for sha in secret_names[:20]:
            say(f"         (not shown: the name of this ref holds a secret) @ {sha}")
        if len(secret_names) > 20:
            say(f"         … and {len(secret_names) - 20} more")

    rc = 1 if (strays or objs or trailers or secrets or secret_names) else 0
    say(f"  => {'VIOLATIONS' if rc else 'CLEAN'}")
    return rc


def _plant(repo, path, content, message):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as fh:
        fh.write(content)
    git(["add", "-A"], repo)
    git(["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", message], repo)


def self_test():
    """Mutation proof: each rule must be provably capable of going red."""
    failures = []
    with tempfile.TemporaryDirectory() as td:
        repo = os.path.join(td, "r")
        os.makedirs(repo)
        git(["init", "-q", "-b", "main"], repo)
        _plant(repo, "ok.py", "print('hi')\n", "init: clean commit")

        # Baseline: a clean repo on main alone must be GREEN, or the gate proves nothing.
        if check(repo, quiet=True) != 0:
            failures.append("BASELINE: a clean single-main repo was not green — gate is over-firing")

        # Tag exemption: a lightweight tag at main's tip must be GREEN.
        git(["tag", "v0.0.1"], repo)
        if check(repo, quiet=True) != 0:
            failures.append("BASELINE: a release tag on main's tip was not green — tag exemption is over-firing")

        # Mutation 4 — a tag on an orphan commit (unreachable from main) must FAIL.
        tree = git(["rev-parse", "HEAD^{tree}"], repo).strip()
        orphan = git(["-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-m", "orphan"], repo).strip()
        git(["tag", "v9.9.9", orphan], repo)
        if check(repo, quiet=True) != 1:
            failures.append("MUTATION 4: a tag on a commit unreachable from the publishing ref did NOT trip rule 1")
        git(["tag", "-d", "v9.9.9"], repo)
        git(["tag", "-d", "v0.0.1"], repo)

        def fresh(name):
            path = os.path.join(td, name)
            os.makedirs(path)
            git(["init", "-q", "-b", "main"], path)
            _plant(path, "ok.py", "print('hi')\n", "init: clean commit")
            return path

        def isolated(label, path, want):
            # want is one of "strays", "objs", "trailers", "secrets", "names"
            found = {"strays": bool(stray_refs(path)),
                     "objs": bool(banned_objects(path)),
                     "trailers": bool(banned_trailers(path)),
                     "secrets": bool(tag_secrets(path)[1]),
                     "names": bool(passed_names_with_a_secret(path, stray_refs(path), publishable_refs(path)))}
            others = [k for k, v in found.items() if v and k != want]
            if not found[want] or others:
                failures.append(f"FIXTURE {label}: expected only {want} to be present, found {sorted(k for k, v in found.items() if v)}")
                return
            if check(path, quiet=True) != 1:
                failures.append(f"{label}: gate did not go red when only this rule was violated")

        # RULE 1 — a stray ref on its own must make the gate red.
        stray = fresh("rule1")
        if check(stray, quiet=True) != 0:
            failures.append("FIXTURE RULE 1 (stray ref): fresh repo was not green")
        else:
            git(["update-ref", "refs/original/refs/heads/main", "refs/heads/main"], stray)
            isolated("RULE 1 (stray ref)", stray, "strays")

        # RULE 2 — a never-publish name at main's tip must make the gate red.
        obj = fresh("rule2")
        if check(obj, quiet=True) != 0:
            failures.append("FIXTURE RULE 2 (never-publish name): fresh repo was not green")
        else:
            _plant(obj, "pkg/__pycache__/mod.cpython-312.pyc", "\x00compiled\x00", "add: compiled artifact")
            isolated("RULE 2 (never-publish name)", obj, "objs")

        # RULE 3 — an AI-attribution trailer at main's tip must make the gate red.
        tr = fresh("rule3")
        if check(tr, quiet=True) != 0:
            failures.append("FIXTURE RULE 3 (AI-attribution trailer): fresh repo was not green")
        else:
            _plant(tr, "note.txt", "x\n", "chore: thing\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
            isolated("RULE 3 (AI-attribution trailer)", tr, "trailers")

        # RULE 4 — a secret in the text of a tag must make the gate red. The planted value is made
        # of two parts, so that this file is not a finding itself.
        sec = fresh("rule4")
        if check(sec, quiet=True) != 0:
            failures.append("FIXTURE RULE 4 (secret in a tag): fresh repo was not green")
        else:
            git(["-c", "user.name=t", "-c", "user.email=t@t", "tag", "--no-sign", "-a", "v0.0.1",
                 "-m", "release\n\n" + "sk-ant-" + "x1" * 12], sec)
            isolated("RULE 4 (secret in a tag)", sec, "secrets")

        light = fresh("rule4-name")
        git(["tag", "sk-ant-" + "x1" * 12], light)
        isolated("RULE 4 (secret in the name of a lightweight tag)", light, "names")

        # Tip-detection pairs have different verdict branches from stray+object.
        # The object-trailer pair also has an older trailer; REACH below supplies
        # the strict history-only fixture for both content detectors.
        for name, want in (("stray-trailer", {"strays", "trailers"}),
                           ("object-trailer", {"objs", "trailers"})):
            pair = fresh(name)
            _plant(pair, "note.txt", "x\n", "chore: thing\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
            if "strays" in want:
                git(["branch", "sidecar"], pair)
            else:
                _plant(pair, "pkg/__pycache__/mod.cpython-312.pyc", "\x00compiled\x00", "add: compiled artifact")
            found = {key for key, hits in (("strays", stray_refs(pair)),
                                          ("objs", banned_objects(pair)),
                                          ("trailers", banned_trailers(pair))) if hits}
            if found != want:
                failures.append(f"FIXTURE PAIR {name}: expected {sorted(want)}, found {sorted(found)}")
            elif check(pair, quiet=True) != 1:
                failures.append(f"PAIR {name}: gate did not go red when these two rules were violated")

        # REACH — rules 2 and 3 must see history reachable only from a non-checked-out ref.
        # Violations are buried >= 4 commits below the tip so a scanner reading only
        # the first 3 commits of each ref fails the self-test.
        # PAIR / ALL THREE — two rules, and then all three, violated together must still turn the gate red.
        reach = fresh("reach")
        git(["checkout", "-q", "-b", "sidecar"], reach)
        _plant(reach, "pkg/__pycache__/mod.cpython-312.pyc", "\x00compiled\x00", "add: compiled artifact")
        git(["checkout", "-q", "main"], reach)
        reach_objects = bool(banned_objects(reach))
        reach_trailers = bool(banned_trailers(reach))
        reach_strays = bool(stray_refs(reach))
        if not reach_objects:
            failures.append("REACH: a .pyc reachable only from a non-checked-out branch did NOT trip rule 2")
        if reach_trailers:
            failures.append("FIXTURE REACH: the trailer detector fired before any trailer was planted")
        if not reach_strays:
            failures.append("FIXTURE PAIR: the sidecar branch was not reported as a stray ref")
        if reach_objects and not reach_trailers and reach_strays and check(reach, quiet=True) != 1:
            failures.append("PAIR: a stray branch plus a never-publish name did not turn the gate red together")
        git(["checkout", "-q", "sidecar"], reach)
        _plant(reach, "note.txt", "x\n", "chore: thing\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
        trailer_commit = git(["rev-parse", "HEAD"], reach).strip()
        git(["rm", "-q", "pkg/__pycache__/mod.cpython-312.pyc"], reach)
        git(["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m",
             "remove: compiled artifact"], reach)
        for n in range(1, 4):
            _plant(reach, f"marker-{n}.txt", f"{n}\n", f"add: marker {n}")
        git(["checkout", "-q", "main"], reach)
        # Assert history-only independently of the detectors under test. Advancing
        # a ref alone leaves the artifact in its tree; both tips must be clean.
        refs = git(["for-each-ref", "--format=%(refname)"], reach).split()
        if any(BANNED_PATH.search(os.fsdecode(name))
               for ref in refs
               for name in git_bytes(["ls-tree", "-rtz", "--name-only", ref], reach).split(b"\0")
               if name):
            failures.append("FIXTURE REACH: a ref tip tree contains a never-publish name")
        tips = git(["for-each-ref", "--format=%(objectname)"], reach).split()
        if any(trailer_commit in git(["rev-list", "-n", "3", tip], reach).split()
               for tip in tips):
            failures.append("FIXTURE REACH: the trailer commit is within the first 3 commits of a ref")

        # Recheck each detector once. Only a previously observed hit can disappear.
        post_objects = bool(banned_objects(reach))
        post_strays = bool(stray_refs(reach))
        post_trailers = bool(banned_trailers(reach))
        if reach_objects and not post_objects:
            failures.append("REACH: the historical .pyc disappeared after the trailer plant — rule 2 is tip-only")
        if reach_strays and not post_strays:
            failures.append("REACH: the sidecar stray ref disappeared after the trailer plant — rule 1 is incomplete")
        if not post_trailers:
            failures.append("REACH: a Co-Authored-By trailer reachable only from a non-checked-out branch did NOT trip rule 3")
        if post_objects and post_strays and post_trailers and check(reach, quiet=True) != 1:
            failures.append("ALL THREE: a repo violating all three rules at once did not turn the gate red")

        # Prose-vs-path discrimination: a commit whose MESSAGE says __pycache__ but which
        # adds no such path must NOT trip rule 2. This is the false-positive that a
        # `git log | grep` implementation would produce.
        prose_repo = os.path.join(td, "prose")
        os.makedirs(prose_repo)
        git(["init", "-q", "-b", "main"], prose_repo)
        _plant(prose_repo, "ok.py", "print('hi')\n", "init: clean commit")
        _plant(prose_repo, "clean.txt", "y\n", "fix: untrack root __pycache__ (swept in by add -A)")
        if banned_objects(prose_repo):
            failures.append("DISCRIMINATION: a commit MESSAGE mentioning __pycache__ was read as a path")

    if failures:
        _stdout("ref_gate --self-test: FAILED")
        for f in failures:
            _stdout(f"  - {f}")
        return 1
    _stdout("ref_gate --self-test: PASSED — all 4 rules provably go red; tags exempt only on published history; prose/path discrimination holds")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    target = None
    for a in sys.argv[1:]:
        if not a.startswith("-"):
            target = a
    if target is None:
        target = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.exit(check(target))
