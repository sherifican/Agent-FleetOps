"""Run the acceptance block of adopt/90_verify_all.md with stand-in programs.

The block is what an adopter, or an agent, uses to say "this works here". It must end with 0 only
when every part passed. Nothing of the real package runs: the guard runner, the monitor's
interpreter and python3 are small scripts in a scratch folder, and only their answers differ.
"""
import re
import subprocess
from pathlib import Path

import pytest

DOCUMENT = Path(__file__).resolve().parents[2] / "adopt" / "90_verify_all.md"
GOOD = "steps: ok=20 violations=0 unmeasured=1 skipped=3\n"


def _steps(ok, violations, unmeasured):
    return f"steps: ok={ok} violations={violations} unmeasured={unmeasured} skipped=3\n"


def _block():
    found = re.findall(r"\*\*ADOPTER COMMAND:\*\*\n\n```bash\n(.*?)```", DOCUMENT.read_text(encoding="utf-8"), re.S)
    assert len(found) == 1, "adopt/90_verify_all.md must have exactly one adopter command"
    return found[0]


def _script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _run(root, printed=GOOD, status=2, broken=None, options=()):
    for name in ("skills/model-routing-table/SKILL.md", "adopt-scratch/system-map/00-host.md",
                 "adopt-scratch/inventory.md"):
        if name != broken:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x", encoding="utf-8")
    (root / "adopt-scratch/curation/triggers").mkdir(parents=True)
    (root / "printed").write_text(printed, encoding="utf-8")
    fails = f'case "$*" in *"{broken}"*) exit 1;; esac\n' if broken else ""
    _script(root / "tui/.venv/bin/python", fails + "exit 0\n")
    _script(root / "bin/python3", fails + "exit 0\n")
    _script(root / "guard/run_guards.sh", f"cat printed\nexit {status}\n")
    return subprocess.run(["/bin/bash", *options, "-c", _block()], cwd=root, capture_output=True, text=True,
                          timeout=60, env={"PATH": f"{root}/bin:/usr/bin:/bin"})


@pytest.mark.parametrize("options", [(), ("-e",), ("-u",), ("-o", "pipefail")], ids=lambda o: " ".join(o) or "plain")
def test_the_block_accepts_a_run_in_which_every_part_passed(tmp_path, options):
    result = _run(tmp_path, options=options)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.endswith("guard-runner-exit=2\nacceptance-exit=0\n")


@pytest.mark.parametrize("options", [(), ("-e",)], ids=["plain", "-e"])
@pytest.mark.parametrize("case", [
    pytest.param({"printed": _steps(19, 1, 1)}, id="violation-and-unmeasured"),
    pytest.param({"printed": _steps(9, 10, 1)}, id="ten-violations"),
    pytest.param({"printed": _steps(19, 0, 2)}, id="two-unmeasured"),
    pytest.param({"printed": _steps(9, 0, 11)}, id="eleven-unmeasured"),
    pytest.param({"printed": _steps(0, 0, 1)}, id="nothing-ok"),
    pytest.param({"printed": ""}, id="runner-printed-nothing"),
    pytest.param({"printed": "no such line\n"}, id="no-steps-line"),
    pytest.param({"printed": GOOD + _steps(19, 1, 1)}, id="two-different-steps-lines"),
    pytest.param({"printed": GOOD + GOOD}, id="two-equal-steps-lines"),
    pytest.param({"status": 0}, id="runner-exit-0"),
    pytest.param({"status": 1}, id="runner-exit-1"),
    pytest.param({"broken": "adopt-scratch/inventory.md"}, id="inventory-missing"),
    pytest.param({"broken": "guard/tests/"}, id="guard-tests-fail"),
    pytest.param({"broken": "guard/teeth_prover.py"}, id="teeth-prover-fails"),
    pytest.param({"broken": "-m pytest -q"}, id="monitor-tests-fail"),
])
def test_the_block_refuses_a_run_in_which_one_part_did_not_pass(tmp_path, case, options):
    result = _run(tmp_path, options=options, **case)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.endswith("acceptance-exit=1\n")
    assert case.get("printed", GOOD) in result.stdout, "the runner's own words must stay visible"


def test_the_block_writes_nothing_into_the_adopters_folders(tmp_path):
    """An earlier attempt's transcript is evidence: a second run must not empty or replace it."""
    kept = tmp_path / "adopt-scratch" / "guard-runner.txt"
    kept.parent.mkdir()
    kept.write_text("the transcript of an earlier attempt\n", encoding="utf-8")
    result = _run(tmp_path, printed="", status=126)
    assert result.returncode == 1, result.stdout + result.stderr
    assert kept.read_text(encoding="utf-8") == "the transcript of an earlier attempt\n"
    assert sorted(p.name for p in kept.parent.iterdir()) == ["curation", "guard-runner.txt", "inventory.md", "system-map"]
