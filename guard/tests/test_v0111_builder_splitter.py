"""Statement/pipeline boundary regressions with literal shell strings, never executed."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h


@pytest.mark.parametrize("command,expected", [
    pytest.param("echo hi|&(true; echo x)", ["echo hi|&(true; echo x)"], id="red-group-word-start"),
    pytest.param("echo hi|&#comment", ["echo hi|&"], id="red-comment-word-start"),
    pytest.param("cmd1 >|& cmd2", ["cmd1 >|", "cmd2"], id="control-redirect"),
    pytest.param("cmd1 |&& cmd2", ["cmd1 |", "cmd2"], id="control-following-amp"),
    pytest.param("echo '|&' & tee f", ["echo '|&'", "tee f"], id="control-quoted"),
    pytest.param(r"echo \|& tee f", [r"echo \|", "tee f"], id="control-escaped"),
    pytest.param("(a |& b); c", ["(a |& b)", "c"], id="control-grouped"),
    pytest.param("a 2>&1", ["a 2>&1"], id="control-fd"),
    pytest.param("a &>f", ["a &>f"], id="control-output"),
    pytest.param("a <&0", ["a <&0"], id="control-input"),
    pytest.param("a >|f", ["a >|f"], id="control-clobber"),
    pytest.param("a && b", ["a", "b"], id="control-and"),
    pytest.param("a || b", ["a", "b"], id="control-or"),
])
def test_statement_boundaries(command, expected):
    assert h.split_shell(command, statements=True) == expected


def test_control_pipeline_mode():
    assert h.split_shell("echo hi|&tee report.md", statements=False) == ["echo hi", "tee report.md"]
