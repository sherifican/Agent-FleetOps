"""The honesty test files that share helpers can each be collected on their own.

test_honesty_stage_log.py imported the guard before anything had put guard/ on the import path, so it could be
run only after a file that does. A run of that file alone ended in a collection error.
"""
import importlib.metadata
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def collect_alone(path, cwd, *import_dirs):
    """Collect one file in a new process that inherits no import path, plugin or working directory.

    PYTHONPATH then holds only the directory pytest itself was imported from: the suite moves HOME, so an
    interpreter whose pytest is in the user site would not find it. Installed plugins are not loaded: one of
    them could add the missing path. `import_dirs` are further directories a test puts there on purpose.
    """
    cwd.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PYTEST"))}
    env["PYTHONPATH"] = os.pathsep.join(map(str, [Path(pytest.__file__).resolve().parents[1], *import_dirs]))
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                           str(path)], capture_output=True, text=True, timeout=120, cwd=cwd, env=env)


@pytest.mark.parametrize("name", ["test_honesty_stage_log.py", "test_honesty_hook_protocol.py"],
                         ids=["stage-log", "control-hook-protocol"])
def test_the_file_is_collected_when_it_is_run_alone(name, tmp_path):
    run = collect_alone(HERE / name, tmp_path / "alone")
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    assert f"{name}::test_" in run.stdout


@pytest.mark.parametrize("adds_the_path", [False, True], ids=["without", "control-with"])
def test_the_collection_does_not_borrow_the_import_path_of_this_process(adds_the_path, tmp_path, monkeypatch):
    """With guard/ on PYTHONPATH, or as the working directory, a file without the path line was collected too."""
    monkeypatch.setenv("PYTHONPATH", str(HERE.parent) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    monkeypatch.chdir(HERE.parent)
    probe = tmp_path / "probe" / "test_probe.py"
    probe.parent.mkdir()
    line = f"import sys; sys.path.insert(0, {str(HERE.parent)!r})\n" if adds_the_path else ""
    probe.write_text(line + "import honesty_stop_gate\n\n\ndef test_nothing():\n    pass\n", encoding="utf-8")
    run = collect_alone(probe, tmp_path / "alone")
    assert (run.returncode == 0) is adds_the_path, run.stdout[-2000:] + run.stderr[-2000:]
    if not adds_the_path:
        assert "No module named 'honesty_stop_gate'" in run.stdout


def test_an_installed_plugin_cannot_supply_the_import_path(tmp_path, monkeypatch):
    """The plugin adds guard/ to the import path, so a file without the path line would be collected."""
    monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", raising=False)
    site = tmp_path / "site"
    info = site / "adds_guard-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: adds-guard\nVersion: 1.0\n", encoding="utf-8")
    (info / "entry_points.txt").write_text("[pytest11]\nadds_guard = adds_guard\n", encoding="utf-8")
    (site / "adds_guard.py").write_text(f"import sys\nsys.path.insert(0, {str(HERE.parent)!r})\n", encoding="utf-8")
    [installed] = importlib.metadata.distributions(path=[str(site)])
    assert [(e.group, e.name) for e in installed.entry_points] == [("pytest11", "adds_guard")], "it is a plugin"
    probe = tmp_path / "test_probe.py"
    probe.write_text("import honesty_stop_gate\n\n\ndef test_nothing():\n    pass\n", encoding="utf-8")
    run = collect_alone(probe, tmp_path / "alone", site)
    assert run.returncode != 0 and "No module named 'honesty_stop_gate'" in run.stdout, run.stdout[-2000:]
