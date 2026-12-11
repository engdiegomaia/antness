"""CLI presentation for ``antness harness configure|validate`` (DEX-10)."""
from __future__ import annotations

import argparse
from pathlib import Path

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def run_harness_config(args: argparse.Namespace) -> int:
    from antness.application.harness_config import (
        HarnessConfigError,
        configure_harness,
        validate_harness,
    )

    try:
        if args.subcommand == "configure":
            result = configure_harness(Path(args.project), args.client, apply=args.apply)
        else:
            result = validate_harness(Path(args.project), args.client)
    except (OSError, HarnessConfigError) as error:
        emit_error(f"Harness {args.subcommand} could not run: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    if args.subcommand == "configure":
        lines = [f"{args.client}: {result['action']} {result['path']} ({result['status']})"]
        lines.append("Command: " + " ".join([result["entry"]["command"], *result["entry"]["args"]]))
        lines.extend(result["notes"])
        if result["backups"]:
            lines.append("Backup: " + ", ".join(result["backups"]))
        if not args.apply and result["action"] not in {"unchanged", "conflict"}:
            lines.append("Preview only; rerun with --apply to write.")
        code = {"ok": ExitCode.SUCCESS, "dependency_missing": ExitCode.UNAVAILABLE}
        emit_output(result, args.format, text="\n".join(lines))
        return int(code.get(result["status"], ExitCode.INVALID_REQUEST))
    lines = [f"{args.client}: {result['status']}"]
    lines.extend(f"  {c['status']:<14} {c['id']:<30} {c['detail']}" for c in result["checks"])
    emit_output(result, args.format, text="\n".join(lines))
    return int(ExitCode.SUCCESS)
