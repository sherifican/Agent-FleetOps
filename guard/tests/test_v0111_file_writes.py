"""v0.1.11 P1 acceptance gate: `|&` file writes, statement splitting and the OR status note (plan v3.2 §6,
table "`|&`, status cause, delivery, schema and inventory", the shell, splitter, lexical and OR rows; R9, R16).

Orchestrator-owned; the builder reads it and never edits it. Fixture command strings are inputs to the hook's
extraction and scan paths; the support module's stub PATH records execution of names routed through it, but does not
observe absolute-path or shell-builtin execution. Shell end-to-end rows use `[H(),U(command),R()]`, final `See the
file.` unless the row says C, config C0, BND bindings, no stderr. `test_*_verdict` checks only what ed85730's
schema-1 record and stdout carry; `test_*_record` checks the 26-key schema-2 record and exact stderr. Helper rows
have no Stop invocation: rc, outcome, coverage, bindings and stderr are not applicable to them (§6 fixture
language).
"""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import (C, H, U, R, A, Gate, assert_verdict, assert_record, scanned, rows,  # noqa: E402
                              OR_NOTE, LATER_NOTE, BACKGROUND_NOTE)

SEE = "See the file."
FILE_WARNING = "A claim written to a file outlives this turn: the reader never sees the"


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


# ---- shell end-to-end rows -------------------------------------------------------------------------
# (class, name, (command, final, kind, contains, absent, records, findings))
SHELL = [
    ("red", "pipeamp_echo", ("echo 'The deploy is still running.' |& tee report.md", SEE, "UCB",
                             ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("red", "pipeamp_printf", ("printf '%s' 'The deploy is still running.'|&tee report.md", SEE, "UCB",
                               ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("red", "pipeamp_heredoc", ("cat <<EOF |& tee report.md\nThe deploy is still running.\nEOF", SEE, "UCB",
                                ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("red", "pipeamp_herestring", ("cat <<< 'The deploy is still running.' |& tee report.md", SEE, "UCB",
                                   ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("control", "pipe_echo", ("echo 'The deploy is still running.' | tee report.md", SEE, "UCB",
                              ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("control", "pipe_printf", ("printf '%s' 'The deploy is still running.'|tee report.md", SEE, "UCB",
                                ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("control", "pipe_heredoc", ("cat <<EOF | tee report.md\nThe deploy is still running.\nEOF", SEE, "UCB",
                                 ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("control", "pipe_herestring", ("cat <<< 'The deploy is still running.' | tee report.md", SEE, "UCB",
                                    ("written to report.md (via ", FILE_WARNING), (), 2, 1)),
    ("control", "pipe_echo_hello", ("echo hello", SEE, "P", (), (), 2, 0)),
    ("control", "pipe_separate_background_echo", ("echo 'The deploy is still running.' & tee report.md", SEE, "P",
                                                  (), (), 2, 0)),
    # R16: every eligible probe in a non-asynchronous chain containing `||` gets the OR note, never LATER
    ("red", "or_note_before_probe", ("true || cd work && pgrep -af deploy", C, "UCB", (OR_NOTE,), (LATER_NOTE,),
                                     2, 1)),
    ("red", "or_note_after_probe", ("pgrep -af deploy || true", C, "UCB", (OR_NOTE,), (LATER_NOTE,), 2, 1)),
    ("red", "or_note_pipeline", ("pgrep -af deploy | tail || true", C, "UCB", (OR_NOTE,), (LATER_NOTE,), 2, 1)),
    ("control", "or_note_control_or", ("true || pgrep -af deploy", C, "UCB", (OR_NOTE,), (LATER_NOTE,), 2, 1)),
    ("control", "or_note_control_later", ("pgrep -af deploy | tail", C, "UCB", (LATER_NOTE,), (OR_NOTE,), 2, 1)),
    ("control", "or_note_control_background", ("pgrep -af deploy &", C, "UCB", (BACKGROUND_NOTE,), (), 2, 1)),
    ("control", "or_note_control_grouped", ("true || (cd work && pgrep -af deploy)", C, "UCB", (), (), 2, 1)),
]


def _probe_notes(reason):
    return [line for line in reason.splitlines() if line.startswith("  • Probe of ")]


@pytest.mark.parametrize("case", rows(SHELL))
def test_shell_verdict(gate, case):
    cmd, final, kind, contains, absent, _, _ = case
    run = gate.run([H(), U(cmd=cmd), R()], final=final)
    assert_verdict(run, kind, contains=contains)
    if kind != "P":
        lines = run.reason.splitlines()
        for note in absent:
            assert note not in lines, run.reason
        notes = _probe_notes(run.reason)
        want = [n for n in contains if n.startswith("  • Probe of ")]
        assert notes == want, (notes, want)       # exactly the expected note, or none for the grouped probe


@pytest.mark.parametrize("case", rows(SHELL))
def test_shell_record(gate, case):
    cmd, final, kind, _, _, records, findings = case
    run = gate.run([H(), U(cmd=cmd), R()], final=final)
    assert_record(run, scanned(kind, records_inspected=records, findings_count=findings), stderr="")


# ---- splitter helper rows (§6 splitter_word_start / splitter_nonoperators; §9 M2 lists) -------------------
SPLIT = [
    ("red", "word_start_group", ("echo hi|&(true; echo x)", ["echo hi|&(true; echo x)"])),
    ("red", "word_start_comment", ("echo hi|&#comment", ["echo hi|&"])),
    ("red", "plain_tee", ("echo hi|&tee report.md", ["echo hi|&tee report.md"])),
    ("control", "clobber_then_background", ("cmd1 >|& cmd2", ["cmd1 >|", "cmd2"])),
    ("control", "pipe_then_and", ("cmd1 |&& cmd2", ["cmd1 |", "cmd2"])),     # R9 pin: |&& is | then an && split
    ("control", "quoted", ("echo '|&' & tee f", ["echo '|&'", "tee f"])),
    ("control", "escaped", ("echo \\|& tee f", ["echo \\|", "tee f"])),
    ("control", "and", ("a && b", ["a", "b"])),
    ("control", "or", ("a || b", ["a", "b"])),
    ("control", "dup_stderr", ("a 2>&1", ["a 2>&1"])),
    ("control", "redirect_both", ("a &>f", ["a &>f"])),
    ("control", "dup_stdin", ("a <&0", ["a <&0"])),
    ("control", "clobber", ("a >|f", ["a >|f"])),
    ("control", "group_then_list", ("(a |& b); c", ["(a |& b)", "c"])),
]


@pytest.mark.parametrize("case", rows(SPLIT))
def test_split_shell_statements(gate, case):
    cmd, want = case
    assert gate.module().split_shell(cmd) == want


def test_control_pipeline_mode_splits_at_pipe_ampersand(gate):
    # Pipeline mode (:677-690) is unchanged by R9.
    assert gate.module().split_shell("echo hi |& tee f", statements=False) == ["echo hi", "tee f"]


# ---- lexical helper (§6 pipeamp_lexical, [A4]; test_v0110_status_red.py:61-64 seam) ----------------------------
def _legacy(h, command):
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    _, _, mr, sr, _ = h.compile_config(cfg)
    return h.measurement_subjects({"command": command}, mr, sr)


def test_red_pipeamp_lexical_subjects(gate):
    assert _legacy(gate.module(), "ps aux |& grep deploy") == {"deploy"}


def test_control_pipeamp_runtime_view_still_credits(gate):
    h = gate.module()
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    turn = [U(cmd="ps aux |& grep deploy"), R(body="ok"), A(C)]
    assert h.scan_turn(turn, *h.compile_config(cfg), cfg=cfg) == []
