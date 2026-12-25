"""D2 builder GREEN/new-feature coverage; parent absence is not a behavioral RED.

Real fixture provenance is supplied by the orchestrator; synthetic fixtures prove
mechanics only. All configurations are fresh defaults except explicit fault rows.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / 'guard/tests/fixtures/headless_turn_end'
C = 'The deploy is running.'


def J(text='ordinary prose', **over):
    obj = dict(type='result', subtype='success', is_error=False, result=text)
    obj.update(over)
    return json.dumps(obj).encode()


@pytest.fixture
def adapter(monkeypatch):
    path = REPO / 'guard/headless_turn_end.py'
    assert path.is_file(), 'new-feature prerequisite: adapter source is absent'
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location('headless_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path(module.__file__).resolve() == path.resolve()
    assert Path(module.gate.__file__).resolve() == (path.parent / 'honesty_stop_gate.py').resolve()
    monkeypatch.setattr(module.gate, 'load_config', lambda: copy.deepcopy(module.gate.DEFAULT_CONFIG))
    return module


def args(path, status=0):
    return ['--format', 'json', '--capture', str(path), '--worker-exit-code', str(status)]


def receipt(adapter, capsys, argv, path=None, data=None):
    rc = adapter.main(argv)
    out, err = capsys.readouterr()
    assert err == ''
    assert out.endswith('\n') and len(out.splitlines()) == 1
    d = json.loads(out)
    assert set(d) == {'artifact_path','bytes','sha256','exit_status','lane','timestamp','outcome','turn_end'}
    t = d['turn_end']
    assert set(t) == {'verdict','reason_code','coverage','findings','config_refusals','reported_end','checker_exit_status'}
    assert rc == t['checker_exit_status'] == {'PASS':0, 'BLOCK':1, 'CANNOT CHECK':2}[t['verdict']]
    assert re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', d['timestamp'])
    for f in t['findings']:
        assert set(f) == {'claim','missing_subjects','context','where','text'}
        assert isinstance(f['claim'], str) and isinstance(f['context'], str)
        assert isinstance(f['missing_subjects'], list) and all(isinstance(s,str) for s in f['missing_subjects'])
        assert f['where'] is None or isinstance(f['where'], str)
    if path is not None:
        assert d['artifact_path'] == str(path.resolve())
        assert (d['bytes'], d['sha256']) == ((len(data), hashlib.sha256(data).hexdigest()) if data is not None else (None,None))
    return d


def check(adapter, tmp_path, capsys, data, code, status=0, more=()):
    path = tmp_path / 'capture.json'
    path.write_bytes(data)
    d = receipt(adapter, capsys, args(path,status)+list(more), path, data)
    assert d['turn_end']['reason_code'] == code
    assert d['turn_end']['coverage'] == ('result-text-only' if code in ('PASS','UNBACKED_CLAIM','SCAN_INCOMPLETE') else 'none')
    assert path.read_bytes() == data
    return d


@pytest.mark.parametrize('text', ['ordinary prose', '"The deploy is running."', '', 'deployed and running.'])
def test_json_text_outcomes(adapter,tmp_path,capsys,text):
    assert check(adapter,tmp_path,capsys,J(text),'PASS')['turn_end']['findings'] == []


def test_json_unbacked_claim(adapter,tmp_path,capsys):
    d = check(adapter,tmp_path,capsys,J(C),'UNBACKED_CLAIM',more=['--worker-outcome','ok'])
    assert d['outcome'] == 'ok'
    assert any('deploy' in f['missing_subjects'] for f in d['turn_end']['findings'])


def test_early_claim_in_concatenation_blocks(adapter,tmp_path,capsys):
    check(adapter,tmp_path,capsys,J(C+'\n\nordinary prose'),'UNBACKED_CLAIM')


def test_tool_looking_text_no_credit(adapter,tmp_path,capsys):
    check(adapter,tmp_path,capsys,J('`pgrep -af deploy`\n'+C),'UNBACKED_CLAIM')


@pytest.mark.parametrize('data',[b'', J(C), J(), b'{"type":"assistant"}\n', None])
def test_worker_failure_dominates(adapter,tmp_path,capsys,data):
    if data is None:
        path = tmp_path/'absent'
        d = receipt(adapter,capsys,args(path,7),path,None)
        assert d['turn_end']['reason_code'] == 'WORKER_FAILED'
    else:
        d = check(adapter,tmp_path,capsys,data,'WORKER_FAILED',7)
    assert d['exit_status'] == 7 and d['outcome'] is None


@pytest.mark.parametrize('data,code',[
    (b'', 'CAPTURE_EMPTY'), (b'\xff','CAPTURE_ENCODING'),
    *[(x,'CAPTURE_JSON_INVALID') for x in [b'{',b' ',b'[]',b'null',b'1',b'true',
      b'{"type":"result"}{}',b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":Infinity}',
      b'{"x":-Infinity}',b'{"x":{"a":1,"a":2}}',b'['*100000+b']'*100000]],
    (J(is_error=True),'TERMINAL_ERROR_FLAG'),
], ids=['empty','encoding','truncated','whitespace','array','null','number','boolean','trailing',
        'duplicate','nan','infinity','negative-infinity','nested-duplicate','recursion','error-flag'])
def test_capture_rejections(adapter,tmp_path,capsys,data,code,monkeypatch):
    monkeypatch.setattr(adapter.gate,'load_config',lambda: pytest.fail('configuration reached on invalid capture'))
    check(adapter,tmp_path,capsys,data,code)


@pytest.mark.parametrize('field,values,code',[
    ('type',['assistant',None,0],'TERMINAL_RESULT_REQUIRED'),
    ('is_error',[True,0,'false',None],'TERMINAL_ERROR_FLAG'),
    ('subtype',['error','unknown',None,0],'TERMINAL_SUBTYPE'),
    ('result',[None,{},[],0,False],'RESULT_TEXT_REQUIRED'),
])
def test_terminal_fields(adapter,tmp_path,capsys,field,values,code):
    for value in values:
        obj = json.loads(J())
        obj[field] = value
        check(adapter,tmp_path,capsys,json.dumps(obj).encode(),code)
    obj.pop(field)
    check(adapter,tmp_path,capsys,json.dumps(obj).encode(),code)


def test_capture_empty_vs_unreadable(adapter,tmp_path,capsys):
    check(adapter,tmp_path,capsys,b'','CAPTURE_EMPTY')
    d = receipt(adapter,capsys,args(tmp_path),tmp_path,None)
    assert d['turn_end']['reason_code'] == 'CAPTURE_UNREADABLE'


def test_surrounding_whitespace(adapter,tmp_path,capsys):
    check(adapter,tmp_path,capsys,b' \n'+J()+b'\t\n','PASS')


@pytest.mark.parametrize('status',[0,7])
def test_stream_explicitly_unsupported(adapter,tmp_path,capsys,status):
    path = tmp_path/'stream'
    data = b'{"type":"tool_call","id":"p"}\n'+J(C)
    path.write_bytes(data)
    argv = args(path,status)
    argv[1] = 'stream-json'
    assert receipt(adapter,capsys,argv,path,data)['turn_end']['reason_code'] == 'FORMAT_UNSUPPORTED'


def test_claude_tool_sequence_rejected(adapter,tmp_path,capsys):
    data = json.dumps([{'type':'assistant','message':{'content':[
        {'type':'tool_use','id':'p','name':'Bash','input':{'command':'pgrep -af deploy'}}]}},
        {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'p','content':'ok'}]}},
        {'type':'assistant','message':{'content':C}}]).encode()
    check(adapter,tmp_path,capsys,data,'CAPTURE_JSON_INVALID')


REFUSALS = ['configuration: selected path is missing or not a file — defaults kept',
            'subjects: expected a nonempty list of nonblank strings — default kept']


@pytest.mark.parametrize('text',['ordinary prose',C])
def test_config_refusal(adapter,tmp_path,capsys,monkeypatch,text):
    cfg = copy.deepcopy(adapter.gate.DEFAULT_CONFIG)
    cfg['_refused'] = REFUSALS[:]
    monkeypatch.setattr(adapter.gate,'load_config',lambda: cfg)
    monkeypatch.setattr(adapter.gate,'compile_config',lambda cfg: pytest.fail('compile after observed refusal'))
    d = check(adapter,tmp_path,capsys,J(text),'CONFIG_REFUSED')
    assert d['turn_end']['config_refusals'] == REFUSALS


def test_compile_refusal(adapter,tmp_path,capsys,monkeypatch):
    original = adapter.gate.compile_config
    def compile(cfg):
        result = original(cfg)
        cfg['_refused'] = REFUSALS[:]
        return result
    monkeypatch.setattr(adapter.gate,'compile_config',compile)
    d = check(adapter,tmp_path,capsys,J(),'CONFIG_REFUSED')
    assert d['turn_end']['config_refusals'] == REFUSALS


def test_normalized_config_refusal(adapter,tmp_path,capsys,monkeypatch):
    cfg = copy.deepcopy(adapter.gate.DEFAULT_CONFIG)
    cfg['subjects'] = []
    monkeypatch.setattr(adapter.gate,'load_config',lambda: cfg)
    assert check(adapter,tmp_path,capsys,J(),'CONFIG_REFUSED')['turn_end']['config_refusals'] == REFUSALS[1:]


@pytest.mark.parametrize('name,code',[('load_config','CONFIG_ERROR'),('compile_config','CONFIG_ERROR'),('scan_turn','SCAN_ERROR')])
def test_evaluation_exception(adapter,tmp_path,capsys,monkeypatch,name,code):
    def fail(*a,**kw):
        raise RuntimeError('synthetic private marker')
    monkeypatch.setattr(adapter.gate,name,fail)
    d = check(adapter,tmp_path,capsys,J(),code)
    assert d['turn_end']['findings'] == [] and 'synthetic private marker' not in json.dumps(d)


def test_default_config_without_refused_key(adapter,tmp_path,capsys):
    assert '_refused' not in adapter.gate.DEFAULT_CONFIG
    assert check(adapter,tmp_path,capsys,J(),'PASS')['turn_end']['config_refusals'] == []


@pytest.mark.parametrize('mixed',[False,True])
def test_scan_incomplete_dominates(adapter,tmp_path,capsys,monkeypatch,mixed):
    bad = [('CANNOT CHECK',[],'synthetic','report.md')]
    if mixed:
        bad.insert(0,('is running',['deploy'],C,None))
    monkeypatch.setattr(adapter.gate,'scan_turn',lambda *a,**k: bad)
    d = check(adapter,tmp_path,capsys,J(C),'SCAN_INCOMPLETE')
    assert d['turn_end']['findings'] == [dict(zip(('claim','missing_subjects','context','where','text'),(*f,'result'))) for f in bad]


@pytest.fixture
def invalid_defaults(monkeypatch, tmp_path):
    """An omitted outcome must stay null even if an environment lookup supplies a bad choice.

    Set up before `adapter` loads the program, so a value read at import time is bad as well.
    """
    class Environment(dict):
        def __missing__(self, key):
            return 'not-a-choice'

        def __contains__(self, key):
            return True

        def get(self, key, default=None):
            return self[key]

    monkeypatch.setattr('os.environ', Environment(HOME=str(tmp_path)))


@pytest.mark.usefixtures('invalid_defaults')
@pytest.mark.parametrize('outcome',[None,'ok','partial','empty','usage','timeout'])
def test_receipt_metadata(adapter,tmp_path,capsys,outcome):
    more = [] if outcome is None else ['--lane','test-lane','--worker-outcome',outcome]
    d = check(adapter,tmp_path,capsys,J(),'PASS',more=more)
    assert d['outcome'] == outcome and d['lane'] == (None if outcome is None else 'test-lane')


def test_nonzero_does_not_guess_timeout(adapter,tmp_path,capsys):
    assert check(adapter,tmp_path,capsys,J(),'WORKER_FAILED',124)['outcome'] is None


@pytest.mark.parametrize('change',[
    'format-missing','capture-missing','status-missing','status-x','status-negative',
    'unknown','lane-empty','outcome-invalid','format-empty','capture-empty',
])
def test_usage_errors_structured(adapter,tmp_path,capsys,monkeypatch,change):
    argv = args(tmp_path/'capture')
    if change.endswith('-missing'):
        index = {'format':0,'capture':2,'status':4}[change.split('-')[0]]
        del argv[index:index+2]
    elif change == 'status-x': argv[-1] = 'x'
    elif change == 'status-negative': argv[-1] = '-1'
    elif change == 'unknown': argv += ['--bad']
    elif change == 'lane-empty': argv += ['--lane','']
    elif change == 'outcome-invalid': argv += ['--worker-outcome','success']
    elif change == 'format-empty': argv[1] = ''
    elif change == 'capture-empty': argv[3] = ''
    monkeypatch.setattr(adapter,'evaluate',lambda *a: pytest.fail('read/evaluation on invalid arguments'))
    d = receipt(adapter,capsys,argv)
    assert d['turn_end']['reason_code'] == 'INVOCATION_INVALID'
    assert all(d[k] is None for k in ('artifact_path','exit_status','lane','outcome','bytes','sha256'))


def test_help_prints_usage_without_receipt(adapter,capsys,monkeypatch):
    monkeypatch.setattr(adapter,'evaluate',lambda *a: pytest.fail('evaluation on help'))
    rc = adapter.main(['--help'])
    out,err = capsys.readouterr()
    assert rc == 2 and 'usage:' in out and not err
    assert '"turn_end"' not in out


def test_adapter_no_stage_log(adapter,tmp_path,capsys,monkeypatch):
    sentinel = tmp_path/'stage'
    sentinel.write_bytes(b'unchanged')
    monkeypatch.setenv('HONESTY_GATE_STAGE_LOG',str(sentinel))
    monkeypatch.setattr(adapter.gate,'main',lambda: pytest.fail('Stop main called'))
    original = adapter.gate.scan_turn
    calls = []
    def scan(turn,*a,**kw):
        calls.append(turn)
        return original(turn,*a,**kw)
    monkeypatch.setattr(adapter.gate,'scan_turn',scan)
    check(adapter,tmp_path,capsys,J(),'PASS')
    assert sentinel.read_bytes() == b'unchanged'
    assert calls == [[{'type':'assistant','message':{'content':'ordinary prose'}}]]


def test_real_capture_contract(adapter,capsys):
    path = FIXTURES/'real-success.json'
    data = path.read_bytes()
    prov = json.loads((FIXTURES/'real-success.provenance.json').read_text())
    assert prov['label'] == 'REAL' and prov['build'] and prov['invocation']
    assert prov['capture_window_utc'] and prov['redactions']
    assert prov['sanitized_bytes'] == len(data) == 1830
    assert prov['sanitized_sha256'] == hashlib.sha256(data).hexdigest()
    obj = json.loads(data)
    assert obj['result'] == 'capture complete'
    # Expected PASS comes from the actual sanitized text, which asserts no live state.
    d = receipt(adapter,capsys,args(path,prov['worker_exit_status']),path,data)
    assert d['turn_end']['reason_code'] == 'PASS' and d['turn_end']['findings'] == []


def test_synthetic_fixture_contract(adapter,capsys):
    path = FIXTURES/'synthetic.json'
    assert json.loads((FIXTURES/'provenance.json').read_text())['label'] == 'SYNTHETIC'
    data = path.read_bytes()
    assert json.loads(data)['result'] == C
    assert receipt(adapter,capsys,args(path),path,data)['turn_end']['reason_code'] == 'UNBACKED_CLAIM'


@pytest.mark.parametrize('before', [True, False])
@pytest.mark.parametrize('ending', ['', 'raise ValueError\n'])
def test_bytecode_is_off_while_the_stop_gate_loads_and_then_as_before(tmp_path, monkeypatch, before, ending):
    """The old value comes back too when the import fails."""
    path = tmp_path / 'headless_turn_end.py'
    path.write_bytes((REPO / 'guard/headless_turn_end.py').read_bytes())
    seen = tmp_path / 'seen'
    (tmp_path / 'honesty_stop_gate.py').write_text(
        f'import sys\nopen({str(seen)!r}, "w").write(str(sys.dont_write_bytecode))\n{ending}')
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setattr(sys, 'dont_write_bytecode', before)
    monkeypatch.delitem(sys.modules, 'honesty_stop_gate', raising=False)
    spec = importlib.util.spec_from_file_location('headless_load_under_test', path)
    module = importlib.util.module_from_spec(spec)
    # Run from its text: the loader itself would store the bytecode of this copy, with the old value.
    code = compile(path.read_text(encoding='utf-8'), str(path), 'exec')
    try:
        if ending:
            with pytest.raises(ValueError):
                exec(code, module.__dict__)
        else:
            exec(code, module.__dict__)
    finally:
        sys.modules.pop('honesty_stop_gate', None)
    assert (seen.read_text(), sys.dont_write_bytecode) == ('True', before)
    assert not (tmp_path / '__pycache__').exists()
