"""P4 builder tests using Stop's existing seam and independent literal expectations."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys

import pytest


@pytest.fixture
def run(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[1] / 'honesty_stop_gate.py'
    spec = importlib.util.spec_from_file_location('builder_background', path)
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    cfg = copy.deepcopy(h.DEFAULT_CONFIG)
    cfg.update(verification_commands=['pgrep', 'ps'], subjects=['deploy'], claim_patterns=['still running'])
    monkeypatch.setattr(h, 'load_config', lambda: cfg)
    original = h.scan_turn
    captured = []
    def scanner(*args, **kwargs):
        result = original(*args, **kwargs)
        captured.append((result, list(kwargs.get('contradictions_out', []))))
        return result
    monkeypatch.setattr(h, 'scan_turn', scanner)
    def call(text, registry, file=False):
        records = [dict(type='user', sessionId='S', promptId='P', message={'content':'status?'})]
        if file:
            records.append(dict(type='assistant', sessionId='S', message={'content':[
                dict(type='tool_use', name='Write', id='w', input=dict(file_path='report.md', content=text))]}))
        transcript = tmp_path / 'transcript.jsonl'
        transcript.write_text('\n'.join(json.dumps(d) for d in records))
        payload = dict(transcript_path=str(transcript), session_id='S', prompt_id='P',
                       background_tasks=registry, last_assistant_message='Hello.' if file else text)
        monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(payload)))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            reason, record = h._stop_decision()
        return reason, record, captured[-1], err.getvalue()
    return call


def task(status='running', **kw):
    return dict(id='deploy', type='shell', command='sleep 45', status=status, **kw)


def test_red_clause_cap_is_ordinary_not_a_contradiction(run):
    reason, record, (ordinary, contradictions), err = run(' '.join(['deploy: done.'] * 65), [task()], file=True)
    assert len(contradictions) == 64
    assert len(ordinary) == 1 and ordinary[0][0] == 'CANNOT CHECK'
    assert record['background_contradictions'] == 64
    assert record['findings_count'] == 65
    assert record['reason_code'] == 'SCAN_INCOMPLETE'
    assert reason.startswith('CANNOT CHECK — claim scanning was incomplete.\n\nBACKGROUND TASK CONTRADICTION')
    assert err == ''


def test_red_nonlist_is_unmeasured_not_zero(run):
    reason, record, _, err = run('Hello.', {})
    assert record.get('background_coverage') == 'invalid'
    assert record.get('background_contradictions') is None
    assert record.get('background_invalid_count') == 1
    assert reason is None
    assert err == 'honesty-stop-gate: invalid background_tasks; expected a list; no registry-only block.\n'


def test_red_terminal_registry_cannot_contradict_a_running_claim(run):
    reason, record, _, err = run('Task deploy is still running.', [task('completed')])
    assert record.get('background_contradictions') == 0
    assert record['reason_code'] == 'UNBACKED_CLAIM'
    assert record['findings_count'] == 1
    assert 'BACKGROUND TASK CONTRADICTION' not in reason
    assert err == ''


@pytest.mark.parametrize('text', ['Command `echo a; b and c` is done.', 'The task deploy command has now completed.'])
def test_red_quoted_delimiters_and_optional_nouns(run, text):
    registry = [dict(id='deploy', type='shell', command='echo a; b and c', status='running')]
    reason, record, _, _ = run(text, registry)
    assert record['reason_code'] == 'BACKGROUND_CONTRADICTION'
    assert record['background_contradictions'] == 1
    assert 'RUN THE CHECK NOW' not in reason


def test_red_duplicate_registry_pairs_are_per_clause(run):
    reason, record, _, _ = run('deploy: done. deploy: done.', [task(), task(), task('paused')])
    assert record['findings_count'] == 4
    assert record['background_contradictions'] == 4
    assert 'reports as nonterminal' in reason


def test_red_ordinary_finding_cap_does_not_suppress_contradictions(run):
    text = 'The deploy is still running. ' * 10 + 'deploy: done.'
    reason, record, (ordinary, contradictions), _ = run(text, [task()], file=True)
    assert len(ordinary) == 8
    assert len(contradictions) == 1
    assert record['findings_count'] == 9
    assert reason.index('BACKGROUND TASK CONTRADICTION') < reason.index('Ordinary claim findings:')


@pytest.mark.parametrize('text', ['If task deploy is done.', 'Task deploy is done?', '"Task deploy has finished."',
                                 '`Task deploy has finished.`', 'Task Deploy has finished.'])
def test_control_conditions_quotes_and_reference_case(run, text):
    reason, record, _, _ = run(text, [task()])
    assert reason is None
    assert record['outcome'] == 'PASS'


def test_control_registry_grants_no_ordinary_credit(run):
    reason, record, _, _ = run('The deploy is still running.', [task('completed')])
    assert record['outcome'] == 'BLOCK'
    assert 'UNVERIFIED LIVE-STATE CLAIM' in reason
