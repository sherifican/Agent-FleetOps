"""Gate for guard/hooks/pre-push — five arms, each one a push the hook must judge.

The hook it replaces scanned the WORKTREE, so a secret that existed only in a commit being pushed
was outside the instrument; and it enumerated a new ref's range with a form that cannot express
"every commit this push would add". Arms 1 and 5 are those two holes.

Planted values are built by concatenation at runtime, so this file's own bytes stay clean under the
repo's scan gate — a test that plants a literal secret publishes one.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import unicodedata

import pytest

# Assembled from fragments so the phrase this arm exists to catch is in no fixture.
BANNED_FIXTURE_PHRASE = "prohibited" + "-" + "fixture" + "-" + "phrase"

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOOK = os.path.join(REPO, "guard", "hooks", "pre-push")
SCAN_GATE = os.path.join(REPO, "_tools", "scan_gate.py")

ZERO = "0" * 40
APPROVED = "fixture@example.invalid"
OUTSIDER = "someone-else@example.invalid"
IDENTITY_TERM = "fixtureperson"
# A key-shaped string the scan gate's aws-key pattern matches, assembled here so the literal never
# appears in tracked bytes.
PLANTED_SECRET = "AK" + "IA" + "ABCDEFGHIJKLMNOP"


def _git(repo, *args, env=None, check=True):
    e = dict(os.environ)
    e.update({"GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": APPROVED,
              "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": APPROVED})
    e.update(env or {})
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, text=True, env=e, check=check)


def _fixture(tmp_path, approved=True):
    """A throwaway repo carrying the scanner, its inputs, and the hook."""
    repo = tmp_path / "clone"
    (repo / "_tools").mkdir(parents=True)
    shutil.copy(SCAN_GATE, repo / "_tools" / "scan_gate.py")
    (repo / "_tools" / "identity_terms.txt").write_text(IDENTITY_TERM + "\n")
    # The OWNER_POLICY arm refuses a scan when its hash list is missing, exactly as the identity
    # arm does, so every copy of the driver needs a list beside it or the scanner's own self-test
    # refuses and the hook blocks before it has judged anything. Synthetic, like the terms file:
    # this fixture states no real policy.
    _banned = unicodedata.normalize("NFC", BANNED_FIXTURE_PHRASE).casefold()
    (repo / "_tools" / "owner_banned.hashes").write_text(
        "# synthetic fixture policy\n"
        f"{hashlib.sha256(_banned.encode('utf-8')).hexdigest()} {len(_banned)}\n")
    if approved:
        (repo / "_tools" / "approved_identities.txt").write_text(APPROVED + "\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "readme.md").write_text("nothing private here\n")
    # Mirror the real repo's .gitignore: the identity list is a private INPUT beside the scanner,
    # never a published byte. Tracked, it plants the identity term in every archived tree.
    (repo / ".gitignore").write_text("_tools/identity_terms.txt\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "base")
    return repo


def _commit(repo, rel, body, author=APPROVED):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    _git(repo, "add", rel)
    _git(repo, "commit", "-q", "--no-verify", "-m", "add " + rel,
         env={"GIT_AUTHOR_EMAIL": author, "GIT_COMMITTER_EMAIL": author})
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _destination(repo):
    """A real bare repo to stand in for the push destination.

    git always calls pre-push with two arguments -- `githooks(5)`: "The hook is called with two
    parameters which provide the name and location of the destination remote". Omitting them here
    made the fixture unlike any real push, and hid that a new-ref range must be computed against
    the DESTINATION rather than against every remote this clone happens to track.
    """
    dest = repo.parent / "destination.git"
    if not dest.exists():
        subprocess.run(["git", "init", "-q", "--bare", str(dest)], check=True,
                       capture_output=True, text=True)
    return dest


def _run_hook(repo, localsha, remotesha, env=None):
    """Drive the hook the way git does: name + URL as argv, the push line on stdin."""
    e = dict(os.environ)
    e.update(env or {})
    line = f"refs/heads/main {localsha} refs/heads/main {remotesha}\n"
    return subprocess.run(["bash", HOOK, "destination", str(_destination(repo))],
                          cwd=str(repo), input=line,
                          capture_output=True, text=True, env=e)


def test_arm1_a_secret_only_in_a_pushed_commit_is_rejected(tmp_path):
    """The worktree is CLEAN; the secret lives only in a commit inside the range."""
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    leak = _commit(repo, "docs/leak.md", "key = " + PLANTED_SECRET + "\n")
    _git(repo, "rm", "-q", "docs/leak.md")
    _git(repo, "commit", "-q", "--no-verify", "-m", "remove it again")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert not (repo / "docs" / "leak.md").exists(), "the worktree must be clean for this arm"

    r = _run_hook(repo, head, base)
    assert r.returncode != 0, f"a secret in a pushed commit must be rejected\n{r.stdout}{r.stderr}"
    assert leak in r.stdout, (
        "the refusal must name the commit that actually carries the secret -- not HEAD, whose "
        "tree is clean: " + r.stdout)


def test_arm2_a_clean_incremental_push_is_accepted(tmp_path):
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    head = _commit(repo, "docs/ordinary.md", "an ordinary line\n")
    r = _run_hook(repo, head, base)
    assert r.returncode == 0, f"a clean push must be accepted\n{r.stdout}{r.stderr}"
    assert "CLEAN" in r.stdout, r.stdout


def test_arm3_a_non_approved_author_is_rejected(tmp_path):
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    head = _commit(repo, "docs/other.md", "an ordinary line\n", author=OUTSIDER)
    r = _run_hook(repo, head, base)
    assert r.returncode != 0, f"an unapproved identity must be rejected\n{r.stdout}{r.stderr}"
    assert head in r.stdout, ("the refusal must name the commit carrying the identity: "
                              + r.stdout)
    assert "identit" in r.stdout.lower(), ("the refusal must say it is about identity: "
                                           + r.stdout)


def test_arm4_a_missing_identity_input_fails_closed_and_names_the_input(tmp_path):
    repo = _fixture(tmp_path, approved=False)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    head = _commit(repo, "docs/ordinary.md", "an ordinary line\n")
    r = _run_hook(repo, head, base, env={"FLEETOPS_APPROVED_IDENTITIES": "",
                                         "HOME": str(tmp_path / "nohome")})
    assert r.returncode != 0, f"an absent identity list must fail closed\n{r.stdout}{r.stderr}"
    assert "MISSING INPUT" in r.stdout, r.stdout
    assert "approved_identities" in r.stdout or "approvedIdentity" in r.stdout, r.stdout


def test_arm5_a_new_ref_has_its_range_enumerated(tmp_path):
    """The boundary a two-dot range cannot express: an all-zero remote sha."""
    repo = _fixture(tmp_path)
    head = _commit(repo, "docs/leak2.md", "token = " + PLANTED_SECRET + "\n")
    r = _run_hook(repo, head, ZERO)
    assert r.returncode != 0, (
        "a new ref must have every commit it would add enumerated and scanned\n"
        f"{r.stdout}{r.stderr}")
    assert head in r.stdout, ("the refusal must name the offending commit, not just refuse: "
                              + r.stdout)


@pytest.mark.parametrize("payload", [IDENTITY_TERM, PLANTED_SECRET, BANNED_FIXTURE_PHRASE],
                         ids=["term", "key", "phrase"])
@pytest.mark.parametrize("where", ["name", "target"])
def test_a_link_to_a_directory_is_scanned_before_a_push(tmp_path, where, payload):
    """The archived tree is a plain directory, where a link to a directory was no entry of the scan:
    a private value in its name or in its target was pushed. The first push is the control: the same
    kind of link without the value. A link that leads nowhere is refused whatever it says, so an
    accepted control also shows that the target is where this test takes it to be."""
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    # The target of the second case is a directory outside the archived tree: a name inside it would
    # be a hit by itself. The hook unpacks the tree two levels below TMPDIR, so the link leads there.
    (tmp_path / ("outside-" + payload)).mkdir()
    (tmp_path / "outside-ordinary").mkdir()
    (tmp_path / "scratch").mkdir()

    def push_link(name, target, onto):
        (repo / "docs" / name).symlink_to(target)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "--no-verify", "-m", "a link")
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        return head, _run_hook(repo, head, onto, env={"TMPDIR": str(tmp_path / "scratch")})

    clean, accepted = push_link(
        "see-ordinary", "../docs" if where == "name" else "../../../../outside-ordinary", base)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    dirty, refused = (push_link("see-" + payload, "../docs", clean) if where == "name"
                      else push_link("link", "../../../../outside-" + payload, clean))
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert "scanner rejected commit " + dirty + "'s archived tree" in refused.stdout
    assert payload not in refused.stdout + refused.stderr


@pytest.mark.parametrize("payload", [IDENTITY_TERM, PLANTED_SECRET])
def test_real_scanner_rejects_private_message_surface(tmp_path, payload):
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "-c", "commit.gpgSign=false", "commit", "--allow-empty",
         "--no-verify", "-qm", "ordinary message")
    clean = _git(repo, "rev-parse", "HEAD").stdout.strip()
    accepted = _run_hook(repo, clean, base)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    _git(repo, "-c", "commit.gpgSign=false", "commit", "--allow-empty",
         "--no-verify", "-qm", "ordinary subject\n\nprivate value: " + payload)
    dirty = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert (_git(repo, "rev-parse", clean + "^{tree}").stdout ==
            _git(repo, "rev-parse", dirty + "^{tree}").stdout)
    refused = _run_hook(repo, dirty, clean)
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert "scanner rejected commit " + dirty + "'s message" in refused.stdout
    assert payload not in refused.stdout + refused.stderr


# ---- the scanner reads the committed bytes, and git's configuration changes nothing about it ------
# `git archive` writes files as a checkout would, so the attributes of the pushed tree and the user's configuration
# can both change them on the way to the scanner.
# (Imported here because guard/README.md cites lines of the part above.)
import io  # noqa: E402
import pathlib  # noqa: E402
import tarfile  # noqa: E402

RECORDER = """import os, shutil, sys
if sys.argv[1] != "--self-test":
    seen = os.environ["SEEN"]
    shutil.copytree(sys.argv[1], os.path.join(seen, str(len(os.listdir(seen)))), symlinks=True)
"""
CONVERTED = b"an ordinary line $Id$\nand a second one\n"
CONVERSIONS = {
    "none": ("", ""),
    "filter": ("*.md filter=fixture", '[filter "fixture"]\n\tsmudge = tr a-z A-Z\n'),
    "ident": ("*.md ident", ""),
    "eol": ("*.md text eol=crlf", ""),
    "old-name-of-text": ("*.md crlf", "[core]\n\teol = crlf\n"),
    "autocrlf": ("", "[core]\n\tautocrlf = true\n"),
    "utf-16le": ("*.md working-tree-encoding=UTF-16LE", ""),
    "utf-32be": ("*.md working-tree-encoding=UTF-32BE", ""),
    "ibm037": ("*.md working-tree-encoding=IBM037", ""),
    "export-subst": ("*.md export-subst", ""),
    "export-ignore": ("docs/converted.md export-ignore", ""),
}


def _user_configuration(text):
    """The configuration of the user who pushes; conftest gives each test a HOME of its own."""
    with open(os.path.join(os.environ["HOME"], ".gitconfig"), "w", encoding="utf-8") as fh:
        fh.write(text)


def _blob(repo, spec):
    return subprocess.run(["git", "-C", str(repo), "cat-file", "blob", spec], capture_output=True, check=True).stdout


@pytest.mark.parametrize("name", CONVERSIONS)
def test_the_scanner_is_given_the_committed_bytes(tmp_path, name):
    attributes, configuration = CONVERSIONS[name]
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / ".gitattributes").write_text(attributes + "\n")
    _git(repo, "add", ".gitattributes")
    content = CONVERTED + (b"$Format:%H$\n" if name == "export-subst" else b"")
    made = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--no-filters", "--stdin"], input=content,
                          capture_output=True, check=True).stdout.decode().strip()
    _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{made},docs/converted.md")
    _git(repo, "commit", "-q", "--no-verify", "-m", "a file that git may convert")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _user_configuration(configuration)

    # The case is a live one: an ordinary archive of this commit does change the file, or leaves it out.
    packed = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", head], capture_output=True, check=True)
    with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as tar:
        found = [tar.extractfile(member).read() for member in tar if member.name == "docs/converted.md"]
    assert (found == [content]) is (name == "none")
    assert (found == []) is (name == "export-ignore")

    (repo / "_tools" / "scan_gate.py").write_text(RECORDER)
    seen = tmp_path / "seen"
    seen.mkdir()
    r = _run_hook(repo, head, base, env={"SEEN": str(seen)})
    assert r.returncode == 0, r.stdout + r.stderr
    paths = _git(repo, "ls-tree", "-r", "-z", "--name-only", head).stdout.split("\0")[:-1]
    assert "docs/converted.md" in paths
    changed = [path for path in paths if (seen / "0" / path).read_bytes() != _blob(repo, f"{head}:{path}")]
    assert changed == []


def test_a_mode_mask_of_the_user_neither_blocks_a_clean_push_nor_leaves_files(tmp_path):
    """tar.umask made the archived files unreadable: the scan refused, and the workspace could not be removed."""
    if os.geteuid() == 0:
        pytest.skip("UNMEASURED: file modes do not keep uid 0 from reading or removing these files")
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    head = _commit(repo, "docs/ordinary.md", "an ordinary line\n")
    _user_configuration("[tar]\n\tumask = 0777\n")
    # The case is a live one: an ordinary archive has the file, and nobody may read it.
    packed = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", head], capture_output=True, check=True)
    with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as tar:
        assert tar.getmember("docs/ordinary.md").mode == 0
    work = tmp_path / "temporary"
    work.mkdir()
    r = _run_hook(repo, head, base, env={"TMPDIR": str(work)})
    for left in work.rglob("*"):                        # so that pytest can remove it when the test is red
        left.chmod(0o700)
    assert (r.returncode, list(work.iterdir())) == (0, []), r.stdout + r.stderr


@pytest.mark.parametrize("author,committer,accepted", [
    (APPROVED, APPROVED, True), (OUTSIDER, APPROVED, False), (APPROVED, OUTSIDER, False)])
def test_a_signed_commit_is_judged_by_its_identities_and_starts_no_signature_program(
        tmp_path, author, committer, accepted):
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", "signed",
         env={"GIT_AUTHOR_EMAIL": author, "GIT_COMMITTER_EMAIL": committer})
    headers, message = _git(repo, "cat-file", "commit", "HEAD").stdout.split("\n\n", 1)
    signature = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n fixture\n -----END PGP SIGNATURE-----"
    head = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"],
                          input=f"{headers}\n{signature}\n\n{message}", capture_output=True, text=True,
                          check=True).stdout.strip()
    program, started = tmp_path / "verify", tmp_path / "started"
    program.write_text(f"#!/bin/sh\n: > '{started}'\necho 'verify: a line about the signature' >&2\nexit 1\n")
    program.chmod(0o755)
    _user_configuration(f"[log]\n\tshowSignature = true\n[gpg]\n\tprogram = {program}\n")
    _git(repo, "show", "-s", head)
    assert started.exists(), "the case is a live one: an ordinary git show starts the program"
    started.unlink()

    r = _run_hook(repo, head, base)
    assert not started.exists()
    assert (r.returncode == 0) is accepted, r.stdout + r.stderr
    assert ("non-approved author or committer identity" in r.stdout) is not accepted


# ---- the environment of the caller decides neither what is unpacked nor what Python runs -----------
def _marking_module(path, ran):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"open({str(ran)!r}, 'w').close()\n")


BESIDE = "a module beside the scanner"


def _caller_settings(name, tmp_path, repo):
    """The variables, and the file that a module leaves which Python runs because of them (or None)."""
    ran = tmp_path / "ran"
    if name == "TAR_OPTIONS":
        return {name: "--exclude=leak.md"}, None
    if name == "TAPE":
        with tarfile.open(tmp_path / "other.tar", "w"):
            return {name: str(tmp_path / "other.tar")}, None
    if name == "PYTHONPATH":                            # an empty entry is the working directory
        _marking_module(repo / "tempfile.py", ran)
        return {name: ":"}, ran
    if name == BESIDE:
        _marking_module(repo / "_tools" / "tempfile.py", ran)
        return {}, ran
    if name == "PYTHONHOME":
        return {name: str(tmp_path / "no-python-here")}, None
    if name == "PYTHONIOENCODING":
        return {name: "ascii"}, None
    base = {"PYTHONUSERBASE": str(tmp_path / "base")} if name == "PYTHONUSERBASE" else {}
    site = subprocess.run(["python3", "-m", "site", "--user-site"], env={**os.environ, **base}, capture_output=True,
                          text=True).stdout.strip()
    assert pathlib.Path(site).is_relative_to(tmp_path), site
    _marking_module(pathlib.Path(site) / "usercustomize.py", ran)
    return base, ran


@pytest.mark.parametrize("name", ["TAR_OPTIONS", "TAPE", "PYTHONPATH", "PYTHONHOME", "PYTHONIOENCODING",
                                  "PYTHONUSERBASE", "user site in HOME", BESIDE])
def test_a_setting_of_the_caller_changes_no_verdict_and_runs_no_module(tmp_path, monkeypatch, name):
    repo = _fixture(tmp_path)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    clean = _commit(repo, "docs/ordinary.md", "an ordinary line\n")
    leak = _commit(repo, "docs/leak.md", "key = " + PLANTED_SECRET + "\n")
    monkeypatch.delenv("PYTHONNOUSERSITE", raising=False)
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    monkeypatch.delenv("PYTHONUSERBASE", raising=False)     # with it the module would go to the real user site
    if name == BESIDE and sys.version_info < (3, 11):
        pytest.skip("UNMEASURED: this Python has no PYTHONSAFEPATH")
    settings, ran = _caller_settings(name, tmp_path, repo)
    if ran is not None:
        alone = ["_tools/scan_gate.py", "--self-test"] if name == BESIDE else ["-c", "import tempfile"]
        subprocess.run(["python3", *alone], cwd=str(repo), env={**os.environ, **settings}, stdin=subprocess.DEVNULL,
                       capture_output=True)
        if not ran.exists():
            pytest.skip(f"UNMEASURED: {name}: this python3 does not run the planted module on its own either")
        ran.unlink()

    accepted, refused = _run_hook(repo, clean, base, env=settings), _run_hook(repo, leak, clean, env=settings)
    assert ran is None or not ran.exists(), "the planted module ran"
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert f"scanner rejected commit {leak}" in refused.stdout
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
