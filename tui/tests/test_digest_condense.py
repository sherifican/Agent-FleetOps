"""fleet digest: what the model makes of the facts replaces them only if it is a whole answer. No model is asked."""
import io
import json

import pytest

from fleet_tui.fleet_cli import digest

RAW = "=== Fleet fleet state (24h) ===\nservices DOWN: hermes"


def _condense(monkeypatch, reply):
    monkeypatch.setattr(digest.urllib.request, "urlopen", lambda request, timeout: io.BytesIO(json.dumps(reply).encode()))
    return digest.condense(RAW)


def test_a_digest_that_was_cut_is_not_used(monkeypatch):
    """It was printed and sent, and the lines after the cut were missing without a word."""
    assert _condense(monkeypatch, {"message": {"content": "all is"}, "done_reason": "length"}) == RAW


@pytest.mark.parametrize("end", [{}, {"done_reason": "stop"}], ids=str)
def test_control_a_whole_digest_is_used(monkeypatch, end):
    assert _condense(monkeypatch, {"message": {"content": "hermes is down"}, **end}) == "hermes is down"


@pytest.mark.parametrize("message", [None, {}, {"content": ""}, {"content": " \n"}, {"content": ["x"]}], ids=repr)
def test_control_without_an_answer_the_facts_stay(monkeypatch, message):
    assert _condense(monkeypatch, {"message": message, "done_reason": "stop"}) == RAW
