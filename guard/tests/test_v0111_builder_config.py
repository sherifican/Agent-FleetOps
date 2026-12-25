"""Builder P2 tests: refusal occurrence integrity and early-stage isolation.

Use parent-existing entry points so a parent rejection is an assertion failure.
"""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys

import pytest


@pytest.fixture
def gate():
    path = Path(__file__).resolve().parents[1] / 'honesty_stop_gate.py'
    spec = importlib.util.spec_from_file_location('builder_config_gate', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_red_unreadable_config_is_structured_fatal(gate, monkeypatch, tmp_path):
    path = tmp_path / 'config.json'
    path.write_text('{}')
    monkeypatch.setenv('HONESTY_GATE_CONFIG', str(path))
    import builtins
    original = builtins.open
    def denied(p, *args, **kwargs):
        if p == str(path):
            raise PermissionError('private sentinel')
        return original(p, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', denied)
    cfg = gate.load_config()
    assert cfg.get('_refusal_details') == [dict(key='configuration', **{'class': 'DOCUMENT_UNREADABLE'}, fatal=True)]
    assert all(cfg[k] == v for k, v in gate.DEFAULT_CONFIG.items())


def test_red_refusal_occurrences_survive_normalization_once(gate, monkeypatch, tmp_path):
    path = tmp_path / 'config.json'
    path.write_text(json.dumps({'write_skip_paths': ['*', '**/*'], 'subjects': None}))
    monkeypatch.setenv('HONESTY_GATE_CONFIG', str(path))
    cfg = gate.load_config()
    expected = [dict(key='write_skip_paths', **{'class': 'ENTRY_DROPPED'}, fatal=False)] * 2
    expected += [dict(key='subjects', **{'class': 'FIELD_DEFAULT'}, fatal=False)]
    assert cfg.get('_refusal_details') == expected
    again = gate._normalize_config(cfg)
    assert again['_refusal_details'] == expected
    assert again['_refused'] == cfg['_refused']


def test_red_tp_type_retains_initial_unreached_fields(gate, monkeypatch):
    monkeypatch.setattr(sys, 'stdin', io.StringIO('{"transcript_path": [1]}'))
    with contextlib.redirect_stderr(io.StringIO()) as err:
        reason, record = gate._stop_decision()
    assert record['stage'] == 'TRANSCRIPT_UNAVAILABLE'
    assert record['reason_code'] == 'TP_TYPE'
    assert record.get('schema_version') == 2
    assert record.get('prompt_binding') == 'not-checked'
    assert record.get('config_source') == 'not-loaded'
    assert record.get('reentry_flag') == 'absent'
    assert record['records_inspected'] is None
    assert err.getvalue() == ''
    assert reason.startswith('CANNOT CHECK — Transcript path must be a string.')


def test_control_injected_defaults_have_no_refusals(gate, monkeypatch, tmp_path):
    path = tmp_path / 'transcript.jsonl'
    path.write_text('')
    monkeypatch.setattr(gate, 'load_config', lambda: copy.deepcopy(gate.DEFAULT_CONFIG))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps({'transcript_path': str(path)})))
    with contextlib.redirect_stderr(io.StringIO()):
        reason, record = gate._stop_decision()
    assert reason is None
    assert record['outcome'] == 'PASS'
    assert record['findings_count'] == 0


@pytest.mark.parametrize("key,encoded", [
    ("K" * 78, '"' + "K" * 78 + '"'),
    ("K" * 79, '"' + "K" * 76 + "..."),
    ("é" * 14, '"' + "\\u00e9" * 12 + "\\u00" + "..."),
], ids=["ascii_80", "ascii_81", "unicode_86"])
def test_unknown_key_diagnostic_encoded_bound(gate, monkeypatch, tmp_path, key, encoded):
    """Bound the encoded key without exposing the value or configuration path."""
    from v0111_p1_support import H, CFG1

    path = tmp_path / "config.json"
    path.write_text(json.dumps({key: "PRIVATE_VALUE"}), encoding="utf-8")
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(json.dumps(H()) + "\n", encoding="utf-8")
    monkeypatch.setenv("HONESTY_GATE_CONFIG", str(path))
    payload = dict(transcript_path=str(transcript), prompt_id="P", session_id="S",
                   stop_hook_active=False, background_tasks=[], last_assistant_message="Hello.")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    stages = []
    monkeypatch.setattr(gate, "_write_stage", lambda record: stages.append(copy.deepcopy(record)))
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
        rc = gate.main()
    assert rc == 0
    assert len(stages) == 1
    assert {k: v for k, v in stages[0].items() if k not in ("timestamp", "pid")} == dict(
        CFG1, config_refusal_classes=["UNKNOWN_KEY"])
    expected_reason = ("CANNOT CHECK — configuration contains 1 refused entries; run --check-config and correct "
                       "the configuration. No claim scan was performed.")
    assert len(out.getvalue().splitlines()) == 1
    assert json.loads(out.getvalue()) == {"decision": "block", "reason": expected_reason}
    assert len(encoded) == 80 and encoded.isascii()
    assert err.getvalue() == f"honesty-stop-gate: configuration refusal 1/1: key={encoded} class=UNKNOWN_KEY\n"
    surfaces = out.getvalue() + err.getvalue() + json.dumps(stages, ensure_ascii=False)
    assert "PRIVATE_VALUE" not in surfaces
    assert str(path) not in surfaces
