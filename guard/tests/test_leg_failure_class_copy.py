"""The monitor carries its own copy of guard/leg_failure_class.py, so that `tui/` also works alone.

A link would lead out of the package: a copy of `tui/` would lose the module. Two files can drift apart, and
the monitor would then judge refusals by older rules, so the bytes are compared here."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "guard" / "leg_failure_class.py"
COPY = REPO / "tui" / "fleet_tui" / "_leg_failure_class.py"


def test_the_monitor_has_the_guards_rules():
    assert not COPY.is_symlink(), f"{COPY.relative_to(REPO)} is a link; a copy of tui/ alone would lose it"
    assert COPY.read_bytes() == SOURCE.read_bytes(), (
        f"the files differ; run: cp {SOURCE.relative_to(REPO)} {COPY.relative_to(REPO)}")
