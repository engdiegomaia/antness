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


def _containers_text(report: dict[str, Any] | None) -> str:
    if not report:
        return ""
    lines = [f"Docker engine {report['engine']['server']}, compose {report['compose']}"]
    lines += [f"  {c['state']:<10} {c.get('health') or '-':<10} {c['name']:<24} {c['image']}"
              for c in report["containers"]]
    lines += [f"  logs {name}: {len(entry['lines'])} of {entry['total']} lines"
              for name, entry in report["logs"].items()]
    lines += [f"  missing: {item}" for item in report["missing_evidence"]]
    lines.append(report["conclusion"])
    return "\n".join(lines)


def run_container_inspect(args: argparse.Namespace) -> int:
    from antness.application.linux_containers import ContainerInspectionError, inspect_compose

    try:
        result = inspect_compose(Path(args.project), project_directory=args.project_dir)
    except (OSError, ModuleNotFoundError, ContainerInspectionError) as error:
        emit_error(f"container inspect: {error}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    lines = [f"Project directory: {result['project_directory']}"]
    for compose in result["compose"]:
        lines.append(f"{compose['path']}: {compose['service_count']} service(s); "
                     f"config check {compose['config_check']['status']}")
        for service in compose["services"]:
            declared = compose["declarations"].get("services", {}).get(service["name"], {})
            lines.append(f"  {service['name']:<20} {service.get('image')}")
            for key in ("devices", "volumes", "privileged", "resources", "healthcheck"):
                if service.get(key):
                    lines.append(f"      {key}: {service[key]}")
            if declared.get("environment_names"):
                lines.append("      environment (names only): " + ", ".join(declared["environment_names"]))
    lines += [f"  error: {item}" for item in result["validation_errors"]]
    lines.append(result["scope"])
    emit_output(result, args.format, text="\n".join(lines))
    return int(ExitCode.SUCCESS)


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
        run_container_diagnostics,
        run_linux_diagnostics,
    )

    if args.command == "diagnose" and args.subcommand in {"workflow", "workflows"}:
        return _run_diagnostic_workflow(args)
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
        elif args.subcommand == "containers":
            result = run_container_diagnostics(Path(args.project), args.target_id, logs=args.logs,
                                               dry_run=args.dry_run, confirm=args.confirm)
            text = (_plan_text(result) if result["status"] in {"planned", "confirmation_required"}
                    else _report_text(result) + "\n" + _containers_text(result.get("containers")))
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


def _workflow_text(result: dict[str, Any]) -> str:
    if result["status"] == "confirmation_required":
        return _plan_text(result["plan"])
    lines = [f"{result['workflow']}: {result['status']} (validated on {result['validated_on']})"]
    lines += [f"  {p['status']:<8} {p['probe']}" + (f" — {p['missing']}" if p["missing"] else "")
              for p in result["probes"]]
    if result["missing_information"]:
        lines.append("Missing: " + "; ".join(result["missing_information"]))
    if result["suggestions"]:
        lines.append("Suggestions (not executed): " + " | ".join(result["suggestions"]))
    lines.append(f"Summary: {result['summary_file']}")
    return "\n".join(lines)


def _run_diagnostic_workflow(args: argparse.Namespace) -> int:
    from antness.application.diagnostic_workflows import (
        WORKFLOWS,
        DiagnosticWorkflowError,
        run_workflow,
    )
    from antness.application.linux_diagnostics import LinuxDiagnosticsError

    if args.subcommand == "workflows":
        listing = {name: {"description": s.description, "prerequisites": list(s.prerequisites),
                          "contacts_target": s.remote} for name, s in WORKFLOWS.items()}
        emit_output({"status": "ok", "workflows": listing}, args.format,
                    text="\n".join(f"{n:<16} {s.description}" for n, s in WORKFLOWS.items()))
        return int(ExitCode.SUCCESS)
    try:
        result = run_workflow(Path(args.project), args.name, target_id=getattr(args, "target", None),
                              confirm=args.confirm, file=args.file, case=args.case)
    except (DiagnosticWorkflowError, LinuxDiagnosticsError, OSError) as error:
        emit_error(str(error), args.format)
        return int(ExitCode.INVALID_REQUEST)
    emit_output(result, args.format, text=_workflow_text(result))
    return int(ExitCode.SUCCESS if result["status"] in {"ok", "confirmation_required"} else ExitCode.OPERATION_FAILED)
