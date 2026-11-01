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


REFUSED = ["permission denied", "Exit code 1\npermission denied", "Exit code 127\ncommand not found",
           "Exit code 2", [{"type":"text","text":"Exit code 1\npermission denied"}],
           "Exit code 1\nUnknown tool", "Exit code 1\nSandbox blocked", "Exit code 1\nHook denied"]
NEAR = ["Exit code 0","Exit code 3","Exit code 126","Exit code 10","Exit code 1 extra","\nExit code 1"]

@pytest.mark.parametrize("body",REFUSED+NEAR+[None,{},[],[{"type":"image"}]])
def test_red_error_result(body):
    assert scan([call("pgrep -af deploy"),result(body,True),claim("deploy has not started")])


def test_red_error_report_body():
    write={"type":"assistant","message":{"content":[{"type":"tool_use","id":"w","name":"Write",
           "input":{"file_path":"report.md","content":"deploy is running."}}]}}
    assert scan([call("pgrep -af deploy"),result("permission denied",True),write])


def test_red_rejected_result_consumed():
    assert scan([call("pgrep -af deploy"),result("permission denied",True),result(),claim("deploy is running.")])


@pytest.mark.parametrize("body,flag", [("Exit code 1",True),([{"type":"text","text":"Exit code 1"}],True),
    ("ok",None),("ok",False),("permission denied",None),("permission denied",False)])
def test_green_result_credit(body,flag):
    assert not scan([call("pgrep -af deploy"),result(body,flag),claim("deploy has not started")])


def test_green_unmatched_result():
    assert scan([call("pgrep -af deploy"),result(ident="different"),claim("deploy is running.")])


def test_green_consumed_id_cannot_credit_another_probe():
    turn=[call("pgrep -af build","a"),result(ident="a"),call("pgrep -af deploy","b"),result(ident="a"),claim("deploy is running.")]
    assert scan(turn)


def test_green_late_result_does_not_back_prose():
    assert scan([call("pgrep -af deploy"),claim("deploy is running."),result()])


@pytest.mark.parametrize("subject,blocked", [
    ("deploy-blue",False),
    ("deploy-green",True),
], ids=["matching-filename-subject","sibling-filename-subject"])
def test_hyphenated_filename_probe(subject,blocked):
    turn=[call("tail -n 5 deploy-blue_run.log"),result(),claim(subject+" is running.")]
    assert bool(scan(turn,TAIL))==blocked
