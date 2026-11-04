"""v0.1.10 orchestrator gate for D4: PyYAML is a declared CI dependency, and its absence fails CI.

Written by the orchestrator from plan v2 section 5 and section 7.6, independently of the
implementation. Expected f7451f9 result: the manifest test fails (no PyYAML line), and the
blocked-import child exits 0 with YAML-dependent tests skipped, so both CI-mode tests fail.
The 1100-byte description fixture is the detection control and passes on f7451f9.
"""
import os
import re
import subprocess
import sys
from pathlib import Path
import pytest

REPO = Path(__file__).resolve().parents[2]
FRONTMATTER = REPO / "guard" / "tests" / "test_skill_frontmatter.py"
MANIFEST = REPO / "tui" / "requirements.txt"


def declarations(text):
    lines = [l.strip() for l in text.splitlines()]
    return [l for l in lines if l and not l.startswith("#")]


def test_manifest_parser_controls():
    assert declarations("PyYAML>=6.0\n").count("PyYAML>=6.0") == 1
    assert declarations("pytest>=8.4\n").count("PyYAML>=6.0") == 0
    assert declarations("# PyYAML>=6.0\n").count("PyYAML>=6.0") == 0


def test_manifest_requires_yaml():
    assert declarations(MANIFEST.read_text(encoding="utf-8")).count("PyYAML>=6.0") == 1


def test_detection_control_1100_byte_description(tmp_path):
    """The real parser path rejects an overlong description (control, passes on f7451f9)."""
    import yaml  # the enclosing gate run needs real PyYAML; absence is a setup failure here
    sys.path.insert(0, str(FRONTMATTER.parent))
    import test_skill_frontmatter as fm
    p = tmp_path / "SKILL.md"
    p.write_bytes(("---\nname: mutant\ndescription: " + "x" * 1100 + "\n---\n").encode())
    data = yaml.safe_load(fm._frontmatter(str(p)))
    with pytest.raises(AssertionError, match=r"description length 1100 outside 1\.\.1024 \(maximum 1024\)"):
        fm._assert_description_length(data.get("description"), str(p))


def blocked_child(tmp_path, ci):
    block = tmp_path / "yaml_blocker"
    (block / "yaml").mkdir(parents=True)
    (block / "yaml" / "__init__.py").write_text(
        "raise ModuleNotFoundError('synthetic absence', name='yaml')\n")
    env = {k: v for k, v in os.environ.items() if k not in ("CI", "PYTEST_ADDOPTS")}
    env["PYTHONPATH"] = str(block) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    if ci is not None:
        env["CI"] = ci
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
         "--basetemp", str(tmp_path / "child-basetemp"), str(FRONTMATTER)],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=240)
    summary = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    assert "error" not in summary.lower() or "failed" in summary.lower(), (
        "collection error voids the observation: " + summary)
    return r.returncode, summary, r.stdout


@pytest.mark.parametrize("ci", ["true", ""])
def test_yaml_absent_under_ci_fails(tmp_path, ci):
    rc, summary, out = blocked_child(tmp_path, ci)
    assert rc != 0, f"CI={ci!r}: YAML absence passed CI as skips: {summary}"
    assert re.search(r"\b\d+ failed\b", summary), summary
    assert re.search(r"\b2 passed\b", summary), "the two parser-independent tests must still run"
