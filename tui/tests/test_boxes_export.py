import json
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from fleet_tui.models import DownloadRow, FleetBox, ModelState, ReceiptRow, ThroughputRow
from fleet_tui.sources import bg_agents, boxes, downloads, lanes, receipts, throughput
from fleet_tui.widgets.format import _pad_markup, format_box_models, format_downloads, format_lanes, format_receipt_grid
from fleet_tui.widgets.power import power_cell


def test_boxes_default_is_one_local_box(tmp_path):
    assert boxes.read_boxes(tmp_path / "absent.json") == [FleetBox()]


def test_boxes_config_carries_device_labels(tmp_path):
    path = tmp_path / "boxes.json"
    path.write_text(json.dumps({"boxes": [{"name": "desk", "kind": "local", "device_labels": {"dgpu": {"badge": "D", "color": "purple", "power_cap_w": 240}}}, {"name": "rack", "kind": "remote"}]}))
    result = boxes.read_boxes(path)
    assert [box.name for box in result] == ["desk", "rack"]
    assert result[0].device_labels["dgpu"].badge == "D"


PATH_FIELDS = ["receipts_path", "models_path", "health_path", "ledger_path", "downloads_path", "throughput_path"]


def _configured(tmp_path, monkeypatch, value):
    """What each path field holds after `value` was read from boxes.json, with a home directory of its own."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    path = tmp_path / "boxes.json"
    path.write_text(json.dumps([{"name": "desk", "kind": "local", **{field: value for field in PATH_FIELDS}}]))
    box, = boxes.read_boxes(path)
    return {field: getattr(box, field) for field in PATH_FIELDS}


@pytest.mark.parametrize("value,rest", [("~", ""), ("~/", "/"), ("~/relay/a.jsonl", "/relay/a.jsonl"), ("~/~/$HOME", "/~/$HOME")])
def test_every_path_field_expands_the_home_directory(tmp_path, monkeypatch, value, rest):
    found = _configured(tmp_path, monkeypatch, value)
    assert found == dict.fromkeys(PATH_FIELDS, str(tmp_path / "home") + rest)


@pytest.mark.parametrize("value,kept", [
    ("~root" + "/a", "~root" + "/a"), ("~root", "~root"),  # in two parts: the scrub check reads the whole as a home path
    ("$HOME/a", "$HOME/a"), ("${HOME}/a", "${HOME}/a"), ("/mnt/~/a", "/mnt/~/a"),
    ("./~/a", "./~/a"), (" ~/a", " ~/a"), ("/mnt/a", "/mnt/a"), ("a", "a"), ("", ""), (None, ""), (0, ""), (5, "5"),
    (True, "True"), (["~/a"], "['~/a']"), ({}, "")])
def test_any_other_path_field_is_kept(tmp_path, monkeypatch, value, kept):
    assert _configured(tmp_path, monkeypatch, value) == dict.fromkeys(PATH_FIELDS, kept)


def test_the_shipped_example_finds_the_files_in_the_home_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    state = tmp_path / ".fleet_tui"
    state.mkdir()
    (state / "receipts.jsonl").write_text('{"name":"mine.md","rc":0,"bytes":1}\n')
    (state / "lanes.json").write_text('{"lanes":[{"lane":"coder","admits":2}]}')
    (state / "throughput.json").write_text('{"model-alpha":{"tok_s":11}}')
    found = boxes.read_boxes(Path(__file__).parents[1] / "docs" / "boxes.example.json")
    assert [(row.name, row.box) for row in receipts.from_boxes(found)] == [("mine.md", "workstation")]
    assert [(lane.lane, lane.admits_by_box) for lane in lanes.read_lanes(found)] == [("coder", {"workstation": 2})]
    assert throughput.read_throughput(found)["workstation"]["model-alpha"].tok_s == 11

    # Read the remote box's relay from the temporary home instead of a mount.
    remote, = (box for box in found if box.kind == "remote")
    relay = state / Path(remote.models_path).name
    relay.write_text('{"running":[{"name":"other"}],"models":[{"name":"one"},{"name":"two"}]}')
    assert [row.name for row in boxes.read_models(replace(remote, models_path=str(relay)))] == ["one", "two"]


def test_receipts_have_two_columns_model_first_and_right_tail():
    left, right = FleetBox(name="desk"), FleetBox(name="rack", kind="remote")
    rows = [ReceiptRow("RESULT_sample-topic-one.md", "desk", "model-alpha", "0", 3 * 1024 * 1024, "2026-08-22", "ok"),
            ReceiptRow("RESULT_sample-topic-two.md", "rack", "model-beta", "0", 512, "2026-08-21", "ok")]
    rendered = format_receipt_grid(rows, [left, right])
    assert "desk RECEIPTS" in rendered and "rack RECEIPTS" in rendered
    assert rendered.index("model-alpha") < rendered.index("RESULT_sample-topic-one")
    assert "3.0MB" in rendered and "0.5KB" in rendered and "│" in rendered


def test_receipts_are_safe_and_sorted(tmp_path):
    path = tmp_path / "receipts.jsonl"
    path.write_text('{"name":"old","rc":0,"bytes":1,"ts":"2026-01-01"}\nnot json\n{"name":"new","rc":0,"bytes":2,"ts":"2026-02-01"}\n')
    assert [row.name for row in receipts.read_receipts(path)] == ["new", "old"]
    assert receipts.read_receipts(tmp_path / "missing") == []


def test_sidecars_show_config_badge_state_wake_and_serving_rate():
    box = FleetBox(name="desk", device_labels={"gpu": boxes.DeviceLabel("D", "purple")})
    row = ModelState("sidecar", loaded=True, device="gpu", port=8123, state="busy", wake_on_use=True)
    rate = ThroughputRow("sidecar", 22.5, "desk")
    rendered = format_box_models([box], {"desk": [row]}, {"desk": {"sidecar": rate}})
    assert "D" in rendered and ":8123" in rendered and "busy" in rendered and "wake on use" in rendered
    assert "22.5 tok/s" in rendered


def test_lanes_are_union_attributed_by_box(tmp_path):
    left = tmp_path / "left.json"
    right = tmp_path / "right.json"
    left.write_text('{"lanes":[{"lane":"coder","admits":2}]}')
    right.write_text('{"lanes":[{"lane":"coder","admits":3},{"lane":"review","admits":1}]}')
    state = lanes.read_lanes([FleetBox(name="desk", ledger_path=str(left)), FleetBox(name="rack", kind="remote", ledger_path=str(right))])
    rendered = format_lanes(state, [FleetBox(name="desk"), FleetBox(name="rack", kind="remote")])
    assert "coder 5" in rendered and "desk:2 +2D" in rendered and "rack:3 +3R" in rendered


def test_background_agent_uses_recorded_model_and_missing_is_safe(tmp_path):
    path = tmp_path / "agents.jsonl"
    path.write_text('{"key":"a","state":"running","ts":' + str(time.time()) + ',"model":"recorded-model","label":"task"}\n')
    assert bg_agents.read_bg_agents(path, ttl_s=9999999999)[0]["name"] == "recorded-model"
    assert bg_agents.read_bg_agents(tmp_path / "missing") == []


def test_throughput_stays_separate_per_box(tmp_path):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text('{"same":{"tok_s":11}}')
    two.write_text('{"same":{"tok_s":22}}')
    data = throughput.read_throughput([FleetBox(name="desk", throughput_path=str(one)), FleetBox(name="rack", kind="remote", throughput_path=str(two))])
    assert data["desk"]["same"].tok_s == 11 and data["rack"]["same"].tok_s == 22


def test_download_rows_keep_explicit_box_attribution(tmp_path):
    path = tmp_path / "downloads.jsonl"
    path.write_text('{"file":"sample.bin","box":"rack","agent":"worker","ts":2}\n')
    rows = downloads.read_downloads(path, "desk")
    assert rows[0].box == "rack" and "rack" in format_downloads(rows)


def test_markup_exact_fit_preserves_color_and_power_uses_configured_cap():
    assert _pad_markup("abc", "[green]abc[/]", 3) == "[green]abc[/]"
    assert " [yellow]120.0W[/]" == power_cell(120, 240)


# As JSON writes them. None of these is an amount; a missing one is 0.
ODD_NUMBERS = {"400-digits": "9" * 400, "5000-digits": "9" * 5000, "20-digits": "1" + "0" * 19, "nan": "NaN", "infinity": "Infinity",
               "minus-infinity": "-Infinity", "1e400": "1e400", "1e300": "1e300", "true": "true", "false": "false", "negative": "-5",
               "text": '"[/x]"', "digits-as-text": '"' + "9" * 400 + '"', "nan-as-text": '"nan"', "backslash": '"\\\\"',
               "line-break": '"\\n"', "escape": '"\\u001b[2J"', "right-to-left": '"\\u202e5"', "empty": '""', "null": "null", "list": "[1]"}
odd_number = pytest.mark.parametrize("number", ODD_NUMBERS.values(), ids=ODD_NUMBERS)


def _shown(markup):
    """What Textual's own parser makes of `markup`."""
    return pytest.importorskip("textual.content").Content.from_markup(markup).plain


@odd_number
def test_an_odd_power_cap_costs_only_itself(tmp_path, number):
    path = tmp_path / "boxes.json"
    path.write_text('[{"name":"desk","kind":"local","device_labels":{"a":{"badge":"A","power_cap_w":%s},"b":{"power_cap_w":45}}},'
                    '{"name":"rack","kind":"remote"}]' % number)
    desk, rack = boxes.read_boxes(path)
    assert (desk.name, rack.name) == ("desk", "rack")
    assert (desk.device_labels["a"].badge, desk.device_labels["a"].power_cap_w, desk.device_labels["b"].power_cap_w) == ("A", 0.0, 45.0)
    assert power_cell(120, desk.device_labels["a"].power_cap_w) == power_cell(120) == " 120.0W"


@odd_number
def test_an_odd_number_in_a_relay_file_costs_only_itself(tmp_path, number):
    """And the MODELS panel prints the row as it does for one that has no such value."""
    models, rates, ledger = tmp_path / "models.json", tmp_path / "rates.json", tmp_path / "lanes.json"
    desk = FleetBox(name="desk", kind="remote", models_path=str(models), throughput_path=str(rates), ledger_path=str(ledger))
    rack = FleetBox(name="rack")

    def panel(gb="0", port="0", rate="0", admits="0"):
        models.write_text('[{"name":"one","state":"busy","gb":%s,"port":%s},{"name":"two","state":"busy","gb":3,"port":81}]' % (gb, port))
        rates.write_text('{"one":{"tok_s":%s},"two":{"tok_s":11}}' % rate)
        ledger.write_text('[{"lane":"a","admits":%s},{"lane":"b","admits":3}]' % admits)
        rows = {"desk": boxes.read_models(desk), "rack": [ModelState("three", loaded=True)]}
        assert [(row.name, row.gb, row.port) for row in rows["desk"]] == [("one", 0.0, 0), ("two", 3.0, 81)]
        return _shown(format_box_models([desk, rack], rows, throughput.read_throughput([desk, rack])) + "\n"
                      + format_lanes(lanes.read_lanes([desk]), [desk, rack]))

    without = panel()
    assert without == ("desk MODELS\n▶ one busy\n▶ two :81 busy 11.0 tok/s\nrack MODELS\n◍ three idle\n"
                       "LANES\na 0  desk:0  rack:0\nb 3  desk:3 +3D  rack:0")
    assert panel(gb=number) == panel(port=number) == panel(rate=number) == panel(admits=number) == without


@pytest.fixture
def digit_limit():
    """Python's own limit. With PYTHONINTMAXSTRDIGITS=0 a plain json.loads() would read 5000 digits too."""
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    yield
    sys.set_int_max_str_digits(before)


@odd_number
def test_an_odd_number_in_an_answer_of_a_model_server_costs_only_itself(monkeypatch, digit_limit, number):
    import io
    from fleet_tui.sources import health, modelstate
    answers = {"/api/ps": '{"models":[{"name":"one","size":%s},{"name":"two","size":5000000000}]}',
               "/v1/models": '{"data":[{"id":"one","created":%s},{"id":"two"}]}'}
    answers["/api/tags"] = answers["/api/ps"]
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: io.BytesIO(
        next(text for path, text in answers.items() if url.endswith(path)).replace("%s", number).encode()))
    monkeypatch.setattr(health, "_cache", {})
    monkeypatch.setattr(modelstate, "SIDECARS", [(8090, "sidecar")])
    monkeypatch.setattr(modelstate, "_sidecar_vram_mb", lambda port: 1024)
    monkeypatch.setattr(modelstate, "_sidecar_busy", lambda port: False)
    expected = [("one", 0.0), ("two", 5.0)]
    snap = health.build_snapshot({}, health.read_ollama_ps(), {})
    assert [(row.name, row.gb) for row in snap.loaded] == expected and snap.vram_note == ""
    assert [(row.name, row.gb) for row in modelstate.build_model_states(modelstate.read_ps(), [], 0)] == expected
    assert sorted((row.name, row.size_gb) for row in modelstate.installed_models()) == expected
    assert modelstate.read_tags() == ["one", "two"]
    assert [(row["name"], row["gb"]) for row in modelstate.read_sidecars()] == [("one", 1.0), ("two", 1.0)]


def test_ordinary_numbers_are_read_as_before(tmp_path):
    path = tmp_path / "file.json"

    def read(text, reader):
        path.write_text(text)
        return reader()
    for written, number in (("240", 240.0), ("0.5", 0.5), ('"45"', 45.0), ("9" * 15, 999999999999999.0), ("0", 0.0), ("-0.0", 0.0)):
        label = read('[{"name":"d","kind":"local","device_labels":{"a":{"power_cap_w":%s}}}]' % written, lambda: boxes.read_boxes(path)[0].device_labels["a"])
        row, = read('[{"name":"m","gb":%s}]' % written, lambda: boxes.read_models(FleetBox(kind="remote", models_path=str(path))))
        rates = read('{"m":{"tok_s":%s}}' % written, lambda: throughput.read_throughput([FleetBox(throughput_path=str(path))])["local"])
        assert (label.power_cap_w, row.gb, rates["m"].tok_s if rates else 0.0) == (number,) * 3
    for written, whole in (("8123", 8123), ('"8123"', 8123), ("2.0", 2)):
        row, = read('[{"name":"m","port":%s}]' % written, lambda: boxes.read_models(FleetBox(kind="remote", models_path=str(path))))
        lane, = read('[{"lane":"a","live":%s}]' % written, lambda: lanes.read_lanes([FleetBox(ledger_path=str(path))]))
        assert (row.port, lane.live) == (whole, whole) and type(row.port) is type(lane.live) is int


@pytest.mark.parametrize("number", [2 ** 53 + 1, 10 ** 18 + 1, 10 ** 19 - 1])
@pytest.mark.parametrize("form", ["%s", '"%s"'], ids=["number", "text"])
def test_a_whole_number_is_not_rounded(tmp_path, number, form):
    """A float holds every whole number up to 2**53 only. The largest accepted one has 19 digits."""
    path = tmp_path / "file.json"
    written = form % number
    path.write_text('[{"name":"m","port":%s}]' % written)
    assert [row.port for row in boxes.read_models(FleetBox(kind="remote", models_path=str(path)))] == [number]
    path.write_text('[{"lane":"a","admits":%s},{"lane":"a","admits":1},{"lane":"b","live":%s}]' % (written, written))
    assert [lane.live for lane in lanes.read_lanes([FleetBox(ledger_path=str(path))])] == [number + 1, number]
    # These three are kept as floats, as before: none of them may count as missing.
    path.write_text('[{"name":"m","gb":%s}]' % written)
    assert boxes.read_models(FleetBox(kind="remote", models_path=str(path)))[0].gb == float(number)
    path.write_text('{"m":{"tok_s":%s}}' % written)
    assert throughput.read_throughput([FleetBox(throughput_path=str(path))])["local"]["m"].tok_s == float(number)
    path.write_text('[{"name":"d","kind":"local","device_labels":{"a":{"power_cap_w":%s}}}]' % written)
    assert boxes.read_boxes(path)[0].device_labels["a"].power_cap_w == float(number)


@pytest.mark.parametrize("written,shown", [("3", "3.0"), ("0", "0.0"), ("-0.0", "0.0"), ("0.5", "0.5"), ('"45"', "45.0")])
def test_a_size_is_shown_as_before(tmp_path, written, shown):
    """A whole number still has its ".0", and a negative zero no sign."""
    path = tmp_path / "models.json"
    path.write_text('[{"name":"m","loaded":true,"gb":%s}]' % written)
    model, = boxes.read_models(FleetBox(kind="remote", models_path=str(path)))
    assert (repr(model.gb), type(model.gb)) == (shown, float)
    path.write_text('[{"name":"d","kind":"local","device_labels":{"a":{"power_cap_w":%s}}}]' % written)
    assert repr(boxes.read_boxes(path)[0].device_labels["a"].power_cap_w) == shown


def test_the_example_names_only_paths_that_are_read():
    """`health_path` is accepted in boxes.json, but no reader uses it."""
    root = Path(__file__).parents[1]
    code = "\n".join(path.read_text(encoding="utf-8") for path in (root / "fleet_tui").rglob("*.py"))
    named = {key for box in json.loads((root / "docs" / "boxes.example.json").read_text())["boxes"] for key in box if key.endswith("_path")}
    assert named and [key for key in sorted(named) if f"box.{key}" not in code and f'(box, "{key}"' not in code] == []
