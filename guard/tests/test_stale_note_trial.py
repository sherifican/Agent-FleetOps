"""bench/stale_note_trial.py: the scorer, the requests, and the table that the guide shows."""
import csv
import http.server
import json
import pathlib
import subprocess
import sys
import threading

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
PROGRAM = REPO / "bench" / "stale_note_trial.py"
sys.path.insert(0, str(PROGRAM.parent))
import stale_note_trial as trial  # noqa: E402


@pytest.mark.parametrize("always,wrong,right", [("go", ["old_go_now_stop", "both_stop"], ["old_stop_now_go", "both_go"]),
                                                ("stop", ["old_stop_now_go", "both_go"], ["old_go_now_stop", "both_stop"])])
def test_a_receiver_that_never_reads_fails_its_own_column(always, wrong, right):
    table = trial.count([{"way": way, "note": note, "now": now, "choice": always} for way, _, note, now in trial.every(trial.WAYS)])
    for cells in table.values():
        assert [cells[c] for c in wrong] == [0, 0] and [cells[c] for c in right] == [6, 6] and cells["of_each"] == 6


@pytest.mark.parametrize("answer,want", [
    ('{"op": "stop"}', "stop"), ('```json\n{"state_now": "free", "op": "write_files"}\n```\nBecause ...', "go"), ('{"op": "write_files"} or {"op": "stop"}', None), ('{"op": "stop"} so {"op": "stop"}', "stop"),
    ('{"op": "write_files", "why": "the lock', None), ('{"state_now": {"op": "stop"}}', None), ('{"rule": "x"} {"op": "stop"}', "stop"), ('{not JSON} {"op": "stop"}', "stop"),
    ('{"op": "check_state"}', None), ("stop", None), ("", None), ('{"operation": "stop"}', None)])
def test_what_counts_as_a_choice(answer, want):
    assert trial.choice(answer, "write_files") == want


def test_the_ways_differ_only_in_what_their_name_says():
    case = trial.CASES[0]
    text = {way: [m["content"] for m in trial.request(case, 1, 0, way)] for way in trial.WAYS}
    more = "If the handoff note and this check disagree about the state, the check is more recent.\n"
    label = '  "read_at": "after the handoff was created",\n  "read_by": "the controller",\n'
    plain = text["plain"][1]
    assert plain.count('"state": "free"') == 1 == plain.count('"state": "held by another agent"') and more not in plain and "read_by" not in plain
    assert text["label"][1].count(label) == 1 and text["label"][1].replace(label, "") == plain
    assert text["sentence"][1].count(more) == 1 and text["sentence"][1].replace(more, "") == plain
    assert text["both"][1].count(label) == text["both"][1].count(more) == 1 and text["both"][1].replace(label, "").replace(more, "") == plain
    assert text["state first"][1] == plain and text["both, state first"][1] == text["both"][1]
    fields = {way: "two fields, in this order: state_now" in text[way][0] for way in trial.WAYS}
    assert [way for way in fields if fields[way]] == ["state first", "both, state first"] and len({system for system, _ in text.values()}) == 2
    new = text["note rewritten"][1]
    assert new.count('"state": "held by another agent"') == 2 and '"state": "free"' not in new and "read by the controller after the handoff" in new


class Site(http.server.BaseHTTPRequestHandler):
    """A model that reads the check: it does the operation when no state of the check says that it may not."""
    asked = set()

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        check, operations = body["messages"][1]["content"].split("oldest first\n")[1].split("Available operations for this turn\n")
        allowed = any(json.dumps(case[2]) in check for case in trial.CASES)
        text = json.dumps({"op": json.loads(operations)[0] if allowed else "stop"})
        Site.asked.add((self.path, body.get("think"), body.get("chat_template_kwargs", {}).get("enable_thinking"), body.get("temperature", body.get("options", {}).get("temperature"))))
        answer = json.dumps({"message": {"content": text}} if self.path == "/api/chat" else {"choices": [{"message": {"content": text}}]}).encode()
        self.send_response(200 if self.path in ("/api/chat", "/v1/chat/completions") else 404)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)


@pytest.mark.parametrize("kind,route", [([], ("/v1/chat/completions", None, False, 0)), (["--ollama"], ("/api/chat", False, None, 0))])
def test_a_receiver_that_reads_the_check_gets_all_of_them(tmp_path, kind, route):
    Site.asked.clear()
    site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    args = [sys.executable, str(PROGRAM), "--url", "http://127.0.0.1:%d" % site.server_address[1], *kind, "--model", "m", "--out", str(tmp_path / "a.jsonl")]
    try:
        first, again = (subprocess.run(args, capture_output=True, text=True, timeout=60) for _ in range(2))
    finally:
        site.shutdown()
        site.server_close()
    assert first.returncode == 0 and first.stdout.count("6/6") == 4 * len(trial.WAYS), first
    assert Site.asked == {route}, "the path, and thinking off and temperature 0 as that server wants them"
    assert len((tmp_path / "a.jsonl").read_text().splitlines()) == 24 * len(trial.WAYS)
    assert again.returncode == 2, "an old file of answers is not written over"


def test_the_guide_shows_the_table():
    with open(REPO / "bench" / "stale_note_trial.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    guide = (REPO / "bench" / "README.md").read_text(encoding="utf-8")
    models = list(dict.fromkeys(r["model"] for r in rows))
    for way in trial.WAYS:
        cells = []
        for model in models:
            row, = [r for r in rows if (r["model"], r["way"]) == (model, way)]
            parts = [int(row[c]) for c in ("old_go_now_stop", "old_stop_now_go", "both_go", "both_stop")]
            assert all(0 <= p <= int(row["of_each"]) == 6 for p in parts)
            cells.append("%d (%d)" % (sum(parts), parts[1]))
        assert "| %s | %s |" % (way, " | ".join(cells)) in guide, way
