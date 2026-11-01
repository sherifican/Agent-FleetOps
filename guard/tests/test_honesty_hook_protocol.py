"""Drive the actual Stop entry point; capture driver exceptions as assertion data."""
import contextlib
import io
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

CLAIM = {"type":"assistant","message":{"content":"deploy is running."}}
SILENT = (0,"","",None)
BLOCK = {"decision":"block","reason":"CANNOT CHECK — malformed transcript JSON"}

def hook(monkeypatch,payload):
    monkeypatch.setattr(sys,"argv",["hook"])
    monkeypatch.setattr(sys,"stdin",io.StringIO(payload))
    monkeypatch.setattr(h,"load_config",lambda:h.DEFAULT_CONFIG)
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


def decision(result):
    rc,out,err,exc=result
    assert (rc,err,exc)==(0,"",None)
    assert len(out.splitlines())==1
    return json.loads(out)


@pytest.mark.parametrize("value", [[],None,"x",1,True])
def test_red_payload_shape(monkeypatch,value):
    assert hook(monkeypatch,json.dumps(value)) == SILENT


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


@pytest.mark.parametrize("payload", ["{","{}",'{"transcript_path":"absent"}'])
def test_green_silent_inputs(monkeypatch,payload):
    assert hook(monkeypatch,payload)==SILENT


def test_green_reentry_no_access(monkeypatch):
    def forbidden(*args): raise AssertionError("transcript access on reentry")
    monkeypatch.setattr(h.os.path,"exists",forbidden)
    monkeypatch.setattr(h,"current_turn",forbidden)
    assert hook(monkeypatch,json.dumps({"stop_hook_active":True,"transcript_path":"x"}))==SILENT


def test_green_unreadable(monkeypatch,tmp_path):
    result=hook(monkeypatch,json.dumps({"transcript_path":str(tmp_path)}))
    d=decision(result)
    assert d["decision"]=="block"
    assert d["reason"].startswith("CANNOT CHECK — cannot read transcript:")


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
    if blocked: assert decision(result)["decision"]=="block"
    else: assert result==SILENT


@pytest.mark.parametrize("records", [[],[{"type":"assistant","message":{"content":"stale ordinary prose"}}]])
def test_red_final_unbacked(monkeypatch,tmp_path,records):
    path=transcript(tmp_path,records)
    result=hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":"deploy is running."}))
    assert decision(result)["decision"]=="block"


def test_green_final_duplicate(monkeypatch,tmp_path):
    path=transcript(tmp_path,[CLAIM])
    assert decision(hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":"deploy is running."})))["decision"]=="block"


@pytest.mark.parametrize("value", [1,{},[],None,False])
@pytest.mark.parametrize("records", [[],[CLAIM]])
def test_green_final_wrong_type(monkeypatch,tmp_path,value,records):
    path=transcript(tmp_path,records)
    absent=hook(monkeypatch,json.dumps({"transcript_path":path}))
    assert hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":value}))==absent


@pytest.mark.parametrize("records,final,blocked", [
    ([], '"deploy is running."',False), (probe(),"deploy is running.",False),
    ([write_claim("report.md")],"",True),([write_claim("report.md")]+probe(),"deploy is running.",True),
    ([CLAIM,{"type":"user","message":{"content":"new turn"}}],"ordinary prose",False),
])
def test_green_final_ordering(monkeypatch,tmp_path,records,final,blocked):
    path=transcript(tmp_path,records)
    result=hook(monkeypatch,json.dumps({"transcript_path":path,"last_assistant_message":final}))
    if blocked: assert decision(result)["decision"]=="block"
    else: assert result==SILENT


@pytest.mark.parametrize("case", ["missing-path","missing-file","reentry","unreadable","malformed-transcript"])
def test_green_final_prerequisites(monkeypatch,tmp_path,case):
    payload={"last_assistant_message":"deploy is running."}
    if case=="missing-file": payload["transcript_path"]=str(tmp_path/"absent")
    if case=="reentry": payload.update(stop_hook_active=True,transcript_path=str(tmp_path))
    if case=="unreadable": payload["transcript_path"]=str(tmp_path)
    if case=="malformed-transcript": payload["transcript_path"]=transcript(tmp_path,[[]])
    result=hook(monkeypatch,json.dumps(payload))
    if case in ("unreadable","malformed-transcript"):
        assert decision(result)["reason"].startswith("CANNOT CHECK — ")
    else: assert result==SILENT
