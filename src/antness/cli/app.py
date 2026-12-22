"""Antness: hardware-aware embedded development CLI."""
from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from antness import __version__ as VERSION
from antness.application.operations import load_latest_report, redact, run_operation
from antness.application.projects import (
    VALIDATION_LEVELS,
    detect,
    diagnose_project,
    initialize_project,
    inspect_project,
    validate_config,
)
from antness.application.reservations import ReservationError, release_target, reserve_target
from antness.cli.availability import is_available
from antness.cli.exit_codes import ExitCode, for_status
from antness.cli.parser import parse_args
from antness.cli.rendering import (
    ASCII_LOGO,
    LOGO,
    TAGLINE,
    emit_error,
    emit_output,
    render_banner,
    show_banner,
    unavailable_result,
)
from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.core.models import TargetIdentity
from antness.hardware.discovery import (
    DeviceDiscoveryError,
    SerialPortDiscoveryProvider,
    discover_devices,
)
from antness.runtime.process import ProcessExecutor, ProcessRequest

__all__ = [
    "ASCII_LOGO",
    "LOGO",
    "TAGLINE",
    "VALIDATION_LEVELS",
    "VERSION",
    "detect",
    "diagnose_project",
    "initialize_project",
    "inspect_project",
    "load_latest_report",
    "main",
    "redact",
    "render_banner",
    "run_operation",
    "show_banner",
    "validate_config",
]

def _find_mcu_build_adapter() -> Path | None:
    """Locate the legacy build tool in a checkout or an installed wheel."""
    package_root = Path(__file__).resolve().parents[1]
    checkout_root = Path(__file__).resolve().parents[3]
    candidates = (
        checkout_root / "mcu/tools/build/scripts/build_cli.py",
        package_root / "resources/mcu/tools/build/scripts/build_cli.py",
    )
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def _stream_process_output(stream: str, text: str) -> None:
    """Write already-redacted process output to its matching terminal stream."""
    output = sys.stdout if stream == "stdout" else sys.stderr
    output.write(text)
    output.flush()


def _capabilities_table(report: dict[str, Any]) -> str:
    """Render discovered capabilities as an aligned, human-readable table."""
    rows = [("CAPABILITY", "STATUS", "INTERFACES", "RISK")]
    rows += [
        (
            str(item["id"]),
            str(item["status"]),
            ",".join(item["interfaces"]) or "-",
            str(item["risk"]),
        )
        for item in report["capabilities"]
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    lines = ["  ".join(value.ljust(widths[index]) for index, value in enumerate(row)).rstrip() for row in rows]
    limitations = [
        f"- {item['id']}: {limitation}"
        for item in report["capabilities"]
        for limitation in item["limitations"]
    ]
    if limitations:
        lines.extend(["", "Limitations:", *limitations])
    lines.extend(["", report["note"]])
    return "\n".join(lines)


def _init_log(root: Path, data: dict[str, Any], *, apply: bool) -> str:
    """Render project initialization as concise progress and file log lines."""
    lines = [f"Antness {VERSION}: init - {root}"]
    lines.append(f"[INFO] Project: {data['project']}")
    lines.append(f"[INFO] Detected tracks: {', '.join(data['tracks']) or 'none'}")
    lines.append(f"[INFO] Detected frameworks: {', '.join(data['frameworks']) or 'none'}")
    lines.append(f"[INFO] Selected tracks: {', '.join(data['selected_tracks']) or 'none'}")

    file_key = "created_files" if apply else "planned_files"
    action = "WROTE" if apply else "PLAN"
    for path in data.get(file_key, []):
        display_path = Path(path).relative_to(root).as_posix() if apply else path
        lines.append(f"[{action}] {display_path}")

    if apply:
        count = len(data.get("created_files", []))
        lines.append(f"[INFO] Initialization complete: {count} files written")
    else:
        lines.append(
            "[INFO] Preview only; no files written. Pass --apply to initialize the project."
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    command_name = args.command
    subcommand = getattr(args, "subcommand", None)
    if command_name == "update":
        from antness.application.sdk_update import SDKUpdateError, fetch_sdk_updates

        try:
            update_result = fetch_sdk_updates(
                checkout=args.checkout,
                remote=args.remote,
            )
        except SDKUpdateError as update_error:
            emit_error(f"SDK update fetch failed: {update_error}", args.format)
            return int(ExitCode.OPERATION_FAILED)
        show_banner(args)
        emit_output(
            update_result,
            args.format,
            text=(
                f"[INFO] Fetched SDK refs from {update_result['remote']} in {update_result['checkout']}\n"
                "[INFO] Fetch complete. The checkout and installed SDK were not changed."
            ),
        )
        return int(ExitCode.SUCCESS)
    if command_name == "harness" and subcommand in ("configure", "validate"):
        from antness.cli.harness_config_command import run_harness_config

        return run_harness_config(args)
    if command_name == "container":
        from antness.cli.diagnose_command import run_container_inspect

        return run_container_inspect(args)
    if command_name in {"monitor", "debug"}:
        from antness.cli.mcu_command import run_mcu_command

        return run_mcu_command(args)
    if command_name == "simulate":
        from antness.cli.simulate_command import run_simulate

        return run_simulate(args)
    if command_name == "artifact":
        from antness.cli.artifact_command import run_artifact

        return run_artifact(args)
    if command_name == "evidence":
        from antness.cli.evidence_command import run_evidence

        return run_evidence(args)
    if command_name == "case":
        from antness.cli.case_command import run_case

        return run_case(args)
    if command_name == "yocto":
        from antness.cli.yocto_command import run_yocto

        return run_yocto(args)
    if command_name == "dt":
        from antness.cli.dt_command import run_dt

        return run_dt(args)
    if command_name == "diagnose" or (command_name == "device" and subcommand == "inspect"):
        from antness.cli.diagnose_command import run_diagnose

        return run_diagnose(args)
    if command_name == "context":
        from antness.cli.context_command import run_context

        return run_context(args)
    if command_name == "setup":
        from antness.cli.setup_command import run_setup

        return run_setup(args)
    if command_name == "profile":
        from antness.cli.profile_command import run_profile

        return run_profile(args)
    if command_name == "adopt":
        from antness.cli.adopt_command import run_adopt

        return run_adopt(args)
    if command_name == "skill" and subcommand in ("list", "search", "inspect", "install", "update"):
        from antness.cli.skill_command import run_skill

        return run_skill(args)
    if command_name == "skill" and subcommand == "validate":
        from antness.application.skills import SkillCatalogError, validate_skill_catalog

        try:
            skills_result = validate_skill_catalog(Path(args.project).expanduser())
        except (OSError, SkillCatalogError, ValueError) as skill_error:
            emit_error(
                f"Skill validation could not run: {skill_error}",
                args.format,
                code="UNAVAILABLE",
            )
            return int(ExitCode.UNAVAILABLE)
        errors = skills_result["errors"]
        summary = (
            f"{'valid' if skills_result['valid'] else 'invalid'}: "
            f"{skills_result['skill_count']} skills, {len(errors)} errors, "
            f"{len(skills_result['warnings'])} warnings; bundled scripts were not executed"
        )
        if errors:
            summary += "\n" + "\n".join(f"- {error}" for error in errors)
        emit_output(skills_result, args.format, text=summary)
        return int(ExitCode.SUCCESS if skills_result["valid"] else ExitCode.INVALID_REQUEST)
    if command_name == "harness" and subcommand == "detect":
        from antness.application.harness import detect_harnesses

        try:
            result = detect_harnesses(Path(args.project).expanduser())
        except (OSError, RuntimeError, ValueError) as discovery_error:
            emit_error(f"Harness discovery could not run: {discovery_error}", args.format)
            return int(ExitCode.INVALID_REQUEST)
        emit_output(
            result,
            args.format,
            text=f"{result['summary']} No configuration contents were read or files changed.",
        )
        return int(ExitCode.SUCCESS)
    if command_name == "harness" and subcommand == "install":
        from antness.application.harness_management import (
            HarnessManagementError,
            manage_harnesses,
        )

        action = "preview" if args.dry_run else args.action
        if args.dry_run and args.action != "preview":
            emit_error("--dry-run can only be combined with the preview action", args.format)
            return int(ExitCode.INVALID_REQUEST)
        try:
            result = manage_harnesses(Path(args.project).expanduser(), action)
        except (OSError, RuntimeError, HarnessManagementError) as management_error:
            emit_error(f"Harness management could not run: {management_error}", args.format)
            return int(ExitCode.INVALID_REQUEST)
        details = [f"{action}: {result['status']}"]
        for operation in result.get("operations", []):
            details.append(f"{operation['action']}: {operation['path']}")
            if operation.get("diff"):
                details.append(operation["diff"].rstrip())
        if action == "manifest":
            details.append(json.dumps(result["manifest"], indent=2))
        if result.get("mutations"):
            details.append("Changed: " + ", ".join(result["mutations"]))
        if result.get("backups"):
            details.append("Backups: " + ", ".join(result["backups"]))
        if result.get("conflicts"):
            details.append("Preserved conflicts: " + ", ".join(result["conflicts"]))
        emit_output(result, args.format, text="\n".join(details))
        return int(ExitCode.SUCCESS if result["status"] == "ok" else ExitCode.INVALID_REQUEST)
    if command_name == "capabilities":
        from antness.application.capabilities import capabilities_report

        capability_report = capabilities_report(
            track=getattr(args, "track", None),
            available_only=getattr(args, "available_only", False),
        )
        show_banner(args)
        emit_output(capability_report, args.format, text=_capabilities_table(capability_report))
        return int(ExitCode.SUCCESS)
    capability = f"{command_name} {subcommand}" if subcommand else command_name
    if command_name == "mcp" and subcommand == "serve":
        root = Path(args.project).resolve()
        if not root.is_dir():
            emit_error("Project path must be an existing directory", "text")
            return int(ExitCode.INVALID_REQUEST)
        try:
            from antness.mcp.server import serve
        except ModuleNotFoundError as import_error:
            if import_error.name != "mcp":
                raise
            emit_error("MCP support is optional; install antness-sdk[mcp] to enable it.", "text", code="UNAVAILABLE")
            return int(ExitCode.UNAVAILABLE)
        serve(root)
        return int(ExitCode.SUCCESS)

    if not is_available(command_name, subcommand):
        result = unavailable_result(capability, "This capability is not implemented in this SDK version.")
        if command_name != "mcp":
            show_banner(args)
        emit_output(result, args.format, text=f"unavailable: {capability} — {result['message']}")
        return int(ExitCode.UNAVAILABLE)

    root = Path(args.project).resolve()
    if command_name == "device" and subcommand == "list" and not root.is_dir():
        emit_error("Project path must be an existing directory", args.format)
        return int(ExitCode.INVALID_REQUEST)
    if command_name == "device" and subcommand in {"reserve", "release"}:
        if not root.is_dir():
            emit_error("Project path must be an existing directory", args.format)
            return int(ExitCode.INVALID_REQUEST)
        try:
            reservation_result = (
                reserve_target(root, args.target_id, ttl_seconds=args.ttl_seconds)
                if subcommand == "reserve"
                else release_target(root, args.lease_id)
            )
        except (ReservationError, OSError, ValueError) as reservation_error:
            emit_error(f"Device reservation failed: {reservation_error}", args.format)
            return int(ExitCode.INVALID_REQUEST)
        show_banner(args)
        emit_output(
            reservation_result,
            args.format,
            text=(
                f"reserved: {reservation_result['target_id']} until {reservation_result['reservation']['expires_at']}"
                if subcommand == "reserve"
                else f"released: {reservation_result['reservation_id']}"
            ),
        )
        return int(ExitCode.SUCCESS)
    config = root / ".antness" / "project.json"
    data = inspect_project(root)
    if "configuration_error" in data:
        emit_error(f"Invalid {config}: {data['configuration_error']}", args.format)
        return int(ExitCode.INVALID_REQUEST)
    config_errors = data.pop("configuration_errors")
    detected = {"tracks": data["tracks"], "frameworks": data["frameworks"]}
    if args.command == "device" and subcommand == "list":
        configuration = data.get("configuration", {})
        targets: Sequence[TargetIdentity] = ()
        mappings: dict[str, dict[str, str]] = {}
        if isinstance(configuration, dict) and configuration:
            try:
                loaded = load_configuration_layers(root)
            except (ConfigurationLoadError, OSError) as config_error:
                emit_error(f"Invalid Antness device configuration: {config_error}", args.format)
                return int(ExitCode.INVALID_REQUEST)
            targets = loaded.layers.project.targets or ()
            mappings = loaded.layers.local.device_mappings or {}
        try:
            snapshot = discover_devices(
                configured_targets=targets,
                device_mappings=mappings,
                providers=(SerialPortDiscoveryProvider(root),),
            )
        except (DeviceDiscoveryError, OSError, ValueError) as discovery_error:
            emit_error(f"Device discovery failed: {discovery_error}", args.format)
            return int(ExitCode.INVALID_REQUEST)
        result = snapshot.model_dump(mode="json")
        show_banner(args)
        emit_output(
            result,
            args.format,
            text="\n".join(
                f"{device.state}: {device.target.target_id if device.target else device.stable_id or device.locator}"
                for device in snapshot.devices
            ) or "No configured targets or local serial resources found.",
        )
        return int(ExitCode.SUCCESS)
    if args.command in ("project", "doctor", "init"):
        if args.command == "project" and args.action == "validate":
            validation = {
                "project": root.name,
                "valid": not config_errors,
                "errors": config_errors,
            }
            show_banner(args)
            emit_output(
                validation,
                args.format,
                text=f"{'valid' if validation['valid'] else 'invalid'}: project configuration — {root}",
            )
            return int(ExitCode.SUCCESS if validation["valid"] else ExitCode.INVALID_REQUEST)
        if args.command == "doctor":
            from antness.application.doctor import diagnose, render_report

            data = diagnose(root, getattr(args, "profile", None))
            show_banner(args)
            emit_output(data, args.format, text=render_report(data))
            return int(ExitCode.SUCCESS if data["status"] == "ok" else ExitCode.UNAVAILABLE)
        if args.command == "init":
            from antness.application.profiles import ProfileError

            try:
                data = initialize_project(
                    root, apply=args.apply, track=args.track, profiles=args.profile
                )
            except ProfileError as profile_error:
                emit_error(f"Initialization could not run: {profile_error}", args.format)
                return int(ExitCode.INVALID_REQUEST)
            if "conflict" in data:
                reason = data.get("conflict_reason")
                detail = f": {reason}" if reason else ""
                emit_error(f"Refusing to overwrite {data['conflict']}{detail}", args.format)
                return int(ExitCode.INVALID_REQUEST)
        show_banner(args)
        text_output = (
            _init_log(root, data, apply=args.apply)
            if args.command == "init"
            else f"Antness {VERSION}: {args.command} - {root}\n{json.dumps(data, indent=2)}"
        )
        emit_output(data, args.format, text=text_output)
        return int(ExitCode.SUCCESS if args.command != "doctor" or data["status"] == "ok" else ExitCode.UNAVAILABLE)
    if args.command == "report" and args.engineering:
        from antness.cli.case_command import run_engineering_report

        return run_engineering_report(args)
    if args.command == "report":
        report, error = load_latest_report(root)
        if error:
            emit_error(error, args.format)
            return int(ExitCode.INVALID_REQUEST)
        assert report is not None
        label = report.get("workflow") or f"{report.get('track', 'unknown')} {report.get('operation', 'operation')}"
        emit_output(
            report,
            args.format,
            text=f"{report['status']}: {label} ({report['validated_on']}) — {report['result_file']}",
        )
        return int(for_status(str(report.get("status", "error"))))
    if args.command == "workflow":
        if config_errors:
            emit_error("Invalid Antness configuration:\n- " + "\n- ".join(config_errors), args.format)
            return int(ExitCode.INVALID_REQUEST)
        workflows = data["configuration"].get("workflows", {})
        if subcommand in {"status", "cancel", "resume", "reconcile"} or (
            subcommand in {"plan", "run"} and (args.name in {"engineering", "system"} or args.definition)
        ):
            from antness.cli.workflow_command import run_workflow_command

            return run_workflow_command(args, root, data["configuration"])
        if subcommand == "list":
            names = sorted(workflows)
            workflow_list: dict[str, Any] = {"workflows": names, "validated_on": "host"}
            emit_output(workflow_list, args.format, text="\n".join(names) or "No workflows configured.")
            return int(ExitCode.SUCCESS)
        steps = workflows.get(args.name)
        if steps is None:
            emit_error(f"Unknown workflow '{args.name}'. Configured workflows: {', '.join(sorted(workflows)) or '(none)'}", args.format)
            return int(ExitCode.INVALID_REQUEST)
        plan = [{"track": step["track"], "operation": step["operation"], "target": args.target} for step in steps]
        if subcommand == "plan" or args.dry_run:
            outcome = {"workflow": args.name, "status": "planned", "steps": plan, "validated_on": "host"}
            emit_output(outcome, args.format, text="\n".join(f"{i + 1}. {x['track']} {x['operation']}" for i, x in enumerate(plan)))
            return int(ExitCode.SUCCESS)
        outcomes = []
        overall_start = datetime.now(timezone.utc).isoformat()
        exit_code = int(ExitCode.SUCCESS)
        for step in plan:
            step_code, step_result = run_operation(
                root,
                data["configuration"],
                step["track"],
                step["operation"],
                step["target"],
                on_output=_stream_process_output if args.format == "text" else None,
            )
            outcomes.append(step_result)
            if step_code:
                exit_code = step_code
                break
        result_dir = root / data["configuration"].get("evidence", {}).get("directory", ".antness/results")
        result_dir = result_dir.resolve(); result_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        workflow_result = {"workflow": args.name, "status": "ok" if exit_code == 0 else "failed", "started_at": overall_start, "steps": outcomes, "validated_on": "hardware" if any(r["validated_on"] == "hardware" for r in outcomes) else ("simulator" if any(r["validated_on"] == "simulator" for r in outcomes) else ("target_build" if any(r["validated_on"] == "target_build" for r in outcomes) else "host"))}
        workflow_path = result_dir / f"{stamp}-workflow-{args.name}.json"
        workflow_result["result_file"] = str(workflow_path.relative_to(root))
        workflow_path.write_text(json.dumps(workflow_result, indent=2) + "\n")
        emit_output(
            workflow_result,
            args.format,
            text=f"{workflow_result['status']}: workflow {args.name} ({len(outcomes)}/{len(steps)} steps); evidence: {workflow_result['result_file']}",
        )
        return exit_code
    if args.command in ("build", "test"):
        track = args.track or (detected["tracks"][0] if len(detected["tracks"]) == 1 else None)
        if not track:
            emit_error("Select --track mcu or --track linux (project detection is ambiguous or empty).", args.format)
            return int(ExitCode.INVALID_REQUEST)
        if config_errors:
            emit_error("Invalid Antness configuration:\n- " + "\n- ".join(config_errors), args.format)
            return int(ExitCode.INVALID_REQUEST)
        track_config = data["configuration"].get("tracks", {}).get(track, {})
        operation_spec = track_config.get(args.command)
        # Keep established MCU build behavior when no project command is configured.
        if track == "mcu" and args.command == "build" and operation_spec is None:
            tool = _find_mcu_build_adapter()
            if tool is None:
                emit_error("MCU build adapter is not installed in this Antness distribution.", args.format, code="UNAVAILABLE")
                return int(ExitCode.UNAVAILABLE)
            command = [sys.executable, str(tool), "build", "--workspace", str(root)] + (args.args or [])
            callback = _stream_process_output if args.format == "text" else None
            adapter_result = ProcessExecutor().execute(
                ProcessRequest(argv=command, cwd=root, on_output=callback)
            )
            if args.format == "json":
                emit_output(
                    {
                        "operation": "build",
                        "status": adapter_result.status.value,
                        "validated_on": "host",
                        "returncode": adapter_result.returncode,
                        "exit_code": adapter_result.exit_code,
                        "duration_ms": adapter_result.duration_ms,
                        "stdout": adapter_result.stdout,
                        "stderr": adapter_result.stderr,
                        "stdout_truncated": adapter_result.stdout_truncated,
                        "stderr_truncated": adapter_result.stderr_truncated,
                        "output_events_dropped": adapter_result.output_events_dropped,
                        "output_delivery_incomplete": adapter_result.output_delivery_incomplete,
                        "process_termination_confirmed": adapter_result.process_termination_confirmed,
                        "side_effect_state": adapter_result.side_effect_state,
                        "warnings": list(adapter_result.warnings),
                    },
                    args.format,
                )
            elif adapter_result.error_message:
                code = adapter_result.error_code.value if adapter_result.error_code else "EXECUTION_FAILED"
                emit_error(adapter_result.error_message, args.format, code=code)
            return int(ExitCode.SUCCESS) if adapter_result.ok else adapter_result.exit_code
        if operation_spec is None:
            emit_error(f"No {track}.{args.command} configured in {config}; Antness will not guess a command.", args.format)
            return int(ExitCode.INVALID_REQUEST)
        try:
            exit_code, result = run_operation(
                root,
                data["configuration"],
                track,
                args.command,
                args.target,
                on_output=_stream_process_output if args.format == "text" else None,
            )
        except (OSError, ValueError) as e:
            emit_error(str(e), args.format)
            return int(ExitCode.INVALID_REQUEST)
        emit_output(
            result,
            args.format,
            text=f"{result['status']}: {track} {args.command} ({result['validated_on']}) in {result['duration_ms']} ms\nEvidence: {result['result_file']}\nLog: {result['log']}",
        )
        return exit_code
    emit_error("This operation requires a configured Antness workflow; use 'antness init' and inspect the configuration first.", args.format)
    return int(ExitCode.INVALID_REQUEST)


if __name__ == "__main__":
    raise SystemExit(main())
