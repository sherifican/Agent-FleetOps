"""Source-only checks for TUI build and install metadata."""

from fnmatch import fnmatchcase
from pathlib import Path
import tomllib


PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _metadata():
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def test_setuptools_build_discovers_only_tui_packages():
    metadata = _metadata()
    assert metadata["build-system"] == {
        "requires": ["setuptools>=64"],
        "build-backend": "setuptools.build_meta",
    }
    finder = metadata["tool"]["setuptools"]["packages"]["find"]
    assert finder["where"] == ["."]
    assert finder["include"] == ["fleet_tui*"]
    assert finder["exclude"] == ["specs*", "tests*"]
    assert finder["namespaces"] is False
    for package in ("fleet_tui", "fleet_tui.sources", "fleet_tui.widgets", "fleet_tui.fleet_cli"):
        assert any(fnmatchcase(package, pattern) for pattern in finder["include"])
        assert not any(fnmatchcase(package, pattern) for pattern in finder["exclude"])
    for package in ("specs", "tests"):
        assert not any(fnmatchcase(package, pattern) for pattern in finder["include"])
        assert any(fnmatchcase(package, pattern) for pattern in finder["exclude"])


def test_project_install_metadata_remains_stable():
    project = _metadata()["project"]
    assert project["name"] == "fleet_tui"
    assert project["version"] == "4.0"
    assert project["requires-python"] == ">=3.11"
    assert project["dependencies"] == [
        "rich", "textual>=8.2.8", "pyte>=0.8", "textual-serve>=1.1",
    ]
    assert project["optional-dependencies"]["dev"] == [
        "pytest>=8.4", "pytest-asyncio>=1", "PyYAML>=6.0",
    ]
    assert "scripts" not in project


def test_the_dev_extra_brings_what_the_requirements_file_brings():
    """Two documented installs, one environment: the guard tests need PyYAML from either."""
    project = _metadata()["project"]
    lines = PYPROJECT.with_name("requirements.txt").read_text(encoding="utf-8").splitlines()
    declared = project["dependencies"] + project["optional-dependencies"]["dev"]
    assert sorted(declared) == sorted(line for line in lines if line.strip())
