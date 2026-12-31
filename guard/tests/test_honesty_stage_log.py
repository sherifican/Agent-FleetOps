"""GREEN controls for best-effort stage writing; injected faults are synthetic."""
import contextlib
import io
import json
import os
import re
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h
from test_honesty_hook_protocol import hook, transcript, CLAIM, SILENT

I_UNMEASURED = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
B_ABSENT = "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n"
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT

FIELDS = {"schema_version","timestamp","pid","mode","stage","outcome","reason_code",
          "coverage","records_inspected","findings_count","exit_status","exception_class",
          "prompt_binding","session_binding","claim_attribution","identity_excluded_count",
          "identity_missing_count","identity_invalid_count","background_coverage",
          "background_invalid_count","background_contradictions","config_source",
          "config_refusal_count","reentry_flag","protocol_delivery","delivery_error"}
STAGES = {"INPUT_INVALID","REENTRY","TRANSCRIPT_UNAVAILABLE","TRANSCRIPT_INVALID","CONFIG","IDENTITY","SCAN"}
CODES = {"INPUT_READ_ERROR","BAD_JSON","NON_OBJECT","STOP_HOOK_ACTIVE","TP_UNSET","TP_TYPE",
         "TP_INVALID","TP_MISSING","TP_UNREADABLE","TRANSCRIPT_SHAPE","EVALUATION_ERROR",
         "SCAN_INCOMPLETE","UNBACKED_CLAIM","PASS","CONFIG_REFUSED","IDENTITY_INPUT_INVALID",
         "PROMPT_NOT_OBSERVED", "SESSION_NOT_OBSERVED","BACKGROUND_CONTRADICTION"}
ENUMS = {
    "prompt_binding": {"not-checked","bound","UNMEASURED"},
    "session_binding": {"not-checked","bound","UNMEASURED"},
    "claim_attribution": {"not-checked","conservative-envelope","legacy-last-human","final-only","none"},
    "background_coverage": {"not-checked","reported","partial","invalid","UNMEASURED"},
    "config_source": {"not-loaded","explicit","default"},
    "reentry_flag": {"not-checked","absent","true","false","invalid"},
    "protocol_delivery": {"not-required","write-flush-ok","failed"},
}


def read_stage(line):
    rec=json.loads(line)
    assert type(rec) is dict and set(rec)==FIELDS
    assert type(rec["schema_version"]) is int and rec["schema_version"]==2
    assert type(rec["pid"]) is int and rec["pid"]==os.getpid()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",rec["timestamp"])
    assert rec["mode"]=="stop" and rec["stage"] in STAGES
    assert rec["outcome"] in {"PASS","BLOCK","CANNOT CHECK","SKIP_REENTRY"}
    assert rec["reason_code"] in CODES
    assert rec["coverage"] in {"none","final-only","transcript+optional-final"}
    for key in ("records_inspected","findings_count","identity_excluded_count",
                "identity_missing_count","identity_invalid_count","background_invalid_count",
                "background_contradictions","config_refusal_count"):
        assert rec[key] is None or (type(rec[key]) is int and 0<=rec[key]<=2147483647)
    assert type(rec["exit_status"]) is int and rec["exit_status"]==0
    if rec["reason_code"]=="EVALUATION_ERROR":
        assert re.fullmatch(r"[A-Za-z0-9_]{1,80}",rec["exception_class"])
    else:
        assert rec["exception_class"] is None
    for key, values in ENUMS.items():
        assert rec[key] in values
    if rec["protocol_delivery"]=="failed":
        assert re.fullmatch(r"[A-Za-z0-9_]{1,80}",rec["delivery_error"])
    else:
        assert rec["delivery_error"] is None
    return rec


def sink(): return Path(os.environ["HONESTY_GATE_STAGE_LOG"])


def test_stage_schema_and_privacy(monkeypatch,tmp_path):
    path=transcript(tmp_path,[{"type":"assistant","message":{"content":"ordinary prose"}}])
    payload=dict(transcript_path=path,session_id="private-marker",extra="private-marker")
    assert hook(monkeypatch,json.dumps(payload))==(0,"",LEGACY_SCAN_STDERR,None)
    raw=sink().read_text()
    assert len(raw.splitlines())==1
    rec=read_stage(raw)
    assert (rec["records_inspected"],rec["findings_count"])==(1,0)
    assert "private-marker" not in raw and path not in raw and "ordinary prose" not in raw
    assert len(raw.encode())<=2048


def test_stage_path_resolved_per_invocation(monkeypatch,tmp_path):
    for name in ("a","b"):
        path=tmp_path/(name+".jsonl")
        monkeypatch.setenv("HONESTY_GATE_STAGE_LOG",str(path))
        hook(monkeypatch,"{}")
        assert read_stage(path.read_text())["reason_code"]=="TP_UNSET"


@pytest.mark.parametrize("mode", ["unset","disabled","relative","absolute"])
def test_stage_override_modes(monkeypatch,tmp_path,mode):
    monkeypatch.setattr(h,"HERE",str(tmp_path))
    path=tmp_path/("honesty_stop_gate.stage.jsonl" if mode=="unset" else "selected.jsonl")
    if mode=="unset": monkeypatch.delenv("HONESTY_GATE_STAGE_LOG",raising=False)
    else: monkeypatch.setenv("HONESTY_GATE_STAGE_LOG",{"disabled":"","relative":"relative.jsonl","absolute":str(path)}[mode])
    calls=[]
    original=os.open
    def opening(*args): calls.append(args); return original(*args)
    monkeypatch.setattr(h.os,"open",opening)
    hook(monkeypatch,"{}")
    monkeypatch.undo()                              # pytest may remove tmp_path before it takes the replacement back
    assert len(calls)==(1 if mode in ("unset","absolute") else 0)
    if calls: assert read_stage(path.read_text())["reason_code"]=="TP_UNSET"


def test_stage_appends_once(monkeypatch):
    calls=[]
    original=os.write
    def writing(*args): calls.append(args); return original(*args)
    monkeypatch.setattr(h.os,"write",writing)
    hook(monkeypatch,"{}"); hook(monkeypatch,"{}")
    assert len(calls)==2
    lines=sink().read_text().splitlines()
    assert len(lines)==2
    assert all(read_stage(line)["reason_code"]=="TP_UNSET" for line in lines)
    assert all(read_stage(line)["protocol_delivery"]=="write-flush-ok" for line in lines)


def test_stage_open_sequence(monkeypatch):
    events=[]
    def opening(path,flags,mode): events.append(("open",path,flags,mode)); return 987
    def fstat(fd): events.append(("fstat",fd)); return SimpleNamespace(st_mode=stat.S_IFREG|0o600)
    def writing(fd,data): events.append(("write",fd,data)); return len(data)
    def close(fd): events.append(("close",fd))
    with monkeypatch.context() as m:
        for name,fn in (("open",opening),("fstat",fstat),("write",writing),("close",close)):
            m.setattr(h.os,name,fn)
        result=hook(m,"{}")
    assert result[0]==0 and result[2:]==("",None)
    assert [e[0] for e in events]==["open","fstat","write","close"]
    assert events[0][2]==os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NONBLOCK|os.O_NOFOLLOW
    assert events[0][3]==0o600
    assert all(e[1]==987 for e in events[1:])
    assert read_stage(events[2][2])["reason_code"]=="TP_UNSET"
    assert read_stage(events[2][2])["protocol_delivery"]=="write-flush-ok"


@pytest.mark.parametrize("mode", [stat.S_IFIFO,stat.S_IFDIR,stat.S_IFSOCK,"ELOOP"])
def test_stage_nonregular_refused(monkeypatch,mode):
    before=hook(monkeypatch,"{}")
    writes=[]; closed=[]
    def opening(*args):
        if mode=="ELOOP": raise OSError(40,"synthetic ELOOP")
        return 987
    with monkeypatch.context() as m:
        m.setattr(h.os,"open",opening)
        m.setattr(h.os,"fstat",lambda fd:SimpleNamespace(st_mode=mode))
        m.setattr(h.os,"write",lambda *args:writes.append(args))
        m.setattr(h.os,"close",lambda fd:closed.append(fd))
        assert hook(m,"{}")==before
    assert writes==[] and closed==([] if mode=="ELOOP" else [987])


@pytest.mark.parametrize("payload_kind", ["input","pass","block"])
@pytest.mark.parametrize("fault", ["encode","open-permission","open-erofs","open-enospc","fstat","write-eio","short","close"])
def test_stage_failures_observational(monkeypatch,tmp_path,payload_kind,fault):
    path=transcript(tmp_path,[CLAIM] if payload_kind=="block" else [])
    payload="{}" if payload_kind=="input" else json.dumps({"transcript_path":path})
    baseline=hook(monkeypatch,payload)
    assert baseline[2]==("" if payload_kind=="input" else LEGACY_SCAN_STDERR)
    destination=tmp_path/"fault.jsonl"
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG",str(destination))
    calls=[]; original_write=os.write; original_close=os.close; original_open=os.open; original_fstat=os.fstat
    def failure(*args,**kwargs):
        calls.append(fault)
        raise OSError("synthetic " + fault)
    def short(fd,data):
        calls.append(fault)
        return original_write(fd,data[:-1])
    def close(fd):
        original_close(fd)
        failure()
    # The transcript is opened and looked at with the same two calls: the fault is for the log alone.
    def opening(name,*args,**kwargs):
        return original_open(name,*args,**kwargs) if name==path else failure()
    def looking(fd):
        return original_fstat(fd) if os.path.samestat(original_fstat(fd),os.stat(path)) else failure()
    with monkeypatch.context() as m:
        if fault=="encode":
            original=json.dumps
            def encode(obj,*args,**kwargs):
                if isinstance(obj,dict) and "schema_version" in obj: return "\ud800"
                return original(obj,*args,**kwargs)
            m.setattr(h.json,"dumps",encode)
        elif fault.startswith("open-"): m.setattr(h.os,"open",opening)
        elif fault=="fstat": m.setattr(h.os,"fstat",looking)
        elif fault=="write-eio": m.setattr(h.os,"write",failure)
        elif fault=="short": m.setattr(h.os,"write",short)
        elif fault=="close": m.setattr(h.os,"close",close)
        assert hook(m,payload)==baseline
    assert len(calls)==(0 if fault=="encode" else 1)
    if fault=="short":
        assert destination.read_bytes() and not destination.read_bytes().endswith(b"\n")


def test_logger_failure_does_not_change_decision(monkeypatch,tmp_path):
    payload=json.dumps({"transcript_path":transcript(tmp_path,[CLAIM])})
    baseline=hook(monkeypatch,payload)
    assert baseline[2]==LEGACY_SCAN_STDERR
    def fail(*args): raise OSError("synthetic write failure")
    monkeypatch.setattr(h.os,"write",fail)
    assert hook(monkeypatch,payload)==baseline


@pytest.mark.parametrize("argv,selected,rc", [(["--self-test"],"self",0),(["--check-config"],"config",1),(["--check-config","--self-test"],"self",0)])
def test_stage_no_diagnostic_logging(monkeypatch,argv,selected,rc):
    called=[]
    def diagnostic(label,status): called.append(label); print("diagnostic"); return status
    def forbidden(*args): raise AssertionError("unexpected log/stdin")
    monkeypatch.setattr(h,"self_test",lambda:diagnostic("self",0))
    monkeypatch.setattr(h,"check_config",lambda:diagnostic("config",1))
    monkeypatch.setattr(h,"_write_stage",forbidden)
    monkeypatch.setattr(sys,"stdin",SimpleNamespace(read=forbidden))
    monkeypatch.setattr(sys,"argv",["hook"]+argv)
    out=io.StringIO()
    with contextlib.redirect_stdout(out): assert h.main()==rc
    assert called==[selected] and out.getvalue()=="diagnostic\n"


def test_stage_invalid_line_not_record(monkeypatch):
    hook(monkeypatch,"{}")
    valid=sink().read_text()
    assert read_stage(valid)["reason_code"]=="TP_UNSET"
    old_schema=json.loads(valid)
    old_schema["schema_version"]=1
    for invalid in ("{}\n",json.dumps(old_schema)+'\n','{"schema_version":2',valid.rstrip()+valid):
        with pytest.raises((AssertionError,ValueError)): read_stage(invalid)


def test_stage_fixture_isolation(monkeypatch,tmp_path):
    import conftest
    path=sink()
    assert path==tmp_path/"stage-log/stage.jsonl"
    assert "HONESTY_GATE_STAGE_LOG" not in conftest._AMBIENT_VARS
    assert ("guard/honesty_stop_gate.stage.jsonl","the Stop-hook stage log") in conftest.SINK_INVENTORY
    hook(monkeypatch,"{}")
    assert read_stage(path.read_text())["reason_code"]=="TP_UNSET"


@pytest.mark.no_env_isolation
def test_stage_optout_explicit_disable(monkeypatch):
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG","")
    def forbidden(*args): raise AssertionError("disabled log opened")
    monkeypatch.setattr(h.os,"open",forbidden)
    assert hook(monkeypatch,"{}")[0]==0
    monkeypatch.undo()
