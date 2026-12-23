"""Caller for guard/delegation_tally.py, which is a REPORTER and not a guard.

It has no verdict to go red on, so the property under test is the one thing it could get wrong in a
way that would matter: a commit made before the trailer convention existed must be reported as
UNTAGGED and never imputed to either bucket. Counting an untagged pre-hook commit as "authored
directly" would manufacture the very datum the tool exists to collect.

The fixture is a synthetic git repository, so the assertion does not depend on this repo's history.
"""
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TALLY = os.path.join(REPO, "guard", "delegation_tally.py")

PRE_HOOK_DATE = "2026-08-01T12:00:00"       # before the hook existed
POST_HOOK_DATE = "2026-08-05T12:00:00"      # after it


def _git(repo, *args, env=None):
    e = dict(os.environ)
    e.update({"GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
              "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"})
    e.update(env or {})
    return subprocess.run(["git", "-C", str(repo)] + list(args),
                          capture_output=True, text=True, env=e, check=True)


def _commit(repo, name, message, when):
    (repo / name).write_text(name + "\n")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "--no-verify", "-m", message,
         env={"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})


def _fixture(tmp_path):
    repo = tmp_path / "synthetic"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commit(repo, "old.txt", "a commit from before the trailer convention", PRE_HOOK_DATE)
    _commit(repo, "tagged.txt",
            "a delegated commit\n\nDelegated-to: some-model via some-cli", POST_HOOK_DATE)
    _commit(repo, "untagged.txt", "a commit with no trailer at all", POST_HOOK_DATE)
    return repo


def _run(repo, since):
    return subprocess.run([sys.executable, TALLY, "--repo", str(repo), "--since", since],
                          capture_output=True, text=True)


def test_a_pre_hook_commit_is_never_imputed(tmp_path):
    repo = _fixture(tmp_path)
    # Sweep from before the hook so the pre-hook commit is inside the window and must still be
    # reported as untagged rather than folded into either bucket.
    r = _run(repo, "2026-07-01")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "UNTAGGED: 2" in r.stdout, r.stdout
    assert "DELEGATED 1/1" in r.stdout, r.stdout
    assert "AUTHORED-DIRECTLY 0/1" in r.stdout, r.stdout


def test_the_reporter_reads_the_trailer_it_was_given(tmp_path):
    repo = _fixture(tmp_path)
    r = _run(repo, "2026-08-04")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "some-model via some-cli" in r.stdout, r.stdout


HOOK = os.path.join(REPO, "guard", "hooks", "commit-msg")


def _empty(tmp_path, messages=()):
    """A repository with one commit after the hook's start for each message, as it was written."""
    repo = tmp_path / "synthetic"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commits(repo, messages)
    return repo


def _commits(repo, messages, parents=()):
    for message in messages:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", "HEAD"],
                              capture_output=True, text=True).stdout.split()
        tree = _git(repo, "write-tree").stdout.strip()
        when = {"GIT_AUTHOR_DATE": POST_HOOK_DATE, "GIT_COMMITTER_DATE": POST_HOOK_DATE}
        options = [option for parent in head + list(parents) for option in ("-p", parent)]
        made = _git(repo, "commit-tree", tree, "-m", message, *options, env=when).stdout.strip()
        _git(repo, "update-ref", "HEAD", made)
    return made if messages else None


def _lines(repo):
    r = _run(repo, "2026-08-04")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def test_a_commit_with_two_trailers_is_one_commit(tmp_path):
    """It was counted once for each trailer: here 6 for 4 commits. Now the commit is named, with
    what it says, and is in neither number."""
    repo = _empty(tmp_path, ["a\n\nDelegated-to: a model", "b\n\nAuthored-directly: wiring"])
    mixed = _commits(repo, ["c\n\nDelegated-to: a model\nAuthored-directly: the wiring of it"])
    twice = _commits(repo, ["d\n\nDelegated-to: a model\nDelegated-to: a friend"])
    out = _lines(repo)
    assert "commits: 4   tagged: 4   UNTAGGED: 0" in out, out
    assert "DELEGATED 1/4 (25%)   AUTHORED-DIRECTLY 1/4 (25%)" in out, out
    assert ("BOTH KINDS OF TRAILER 1/4 (25%) — counted as neither:\n"
            f"    {mixed[:12]}  Delegated-to: a model · Authored-directly: the wiring of it\n") in out, out
    assert ("MORE THAN ONE OF ONE KIND 1/4 (25%) — counted as neither:\n"
            f"    {twice[:12]}  Delegated-to: a model · Delegated-to: a friend\n") in out, out
    assert "      1  a model\n" in out and "a friend\n    " not in out, out


def test_the_older_name_of_a_trailer_is_the_same_kind(tmp_path):
    repo = _empty(tmp_path, ["a\n\nClaude-direct: wiring\nAuthored-directly: wiring"])
    out = _lines(repo)
    assert "MORE THAN ONE OF ONE KIND 1/1" in out and "BOTH KINDS" not in out, out


def test_a_merge_stands_in_its_own_line(tmp_path):
    """It needs no trailer, so it was counted as an untagged commit."""
    repo = _empty(tmp_path, ["a\n\nDelegated-to: a model"])
    side = _commits(repo, ["b\n\nDelegated-to: a model"])
    _git(repo, "update-ref", "HEAD", side + "~1")
    _commits(repo, ["c\n\nAuthored-directly: wiring"])
    _commits(repo, ["Merge branch 'side'"], parents=[side])
    _commits(repo, ["Merge two\n\nDelegated-to: a merger"], parents=[side, side + "~1"])
    out = _lines(repo)
    assert "commits: 3   tagged: 3   UNTAGGED: 0" in out, out
    assert "merges: 2   (in no other number here; 1 with a trailer)" in out, out
    assert "DELEGATED 2/3" in out and "AUTHORED-DIRECTLY 1/3" in out and "a merger" not in out, out


def test_control_a_subject_does_not_make_a_merge(tmp_path):
    out = _lines(_empty(tmp_path, ["Merge config loaders"]))
    assert "commits: 1   tagged: 0   UNTAGGED: 1" in out and "merges:" not in out, out


def test_a_window_with_nothing_but_merges_is_not_empty(tmp_path):
    repo = _fixture(tmp_path)
    side = _git(repo, "rev-parse", "HEAD~1").stdout.strip()
    tree = _git(repo, "write-tree").stdout.strip()
    late = {"GIT_AUTHOR_DATE": "2026-08-09T12:00:00", "GIT_COMMITTER_DATE": "2026-08-09T12:00:00"}
    made = _git(repo, "commit-tree", tree, "-m", "Merge", "-p", "HEAD", "-p", side, env=late).stdout
    _git(repo, "update-ref", "HEAD", made.strip())
    r = _run(repo, "2026-08-08")
    assert r.returncode == 0 and "no commits since" not in r.stdout, r.stdout + r.stderr
    assert "commits: 0   tagged: 0   UNTAGGED: 0" in r.stdout and "merges: 1 " in r.stdout, r.stdout


def test_the_text_names_the_ways_past_the_hook(tmp_path):
    out = _lines(_empty(tmp_path, ["a"]))
    for way in ("the hook exempts the commit", "a revert", "`fixup!`", "`squash!`", "it did not run",
                "`--no-verify`", "a clone without the hook", "a commit git makes without asking it", "`git am`"):
        assert way in out, (way, out)


def test_no_character_of_a_message_ends_it(tmp_path):
    """U+001E was the mark between two commits, so a message that holds one lost what came after."""
    repo = _empty(tmp_path, ["a\x1eb\n\nDelegated-to: a model", "c\n\n\x1e\x1f\x1d\n\nAuthored-directly: wiring"])
    out = _lines(repo)
    assert "commits: 2   tagged: 2   UNTAGGED: 0" in out, out
    assert "DELEGATED 1/2 (50%)   AUTHORED-DIRECTLY 1/2 (50%)" in out, out


def test_a_message_that_is_not_utf8_is_read(tmp_path):
    """`git commit` writes none, other tools do. The tally ended in a traceback, and later counted every
    value with such a byte as one."""
    repo = _empty(tmp_path, ["a"])
    raw = subprocess.run(["git", "-C", str(repo), "cat-file", "commit", "HEAD"], capture_output=True, check=True).stdout
    head, tip = raw, ""
    for value in (b"\xff", b"\xfe", b"\xfe", "\ufffd".encode()):
        first, rest = head.split(b"\n", 1)
        tip = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"], check=True,
                             input=first + (b"\nparent " + tip.encode() if tip else b"") + b"\n" + rest
                             + b"\nDelegated-to: " + value + b"\n", capture_output=True).stdout.decode().strip()
    _git(repo, "update-ref", "HEAD", tip)
    lines = _lines(repo)
    assert "commits: 4   tagged: 4   UNTAGGED: 0" in lines, lines
    assert all(row in lines for row in ("2  \\xfe", "1  \\xff", "1  \ufffd")), lines


def test_the_setting_for_the_encoding_of_the_log_changes_no_value(tmp_path):
    repo = _empty(tmp_path, ["a\n\nDelegated-to: Zo\u00eb"])
    _git(repo, "config", "i18n.logOutputEncoding", "ISO-8859-1")
    assert "1  Zo\u00eb" in _lines(repo)


def test_the_tally_and_the_hook_agree_on_what_a_trailer_is(tmp_path):
    """The hook refuses an empty value. The tally took the next line, or a blank, for the value. What
    is blank depended on the hook's locale, and in the tally on Unicode: now it is ASCII in both."""
    messages = {"a\n\nDelegated-to: x": 1, "a\n\nAuthored-directly:x": 1, "a\n\nDelegated-to: x\n\nmore": 1,
                "Delegated-to: x": 1, "a\n\nDelegated-to:\t x \t": 1, "a": 0, "a\n\nDelegated-to:": 0,
                "a\n\nDelegated-to:   ": 0, "a\n\nDelegated-to:\n\nmore": 0, "a\n\nDelegated-to:  \nmore": 0,
                "a\n\n Delegated-to: x": 0, "a\n\ndelegated-to: x": 0, "a\n\nDelegated-to : x": 0,
                "a\n\nDelegated-to:\u00a0": 1, "a\n\nDelegated-to: \u2003 ": 1, "a\n\nDelegated-to: \udcff": 1,
                "a\n\nDelegated-to: \r\v\f": 0, "a\n\nb\rDelegated-to: x": 0, "a\n\nDelegated-to: \x1f": 1}
    differ = {}
    for n, (message, tagged) in enumerate(messages.items()):
        where = tmp_path / str(n)
        where.mkdir()
        (where / "message").write_bytes(os.fsencode(message) + b"\n")
        hook = {subprocess.run(["bash", HOOK, str(where / "message")], capture_output=True, cwd=where,
                               env=dict(os.environ, LC_ALL=locale)).returncode for locale in ("C", "C.UTF-8")}
        r = _run(_empty(where, [message]), "2026-08-04")
        if (hook, "tagged: %d " % tagged in r.stdout) != ({1 - tagged}, True):
            differ[message] = (hook, r.stdout + r.stderr)
    assert not differ, differ


def test_a_value_starts_no_line_and_no_command_of_its_own(tmp_path):
    """Whoever writes a commit chooses the value. A carriage return in it began a line of the report, which a CI log
    or a reader takes for one of the tally's own, and a terminal obeyed its control characters."""
    values = {"x\r::error::y": "'x\\r::error::y'", "\x1b[2Kgone": "'\\x1b[2Kgone'", "##[error]y": "##\\x5berror]y",
              "a\u2028      9  b": "'a\\u2028      9  b'"}
    repo = _empty(tmp_path, ["a\n\nDelegated-to: " + value for value in values])
    mixed = _commits(repo, ["b\n\nDelegated-to: x\r::warning::y\nAuthored-directly: ##[group]z"])
    r = subprocess.run([sys.executable, TALLY, "--repo", str(repo)], capture_output=True)
    out = r.stdout.decode("utf-8")
    assert r.returncode == 0 and "\r" not in out and "\x1b" not in out and "##[" not in out and "\u2028" not in out, ascii(out)
    assert all("      1  %s\n" % shown in out for shown in values.values()), out
    assert "    %s  Delegated-to: 'x\\r::warning::y' · Authored-directly: ##\\x5bgroup]z\n" % mixed[:12] in out, out


def test_control_an_ordinary_value_is_printed_as_it_is(tmp_path):
    values = ["a model via a cli", "caf\u00e9 \u00b7 'quoted' \\ 100%", "::error::x", "\u6f22"]
    out = _lines(_empty(tmp_path, ["a\n\nDelegated-to: " + value for value in values]))
    assert all("      1  %s\n" % value in out for value in values), out
