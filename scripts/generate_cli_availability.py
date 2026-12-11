#!/usr/bin/env python3
"""Regenerate the README CLI availability table from the authoritative model.

The table between the markers in README.md is generated, never hand-edited.
``tests/test_cli_availability_contract.py`` fails when it drifts.

    python3 scripts/generate_cli_availability.py [--check]
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from antness.cli.availability import COMMANDS

START = "<!-- BEGIN GENERATED CLI AVAILABILITY -->"
END = "<!-- END GENERATED CLI AVAILABILITY -->"


def render() -> str:
    rows = [
        "| Command | Status | Backing capability |",
        "|---|---|---|",
    ]
    for spec in COMMANDS:
        if spec.operation is not None:
            backing = f"`{spec.operation}`"
        elif spec.available:
            backing = "presentation-only"
        else:
            backing = "—"
        rows.append(f"| `antness {spec.name}` | {spec.status.value} | {backing} |")
    return "\n".join([START, "", *rows, "", END])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail instead of writing")
    arguments = parser.parse_args()

    readme = pathlib.Path(__file__).resolve().parents[1] / "README.md"
    text = readme.read_text(encoding="utf-8")
    if START not in text or END not in text:
        print(f"{readme}: generated CLI availability markers are missing", file=sys.stderr)
        return 1
    before, _, rest = text.partition(START)
    _, _, after = rest.partition(END)
    updated = before + render() + after
    if updated == text:
        return 0
    if arguments.check:
        print(f"{readme}: CLI availability table is out of date", file=sys.stderr)
        return 1
    readme.write_text(updated, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
