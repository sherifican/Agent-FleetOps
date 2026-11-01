"""Extractor faults must never masquerade as semantic violations or measured coverage."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from guard import research_properties as rp, teeth_prover as tp

MARKER="\nPROBE_MARKER\n"
def mutation(target="relevance_values_valid"):
    return tp.Mutation("marker",target,lambda text:text+MARKER)

def inject(monkeypatch,mode):
    orig=rp._relevance_pairs
    calls=0
    def failing(text):
        nonlocal calls
        marked="PROBE_MARKER" in text
        if marked: calls+=1
        if (mode=="baseline" or mode=="all" and marked
                or mode=="critical" and "CRITICAL" in text
                or mode=="target" and marked and calls==2
                or mode=="nontarget" and marked and calls==1):
            raise RuntimeError("planted "+mode)
        return orig(text)
    monkeypatch.setattr(rp,"_relevance_pairs",failing)

@pytest.mark.parametrize("mode,target", [("all","relevance_values_valid"),("baseline","relevance_values_valid"),
    ("target","relevance_values_valid"),("nontarget","actions_in_vocab")])
def test_red_safe_error_proof(monkeypatch,mode,target):
    inject(monkeypatch,mode)
    assert tp.prove(tp.DEFAULT_FIXTURE,[mutation(target)])[0].outcome=="UNMEASURED"


def test_red_critical_main(monkeypatch,capsys):
    inject(monkeypatch,"critical")
    assert tp.main([])==2
    # The separate baseline coverage pass still succeeded.
    assert "coverage complete" in capsys.readouterr().out


@pytest.mark.parametrize("mode",["safe","raised"])
def test_red_coverage_errors(monkeypatch,mode):
    if mode=="safe": inject(monkeypatch,"baseline")
    else:
        def boom(*args,**kwargs): raise RuntimeError("coverage failed")
        monkeypatch.setattr(tp,"extract",boom)
    assert tp.coverage(tp.DEFAULT_FIXTURE) is None


def test_red_coverage_only_main(monkeypatch,capsys):
    original=tp.extract
    calls=0
    def late(*args,**kwargs):
        nonlocal calls
        calls+=1
        if calls==12: raise RuntimeError("coverage-only failure")
        return original(*args,**kwargs)
    monkeypatch.setattr(tp,"extract",late)
    rc=tp.main([])
    out=capsys.readouterr().out
    assert calls==12
    assert rc==2
    assert "coverage UNMEASURED" in out
    assert "coverage complete" not in out


def test_green_marker_vacuous():
    assert tp.prove(tp.DEFAULT_FIXTURE,[mutation()])[0].outcome=="VACUOUS"


def test_green_coverage_tuples():
    assert tp.coverage(tp.DEFAULT_FIXTURE)==()
    gaps=tp.coverage(tp.DEFAULT_FIXTURE,[])
    assert gaps and gaps==tuple(sorted(gaps))


def test_green_four_argument_property():
    prop=rp.Property("test",False,None,"internal error: mere text")
    assert prop.name=="test" and prop.detail=="internal error: mere text"


def test_green_apply_exception_summary(monkeypatch,capsys):
    def boom(text): raise RuntimeError("apply failure")
    monkeypatch.setattr(tp,"MUTATIONS",[tp.Mutation("boom","actions_in_vocab",boom)])
    assert tp.main([])==2
    assert "coverage INCOMPLETE (9 unprovable)" in capsys.readouterr().out


def test_error_metadata_distinct_from_detail(monkeypatch):
    original=tp.extract
    def detail_only(*args,**kwargs):
        props=original(*args,**kwargs)
        p=props["actions_in_vocab"]
        props[p.name]=rp.Property(p.name,p.ok,p.value,"internal error: diagnostic text only")
        return props
    monkeypatch.setattr(tp,"extract",detail_only)
    assert tp.prove(tp.DEFAULT_FIXTURE,[mutation()])[0].outcome=="VACUOUS"


def test_safe_error_records_provenance(monkeypatch):
    inject(monkeypatch,"baseline")
    props=rp.extract(tp.DEFAULT_FIXTURE)
    p=props["relevance_values_valid"]
    assert p.error=="RuntimeError: planted baseline"
    assert not p.ok and p.value is None
    assert "planted baseline" in p.detail
