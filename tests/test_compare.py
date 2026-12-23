from copy import deepcopy

import pytest
import yaml

from telemetry_diff.compare import Change, compare, main, report

RECORDING = {
    "file_format": "definition/2",
    "attributes": [
        {"key": "model", "type": "string"},
        {"key": "tokens", "type": "int"},
        {"key": "host", "type": "string"},
    ],
    "spans": [
        {
            "type": "chat",
            "kind": "client",
            "attributes": [{"ref": "model"}, {"ref": "tokens"}],
        }
    ],
    "metrics": [
        {
            "name": "duration",
            "instrument": "histogram",
            "unit": "s",
            "attributes": [{"ref": "model"}],
        }
    ],
    "events": [{"name": "done", "attributes": [{"ref": "model"}]}],
}


def _remove_span_attribute(new):
    new["spans"][0]["attributes"].pop()


def _remove_metric_attribute(new):
    new["metrics"][0]["attributes"].clear()


def _rename_span(new):
    new["spans"][0]["type"] = "talk"


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        (lambda new: None, []),
        (_remove_span_attribute, ["span `chat`: attribute `tokens` removed"]),
        (_remove_metric_attribute, ["metric `duration`: attribute `model` removed"]),
        (_rename_span, ["span `chat` removed", "span `talk` added"]),
        (
            lambda new: new["spans"][0].update(kind="internal"),
            ["span `chat`: kind changed from `client` to `internal`"],
        ),
        (
            lambda new: new["metrics"][0].update(unit="ms"),
            ["metric `duration`: unit changed from `s` to `ms`"],
        ),
        (
            lambda new: new["metrics"][0].update(instrument="counter"),
            ["metric `duration`: instrument changed from `histogram` to `counter`"],
        ),
        (
            lambda new: new["attributes"][1].update(type="string"),
            ["attribute `tokens`: type changed from `int` to `string`"],
        ),
        (lambda new: new.pop("events"), ["event `done` removed"]),
        (lambda new: new["attributes"].pop(), ["resource attribute `host` removed"]),
    ],
)
def test_compare_reports_each_change_once(edit, expected):
    new = deepcopy(RECORDING)
    edit(new)
    assert [change.text for change in compare(RECORDING, new)] == expected


def test_additions_are_not_breaking():
    new = deepcopy(RECORDING)
    new["attributes"].append({"key": "extra", "type": "int"})
    new["spans"][0]["attributes"].append({"ref": "extra"})
    assert compare(RECORDING, new) == [
        Change("span `chat`: attribute `extra` added", breaking=False)
    ]


def test_report_puts_breaking_changes_first():
    text = report([Change("a removed", True), Change("b added", False)])
    assert text == (
        "## May break dashboards (1)\n\n- a removed\n\n## Added (1)\n\n- b added"
    )


def test_command_line(tmp_path, capsys):
    changed = deepcopy(RECORDING)
    changed["metrics"][0]["unit"] = "ms"
    old, new = tmp_path / "old", tmp_path / "new.yaml"
    old.mkdir()
    (old / "registry.yaml").write_text(yaml.safe_dump(RECORDING))
    new.write_text(yaml.safe_dump(changed))

    assert main(["compare", str(old), str(new)]) == 0
    assert "unit changed from `s` to `ms`" in capsys.readouterr().out
    assert main(["compare", str(old), str(new), "--fail-on-breaking"]) == 1
    assert main(["compare", str(old), str(old), "--fail-on-breaking"]) == 0


@pytest.mark.parametrize("content", ["hello", "attributes: []", "a: [", None])
def test_unreadable_recording_is_an_error(tmp_path, content):
    file = tmp_path / "bad.yaml"
    if content is not None:
        file.write_text(content)
    with pytest.raises(SystemExit) as error:
        main(["compare", str(file), str(file)])
    assert error.value.code == 2
