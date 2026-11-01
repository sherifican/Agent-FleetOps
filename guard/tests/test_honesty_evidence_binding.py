"""Evidence must retain subject identity and represent a completed qualifying probe."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

TAIL = dict(h.DEFAULT_CONFIG,verification_commands=h.DEFAULT_CONFIG['verification_commands']+[r'tail\b'])

def call(cmd, ident="p"):
    return {"type":"assistant","message":{"content":[{"type":"tool_use","id":ident,"name":"Bash","input":{"command":cmd}}]}}

def result(body="ok", flag=None, ident="p"):
    block={"type":"tool_result","tool_use_id":ident,"content":body}
    if flag is not None: block["is_error"]=flag
    return {"type":"user","message":{"content":[block]}}

def claim(text):
    return {"type":"assistant","message":{"content":text}}

def scan(turn,cfg=None):
    cfg=cfg or h.DEFAULT_CONFIG
    return h.scan_turn(turn,*h.compile_config(cfg),cfg=cfg)

@pytest.mark.parametrize("cmd,cfg,missing", [
    ("pgrep -af deploy-blue",None,"deploy-green"),
    ("tail deploy-blue_run.log",TAIL,"deploy-green"),
    ("pgrep -af deploy",None,"deploy-blue"),
])
def test_red_distinct_subject(cmd,cfg,missing):
    findings=scan([call(cmd),result(),claim(missing+" is running.")],cfg)
    assert findings
    assert missing in findings[0][1]


def test_red_direct_subject():
    args=h.compile_config(h.DEFAULT_CONFIG)
    assert h.subjects("deploy-blue",args[3])=={"deploy-blue"}


def test_red_unknown_claim_subject():
    args=h.compile_config(h.DEFAULT_CONFIG)
    assert h.claim_subjects("widget-blue is running.",args[3],args[4])=={"widget-blue"}


@pytest.mark.parametrize("cmd,text,cfg,blocked", [
    ("pgrep -af deploy-blue","deploy-blue is running.",None,False),
    ("pgrep -af DEPLOY-BLUE","deploy-blue is running.",None,False),
    ("pgrep -af deploy","deploy is running.",None,False),
    ("tail worker3_run.log","worker3 is running.",TAIL,False),
    ("tail worker3_run.log","worker3 is running.",None,True),
    ("pgrep -af build","deploy is running.",None,True),
    ("echo deploy","deploy is running.",None,True),
    ("pgrep -af build; echo deploy","deploy is running.",None,True),
    ("ps aux | grep deploy","deploy is running.",None,False),
    ("echo deploy",'"deploy is running."',None,False),
])
def test_green_subject_controls(cmd,text,cfg,blocked):
    assert bool(scan([call(cmd),result(),claim(text)],cfg))==blocked


def test_green_no_probe():
    assert scan([claim("deploy-blue is running.")])
