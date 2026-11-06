"""P3 builder tests using the parent-existing decision seam, without P1 imports."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys

import pytest


def human(**meta):
    return dict(type='user', message={'content': 'status?'}, **meta)


def use(**meta):
    return dict(type='assistant', message={'content': [dict(type='tool_use', id='u', name='Bash',
                input={'command': 'pgrep -af deploy'})]}, **meta)


def result(**meta):
    return dict(type='user', message={'content': [dict(type='tool_result', tool_use_id='u', content='123 deploy')]}, **meta)


@pytest.fixture
def run(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[1] / 'honesty_stop_gate.py'
    spec = importlib.util.spec_from_file_location('builder_identity', path)
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    monkeypatch.setattr(h, 'load_config', lambda: copy.deepcopy(h.DEFAULT_CONFIG))
    def call(records, **delta):
        transcript = tmp_path / 'transcript.jsonl'
        transcript.write_text('\n'.join(json.dumps(r) for r in records))
        payload = dict(transcript_path=str(transcript), session_id='S', prompt_id='P',
                       background_tasks=[], last_assistant_message='The deploy is still running.')
        payload.update(delta)
        monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(payload)))
        with contextlib.redirect_stderr(io.StringIO()):
            return h._stop_decision()
    return call


def test_red_human_session_absence_is_not_claim_metadata(run):
    reason, rec = run([human(promptId='P')], last_assistant_message='Hello.')
    assert reason is None
    assert rec.get('identity_missing_count') == 0
    assert rec.get('session_binding') == 'bound'


@pytest.mark.parametrize('half', ['use', 'result'])
def test_red_missing_record_session_unmeasures_binding(run, half):
    u, r = use(sessionId='S'), result(sessionId='S', promptId='P')
    (u if half == 'use' else r).pop('sessionId')
    reason, rec = run([human(sessionId='S', promptId='P'), u, r])
    assert rec.get('session_binding') == 'UNMEASURED'
    assert rec.get('identity_missing_count') == 1
    assert rec['outcome'] == 'BLOCK'
    assert 'UNVERIFIED LIVE-STATE CLAIM' in reason


def test_red_late_target_human_keeps_result_position_credit(run):
    reason, rec = run([human(sessionId='S', promptId='old'), use(sessionId='S'),
                       result(sessionId='S', promptId='P'), human(sessionId='S', promptId='P')])
    assert reason is None
    assert rec['records_inspected'] == 2


def test_red_ambiguous_candidates_are_retired_for_replay(run):
    reason, rec = run([human(sessionId='S', promptId='P'), use(sessionId='S'), use(sessionId='S'),
                       result(sessionId='S', promptId='P'), result(sessionId='S', promptId='P')])
    assert rec['outcome'] == 'BLOCK'
    assert rec.get('identity_invalid_count') == 1
    assert reason is not None


def test_control_credit_cannot_back_earlier_prose(run):
    claim = dict(type='assistant', message={'content': 'The deploy is still running.'}, sessionId='S')
    reason, rec = run([human(sessionId='S', promptId='P'), claim, use(sessionId='S'),
                       result(sessionId='S', promptId='P')], last_assistant_message='Hello.')
    assert rec['outcome'] == 'BLOCK'
    assert rec['findings_count'] == 1
    assert reason is not None
