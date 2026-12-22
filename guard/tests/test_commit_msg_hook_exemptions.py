"""Which commits guard/hooks/commit-msg lets through without a trailer, with git itself calling it.

The hook believed a subject line: `Merge config loaders` is an ordinary commit and passed as a
merge. Now a merge or a revert is exempt only while git has a MERGE_HEAD or a REVERT_HEAD, so
every case here is made by the git command that makes it in real life, in a repository of its own.
A hook that git did not call has decided nothing: each case also states whether it was called.
"""
import os
import subprocess

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOOK = os.path.join(REPO, "guard", "hooks", "commit-msg")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_EDITOR="true",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
TRAILER = "Authored-directly: a fixture"


class Repo:
    """`main` changed a.txt, `side` added side.txt, `other` changed a.txt as well."""

    def __init__(self, tmp_path, monkeypatch):
        self.path, self.log = str(tmp_path / "repo"), tmp_path / "called"
        hooks = tmp_path / "hooks"
        hooks.mkdir()
        (hooks / "commit-msg").write_text(
            '#!/usr/bin/env bash\ncp "$1" "$HOOK_LOG.before"\nbash "$HOOK" "$@"; rc=$?\n'
            'cmp -s "$1" "$HOOK_LOG.before" && echo same >> "$HOOK_LOG" || echo WRITTEN >> "$HOOK_LOG"\n'
            'exit $rc\n')
        (hooks / "commit-msg").chmod(0o755)
        for name, value in dict(ENV, HOOK=HOOK, HOOK_LOG=str(self.log)).items():
            monkeypatch.setenv(name, value)
        for name in set(os.environ) - set(ENV) - {"HOOK", "HOOK_LOG"}:
            monkeypatch.delenv(name)
        os.mkdir(self.path)
        self.git("init", "-q", "-b", "main", "--template=")
        self.commit("a.txt", "base\n")
        self.git("branch", "side")
        self.git("branch", "other")
        self.commit("a.txt", "main\n", "change a")
        self.git("checkout", "-q", "side")
        self.commit("side.txt", "side\n", "add side")
        self.git("checkout", "-q", "other")
        self.commit("a.txt", "other\n", "change a otherwise")
        self.git("checkout", "-q", "main")
        self.git("config", "core.hooksPath", str(hooks))

    def git(self, *args, check=True):
        done = subprocess.run(["git", "-C", self.path, *args], capture_output=True, text=True)
        assert not check or done.returncode == 0, (args, done.stdout, done.stderr)
        return done

    def commit(self, name, text, subject="base"):
        with open(os.path.join(self.path, name), "w", encoding="utf-8") as fh:
            fh.write(text)
        self.git("add", name)
        self.git("commit", "-q", "--no-verify", "-m", subject)

    def conflict(self, *command):
        assert self.git(*command, check=False).returncode != 0, "there was no conflict"
        self.resolve()

    def resolve(self):
        with open(os.path.join(self.path, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("both\n")
        self.git("add", "a.txt")

    def judged(self, *command):
        """("accepted" or "rejected", the times git called the hook) for the commit `command` makes."""
        before = self.git("rev-parse", "HEAD").stdout
        called = len(self.calls())
        done = self.git(*command, check=False)
        moved = self.git("rev-parse", "HEAD").stdout != before
        refused = "COMMIT REJECTED" in done.stderr
        assert moved != refused and (done.returncode == 0) == moved, (command, done.stdout, done.stderr)
        assert "WRITTEN" not in self.calls(), "the hook changed the message"
        return "accepted" if moved else "rejected", len(self.calls()) - called

    def calls(self):
        return self.log.read_text().split() if self.log.exists() else []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return Repo(tmp_path, monkeypatch)


ORDINARY = ["Merge config loaders", "Merge branch 'side'", "Revert to the old format",
            'Revert "change a"', "Merge", "add a file"]


@pytest.mark.parametrize("subject", ORDINARY)
def test_a_subject_does_not_make_an_ordinary_commit_exempt(repo, subject):
    command = ("commit", "--allow-empty", "-m", subject)
    assert repo.judged(*command) == ("rejected", 1)
    assert repo.judged(*command, "-m", TRAILER) == ("accepted", 1)


def _merge(repo):
    return "merge", "--no-edit", "side"


def _merge_no_ff(repo):
    repo.git("checkout", "-q", "-b", "ahead")
    repo.commit("ahead.txt", "ahead\n", "ahead")
    repo.git("checkout", "-q", "main")
    return "merge", "--no-ff", "--no-edit", "ahead"


def _merge_own_words(repo):
    return "merge", "-m", "bring the side work in", "side"


def _merge_two(repo):
    repo.git("branch", "third", "side~1")
    repo.git("checkout", "-q", "third")
    repo.commit("third.txt", "third\n", "third")
    repo.git("checkout", "-q", "main")
    return "merge", "--no-edit", "side", "third"


def _merge_conflict(repo):
    repo.conflict("merge", "other")
    return "commit", "--no-edit"


def _merge_continue(repo):
    repo.conflict("merge", "other")
    return "merge", "--continue"


def _revert_conflict(repo):
    repo.commit("a.txt", "again\n", "change a again")
    repo.conflict("revert", "HEAD~1")
    return "commit", "--no-edit"


def _revert_continue(repo):
    _revert_conflict(repo)
    return "revert", "--continue"


def _revert_no_commit(repo):
    repo.git("revert", "--no-commit", "HEAD")
    return "commit", "-m", "take the change back"


EXEMPT = [_merge, _merge_no_ff, _merge_own_words, _merge_two, _merge_conflict, _merge_continue,
          _revert_conflict, _revert_continue, _revert_no_commit]


@pytest.mark.parametrize("where", ["main worktree", "linked worktree"])
@pytest.mark.parametrize("make", EXEMPT, ids=lambda make: make.__name__.strip("_"))
def test_what_git_calls_a_merge_or_a_revert_is_exempt(repo, tmp_path, make, where):
    first = repo.path
    if where == "linked worktree":
        repo.git("checkout", "-q", "--detach")
        repo.git("worktree", "add", "-q", str(tmp_path / "linked"), "main")
        repo.path = str(tmp_path / "linked")
    command = make(repo)
    if where == "linked worktree" and make not in (_merge, _merge_no_ff, _merge_own_words, _merge_two):
        # The merge or the revert is that of the linked worktree alone.
        linked, repo.path = repo.path, first
        assert repo.judged("commit", "--allow-empty", "-m", "Merge x") == ("rejected", 1)
        repo.path = linked
    assert repo.judged(*command) == ("accepted", 1)
    assert "Authored-directly" not in repo.git("log", "-1", "--format=%B").stdout
    assert repo.judged("commit", "--allow-empty", "-m", "Merge x") == ("rejected", 1), (
        "the commit after it is an ordinary one")


def _reftable(repo):
    if repo.git("refs", "migrate", "--ref-format=reftable", check=False).returncode != 0:
        pytest.skip("UNMEASURED: this git has no reftable")


def test_a_revert_is_known_where_refs_are_not_files(repo):
    _reftable(repo)
    command = _revert_no_commit(repo)
    assert not os.path.exists(os.path.join(repo.path, ".git", "REVERT_HEAD"))
    assert repo.judged(*command) == ("accepted", 1)
    assert repo.judged(*_merge(repo)) == ("accepted", 1)
    assert repo.judged("commit", "--allow-empty", "-m", "Revert x") == ("rejected", 1)


@pytest.mark.parametrize("kind", ["heads", "tags"])
@pytest.mark.parametrize("store", ["files", "reftable"])
def test_a_ref_called_like_the_mark_is_none_and_hides_none(repo, store, kind):
    """Alone it exempts nothing. Beside a real mark the short name is ambiguous, and asked for it
    git named neither, so a real revert was refused."""
    if store == "reftable":
        _reftable(repo)
    for name in ("MERGE_HEAD", "REVERT_HEAD"):
        repo.git("update-ref", "refs/%s/%s" % (kind, name), "HEAD")
    assert repo.judged("commit", "--allow-empty", "-m", "Merge x") == ("rejected", 1)
    assert repo.judged(*_revert_no_commit(repo)) == ("accepted", 1)
    assert repo.judged(*_merge(repo)) == ("accepted", 1)
    assert repo.judged("commit", "--allow-empty", "-m", "Revert x") == ("rejected", 1)


def test_git_does_not_ask_the_hook_about_a_revert_without_conflict(repo):
    """Named in the hook's header, and the reason an untagged revert can stand in the log."""
    assert repo.judged("revert", "--no-edit", "HEAD") == ("accepted", 0)


def _amend_merge(repo):
    repo.git("merge", "-q", "--no-verify", "--no-edit", "side")
    return "commit", "--amend"


def _amend_revert(repo):
    repo.git("revert", "--no-edit", "HEAD")
    return "commit", "--amend"


def _squash_merge(repo):
    repo.git("merge", "-q", "--squash", "side")
    return ("commit",)


def _pick_conflict(repo):
    repo.conflict("cherry-pick", "other")
    return ("commit",)


def _pick_a_revert(repo):
    repo.git("checkout", "-q", "other")
    repo.git("revert", "--no-edit", "HEAD")
    repo.git("checkout", "-q", "main")
    repo.conflict("cherry-pick", "other")
    return ("commit",)


@pytest.mark.parametrize("make", [_amend_merge, _amend_revert, _squash_merge, _pick_conflict, _pick_a_revert],
                         ids=lambda make: make.__name__.strip("_"))
def test_the_actions_the_header_names_need_a_trailer(repo, make):
    command = make(repo)
    assert repo.judged(*command, "--no-edit") == ("rejected", 1)
    subject = repo.git("log", "-1", "--format=%s").stdout.strip()
    assert repo.judged(*command, "-m", subject, "-m", TRAILER) == ("accepted", 1)


@pytest.mark.parametrize("sequence", ["s/^pick/reword/", "s/^merge -C/merge -c/"])
def test_rewording_in_a_rebase_needs_a_trailer(repo, monkeypatch, sequence):
    repo.git("checkout", "-q", "-b", "topic", "HEAD~1")
    repo.commit("t.txt", "t\n", "topic")
    if "merge" in sequence:
        repo.git("merge", "-q", "--no-verify", "--no-edit", "side")
    else:
        repo.git("revert", "--no-edit", "HEAD")
    monkeypatch.setenv("GIT_SEQUENCE_EDITOR", "sed -i '%s'" % sequence)
    done = repo.git("rebase", "-i", "--rebase-merges", "main", check=False)
    assert done.returncode != 0 and "COMMIT REJECTED" in done.stderr, (done.stdout, done.stderr)
    repo.git("rebase", "--abort")
    monkeypatch.setenv("GIT_SEQUENCE_EDITOR", "true")
    called = len(repo.calls())
    repo.git("rebase", "-i", "--rebase-merges", "main")
    assert len(repo.calls()) == called, "a rebase that rewords nothing does not call the hook"


@pytest.mark.parametrize("option", ["--fixup", "--squash"])
def test_a_commit_made_to_disappear_is_exempt(repo, option):
    assert repo.judged("commit", "--allow-empty", "--no-edit", option, "HEAD") == ("accepted", 1)
    assert repo.git("log", "-1", "--format=%s").stdout.startswith(option[2:] + "! ")
