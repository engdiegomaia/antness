"""Contracts for CLI command registration, argument placement, and unavailable tools."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

from antness.cli.app import main
from antness.cli.exit_codes import ExitCode, for_status
from antness.cli.parser import build_parser, parse_args


class _TerminalBuffer(io.StringIO):
    def isatty(self) -> bool:
        return True


class CliParserTests(unittest.TestCase):
    def test_documented_command_surface_parses(self) -> None:
        cases = (
            ("init",), ("setup",), ("doctor",), ("project", "inspect"),
            ("project", "validate"), ("build",), ("clean",), ("test",),
            ("flash",), ("monitor",), ("debug",), ("device", "list"),
            ("device", "inspect", "target-1"), ("device", "reserve", "target-1"),
            ("device", "release", "lease-1"), ("agent", "list"),
            ("agent", "run", "inspect the project"), ("agent", "resume", "session-1"),
            ("agent", "status", "session-1"), ("agent", "cancel", "session-1"),
            ("skill", "list"), ("skill", "inspect", "firmware-engineer"),
            ("skill", "install", "firmware-engineer"), ("skill", "validate"),
            ("workflow", "list"), ("workflow", "plan", "checks"),
            ("workflow", "run", "checks"), ("workflow", "status"),
            ("workflow", "resume"), ("workflow", "cancel"),
            ("context", "index"), ("context", "search", "register map"),
            ("context", "inspect"), ("mcp", "serve"), ("harness", "detect"),
            ("harness", "install"), ("harness", "validate"),
            ("evidence", "list"), ("evidence", "inspect", "ev-1"),
            ("evidence", "export", "ev-1"), ("report",),
        )
        for command in cases:
            with self.subTest(command=command):
                args = parse_args(command)
                self.assertEqual(args.command, command[0])

    def test_help_marks_registered_unimplemented_commands(self) -> None:
        help_text = build_parser().format_help()

        self.assertIn("Flash a configured target (unavailable)", help_text)
        self.assertIn("(unavailable)", help_text)
        self.assertIn("report", help_text)
        command_parser = build_parser()
        command_action = next(action for action in command_parser._actions if action.dest == "command")
        device_parser = command_action.choices["device"]
        skill_parser = command_action.choices["skill"]
        device_actions = next(
            action for action in device_parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        skill_actions = next(
            action for action in skill_parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        harness_parser = command_action.choices["harness"]
        harness_actions = next(
            action for action in harness_parser._actions if isinstance(action, argparse._SubParsersAction)
        )
        self.assertNotIn("(unavailable)", device_actions.choices["list"].format_help())
        self.assertNotIn("(unavailable)", skill_actions.choices["validate"].format_help())
        self.assertNotIn("(unavailable)", harness_actions.choices["detect"].format_help())

    def test_global_options_work_before_and_after_leaf_commands(self) -> None:
        before = parse_args(("--project", "/tmp/a", "project", "inspect", "--format", "json"))
        after = parse_args(("build", "--project", "/tmp/a", "--track", "mcu", "--format", "json"))
        nested = parse_args(("workflow", "run", "ci", "--project", "/tmp/a", "--dry-run"))

        self.assertEqual((before.project, before.format), ("/tmp/a", "json"))
        self.assertEqual((after.project, after.track, after.format), ("/tmp/a", "mcu", "json"))
        self.assertEqual((nested.project, nested.subcommand, nested.dry_run), ("/tmp/a", "run", True))

    def test_unimplemented_command_is_explicit_and_machine_readable(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", ["antness", "--format", "json", "flash"]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            result = main()

        self.assertEqual(result, ExitCode.UNAVAILABLE)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(
            json.loads(stdout.getvalue()),
            {
                "operation": "flash",
                "status": "unavailable",
                "message": "This capability is not implemented in this SDK version.",
                "validated_on": "host",
            },
        )

    def test_project_validate_is_an_actual_operation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stdout = io.StringIO()
            with (
                patch.object(sys, "argv", ["antness", "project", "validate", "--project", directory, "--format", "json"]),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                result = main()

        payload = json.loads(stdout.getvalue())
        self.assertEqual(result, ExitCode.INVALID_REQUEST)
        self.assertFalse(payload["valid"])
        self.assertEqual(payload["errors"], [".antness/project.json is missing"])

    def test_json_errors_keep_stderr_clean_and_include_an_exit_category(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with (
                patch.object(sys, "argv", ["antness", "build", "--project", directory, "--format", "json"]),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                result = main()

        self.assertEqual(result, ExitCode.INVALID_REQUEST)
        self.assertEqual(stderr.getvalue(), "")
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "INVALID_REQUEST")

    def test_mcp_stdio_command_never_emits_terminal_artwork(self) -> None:
        stdout = _TerminalBuffer()
        with (
            patch.object(sys, "argv", ["antness", "mcp", "serve", "--transport", "stdio"]),
            patch("antness.mcp_server.run_server") as run_server,
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            result = main()

        self.assertEqual(result, ExitCode.SUCCESS)
        run_server.assert_called_once()
        self.assertNotIn("ANTNESS", stdout.getvalue())
        self.assertNotIn("\x1b[", stdout.getvalue())

    def test_exit_code_mapping_preserves_legacy_operation_contract(self) -> None:
        self.assertEqual(for_status("ok"), ExitCode.SUCCESS)
        self.assertEqual(for_status("failed"), ExitCode.OPERATION_FAILED)
        self.assertEqual(for_status("timeout"), ExitCode.OPERATION_FAILED)


if __name__ == "__main__":
    unittest.main()
