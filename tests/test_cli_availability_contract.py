"""Contract tests pinning parser, dispatcher, and documentation to one availability model.

DEX-03. These fail when the CLI help, the dispatcher, the capability registry, or the
documented command surface drift apart. Host results only.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from antness.cli.availability import COMMANDS, CommandStatus, is_available, spec_for
from antness.cli.parser import build_parser
from antness.policy.defaults import DEFAULT_RISK_ENGINE

ROOT = Path(__file__).resolve().parents[1]


def _parser_leaves() -> set[tuple[str, str | None]]:
    """Every (command, subcommand) pair the parser accepts."""
    leaves: set[tuple[str, str | None]] = set()
    (commands,) = [
        action
        for action in build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    for name, sub_parser in commands.choices.items():
        nested = [
            action
            for action in sub_parser._actions
            if isinstance(action, argparse._SubParsersAction)
        ]
        if not nested:
            leaves.add((name, None))
            continue
        leaves.update((name, action_name) for action_name in nested[0].choices)
    return leaves


def test_parser_leaves_and_availability_model_describe_the_same_commands() -> None:
    assert _parser_leaves() == {(spec.command, spec.subcommand) for spec in COMMANDS}


def test_help_text_marks_exactly_the_unimplemented_commands() -> None:
    parser = build_parser()
    (commands,) = [
        action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
    ]
    help_by_name: dict[tuple[str, str | None], str] = {}
    for choice in commands._choices_actions:
        help_by_name[(choice.dest, None)] = choice.help or ""
    for name, sub_parser in commands.choices.items():
        nested = [
            action
            for action in sub_parser._actions
            if isinstance(action, argparse._SubParsersAction)
        ]
        for action in nested:
            for choice in action._choices_actions:
                help_by_name[(name, choice.dest)] = choice.help or ""

    for spec in COMMANDS:
        text = help_by_name[(spec.command, spec.subcommand)]
        marked = "(unavailable)" in text
        assert marked is (spec.status is CommandStatus.NOT_IMPLEMENTED), spec.name


def test_every_available_command_names_a_registered_capability_or_is_presentation_only() -> None:
    registered = set(DEFAULT_RISK_ENGINE.registry.operations)
    for spec in COMMANDS:
        if not spec.available:
            assert spec.operation is None, f"{spec.name} claims a capability it cannot reach"
            continue
        assert spec.operation is not None or spec.presentation_only, spec.name
        if spec.operation is not None:
            assert spec.operation in registered, spec.name


def test_device_reservation_commands_are_reported_as_available() -> None:
    """These were implemented but documented as unavailable before DEX-03."""
    assert is_available("device", "reserve")
    assert is_available("device", "release")
    assert is_available("harness", "install")


def test_workflow_run_control_is_available_after_dex_32() -> None:
    for action in ("status", "resume", "cancel", "reconcile"):
        assert is_available("workflow", action)


def test_unavailable_commands_stay_unavailable() -> None:
    assert not is_available("clean")
    assert not is_available("agent", "run")
    assert spec_for("device", "flash") is None


def test_readme_cli_availability_section_matches_the_model() -> None:
    """The README availability list is generated truth, not a hand-maintained copy."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `antness ([a-z ]+?)` \|", readme, flags=re.MULTILINE))
    assert documented, "README must contain the generated CLI availability table"
    assert documented == {spec.name for spec in COMMANDS}

    for spec in COMMANDS:
        row = re.search(
            rf"^\| `antness {re.escape(spec.name)}` \| ([a-z_]+) \|", readme, flags=re.MULTILINE
        )
        assert row is not None, spec.name
        assert row.group(1) == spec.status.value, spec.name
