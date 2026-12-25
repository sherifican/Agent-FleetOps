"""A default that a program takes from the environment is checked like the argument it stands for.

argparse compares an argument with `choices`, but not a default, so an unknown SCRUB_PROFILE ran the baseline and could
end with 0.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRUB = REPO / "guard/scrub_arm.py"


def scrub(tree, *args, **env):
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("SCRUB_")}, **env}
    p = subprocess.run([sys.executable, "-B", str(SCRUB), "--root", str(tree), *args], env=env, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "a.txt").write_text("ordinary\n")
    return tmp_path


@pytest.mark.parametrize("args", [(), ("--selftest",), ("--overlay", "x")], ids=["a scan", "the selftest", "an overlay"])
@pytest.mark.parametrize("name", ["nosuch", "Adopter", " adopter", " "])
def test_an_unknown_profile_in_the_variable_is_refused_like_one_on_the_command_line(tree, name, args):
    rc, out, err = scrub(tree, *args, SCRUB_PROFILE=name)
    assert (rc, out) == (2, ""), out + err
    typed = scrub(tree, *args, "--profile", name)
    assert typed[0] == 2
    assert err.endswith("scrub_arm.py: error: environment variable SCRUB_PROFILE: invalid choice: %r (choose from adopter, maintainer)\n" % name)
    assert err.splitlines()[:-1] == typed[2].splitlines()[:-1]                 # the usage, and nothing else


@pytest.mark.parametrize("env", [{}, {"SCRUB_PROFILE": ""}, {"SCRUB_PROFILE": "adopter"}], ids=["not set", "empty", "adopter"])
def test_a_variable_that_is_empty_is_as_if_it_were_not_set(tree, env):
    """run_guards.sh reads it that way too. The line names the profile that ran."""
    rc, out, err = scrub(tree, **env)
    assert (rc, err) == (0, "") and "profile=adopter " in out and "clean for the adopter profile's" in out


def test_an_empty_variable_does_not_drop_an_overlay_in_silence(tree):
    rc, out, _err = scrub(tree, SCRUB_PROFILE="", SCRUB_OVERLAY="x")
    assert rc == 2 and "an overlay was supplied but the profile is 'adopter'" in out


def test_control_the_argument_goes_before_the_variable(tree):
    assert scrub(tree, "--profile", "adopter", SCRUB_PROFILE="nosuch")[0] == 0
    rc, out, _err = scrub(tree, "--profile", "maintainer", SCRUB_PROFILE="adopter")
    assert rc == 2 and "the maintainer profile requires the private overlay" in out
    rc, out, _err = scrub(tree, SCRUB_PROFILE="maintainer")
    assert rc == 2 and "the maintainer profile requires the private overlay" in out


@pytest.mark.parametrize("program,variable,rc,message", [
    ("guard/org_lint.py", "ORG_LINT_ROOT", 2, "no readable README.md"),
    ("guard/comms_filing.py", "COMMS_ROOT", 2, "UNMEASURED"),
    ("actionable_rollup.py", "VIDEO_ROOT", 0, "ACTIONABLE_ROLLUP.md"),
])
def test_a_path_default_uses_the_directory_in_the_environment(tree, tmp_path_factory, program, variable, rc, message):
    home = tmp_path_factory.mktemp("home")   # another directory than the tree: a program that reads HOME must fail
    assert not (tree / message).exists()
    p = subprocess.run([sys.executable, "-B", str(REPO / program)],
                       env={variable: str(tree), "HOME": str(home), "PYTHONPATH": str(REPO)},
                       capture_output=True, text=True, timeout=60)
    assert (p.returncode, p.stderr) == (rc, "")
    assert message in p.stdout and str(tree) in p.stdout and str(home) not in p.stdout
    assert list(home.iterdir()) == []
    if rc == 0:
        assert (tree / message).read_text(encoding="utf-8").startswith("# ")


def test_no_program_gives_argparse_a_default_from_the_environment_with_choices():
    """A default that is a string goes through `type`, and never through `choices`."""
    found = []
    for path in [*REPO.glob("*.py"), *REPO.glob("_tools/*.py"), *REPO.glob("guard/*.py"), *REPO.glob("bench/*.py"), *REPO.glob("tui/fleet_tui/**/*.py")]:
        for call in re.split(r"add_argument\(", path.read_text(encoding="utf-8"))[1:]:
            call = call.split("add_argument", 1)[0].split("parse_args", 1)[0]
            if re.search(r"default=[^,]*(?:environ|getenv)", call) and "choices=" in call:
                found.append(path.relative_to(REPO).as_posix())
    assert found == []
