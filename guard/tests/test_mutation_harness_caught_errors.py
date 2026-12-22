"""Six mutations are caught by the check their claim names, five of them although the bug makes the code raise.

The check that asked goes red by its name. An error for any other reason still ends the guard in a traceback, and
the harness reports ERROR for it, not a caught mutation. The motion and the semantic guard need numpy.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mutation_harness as m  # noqa: E402

NUMPY = ("motion", "semantic")


def _judge(tmp_path, guard, path, old, new):
    """(verdict, output) of GUARD in a sandbox where OLD, which stands once in PATH, is NEW."""
    if guard in NUMPY:
        pytest.importorskip("numpy")
    for rel in m.FILES:
        text = Path(m.REPO, rel).read_text(encoding="utf-8")
        if rel == path:
            assert text.count(old) == 1
            text = text.replace(old, new)
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    rc, out = m.run_guard(str(tmp_path), guard)
    return m.classify(guard, rc, out)[0], out


@pytest.mark.parametrize("mid", ["MG5", "MG9", "MG10", "SS5", "RR2", "RG2"])
def test_the_named_check_catches_the_mutation(tmp_path, mid):
    mutation = next(x for x in m.MUTATIONS if x["id"] == mid)
    verdict, out = _judge(tmp_path, mutation["guard"], mutation["file"], mutation["old"], mutation["new"])
    assert verdict == "KILLED", out[-1500:]
    assert m.expected(mutation) and m.caught_by(mutation, out)[0] == "named", m.failed_checks(mutation["guard"], out)


OTHER = {
    "motion-another-error": ("motion", m.VM, "        dx, dy, resid, raw = motion_verdict(prev, g)\n",
                             "        dx, dy, resid, raw = motion_verdict(prev, g, None)\n", "TypeError"),
    "motion-nothing-returned": ("motion", m.VM, "        dx, dy, resid, raw = motion_verdict(prev, g)\n",
                                "        dx, dy, resid, raw = None\n", "TypeError"),
    "motion-a-name-that-is-gone": ("motion", m.VM, "        dx, dy, resid, raw = motion_verdict(prev, g)\n",
                                   "        dx, dy, resid, raw = no_verdict(prev, g)\n", "NameError"),
    # The words of the error that MG9 and MG10 raise, but both frames are there.
    "motion-the-same-words-in-the-sequence": ("motion", m.VM, "        dx, dy, resid, raw = motion_verdict(prev, g)\n",
                                              "        dx, dy, resid, raw = motion_verdict(prev, g)\n        None * raw\n",
                                              "TypeError: unsupported operand type(s) for *: 'NoneType' and 'float'"),
    # In the verdict too, but only when the sequence asks: a direct call ends the guard in any case.
    "motion-the-same-words-in-the-verdict": ("motion", m.VM, "    return dx, dy, resid, raw\n",
                                             "    if __import__('sys')._getframe(1).f_code.co_name == 'classify_sequence':\n"
                                             "        None * raw\n    return dx, dy, resid, raw\n",
                                             "TypeError: unsupported operand type(s) for *: 'NoneType' and 'float'"),
    "reader-another-value-error": ("reader", "guard/reader_record.py", "    except UnicodeDecodeError as exc:\n",
                                   "    except UnicodeDecodeError as exc:\n        raise ValueError('other')\n",
                                   "ValueError: other"),
    "reconcile-another-key": ("reconcile", "guard/reconcile_gate.py",
                              '        for field in VERDICT_FIELDS:\n            if field not in c:',
                              '        for field in VERDICT_FIELDS:\n            if c["other"] not in c:',
                              "KeyError: 'other'"),
}


@pytest.mark.parametrize("case", sorted(OTHER))
def test_control_an_error_for_another_reason_is_not_a_caught_mutation(tmp_path, case):
    *mutant, error = OTHER[case]
    verdict, out = _judge(tmp_path, *mutant)
    assert verdict == "ERROR" and error in out, out[-1500:]
