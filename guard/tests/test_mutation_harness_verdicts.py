"""Thin verdict contract: crashes and marker contradictions are not kills."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mutation_harness as m
TB = "Traceback (most recent call last):\nRuntimeError: planted"
MARKER = m.GUARDS["scrub"][1]

@pytest.mark.parametrize("key,rc,out", [
    ("scrub",1,TB), ("scrub",127,"plain"), ("scrub",-9,"plain"),
    ("scrub",126,"plain"), ("scrub",128,"plain"), ("scrub",137,"plain"),
    ("scrub",2,"plain"), ("scrub",1,MARKER), ("scrub",0,TB),
    ("scrub",0,TB+MARKER), ("prefilter",2,TB),
], ids=["crash","not-found","signal","cannot-exec","128","137","2","marker-1","crash-0","crash-marker-0","prefilter-crash"])
def test_red_error(key,rc,out):
    assert m.classify(key,rc,out)[0] == "ERROR"

@pytest.mark.parametrize("key,rc,out,want", [
    ("prefilter",2,"UNMEASURED","ABSTAINED"), ("scrub",-1,"","ERROR"),
    ("scrub",0,MARKER,"SURVIVED"), ("scrub",0,"plain","ANOMALY"),
    ("scrub",1,"FAIL","KILLED"),
])
def test_green_control(key,rc,out,want):
    assert m.classify(key,rc,out)[0] == want
