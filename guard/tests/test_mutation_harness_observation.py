"""The two looks at the working tree see every untracked file, whatever the user's git settings say.

`git status --porcelain` names an untracked directory and not the files in it, so a file that a run
put into such a directory was not seen. A user's settings could hide more, or all untracked files.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mutation_harness as m  # noqa: E402
import one_writer_gate  # noqa: E402

BODY = """import os, sys
if value != 1:
    print('FAIL')
    sys.exit(1)
planted = os.environ.get('PLANTED')
if planted:
    open(planted, 'a').close()
print('TINY OK')
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository with one commit, an untracked directory, and a harness with one mutation."""
    for name in one_writer_gate.REPO_LOCAL_ENV:
        monkeypatch.delenv(name, raising=False)
    settings = tmp_path / "user-settings"
    settings.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    root = tmp_path / "repo"
    (root / "guard").mkdir(parents=True)
    (root / "guard/tiny.py").write_text("value = 1\n" + BODY)
    (root / ".gitignore").write_text("ignored-by-the-repository\n")
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=a", "-c", "user.email=a@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    (root / "notes").mkdir()
    (root / "notes/old").write_text("")
    monkeypatch.setattr(m, "REPO", str(root))
    monkeypatch.setattr(m, "FILES", ["guard/tiny.py"])
    monkeypatch.setattr(m, "GUARDS", {"tiny": ("guard/tiny.py", "TINY OK")})
    monkeypatch.setattr(m, "MUTATIONS", [dict(id="T1", guard="tiny", file="guard/tiny.py",
                                             old="value = 1\n", new="value = 2\n", desc="d", claims="c")])
    monkeypatch.setattr(sys, "argv", ["mutation_harness.py"])
    return root


def settings_none(settings, tmp_path):
    return None


def settings_hide_untracked(settings, tmp_path):
    settings.write_text("[status]\n\tshowUntrackedFiles = no\n")


def settings_ignore_file(settings, tmp_path):
    (tmp_path / "user-ignore").write_text("new*\n")
    settings.write_text("[core]\n\texcludesFile = %s\n" % (tmp_path / "user-ignore"))


def settings_monitor(settings, tmp_path):
    """A file-system monitor that says that nothing changed since the last look."""
    hook = tmp_path / "monitor"
    hook.write_text("#!/bin/sh\nprintf 'token\\0'\n")
    hook.chmod(0o755)
    settings.write_text("[core]\n\tfsmonitor = %s\n\tuntrackedCache = true\n" % hook)


SETTINGS = [settings_none, settings_hide_untracked, settings_ignore_file, settings_monitor]


@pytest.mark.parametrize("where", ["notes/new", "new"])
@pytest.mark.parametrize("setting", SETTINGS, ids=lambda f: f.__name__)
def test_a_new_untracked_file_is_a_changed_tree(repo, tmp_path, monkeypatch, capsys, setting, where):
    setting(tmp_path / "user-settings", tmp_path)
    monkeypatch.setenv("PLANTED", str(repo / where))
    rc = m.main()
    out = capsys.readouterr().out
    assert rc == 3 and "WORKING TREE CHANGED" in out, out
    assert "?? %s\n" % where in out, out


def test_a_new_file_is_seen_when_an_inherited_variable_names_another_repository(
        repo, tmp_path, monkeypatch, capsys):
    other = tmp_path / "other"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("PLANTED", str(repo / "new"))
    assert m.main() == 3, capsys.readouterr().out


def own_setting(repo, name, value):
    subprocess.run(["git", "-C", str(repo), "config", name, value], check=True)


@pytest.fixture
def two_cases(repo):
    """The repository tracks `Makefile`, on a file system that tells it from `makefile`."""
    (repo / "Makefile").write_text("")
    if (repo / "makefile").exists():
        pytest.skip("this file system does not tell upper from lower case")
    subprocess.run(["git", "-C", str(repo), "add", "Makefile"], check=True)
    return repo


@pytest.mark.parametrize("scope", ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"])
def test_a_name_that_differs_only_in_case_is_seen_whatever_the_user_or_the_system_set(
        two_cases, tmp_path, monkeypatch, capsys, scope):
    (tmp_path / "case").write_text("[core]\n\tignoreCase = true\n")
    monkeypatch.setenv(scope, str(tmp_path / "case"))
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM", raising=False)
    monkeypatch.setenv("PLANTED", str(two_cases / "makefile"))
    assert m.main() == 3
    assert "?? makefile\n" in capsys.readouterr().out


def test_control_the_repository_s_own_answer_about_case_counts(two_cases):
    """git writes it there itself on a file system that does not tell the two names apart."""
    (two_cases / "makefile").write_text("")
    listed = "A  Makefile\n%s?? notes/old\n"
    for value, line in (("false", "?? makefile\n"), ("true", "")):
        own_setting(two_cases, "core.ignoreCase", value)
        p = m.sh(m.GIT_STATUS, cwd=str(two_cases))
        assert (p.returncode, p.stdout) == (0, listed % line), (value, p.stderr)


def test_control_a_file_that_only_the_repository_s_own_excludes_file_names_is_not_counted(repo, tmp_path):
    (repo / "new").write_text("")
    (tmp_path / "own-ignore").write_text("new\n")
    for name, line in ((os.devnull, "?? new\n"), (str(tmp_path / "own-ignore"), "")):
        own_setting(repo, "core.excludesFile", name)
        p = m.sh(m.GIT_STATUS, cwd=str(repo))
        assert (p.returncode, p.stdout) == (0, line + "?? notes/old\n"), (name, p.stderr)


def test_an_ignore_file_that_git_reads_without_any_setting_hides_nothing(repo, tmp_path, monkeypatch, capsys):
    (tmp_path / "xdg/git").mkdir(parents=True)
    (tmp_path / "xdg/git/ignore").write_text("new\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("PLANTED", str(repo / "new"))
    assert m.main() == 3, capsys.readouterr().out


def test_a_repository_that_git_refuses_for_its_owner_is_not_measured(repo, tmp_path, monkeypatch, capsys):
    """The user trusts every directory, but that is written in a file that these looks leave out."""
    (tmp_path / "user-settings").write_text("[safe]\n\tdirectory = *\n")
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")       # git's own switch for its tests
    untrusted = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    if subprocess.run(["git", "-C", str(repo), "status"], env=untrusted, capture_output=True).returncode == 0:
        pytest.skip("this git does not look at the owner")
    assert m.main() == 2
    out = capsys.readouterr().out
    assert "UNMEASURED: initial Git status observation unavailable (exit 128)" in out
    assert "dubious ownership" in out and "SCOREBOARD" not in out and "unchanged" not in out


def test_a_monitor_of_the_repository_s_own_hides_no_change(repo, tmp_path):
    hook = tmp_path / "monitor"
    hook.write_text("#!/bin/sh\nprintf 'token\\0'\n")
    hook.chmod(0o755)
    own_setting(repo, "core.fsmonitor", str(hook))
    subprocess.run(["git", "-C", str(repo), "status"], check=True, capture_output=True)
    (repo / ".gitignore").write_text("changed\n")
    assert " M .gitignore\n" in m.sh(m.GIT_STATUS, cwd=str(repo)).stdout


def test_a_setting_of_the_repository_s_own_does_not_leave_untracked_files_out(repo):
    own_setting(repo, "status.showUntrackedFiles", "no")
    assert "?? notes/old\n" in m.sh(m.GIT_STATUS, cwd=str(repo)).stdout


def test_a_change_in_a_submodule_that_gitmodules_says_to_ignore_is_seen(repo, tmp_path):
    who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid", "-c", "protocol.file.allow=always"]
    inner = tmp_path / "inner"
    subprocess.run(["git", "init", "-q", str(inner)], check=True)
    subprocess.run(["git", "-C", str(inner), *who, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run(["git", "-C", str(repo), *who, "submodule", "add", "-q", str(inner), "sub"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "-f", ".gitmodules", "submodule.sub.ignore", "all"], check=True)
    subprocess.run(["git", "-C", str(repo), *who, "commit", "-qam", "y"], check=True)
    (repo / "sub/new").write_text("")
    assert " M sub\n" in m.sh(m.GIT_STATUS, cwd=str(repo)).stdout


def test_a_name_that_is_not_ascii_is_quoted_whatever_the_repository_set(repo):
    own_setting(repo, "core.quotePath", "false")
    try:
        open(os.fsencode(repo) + b"/\xff", "w").close()
    except OSError:
        pytest.skip("this file system refuses a name that is not valid text")
    assert '?? "\\377"\n' in m.sh(m.GIT_STATUS, cwd=str(repo)).stdout


def test_the_list_of_variables_is_the_one_of_the_one_writer_gate():
    assert m.REPO_LOCAL_ENV == one_writer_gate.REPO_LOCAL_ENV


@pytest.mark.parametrize("setting", SETTINGS, ids=lambda f: f.__name__)
@pytest.mark.parametrize("planted", [None, "ignored-by-the-repository"])
def test_control_an_unchanged_tree_and_an_ignored_file_are_no_change(
        repo, tmp_path, monkeypatch, capsys, setting, planted):
    setting(tmp_path / "user-settings", tmp_path)
    if planted:
        monkeypatch.setenv("PLANTED", str(repo / planted))
    rc = m.main()
    assert rc == 0, capsys.readouterr().out


@pytest.mark.parametrize("setting", SETTINGS, ids=lambda f: f.__name__)
def test_a_changed_tracked_file_is_seen(repo, tmp_path, monkeypatch, capsys, setting):
    """A monitor that reports no change hid this one; under the other settings it was seen before too."""
    (repo / "guard/tiny.py").write_text("value = 1\n" + BODY.replace("open(planted, 'a').close()",
                                                                     "open(planted, 'w').write('x')"))
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=a", "-c", "user.email=a@example.invalid",
                    "commit", "-qam", "y"], check=True)
    setting(tmp_path / "user-settings", tmp_path)
    subprocess.run(["git", "-C", str(repo), "status"], check=True, capture_output=True)
    monkeypatch.setenv("PLANTED", str(repo / ".gitignore"))
    assert m.main() == 3
    assert " M .gitignore\n" in capsys.readouterr().out
