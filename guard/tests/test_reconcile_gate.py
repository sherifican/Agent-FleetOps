"""Gate for guard/reconcile_gate.py — an all-agree ACT on an unverified shared premise
must be refused.

The reconcile fixture here is the plan's red case: every leg repeats one false source
premise, all verdicts agree, and the record asks to ACT. The gate must refuse until the
source premise is verified — however many legs agree. Red demo: mutation RG1 in
guard/mutation_harness.py waives the shared-premise verification and this gate must go
red.

Runs two ways: under pytest and standalone —
`python3 guard/tests/test_reconcile_gate.py` — printing the all-pass marker the mutation
harness anchors on.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard.reconcile_gate import gate, selftest  # noqa: E402

GATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reconcile_gate.py")
MARKER = "RECONCILE GATE HAS TEETH - ALL CHECKS PASSED"


def _record(verified, mechanism="supported", action="ACT"):
    return {"claims": [{
        "id": "c1", "action": action,
        "legs": [{"leg": "A", "verdict": "supported"},
                 {"leg": "B", "verdict": "supported"},
                 {"leg": "C", "verdict": "supported"}],
        "conclusion_verdict": "supported",
        "mechanism_verdict": mechanism,
        "premises": [{"id": "src-1", "shared": True, "verified": verified,
                      "verifier": "independent fetch" if verified else ""}]}]}


def _judged(judge, *args):
    """What gate(), or its selftest, returns. An absent conclusion_verdict that it looks up fails the check that
    asked, by its name. Any other exception ends the standalone run, so that the harness can tell them apart."""
    try:
        return judge(*args)
    except KeyError as exc:
        if exc.args != ("conclusion_verdict",):
            raise
        raise AssertionError("an ACT without a conclusion_verdict field was judged as if it had one") from None


def test_unanimous_act_on_unverified_shared_premise_is_refused():
    rc, out = gate(_record(verified=False))
    assert rc == 1, ("three legs repeating one unverified source premise cleared ACT — "
                     "correlated error laundered as confidence")
    assert any("R1" in ln and "correlated" in ln for ln in out), out


def test_verified_shared_premise_clears_act():
    rc, out = gate(_record(verified=True))
    assert rc == 0, "a verified shared premise must clear: %r" % out


def test_act_whose_mechanism_verdict_is_not_held_is_refused():
    rc, out = gate(_record(verified=True, mechanism="unproven"))
    assert rc == 1, "the reason must be judged separately from the answer"
    assert any("R2" in ln for ln in out), out


def test_act_missing_the_conclusion_verdict_field_is_unjudgeable():
    """Measured red: an ACT carrying mechanism_verdict and NO conclusion_verdict field at
    all returned (0, []). The contract requires BOTH, precisely so being accidentally
    right is distinguishable from having diagnosed correctly."""
    rec = _record(verified=True)
    del rec["claims"][0]["conclusion_verdict"]
    rc, out = _judged(gate, rec)
    assert rc == 2, "a required verdict field can be omitted and the ACT still ships"
    assert any("conclusion_verdict" in ln for ln in out), out


def test_act_with_premises_omitted_is_unjudgeable():
    rec = _record(verified=True)
    del rec["claims"][0]["premises"]
    rc, out = gate(rec)
    assert rc == 2, "an ACT with no premises recorded shipped as clean"
    assert any("premises is absent" in ln for ln in out), out


def test_act_listing_zero_shared_premises_is_refused():
    rec = _record(verified=True)
    rec["claims"][0]["premises"] = []
    rc, out = gate(rec)
    assert rc == 1, "an ACT listing no shared premise shipped, so a correlated-error ACT rides"
    assert any("R3" in ln for ln in out), out


def test_a_stringly_boolean_is_rejected_not_coerced():
    """`"verified": "false"` with `"verifier": "none"` returned rc=0: a quoted "false" is a
    non-empty string, and every truthiness test passes it."""
    rec = _record(verified=True)
    rec["claims"][0]["premises"] = [{"id": "src-1", "shared": True,
                                     "verified": "false", "verifier": "none"}]
    rc, out = gate(rec)
    assert rc == 2, "a stringly boolean was coerced into a positive"
    assert any("JSON boolean" in ln for ln in out), out


def test_a_malformed_element_is_reported_not_raised():
    """The contract advertises exit 2; the first draft raised AttributeError."""
    rc, out = gate({"claims": ["nope"]})
    assert rc == 2, "a malformed record must be CANNOT CHECK: %r" % out
    assert any("not an object" in ln for ln in out), out


def test_hold_is_not_blocked():
    rc, out = gate(_record(verified=False, action="HOLD"))
    assert rc == 0, "HOLD is already not acted on; blocking it is noise: %r" % out


def test_invalid_record_is_cannot_check():
    rc, out = gate({"claims": "not-a-list"})
    assert rc == 2, "an unreadable record must be loud, never green: %r" % out


def _printed(record):
    """(exit status, output) of the program itself for this record."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as fh:
        json.dump(record, fh)
        fh.flush()
        done = subprocess.run([sys.executable, GATE, fh.name], capture_output=True, text=True)
    return done.returncode, done.stdout


def test_a_record_that_acts_on_nothing_does_not_praise_its_claims():
    """It said that every acted claim carries verified premises, also when there was none."""
    hold = _record(verified=False, action="HOLD")["claims"][0]
    for claims in ([], [hold], [hold, hold]):
        rc, out = _printed({"claims": claims})
        assert rc == 0, "a record without an ACT is not refused: %r" % out
        assert out == "reconcile gate clean — nothing to judge: ACT on 0 of %d claims\n" % len(claims), out


def test_the_clean_line_counts_the_claims_it_judged():
    act, hold = (_record(verified=True, action=a)["claims"][0] for a in ("ACT", "HOLD"))
    rc, out = _printed({"claims": [act, hold, act]})
    assert rc == 0 and "every acted claim" in out and "2 of 3 claims" in out, out


def test_selftest_is_green():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _judged(selftest)
    assert rc == 0, "selftest red:\n" + buf.getvalue()


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except AssertionError as exc:
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, exc))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(MARKER)
