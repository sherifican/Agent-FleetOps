"""The honesty test files that share helpers can each be collected on their own.

test_honesty_stage_log.py imported the guard before anything had put guard/ on the import path, so it could be
run only after a file that does. A run of that file alone ended in a collection error.
"""
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("name", ["test_honesty_stage_log.py", "test_honesty_hook_protocol.py"],
                         ids=["stage-log", "control-hook-protocol"])
def test_the_file_is_collected_when_it_is_run_alone(name):
    run = subprocess.run([sys.executable, "-B", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                          str(HERE / name)], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    assert f"{name}::test_" in run.stdout
