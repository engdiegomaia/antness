"""CLI presentation for ``antness diagnose`` and ``antness device inspect`` (DEX-21/23)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def _plan_text(result: dict[str, Any]) -> str:
    c = result["connection"]
    lines = [
        (
            f"Target {result['target_id']}: {c['username']}@{c['hostname']}:{c['port']} "
            f"(host key checking: strict, known_hosts {c['known_hosts']})"
        ),
        "Registered read-only diagnostics:",
        *(f"  {d['diagnostic']:<20} {d['command']:<45} {d['privileges']}" for d in result["diagnostics"]),
    ]
    if result["status"] == "confirmation_required":
        lines.append(result["message"])
    else:
        lines.append("Dry run: no connection was made.")
    return "\n".join(lines)


def _report_text(result: dict[str, Any]) -> str:
    if result["status"] == "reserved_by_other":
        return f"Target {result['target_id']} is reserved by {result['holder']}; nothing was run."
    lines = [f"Target {result['target_id']} ({result['host']}) at {result['started_at']}: {result['status']}"]
    for item in result["results"]:
        detail = "" if item["status"] == "ok" else f" - {item.get('error') or ''}".rstrip(" -")
        lines.append(f"  {item['status']:<22} {item['diagnostic']}{detail}")
    lines.append(f"Raw output: {result['artifacts']}. Validated on: {result['validated_on']}.")
    return "\n".join(lines)


def _camera_text(camera: dict[str, Any] | None) -> str:
    if not camera:
        return ""
    lines = ["Camera stages:"]
    for stage, entry in camera["stages"].items():
        lines.append(f"  {stage:<22} {entry['status']}" + (f" - {entry['note']}" if "note" in entry else ""))
    lines += [f"  missing: {item}" for item in camera["missing_evidence"]]
    lines.append(camera["conclusion"])
    return "\n".join(lines)


def run_diagnose(args: argparse.Namespace) -> int:
    from antness.application.linux_diagnostics import (
        DIAGNOSTICS,
        LinuxDiagnosticsError,
        inspect_device,
        profile_diagnostics,
        run_camera_diagnostics,
        run_linux_diagnostics,
    )

    try:
        if args.command == "device":
            result = inspect_device(Path(args.project), args.target_id)
            text = "\n".join(f"{k}: {v}" for k, v in result.items() if k != "status")
        elif args.subcommand == "list":
            result = {"status": "ok", "diagnostics": DIAGNOSTICS}
            text = "\n".join(
                f"{name:<20} {spec['command']:<45} risk {spec['risk']}, {spec['privileges']}"
                for name, spec in DIAGNOSTICS.items()
            )
        elif args.subcommand == "camera":
            result = run_camera_diagnostics(Path(args.project), args.target_id,
                                            dry_run=args.dry_run, confirm=args.confirm)
            text = (_plan_text(result) if result["status"] in {"planned", "confirmation_required"}
                    else _report_text(result) + "\n" + _camera_text(result.get("camera")))
        else:
            selected = list(args.diagnostic or [])
            if args.profile:
                selected = [*profile_diagnostics(args.profile), *selected]
            result = run_linux_diagnostics(
                Path(args.project), args.target_id, diagnostics=selected or None,
                dry_run=args.dry_run, confirm=args.confirm,
            )
            text = (_plan_text(result) if result["status"] in {"planned", "confirmation_required"}
                    else _report_text(result))
    except (OSError, LinuxDiagnosticsError) as error:
        emit_error(f"{args.command}: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=text)
    if result["status"] in {"ok", "planned"}:
        return int(ExitCode.SUCCESS)
    if result["status"] == "confirmation_required":
        return int(ExitCode.UNAVAILABLE)
    return int(ExitCode.OPERATION_FAILED)
