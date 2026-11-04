"""Builder GREEN coverage for the YAML dependency contract (D4)."""
import builtins
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import test_skill_frontmatter as fm

CI_REASON = "PyYAML is required in CI; install tui/requirements.txt"
LOCAL_REASON = ("PyYAML is not installed; YAML frontmatter checks skipped locally; "
                "install tui/requirements.txt")
ROOT = Path(fm.ROOT)


def block_yaml(monkeypatch, error):
    original = builtins.__import__
    def importing(name, *args, **kwargs):
        if name == "yaml":
            raise error
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", importing)


def test_require_yaml_absent_local(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    block_yaml(monkeypatch, ModuleNotFoundError("synthetic absence", name="yaml"))
    with pytest.raises(pytest.skip.Exception, match=re.escape(LOCAL_REASON)):
        fm._require_yaml()


@pytest.mark.parametrize("ci", ["true", "", "0", "false"])
def test_require_yaml_absent_ci(monkeypatch, ci):
    monkeypatch.setenv("CI", ci)
    block_yaml(monkeypatch, ModuleNotFoundError("synthetic absence", name="yaml"))
    with pytest.raises(pytest.fail.Exception, match=re.escape(CI_REASON)):
        fm._require_yaml()


@pytest.mark.parametrize("ci", [None, "true"])
def test_require_yaml_present(monkeypatch, ci):
    if ci is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", ci)
    sentinel = object()
    monkeypatch.setitem(sys.modules, "yaml", sentinel)
    assert fm._require_yaml() is sentinel


@pytest.mark.parametrize("ci", [None, "true"])
@pytest.mark.parametrize("error", [ImportError("synthetic broken install"),
    ModuleNotFoundError("synthetic transitive absence", name="yaml_dependency")])
def test_require_yaml_broken_import(monkeypatch, ci, error):
    if ci is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", ci)
    block_yaml(monkeypatch, error)
    with pytest.raises(type(error)) as caught:
        fm._require_yaml()
    assert caught.value is error


def yaml_declarations(text):
    declarations = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        token = re.match(r"[A-Za-z0-9][A-Za-z0-9_.-]*", line)
        if token and re.sub(r"[-_.]+", "-", token[0]).lower() == "pyyaml":
            declarations.append(line)
    return declarations


def test_ci_manifest_declares_pyyaml():
    assert yaml_declarations("PyYAML>=6.0\n") == ["PyYAML>=6.0"]
    assert yaml_declarations("pytest>=8.4\n") == []
    assert yaml_declarations("# PyYAML>=6.0\n") == []
    assert yaml_declarations("pyyaml>=6.0\nPyYAML>=6.0\n") == ["pyyaml>=6.0", "PyYAML>=6.0"]
    assert yaml_declarations((ROOT / "tui/requirements.txt").read_text()) == ["PyYAML>=6.0"]


def test_actual_parse_rejects_1100(tmp_path):
    import yaml
    assert callable(yaml.safe_load)
    path = tmp_path / "SKILL.md"
    path.write_bytes(("---\nname: mutant\ndescription: " + "x"*1100 + "\n---\n").encode())
    with pytest.raises(AssertionError, match=r"description length 1100 outside 1\.\.1024"):
        fm.test_frontmatter_parses(str(path))


def child(tmp_path, ci):
    # Import pytest first; block exactly yaml imports, not pytest or transitive dependencies.
    script = '''import builtins, pytest, sys
original = builtins.__import__
def importing(name, *args, **kwargs):
    if name == "yaml":
        raise ModuleNotFoundError("synthetic absence", name="yaml")
    return original(name, *args, **kwargs)
builtins.__import__ = importing
raise SystemExit(pytest.main(sys.argv[1:]))
'''
    env = dict(os.environ, PYTEST_ADDOPTS="", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               PYTHONDONTWRITEBYTECODE="1")
    env.pop("CI", None)
    if ci is not None:
        env["CI"] = ci
    command = [sys.executable, "-B", "-c", script, "-p", "no:cacheprovider", "-q", "-rfEs",
               str(ROOT / "guard/tests/test_skill_frontmatter.py"),
               "--basetemp=" + str(tmp_path / "child-basetemp")]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    (tmp_path / "child.stdout").write_text(result.stdout)
    (tmp_path / "child.stderr").write_text(result.stderr)
    (tmp_path / "child.rc").write_text(str(result.returncode))
    return result


def test_absent_yaml_ci_integration(tmp_path):
    result = child(tmp_path, "true")
    assert result.returncode == 1, result.stdout + result.stderr
    assert CI_REASON in result.stdout
    assert re.search(r"\b37 failed, 2 passed\b", result.stdout), result.stdout
    assert " skipped" not in result.stdout


def test_absent_yaml_local_integration(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    result = child(tmp_path, None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"\b2 passed, 37 skipped\b", result.stdout), result.stdout
    assert LOCAL_REASON in result.stdout


def test_frontmatter_docstring_contract():
    paragraph = ('The parse tests above skip without PyYAML only when CI is absent; if CI is present, '
        'missing PyYAML fails the tests. This text-level check needs no parser: the break was an '
        'UNQUOTED description containing ": ", so require every description to be quoted whenever it contains one.')
    assert " ".join(fm.test_description_is_quoted_without_yaml.__doc__.split()).count(paragraph) == 1
