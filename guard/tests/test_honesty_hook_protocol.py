"""Drive the actual Stop entry point; capture driver exceptions as assertion data."""
import copy
import os
import contextlib
import io
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

CLAIM = {"type":"assistant","message":{"content":"deploy is running."}}
UNSCANNED = " Final message was not scanned independently."
I_UNMEASURED = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
B_ABSENT = "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n"
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT
F_LINE = "honesty-stop-gate: invalid stop_hook_active; only JSON true lets the stop through.\n"
SILENT = (0,"","",None)
BLOCK = {"decision":"block","reason":"CANNOT CHECK — malformed transcript JSON"}

def hook(monkeypatch,payload,loader=None):
    monkeypatch.setattr(sys,"argv",["hook"])
    monkeypatch.setattr(sys,"stdin",io.StringIO(payload))
    monkeypatch.setattr(h,"load_config",loader if loader is not None else lambda:copy.deepcopy(h.DEFAULT_CONFIG))
    out,err=io.StringIO(),io.StringIO()
    rc=exc=None
    with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
        try: rc=h.main()
        except Exception as e: exc=type(e).__name__
    return rc,out.getvalue(),err.getvalue(),exc


def transcript(tmp_path,records):
    p=tmp_path/"transcript.jsonl"
    p.write_text("\n".join(map(json.dumps,records)))
    return str(p)


def decision(result, expected_stderr=""):
    rc,out,err,exc=result
    assert (rc,err,exc)==(0,expected_stderr,None)
    assert len(out.splitlines())==1
    return json.loads(out)


@pytest.mark.parametrize("value", [[],None,"x",1,True])
def test_red_payload_shape(monkeypatch,value):
    assert decision(hook(monkeypatch,json.dumps(value))) == {"decision":"block", "reason":"CANNOT CHECK — Stop payload must be an object."}
    assert stage()["stage"] == "INPUT_INVALID"


@pytest.mark.parametrize("kind", ["user","assistant"])
@pytest.mark.parametrize("value", [None,"",0,False,[],"bad",1,True,[{}]])
def test_red_message_shape(monkeypatch,tmp_path,kind,value):
    path=transcript(tmp_path,[CLAIM,{"type":kind,"message":value}])
    result=hook(monkeypatch,json.dumps({"transcript_path":path}))
    # Compare decoded tuple, so a baseline exception is a failing value assertion.
    rc,out,err,exc=result
    decoded=json.loads(out) if out else None
    assert (rc,decoded,err,exc)==(0,BLOCK,"",None)


@pytest.mark.parametrize("value", [[],"x",None,1,False])
def test_red_record_shape(monkeypatch,tmp_path,value):
    path=transcript(tmp_path,[value])
    rc,out,err,exc=hook(monkeypatch,json.dumps({"transcript_path":path}))
    assert (rc,json.loads(out) if out else None,err,exc)==(0,BLOCK,"",None)


def test_green_invalid_jsonl(monkeypatch,tmp_path):
    p=tmp_path/"invalid.jsonl"; p.write_text("{")
    assert decision(hook(monkeypatch,json.dumps({"transcript_path":str(p)})))==BLOCK


@pytest.mark.parametrize("payload,code,reason", [
    ("", "BAD_JSON", "Stop payload is not valid JSON."),
    ("{", "BAD_JSON", "Stop payload is not valid JSON."),
    ("{}", "TP_UNSET", "Transcript path is absent." + UNSCANNED),
    ('{"transcript_path":"absent"}', "TP_MISSING", "Transcript file is missing." + UNSCANNED),
])
def test_green_invalid_inputs(monkeypatch,payload,code,reason):
    assert decision(hook(monkeypatch,payload))["reason"] == "CANNOT CHECK — " + reason
    assert stage()["reason_code"] == code


@pytest.mark.parametrize("value", [True])
def test_green_reentry_no_access(monkeypatch,value):
    def forbidden(*args): raise AssertionError("transcript access on reentry")
    with monkeypatch.context() as m:
        m.setattr(h.os.path,"exists",forbidden)
        m.setattr(h,"current_turn",forbidden)
        observed = hook(m,json.dumps({"stop_hook_active":value,"transcript_path":{"bad":"type"}}),loader=forbidden)
    assert observed==SILENT
    assert stage()["outcome"] == "SKIP_REENTRY"


@pytest.mark.parametrize("value", [1,"yes",[1],{"x":1},"false","0"])
def test_red_invalid_truthy_flag_validates_path(monkeypatch, value):
    def forbidden(*args): raise AssertionError("prerequisite access")
    got = decision(hook(monkeypatch, json.dumps({"stop_hook_active": value,
                   "transcript_path": {"bad": "type"}}), loader=forbidden), expected_stderr=F_LINE)
    assert got["reason"] == "CANNOT CHECK — Transcript path must be a string." + UNSCANNED
    assert stage()["reason_code"] == "TP_TYPE"


@pytest.mark.parametrize("value", [1,"yes",[1],{"x":1},"false","0",None,0,"",[],{}])
def test_red_invalid_flag_scans(monkeypatch, tmp_path, value):
    path = transcript(tmp_path, [CLAIM])
    got = decision(hook(monkeypatch, json.dumps({"stop_hook_active": value, "transcript_path": path})),
                   expected_stderr=F_LINE + LEGACY_SCAN_STDERR)
    assert got["decision"] == "block"
    assert stage()["reason_code"] == "UNBACKED_CLAIM"


def test_green_unreadable(monkeypatch,tmp_path):
    result=hook(monkeypatch,json.dumps({"transcript_path":str(tmp_path)}))
    d=decision(result)
    assert d["decision"]=="block"
    assert d["reason"] == "CANNOT CHECK — Transcript could not be read." + UNSCANNED


def probe():
    return [
        {"type":"assistant","message":{"content":[{"type":"tool_use","id":"p","name":"Bash","input":{"command":"pgrep -af deploy"}}]}},
        {"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"p","content":"ok"}]}}]


def write_claim(path):
    return {"type":"assistant","message":{"content":[{"type":"tool_use","id":"w","name":"Write","input":{"file_path":path,"content":"deploy is running."}}]}}


@pytest.mark.parametrize("records,blocked", [
    ([CLAIM],True),([],False),([{"type":"assistant","message":{"content":"ordinary prose"}}],False),
    ([{"type":"assistant","message":{"content":'"deploy is running."'}}],False),
    (probe()+[CLAIM],False),([CLAIM,{"type":"user","message":{"content":"new turn"}}],False),
    ([write_claim("module.py")],False),([write_claim("report.md")]+probe(),True),
    (probe()+[write_claim("report.md")],False),([{"type":"assistant"}],False),
])
def test_green_turn_controls(monkeypatch,tmp_path,records,blocked):
    path=transcript(tmp_path,records)
    result=hook(monkeypatch,json.dumps({"transcript_path":path}))
    if blocked: assert decision(result, expected_stderr=LEGACY_SCAN_STDERR)["decision"]=="block"
    else: assert result==(0,"",LEGACY_SCAN_STDERR,None)
    rec = stage()
    assert rec["stage"] == "SCAN"
    assert rec["outcome"] == ("BLOCK" if blocked else "PASS")
    expected = len(records)
    for index, record in enumerate(records):
        if record.get("type") == "user" and isinstance(record.get("message", {}).get("content"), str):
            expected = len(records) - index - 1
    assert rec["records_inspected"] == expected
    assert (rec["findings_count"] > 0) == blocked


@pytest.mark.parametrize("records", [[],[{"type":"assistant","message":{"content":"stale ordinary prose"}}]])
def test_red_final_unbacked(monkeypatch,tmp_path,records):
    path=transcript(tmp_path,records)
    result=hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":"deploy is running."}))
    assert decision(result, expected_stderr=LEGACY_SCAN_STDERR)["decision"]=="block"


def test_green_final_duplicate(monkeypatch,tmp_path):
    path=transcript(tmp_path,[CLAIM])
    assert decision(hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":"deploy is running."})), expected_stderr=LEGACY_SCAN_STDERR)["decision"]=="block"


@pytest.mark.parametrize("value", [1,{},[],None,False])
@pytest.mark.parametrize("records", [[],[CLAIM]])
def test_green_final_wrong_type(monkeypatch,tmp_path,value,records):
    path=transcript(tmp_path,records)
    absent=hook(monkeypatch,json.dumps({"transcript_path":path}))
    assert absent[0] == 0 and absent[2:] == (LEGACY_SCAN_STDERR, None)
    assert hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":value}))==absent


@pytest.mark.parametrize("records,final,blocked", [
    ([], "",False), ([], '"deploy is running."',False), (probe(),"deploy is running.",False),
    ([write_claim("report.md")],"",True),([write_claim("report.md")]+probe(),"deploy is running.",True),
    ([CLAIM,{"type":"user","message":{"content":"new turn"}}],"ordinary prose",False),
])
def test_green_final_ordering(monkeypatch,tmp_path,records,final,blocked):
    path=transcript(tmp_path,records)
    result=hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":final}))
    if blocked: assert decision(result, expected_stderr=LEGACY_SCAN_STDERR)["decision"]=="block"
    else: assert result==(0,"",LEGACY_SCAN_STDERR,None)
    rec = stage()
    assert rec["stage"] == "SCAN"
    assert rec["outcome"] == ("BLOCK" if blocked else "PASS")
    expected = len(records)
    for index, record in enumerate(records):
        if record.get("type") == "user" and isinstance(record.get("message", {}).get("content"), str):
            expected = len(records) - index - 1
    assert rec["records_inspected"] == expected
    assert (rec["findings_count"] > 0) == blocked


@pytest.mark.parametrize("case", ["missing-path","missing-file","reentry","unreadable","malformed-transcript"])
def test_green_final_prerequisites(monkeypatch,tmp_path,case):
    payload={"last_assistant_message":"deploy is running."}
    if case=="missing-file": payload["transcript_path"]=str(tmp_path/"absent")
    if case=="reentry": payload.update(stop_hook_active=True,transcript_path=str(tmp_path))
    if case=="unreadable": payload["transcript_path"]=str(tmp_path)
    if case=="malformed-transcript": payload["transcript_path"]=transcript(tmp_path,[[]])
    result=hook(monkeypatch,json.dumps(payload))
    if case != "reentry":
        assert decision(result)["reason"].startswith("CANNOT CHECK — ")
    else: assert result==SILENT




def stage():
    path = Path(os.environ["HONESTY_GATE_STAGE_LOG"])
    assert path.is_file(), "terminal stage record absent"
    return json.loads(path.read_text().splitlines()[-1])


@pytest.mark.parametrize("value", [False,0,"",[],{},None])
def test_false_reentry_flags_validate_path(monkeypatch,value):
    assert decision(hook(monkeypatch,json.dumps({"stop_hook_active":value})), expected_stderr="" if value is False else F_LINE)["reason"] == "CANNOT CHECK — Transcript path is absent." + UNSCANNED
    assert stage()["reason_code"] == "TP_UNSET"


@pytest.mark.parametrize("final", [False,True])
@pytest.mark.parametrize("value,code,reason", [
    (None,"TP_UNSET","Transcript path is absent."),
    ("","TP_UNSET","Transcript path is absent."),
    (0,"TP_UNSET","Transcript path is absent."),
    (False,"TP_UNSET","Transcript path is absent."),
    ([],"TP_UNSET","Transcript path is absent."),
    ({},"TP_UNSET","Transcript path is absent."),
    (1,"TP_TYPE","Transcript path must be a string."),
    (True,"TP_TYPE","Transcript path must be a string."),
    ([1],"TP_TYPE","Transcript path must be a string."),
    ({"bad":"type"},"TP_TYPE","Transcript path must be a string."),
    ("\x00","TP_INVALID","Transcript path is invalid."),
    ("\ud800","TP_INVALID","Transcript path is invalid."),
])
def test_path_boundary_matrix(monkeypatch,value,code,reason,final):
    def forbidden(*args, **kwargs):
        raise AssertionError("input must be rejected before filesystem/config/scanner")
    monkeypatch.setattr(h,"current_turn",forbidden)
    monkeypatch.setattr(h,"scan_turn",forbidden)
    payload={"transcript_path":value}
    if final: payload["last_assistant_message"]="The deploy is running."
    assert decision(hook(monkeypatch,json.dumps(payload),loader=forbidden))["reason"] == "CANNOT CHECK — " + reason + UNSCANNED
    assert (stage()["reason_code"],stage()["exception_class"]) == (code,None)


@pytest.mark.parametrize("final", [False,True])
@pytest.mark.parametrize("error,code", [
    (PermissionError("private-marker"),"TP_UNREADABLE"),
    (NotADirectoryError("private-marker"),"TP_UNREADABLE"),
    (UnicodeDecodeError("utf-8",b"\xff",0,1,"private-marker"),"TP_UNREADABLE"),
    (FileNotFoundError("private-marker"),"TP_MISSING"),
])
def test_path_open_failure(monkeypatch,tmp_path,error,code,final):
    import builtins
    path=str(tmp_path/"selected")
    original=builtins.open
    def opening(p,*args,**kwargs):
        if p == path: raise error
        return original(p,*args,**kwargs)
    monkeypatch.setattr(builtins,"open",opening)
    def forbidden(): raise AssertionError("config after unavailable transcript")
    payload={"transcript_path":path}
    if final: payload["last_assistant_message"]="The deploy is running."
    reason=decision(hook(monkeypatch,json.dumps(payload),loader=forbidden))["reason"]
    expected="Transcript file is missing." if code=="TP_MISSING" else "Transcript could not be read."
    assert reason == "CANNOT CHECK — " + expected + UNSCANNED
    assert (stage()["reason_code"],stage()["exception_class"]) == (code,None)


@pytest.mark.parametrize("error", [OSError("synthetic"),UnicodeError("synthetic")])
def test_input_read_failure(monkeypatch,error):
    class Unreadable:
        def read(self): raise error
    monkeypatch.setattr(sys,"argv",["hook"])
    monkeypatch.setattr(sys,"stdin",Unreadable())
    def forbidden(*args): raise AssertionError("evaluator entered")
    monkeypatch.setattr(h,"load_config",forbidden)
    monkeypatch.setattr(h,"current_turn",forbidden)
    out,err=io.StringIO(),io.StringIO()
    with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
        rc=h.main()
    assert decision((rc,out.getvalue(),err.getvalue(),None))["reason"] == "CANNOT CHECK — Stop payload could not be read."
    assert (stage()["reason_code"],stage()["exception_class"]) == ("INPUT_READ_ERROR",None)


def test_payload_parser_recursion(monkeypatch):
    assert decision(hook(monkeypatch,"["*100000+"]"*100000))["reason"] == "CANNOT CHECK — Stop payload is not valid JSON."
    assert stage()["reason_code"] == "BAD_JSON"


def test_scanner_exception_visible(monkeypatch,tmp_path):
    monkeypatch.delenv("HONESTY_GATE_CONFIG", raising=False)
    path=transcript(tmp_path,[CLAIM])
    def fail(*args,**kwargs): raise RuntimeError("private-marker")
    monkeypatch.setattr(h,"scan_turn",fail)
    assert decision(hook(monkeypatch,json.dumps({"transcript_path":path})), expected_stderr=LEGACY_SCAN_STDERR)["reason"] == "CANNOT CHECK — evaluation raised RuntimeError."
    rec=stage()
    assert (rec["stage"],rec["records_inspected"],rec["findings_count"],rec["coverage"]) == ("SCAN",1,None,"none")
    assert rec["exception_class"] == "RuntimeError"
    assert "private-marker" not in json.dumps(rec)
    assert rec["schema_version"] == 2
    assert (rec["prompt_binding"], rec["session_binding"], rec["claim_attribution"]) == ("UNMEASURED", "UNMEASURED", "legacy-last-human")
    assert (rec["identity_excluded_count"], rec["identity_missing_count"], rec["identity_invalid_count"]) == (0, 0, 0)
    assert (rec["background_coverage"], rec["background_invalid_count"], rec["background_contradictions"]) == ("UNMEASURED", 0, None)
    assert (rec["config_source"], rec["config_refusal_count"], rec["reentry_flag"]) == ("default", 0, "absent")


@pytest.mark.parametrize("phase", ["load","compile"])
def test_config_exception_visible(monkeypatch,tmp_path,phase):
    monkeypatch.delenv("HONESTY_GATE_CONFIG", raising=False)
    path=transcript(tmp_path,[])
    def fail(*args,**kwargs): raise RuntimeError("private-marker")
    def forbidden(*args,**kwargs): raise AssertionError("scanner entered")
    monkeypatch.setattr(h,"scan_turn",forbidden)
    if phase=="compile": monkeypatch.setattr(h,"compile_config",fail)
    got=decision(hook(monkeypatch,json.dumps({"transcript_path":path}),loader=fail if phase=="load" else None))
    assert got["reason"] == "CANNOT CHECK — evaluation raised RuntimeError."
    rec=stage()
    assert (rec["stage"],rec["records_inspected"],rec["findings_count"]) == ("CONFIG",None,None)
    assert "private-marker" not in json.dumps(rec)

    assert rec.get("config_source") == ("not-loaded" if phase == "load" else "default")
    assert rec.get("config_refusal_count") == (None if phase == "load" else 0)
    assert all(rec.get(k) == "not-checked" for k in ("prompt_binding", "session_binding", "claim_attribution", "background_coverage"))
    assert all(rec.get(k) is None for k in ("identity_excluded_count", "identity_missing_count", "identity_invalid_count", "background_invalid_count", "background_contradictions"))


@pytest.mark.parametrize("directory", [False,True])
def test_transcript_precedes_config(monkeypatch,tmp_path,directory):
    def forbidden(): raise AssertionError("config was called")
    path=str(tmp_path if directory else tmp_path/"absent")
    decision(hook(monkeypatch,json.dumps({"transcript_path":path}),loader=forbidden))
    assert stage()["reason_code"] == ("TP_UNREADABLE" if directory else "TP_MISSING")

    rec = stage()
    assert rec.get("config_source") == "not-loaded"
    assert rec.get("config_refusal_count") is None
    assert all(rec.get(k) == "not-checked" for k in ("prompt_binding", "session_binding", "claim_attribution", "background_coverage"))
    assert all(rec.get(k) is None for k in ("identity_excluded_count", "identity_missing_count", "identity_invalid_count", "background_invalid_count", "background_contradictions", "records_inspected", "findings_count"))


@pytest.mark.parametrize("name,expected", [("X"*120,"X"*80),("Échec异常","_chec__")])
def test_exception_class_scope_and_bound(monkeypatch,tmp_path,name,expected):
    path=transcript(tmp_path,[])
    error=type(name,(Exception,),{})
    def fail(): raise error("private-marker")
    assert decision(hook(monkeypatch,json.dumps({"transcript_path":path}),loader=fail))["reason"] == "CANNOT CHECK — evaluation raised " + expected + "."
    assert stage()["exception_class"] == expected
    decision(hook(monkeypatch,"{}"))
    assert stage()["exception_class"] is None


def test_scan_incomplete_preserves_format(monkeypatch,tmp_path):
    path=transcript(tmp_path,[])
    bad=[("CANNOT CHECK",[],"synthetic cap","report.md"),("is running",["deploy"],"The deploy is running.",None)]
    monkeypatch.setattr(h,"scan_turn",lambda *args,**kwargs:bad)
    reason=decision(hook(monkeypatch,json.dumps({"transcript_path":path})), expected_stderr=LEGACY_SCAN_STDERR)["reason"]
    assert reason == h.block_message(bad,h.DEFAULT_CONFIG["verify_hint"])
    assert reason.startswith("⚠ UNVERIFIED LIVE-STATE CLAIM IN THIS TURN")
    assert (stage()["reason_code"],stage()["findings_count"]) == ("SCAN_INCOMPLETE",2)
