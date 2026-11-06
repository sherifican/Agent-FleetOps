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
