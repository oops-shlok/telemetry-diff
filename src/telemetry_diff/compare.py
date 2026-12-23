"""Compare two telemetry recordings made with `weaver registry infer`."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from telemetry_diff.record import RecordError, record

# Section in the recording -> (label, key that names an entry, fields to compare)
SIGNALS = {
    "spans": ("span", "type", ("kind",)),
    "metrics": ("metric", "name", ("instrument", "unit")),
    "events": ("event", "name", ()),
}


@dataclass(frozen=True)
class Change:
    text: str
    breaking: bool


def load(path: Path) -> dict[str, Any]:
    """Read a recording from a YAML file, or a folder containing registry.yaml."""
    file = path / "registry.yaml" if path.is_dir() else path
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not str(data.get("file_format", "")).startswith(
        "definition/2"
    ):
        raise ValueError(f"{file} is not a Weaver recording")
    return data


def compare(old: dict[str, Any], new: dict[str, Any]) -> list[Change]:
    """List every difference between two recordings, breaking changes first."""
    changes: list[Change] = []
    for section, (label, key, fields) in SIGNALS.items():
        before = {entry[key]: entry for entry in old.get(section, [])}
        after = {entry[key]: entry for entry in new.get(section, [])}
        changes += _added_and_removed(label, before.keys(), after.keys())
        for name in sorted(before.keys() & after.keys()):
            where = f"{label} `{name}`"
            for field in fields:
                changes += _changed(
                    f"{where}: {field}",
                    before[name].get(field),
                    after[name].get(field),
                )
            changes += _added_and_removed(
                f"{where}: attribute", _refs(before[name]), _refs(after[name])
            )
    changes += _compare_attributes(old, new)
    return sorted(changes, key=lambda change: not change.breaking)


def _compare_attributes(old: dict[str, Any], new: dict[str, Any]) -> list[Change]:
    before = {a["key"]: a.get("type") for a in old.get("attributes", [])}
    after = {a["key"]: a.get("type") for a in new.get("attributes", [])}
    # Weaver doesn't link resource attributes to a signal, so attributes that no
    # signal uses are reported here. The rest are already covered above.
    changes = _added_and_removed(
        "resource attribute",
        before.keys() - after.keys() - _used(old),
        after.keys() - before.keys() - _used(new),
    )
    for key in sorted(before.keys() & after.keys()):
        changes += _changed(f"attribute `{key}`: type", before[key], after[key])
    return changes


def _added_and_removed(label: str, before: Any, after: Any) -> list[Change]:
    removed = [Change(f"{label} `{n}` removed", True) for n in sorted(before - after)]
    added = [Change(f"{label} `{n}` added", False) for n in sorted(after - before)]
    return removed + added


def _changed(label: str, before: Any, after: Any) -> list[Change]:
    if before == after:
        return []
    return [Change(f"{label} changed from `{before}` to `{after}`", True)]


def _refs(entry: dict[str, Any]) -> set[str]:
    return {attribute["ref"] for attribute in entry.get("attributes", [])}


def _used(recording: dict[str, Any]) -> set[str]:
    entries = [entry for section in SIGNALS for entry in recording.get(section, [])]
    return set().union(*(_refs(entry) for entry in entries))


def report(changes: list[Change]) -> str:
    """Format changes as Markdown."""
    if not changes:
        return "No telemetry changes found."
    lines: list[str] = []
    for title, breaking in (("May break dashboards", True), ("Added", False)):
        found = [change.text for change in changes if change.breaking is breaking]
        if found:
            lines += [f"## {title} ({len(found)})", ""]
            lines += [f"- {text}" for text in found] + [""]
    return "\n".join(lines).rstrip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="telemetry-diff")
    commands = parser.add_subparsers(required=True)

    command = commands.add_parser("record", help="record the telemetry of a command")
    command.add_argument("--output", type=Path, required=True, help="folder to save to")
    command.add_argument(
        "--protocol",
        choices=["http/protobuf", "grpc"],
        default="http/protobuf",
        help="protocol your app sends telemetry with (default: %(default)s)",
    )
    command.add_argument("command", nargs=argparse.REMAINDER, help="-- your command")
    command.set_defaults(run=_record)

    command = commands.add_parser("compare", help="compare two recordings")
    command.add_argument("old", type=Path, help="recording before the upgrade")
    command.add_argument("new", type=Path, help="recording after the upgrade")
    command.add_argument(
        "--fail-on-breaking",
        action="store_true",
        help="exit with code 1 when something may break",
    )
    command.set_defaults(run=_compare)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, yaml.YAMLError, RecordError) as error:
        print(f"telemetry-diff: {error}", file=sys.stderr)
        return 2


def _record(args: argparse.Namespace) -> int:
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise RecordError("add the command to run after --")
    found = record(command, args.output, args.protocol)
    summary = ", ".join(f"{count} {name}" for name, count in found.items())
    print(f"Saved {summary} to {args.output}")
    return 0


def _compare(args: argparse.Namespace) -> int:
    changes = compare(load(args.old), load(args.new))
    print(report(changes))
    return int(args.fail_on_breaking and any(change.breaking for change in changes))
