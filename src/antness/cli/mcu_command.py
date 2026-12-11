"""`antness monitor` and `antness debug` (DEX-36)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from antness.application.mcu_operations import MCUOperationError, run
from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _selection(args: argparse.Namespace) -> tuple[str, dict[str, Any]]:
    if args.command == "debug":
        if args.subcommand == "probes":
            return "device.list", {}
        return f"debug.{args.subcommand}", {"backend": args.backend}
    if args.list:
        return "serial.list", {}
    params: dict[str, Any] = {"baud": args.baud} if args.baud else {}
    if args.pattern:
        params["pattern"] = args.pattern
        if args.timeout:
            params["timeout"] = args.timeout
        return "serial.wait_for", params
    params["duration"] = args.duration or 10.0
    return "serial.capture", params


def _text(result: dict[str, Any]) -> str:
    if result["status"] == "confirmation_required":
        return (f"{result['operation']} on {result['target_id']} is {result['risk']}: {result['reason']}\n"
                f"Parameters: {result['parameters']}\n"
                f"Re-run with --confirm {result['token']} (single-use, expires {result['expires_at']}).")
    lines = [f"{result['operation']}: {result['status']} (validated on {result.get('validated_on')})"]
    if result.get("refusal"):
        lines.append(f"Refused: {result['refusal']}")
    lines += [f"  {e.get('code')}: {e.get('message')}" for e in result.get("errors", [])]
    lines.append(f"Result: {result['result_file']}")
    return "\n".join(lines)


def run_mcu_command(args: argparse.Namespace) -> int:
    try:
        operation, params = _selection(args)
        result = run(Path(args.project), operation, target_id=getattr(args, "target", None), parameters=params,
                     confirm=getattr(args, "confirm", None))
    except (MCUOperationError, OSError) as error:
        emit_error(str(error), args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=_text(result))
    if result["status"] == "confirmation_required":
        return int(ExitCode.SUCCESS)
    return int(ExitCode.SUCCESS if result["status"] == "success" else ExitCode.OPERATION_FAILED)
