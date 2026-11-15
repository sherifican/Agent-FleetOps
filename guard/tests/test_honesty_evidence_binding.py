"""Evidence must retain subject identity and represent a completed qualifying probe."""
import copy
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

I_UNMEASURED = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
B_ABSENT = "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n"
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT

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
    cfg=copy.deepcopy(cfg if cfg is not None else h.DEFAULT_CONFIG)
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


# D3 builder GREEN matrix: command strings are fixtures; none are executed.
C = "The deploy is running."
A = "The deploy has not started."
BOTH = "Both deploy and build are still running."
LATER = "  • Probe of deploy: status masked by a later command; run the probe as its own call."
BACKGROUND = "  • Probe of deploy: run in the background, so its status was not observed; run the probe as its own call."
OR_NOTE = "  • Probe of deploy: status masked by an OR chain; run the probe as its own call."


def write(text):
    return {"type":"assistant","message":{"content":[{"type":"tool_use","id":"w","name":"Write",
            "input":{"file_path":"report.md","content":text}}]}}


def T(command, body="ok", flag=None, text=C, sink="prose"):
    return [call(command),result(body,flag),claim(text) if sink=="prose" else write(text)]


def reason(monkeypatch,tmp_path,turn):
    from test_honesty_hook_protocol import hook
    path=tmp_path/"status-transcript.jsonl"
    path.write_text("\n".join(map(json.dumps,turn)),encoding="utf-8")
    rc,out,err,exc=hook(monkeypatch,json.dumps({"transcript_path":str(path)}))
    assert (rc,err,exc)==(0,LEGACY_SCAN_STDERR,None)
    return json.loads(out)["reason"] if out else ""


def legacy(command):
    cfg=copy.deepcopy(h.DEFAULT_CONFIG)
    _,_,mr,sr,_=h.compile_config(cfg)
    return h.measurement_subjects({"command":command},mr,sr)


MATRIX = [
    ("pgrep -af deploy; echo done",False,LATER),
    ("pgrep -af deploy || true",False,OR_NOTE),
    ("pgrep -af deploy | tail",False,LATER),
    ("pgrep -af deploy | tee report.txt",False,LATER),
    ("pgrep -af deploy | echo done",False,LATER),
    ("pgrep -af deploy &",False,BACKGROUND),
    ("pgrep -af deploy & echo done",False,BACKGROUND),
    # Pins the same-call priority that the cross-call test does not cover.
    ("pgrep -af deploy & pgrep -af deploy | tail",False,BACKGROUND),
    ("pgrep -af deploy\necho done",False,LATER),
    ("for s in deploy\ndo\n  pgrep -f deploy\ndone",False,None),
    ("if false; then\npgrep -af deploy\nfi",False,None),
    ("pgrep -af deploy",True,None),
    ("ps aux | grep deploy",True,None),
    ("pgrep -af deploy && pgrep -af build",True,None),
    ("pgrep -af deploy; pgrep -af build",False,LATER),
    ("echo done; pgrep -af deploy",True,None),
    ("cd work && pgrep -af deploy",True,None),
    ("pgrep -af deploy && echo done",True,None),
    ("echo dummy | pgrep -af deploy",True,None),
    ("true || pgrep -af deploy",False,OR_NOTE),
    ("pgrep -af deploy;",True,None),
    ("pgrep -af deploy\n# comment",True,None),
    ("pgrep -af deploy &&\npgrep -af build",True,None),
    ("pgrep -af 'deploy; echo done'",True,None),
    ("pgrep -af deploy # || true",True,None),
    ("pgrep -af deploy 2>&1 | grep -v grep",True,None),
    ('ps aux | grep deploy "unclosed',False,None),
    ("pgrep -af deploy |& grep -v grep",True,None),
    ("echo dummy |& pgrep -af deploy",True,None),
    ("ps aux |& grep deploy",True,None),
    ("pgrep -af deploy |& tail",False,LATER),
    ("pgrep -af deploy &&",False,None),
    ("pgrep -af deploy ||",False,None),
    ("pgrep -af 'deploy |& tail'",True,None),
]


@pytest.mark.parametrize("sink", ["prose","file"])
@pytest.mark.parametrize("command,credited,note", MATRIX)
def test_masked_status_matrix(monkeypatch,tmp_path,command,credited,note,sink):
    turn=T(command,sink=sink)
    bad=scan(turn)
    assert bool(bad)==(not credited)
    message=reason(monkeypatch,tmp_path,turn)
    if credited:
        assert message==""
    else:
        assert "deploy" in {subject for finding in bad for subject in finding[1]}
        if command=="pgrep -af deploy & pgrep -af deploy | tail":
            assert message.splitlines().count(BACKGROUND)==1
            assert LATER not in message
        if note:
            assert message.splitlines().count(note)==1
            lines=message.splitlines(); i=lines.index(note)
            assert lines[i-1].startswith("      written to " if sink=="file" else "      …")
        else:
            assert "  • Probe of " not in message
        recovered=turn[:-1]+[call("pgrep -af deploy","q"),result(ident="q"),turn[-1]]
        assert scan(recovered)==[]
    assert scan(turn[:-1])==[]
    if command=="ps aux |& grep deploy": assert legacy(command)=={"deploy"}


@pytest.mark.parametrize("command,missing", [
    ("pgrep -af deploy && pgrep -af build",set()),
    ("pgrep -af deploy &&\npgrep -af build",set()),
    ("pgrep -af deploy; pgrep -af build",{"deploy"}),
])
@pytest.mark.parametrize("sink", ["prose","file"])
def test_status_two_subjects(command,missing,sink):
    assert {s for finding in scan(T(command,text=BOTH,sink=sink)) for s in finding[1]}==missing
    assert scan(T(command,text="The build is running.",sink=sink))==[]


@pytest.mark.parametrize("operator,suffix,credited", [("&&","pgrep -af build",True),("||","true",False),("|","grep -v grep",True),("|&","grep -v grep",True)])
@pytest.mark.parametrize("gap", ["\n","\n# c\n\n# d\n"," # c\n\n"])
def test_operator_continuations(monkeypatch,tmp_path,operator,suffix,credited,gap):
    command="pgrep -af deploy " + operator + gap
    text=BOTH if operator=="&&" else C
    assert bool(scan(T(command+suffix,text=text)))==(not credited)
    assert scan(T(command))
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,T(command))


@pytest.mark.parametrize("command,credited,note", [
    ("pgrep -af deploy",True,None),
    ("echo done; pgrep -af deploy",True,None),
    ("ps aux | grep deploy",True,None),
    ("ps aux |& grep deploy",True,None),
    ("pgrep -af deploy |& tail",False,LATER),
    ("false && pgrep -af deploy",False,None),
    ("pgrep -af deploy && echo done",False,None),
    ("pgrep -af deploy || true",False,OR_NOTE),
    ("pgrep -af deploy | tail",False,LATER),
    ("pgrep -af deploy &",False,BACKGROUND),
])
@pytest.mark.parametrize("body", ["Exit code 1",[{"type":"text","text":"Exit code 1"}]])
def test_exit1_status_attribution(monkeypatch,tmp_path,command,credited,note,body):
    turn=T(command,body,True,A)
    assert bool(scan(turn))==(not credited)
    message=reason(monkeypatch,tmp_path,turn)
    if note: assert note in message.splitlines()
    else: assert "  • Probe of " not in message


def test_bracket_filter_names_no_subject(monkeypatch,tmp_path):
    command="ps aux | grep '[d]eploy'"
    assert legacy(command)==set()
    turn=T(command,"Exit code 1",True,A)
    assert scan(turn)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,turn)


def test_refusal_is_not_masked_only(monkeypatch,tmp_path):
    turn=T("pgrep -af deploy; echo done","Exit code 1\npermission denied",True,A)
    assert scan(turn)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,turn)


@pytest.mark.parametrize("command,note", [("pgrep -af deploy; echo done",LATER),("pgrep -af deploy &",BACKGROUND)])
def test_masked_note_is_temporal(monkeypatch,tmp_path,command,note):
    earlier=[claim(C),call(command),result()]
    assert scan(earlier)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,earlier)
    assert note in reason(monkeypatch,tmp_path,T(command)).splitlines()


@pytest.mark.parametrize("direct_first", [False,True])
def test_masked_note_cleared_by_eligible_probe(monkeypatch,tmp_path,direct_first):
    masked=[call("pgrep -af deploy; echo done"),result()]
    direct=[call("pgrep -af deploy","q"),result(ident="q")]
    turn=(direct+masked if direct_first else masked+direct)+[claim(C)]
    assert scan(turn)==[] and reason(monkeypatch,tmp_path,turn)==""


def test_status_result_consumption(monkeypatch,tmp_path):
    turn=[call("pgrep -af deploy; echo done"),result(),result(),claim(C)]
    assert scan(turn)
    assert reason(monkeypatch,tmp_path,turn).splitlines().count(LATER)==1
    # RN-8: unmatched-then-match is distinct from a replay of an already consumed ID.
    turn=[call("pgrep -af deploy; echo done"),result(ident="other"),result(),claim(C)]
    assert scan(turn)
    assert reason(monkeypatch,tmp_path,turn).splitlines().count(LATER)==1
    assert scan([call("pgrep -af deploy"),result(ident="other"),result(),claim(C)])==[]
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,[call("pgrep -af deploy; echo done"),result(ident="other"),claim(C)])


@pytest.mark.parametrize("head", ["if false","then","elif false","else","fi","for s in deploy","while false","until true","do","done","case x in","esac","{","}","! true"])
@pytest.mark.parametrize("flag", [None,True])
def test_reserved_heads(monkeypatch,tmp_path,head,flag):
    body="Exit code 1" if flag else "ok"
    turn=T(head+"\npgrep -af deploy",body,flag)
    assert scan(turn)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,turn)
    assert scan(T("echo 'if then for do done !'; pgrep -af deploy",body,flag))==[]


@pytest.mark.parametrize("command", ["echo hi | {\npgrep -af deploy","echo hi | if false; pgrep -af deploy","pgrep -af deploy; case x in a) echo hi;; esac"])
@pytest.mark.parametrize("flag", [None,True])
def test_reserved_stage_and_later_heads(monkeypatch,tmp_path,command,flag):
    turn=T(command,"Exit code 1" if flag else "ok",flag)
    assert scan(turn)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,turn)


def test_heredoc_status_view_strips_data():
    command="cat <<'EOF'\nif false\npgrep -af build &\nEOF\npgrep -af deploy"
    assert scan(T(command))==[]
    assert scan(T(command,text="The build is running."))
    assert scan(T("cat <<'EOF'\npgrep -af deploy\nEOF"))


@pytest.mark.parametrize("command,blocked", [
    ("echo $(true; pgrep -af deploy)",True),
    ("echo 'pgrep -af deploy'",True),
    ("pgrep -af deploy\\;echo",False),
    ("echo $(date); pgrep -af deploy",False),
    ("${x:=(}; pgrep -af deploy",False),
    ("echo $(true # )\n); pgrep -af deploy",False),
    ("echo $(if true; then case x in a) echo;; esac; fi); pgrep -af deploy",False),
    ("echo $(true; pgrep -af deploy",True),
    ("pgrep -af deploy\\",True),
    ("pgrep -af deploy >| report.txt",False),
])
def test_group_and_escape_boundaries(command,blocked):
    assert bool(scan(T(command)))==blocked


def test_background_then_direct(monkeypatch,tmp_path):
    command="pgrep -af build & pgrep -af deploy"
    assert scan(T(command))==[]
    turn=T(command,text="The build is running.")
    assert scan(turn)
    assert BACKGROUND.replace("deploy","build") in reason(monkeypatch,tmp_path,turn).splitlines()


@pytest.mark.parametrize("separator", [";","&&"])
def test_pipefail_not_recognized(separator):
    assert scan(T("set -o pipefail " + separator + " pgrep -af deploy | tail"))


def test_same_call_write_still_unbacked(monkeypatch,tmp_path):
    turn=[call("pgrep -af deploy; echo 'The deploy is running.' > report.md"),result()]
    assert scan(turn)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,turn)


def test_outer_case_runtime_withheld(monkeypatch,tmp_path):
    turn=T("case x in a) echo hi;; esac; pgrep -af deploy")
    assert scan(turn)
    assert "  • Probe of " not in reason(monkeypatch,tmp_path,turn)


def test_commented_heredoc_trailing_statement(monkeypatch,tmp_path):
    command="# <<EOF\npgrep -af deploy\nEOF"
    assert legacy(command)=={"deploy"}
    assert scan(T(command))
    assert LATER in reason(monkeypatch,tmp_path,T(command)).splitlines()
    assert scan(T("# <<EOF\npgrep -af deploy"))==[]


def test_note_priority_and_finding_snapshots(monkeypatch,tmp_path):
    turn=[call("pgrep -af deploy &"),result(),call("pgrep -af deploy; echo done","q"),result(ident="q"),claim(C)]
    message=reason(monkeypatch,tmp_path,turn)
    assert message.splitlines().count(BACKGROUND)==1 and LATER not in message
    turn=[claim(C),call("pgrep -af deploy; echo done"),result(),claim(C)]
    message=reason(monkeypatch,tmp_path,turn)
    assert message.splitlines().count(LATER)==1
    assert message.index(LATER)>message.rindex('  • "deploy is running"')


# RED: a reserved head in a later statement voids even a final direct probe.
def test_later_reserved_head_before_final_probe():
    command = "echo hi; if false; then true; fi; pgrep -af deploy"
    bad = scan(T(command, text="The deploy is running."))
    assert "deploy" in {s for finding in bad for s in finding[1]}
