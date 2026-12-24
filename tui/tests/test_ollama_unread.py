"""An ollama that does not answer is not one that has no model loaded: HEALTH, `fleet status` and `fleet context` say so, in the words
of MODELS."""
import io
import json
import sys

import pytest

from fleet_tui.fleet_cli import __main__ as cli
from fleet_tui.models import HealthSnapshot
from fleet_tui.sources import cloud_legs, dispatch, health, jobs, modelstate
from fleet_tui.widgets.format import format_health, format_models

WORDS = "ollama did not answer: its loaded models are not known"
ANSWERS = {"down": None, "no list": '{"models": "x"}', "models null": '{"models": null}', "models a number": '{"models": 5}', "no object": "[]",
           "no JSON": "<html>", "none": '{"models": []}',
           "one": '{"models": [{"name": "big", "size": 9000000000, "size_vram": 9000000000}]}'}
UNREAD = ["down", "no list", "models null", "models a number", "no object", "no JSON"]


@pytest.fixture
def ollama(monkeypatch):
    """Sets what ollama answers on /api/ps, and whether a sidecar answers; nothing else is asked, and no program is run."""
    def answer(how, sidecar=False):
        def urlopen(url, timeout=None):
            if url.endswith("/api/ps") and ANSWERS[how] is not None:
                return io.BytesIO(ANSWERS[how].encode())
            if sidecar and url.endswith(":8336/v1/models"):
                return io.BytesIO(b'{"data": [{"id": "vision"}]}')
            raise OSError("connection refused")
        monkeypatch.setattr("urllib.request.urlopen", urlopen)
        monkeypatch.setattr(health, "_cache", {})
    monkeypatch.setattr(modelstate, "_sidecar_vram_mb", lambda port: 1024)
    monkeypatch.setattr(modelstate, "_sidecar_busy", lambda port: False)
    for name in ("read_fleet_doctor", "read_services", "read_gpu", "read_sensors", "read_stability", "read_disk"):
        monkeypatch.setattr(health, name, list if name == "read_gpu" else dict)
    monkeypatch.setattr(health, "read_reliability_tail", lambda: "")
    monkeypatch.setattr(health, "read_cpu_util", lambda: None)
    monkeypatch.setattr(jobs, "list_jobs", lambda: [])
    monkeypatch.setattr(dispatch, "recent", lambda: [])
    monkeypatch.setattr(cloud_legs, "cloud_snapshot", lambda dispatches: [])
    return answer


def _said(capsys, monkeypatch, verb, *flags):
    monkeypatch.setattr(sys, "argv", ["fleet", verb, *flags])
    cli.main()
    return capsys.readouterr().out


def _under(text, title, end):
    lines = text.split("\n")
    start = lines.index(title)
    return lines[start + 1:lines.index(end, start)]


@pytest.mark.parametrize("how", UNREAD)
def test_health_and_both_commands_say_that_ollama_did_not_answer(ollama, capsys, monkeypatch, how):
    ollama(how)
    assert health.read_ollama_ps().unread == 1 and health.OLLAMA_UNREAD == WORDS
    snap = health.snapshot()
    assert (snap.loaded, snap.loaded_unread) == ([], True)
    lines = format_health(snap).split("\n")
    assert f"[dim]{WORDS}[/]" in lines and not any(line.startswith("loaded:") for line in lines)   # before: "loaded: none"
    assert _under(_said(capsys, monkeypatch, "status"), "Loaded models:", "GPU usage:") == ["  " + WORDS]   # before: nothing
    assert _under(_said(capsys, monkeypatch, "context"), "### Loaded models", "### GPU usage") == ["- " + WORDS, ""]   # before: "- None"


def test_control_these_are_the_words_of_models(ollama, monkeypatch):
    ollama("down")
    monkeypatch.setattr(modelstate, "read_tags", lambda: [])   # ollama answered for the models on disk
    monkeypatch.setattr(modelstate, "read_gpu_util", lambda: 0)
    assert format_models(modelstate.list_models()) == f"[dim]{WORDS}[/]"


@pytest.mark.parametrize("how", UNREAD)
def test_a_sidecar_is_listed_above_these_words(ollama, capsys, monkeypatch, how):
    ollama(how, sidecar=True)
    lines = format_health(health.snapshot()).split("\n")
    at = next(n for n, line in enumerate(lines) if line.startswith("loaded: "))
    assert "vision (:8336)" in lines[at] and "1.0GB" in lines[at] and lines[at + 1] == f"[dim]{WORDS}[/]"
    assert _under(_said(capsys, monkeypatch, "status"), "Loaded models:", "GPU usage:") == ["  vision (:8336) (1.0 GB)", "  " + WORDS]
    assert _under(_said(capsys, monkeypatch, "context"), "### Loaded models", "### GPU usage") == ["- vision (:8336) (1.0 GB)", "- " + WORDS, ""]


@pytest.mark.parametrize("how,health_line,status,context", [
    ("none", "loaded: none", [], ["- None", ""]),
    ("one", "loaded: [magenta]big[/] 9.0GB", ["  big (9.0 GB)"], ["- big (9.0 GB)", ""])])
def test_control_an_ollama_that_answers_is_shown_as_before(ollama, capsys, monkeypatch, how, health_line, status, context):
    ollama(how)
    assert getattr(health.read_ollama_ps(), "unread", 0) == 0
    snap = health.snapshot()
    text = format_health(snap)
    assert health_line in text.split("\n") and "ollama" not in text and getattr(snap, "loaded_unread", False) is False
    assert _under(_said(capsys, monkeypatch, "status"), "Loaded models:", "GPU usage:") == status
    assert _under(_said(capsys, monkeypatch, "context"), "### Loaded models", "### GPU usage") == context


@pytest.mark.parametrize("how", sorted(ANSWERS))
@pytest.mark.parametrize("verb", ["status", "context"])
def test_control_the_json_of_both_commands_has_the_keys_it_had(ollama, capsys, monkeypatch, how, verb):
    ollama(how)
    answer = json.loads(_said(capsys, monkeypatch, verb, "--json"))
    assert answer["loaded_models"] == ([{"name": "big", "gb": 9.0}] if how == "one" else [])
    assert [key for key in answer if "loaded" in key or "ollama" in key] == ["loaded_models"]


def test_control_a_snapshot_made_without_the_new_field_says_none():
    assert "loaded: none" in format_health(HealthSnapshot()).split("\n")
    assert getattr(health.build_snapshot({}, [], {}), "loaded_unread", False) is False
