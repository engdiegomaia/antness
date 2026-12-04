#!/usr/bin/env python3
"""Antness: hardware-aware embedded development CLI."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Optional
from pathlib import Path

VERSION = "0.1.0"
LOGO = """     .---.\n    /     \\\n   |  .-.  |\n   | (   ) |---o\n    \\ `-' /   o\n     `---'"""
VALIDATION_LEVELS = {"host", "simulator", "target_build", "hardware"}


def validate_config(config: dict) -> list[str]:
    errors = []
    if config.get("schema_version") != 1:
        errors.append("schema_version: expected 1")
    if not isinstance(config.get("project"), dict) or not isinstance(config["project"].get("name"), str):
        errors.append("project.name: expected a string")
    tracks = config.get("tracks")
    if not isinstance(tracks, dict):
        errors.append("tracks: expected an object")
        return errors
    for track, settings in tracks.items():
        if track not in ("mcu", "linux") or not isinstance(settings, dict):
            errors.append(f"tracks.{track}: expected mcu/linux settings object")
            continue
        for operation in ("build", "test"):
            spec = settings.get(operation)
            if spec is None:
                continue
            prefix = f"tracks.{track}.{operation}"
            if not isinstance(spec, dict):
                errors.append(f"{prefix}: expected an object")
                continue
            command = spec.get("command")
            if not isinstance(command, str) or not command.strip():
                errors.append(f"{prefix}.command: expected a non-empty command string")
            level = spec.get("validated_on", "host")
            if level not in VALIDATION_LEVELS:
                errors.append(f"{prefix}.validated_on: expected one of {', '.join(sorted(VALIDATION_LEVELS))}")
            timeout = spec.get("timeout", 1800)
            if not isinstance(timeout, int) or timeout <= 0:
                errors.append(f"{prefix}.timeout: expected a positive integer")
            cwd = spec.get("working_directory", ".")
            if not isinstance(cwd, str) or Path(cwd).is_absolute():
                errors.append(f"{prefix}.working_directory: expected a relative path")
    workflows = config.get("workflows", {})
    if not isinstance(workflows, dict):
        errors.append("workflows: expected an object keyed by workflow name")
    else:
        for name, steps in workflows.items():
            prefix = f"workflows.{name}"
            if not isinstance(steps, list) or not steps:
                errors.append(f"{prefix}: expected a non-empty ordered list of steps")
                continue
            for index, step in enumerate(steps):
                label = f"{prefix}[{index}]"
                if not isinstance(step, dict):
                    errors.append(f"{label}: expected an object")
                    continue
                track, operation = step.get("track"), step.get("operation")
                if track not in ("mcu", "linux"):
                    errors.append(f"{label}.track: expected mcu or linux")
                elif operation not in ("build", "test") or not isinstance(tracks.get(track), dict) or not isinstance(tracks[track].get(operation), dict):
                    errors.append(f"{label}.operation: expected a configured build or test operation for {track}")
    return errors


def redact(value: str) -> str:
    value = re.sub(r"(?i)(token|password|secret|api[_-]?key)(\s*[=:]\s*)[^\s\"']+", r"\1\2[REDACTED]", value)
    return value


def run_operation(root: Path, config: dict, track: str, operation: str, target: Optional[str]):
    spec = config["tracks"][track][operation]
    import shlex
    command = shlex.split(spec["command"])
    cwd = (root / spec.get("working_directory", ".")).resolve()
    if cwd != root and root not in cwd.parents:
        raise ValueError(f"tracks.{track}.{operation}.working_directory escapes the project")
    if not cwd.is_dir():
        raise ValueError(f"working directory does not exist: {cwd}")
    started = datetime.now(timezone.utc).isoformat()
    start = time.monotonic()
    status = "error"
    exit_code = 1
    try:
        proc = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=spec.get("timeout", 1800), check=False)
        exit_code = proc.returncode
        status = "ok" if exit_code == 0 else "failed"
        stdout, stderr = redact(proc.stdout), redact(proc.stderr)
    except subprocess.TimeoutExpired as exc:
        exit_code, status = 124, "timeout"
        stdout = redact((exc.stdout or "").decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""))
        stderr = redact((exc.stderr or "").decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""))
    duration = round((time.monotonic() - start) * 1000)
    result_dir = root / config.get("evidence", {}).get("directory", ".antness/results")
    result_dir = result_dir.resolve()
    result_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    log_path = result_dir / f"{stamp}-{track}-{operation}.log"
    log_path.write_text(f"$ {' '.join(command)}\n{stdout}\n{stderr}")
    result = {"operation": operation, "track": track, "target": target, "validated_on": spec.get("validated_on", "host"), "command": command, "working_directory": str(cwd.relative_to(root)), "started_at": started, "duration_ms": duration, "exit_code": exit_code, "status": status, "log": str(log_path.relative_to(root))}
    result_path = result_dir / f"{stamp}-{track}-{operation}.json"
    result["result_file"] = str(result_path.relative_to(root))
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    return (0 if status == "ok" else 1), result


def detect(root: Path) -> dict:
    checks = {
        "mcu": any((root / p).exists() for p in ("west.yml", "prj.conf", "sdkconfig", "FreeRTOSConfig.h", "platformio.ini")),
        "linux": any((root / p).exists() for p in ("conf/local.conf", "bblayers.conf", "buildroot", "Android.bp")),
    }
    frameworks = []
    for key, paths in {"zephyr": ("west.yml", "prj.conf"), "esp-idf": ("sdkconfig", "idf_component.yml"), "yocto": ("conf/local.conf", "bblayers.conf"), "buildroot": ("buildroot",)}.items():
        if any((root / p).exists() for p in paths): frameworks.append(key)
    return {"tracks": [t for t, found in checks.items() if found], "frameworks": frameworks}


def main() -> int:
    parser = argparse.ArgumentParser(prog="antness", description="Antness — hardware-aware embedded development framework\n" + LOGO, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default=".", help="project directory")
    parser.add_argument("--track", choices=("mcu", "linux"))
    parser.add_argument("--target")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    def add_common(command_parser):
        command_parser.add_argument("--project", default=argparse.SUPPRESS, help="project directory")
        command_parser.add_argument("--track", choices=("mcu", "linux"), default=argparse.SUPPRESS)
        command_parser.add_argument("--target", default=argparse.SUPPRESS)
        command_parser.add_argument("--format", choices=("text", "json"), default=argparse.SUPPRESS)
        command_parser.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS)
        command_parser.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    project = sub.add_parser("project", help="inspect project and detected workflows"); add_common(project)
    project.add_argument("action", nargs="?", default="inspect", choices=("inspect",))
    doctor = sub.add_parser("doctor", help="diagnose project tools and setup"); add_common(doctor)
    init = sub.add_parser("init", help="preview or create Antness project configuration")
    add_common(init)
    init.add_argument("--apply", action="store_true", help="write the displayed configuration")
    for cmd in ("build", "test"):
        action = sub.add_parser(cmd, help=f"run configured {cmd} command")
        add_common(action)
        action.add_argument("--args", nargs=argparse.REMAINDER, help="arguments passed to the existing tool")
    report = sub.add_parser("report", help="show latest operation evidence"); add_common(report)
    workflow = sub.add_parser("workflow", help="run a named ordered workflow"); add_common(workflow)
    workflow_sub = workflow.add_subparsers(dest="workflow_action", required=True)
    workflow_run = workflow_sub.add_parser("run", help="run workflow steps in order")
    add_common(workflow_run)
    workflow_run.add_argument("name")
    workflow_run.add_argument("--dry-run", action="store_true", help="show planned steps without executing")
    args = parser.parse_args()
    root = Path(args.project).resolve()
    config = root / ".antness" / "project.json"
    detected = detect(root)
    data = {"project": root.name, **detected}
    if config.is_file():
        try: data["configuration"] = json.loads(config.read_text())
        except (OSError, json.JSONDecodeError) as e:
            print(f"Invalid {config}: {e}", file=sys.stderr); return 4
    config_errors = validate_config(data["configuration"]) if "configuration" in data else [".antness/project.json is missing"]
    if args.command in ("project", "doctor", "init"):
        if args.command == "doctor":
            data["tools"] = {name: shutil.which(name) for name in ("python3", "west", "idf.py", "bitbake", "cmake", "pytest")}
            data["configuration_errors"] = config_errors if config.is_file() else []
            data["status"] = "ok" if detected["tracks"] and not (config.is_file() and config_errors) else "incomplete"
        if args.command == "init":
            proposed = {"schema_version": 1, "project": {"name": root.name}, "tracks": {t: {} for t in detected["tracks"]}, "evidence": {"directory": ".antness/results"}}
            data["proposed_configuration"] = proposed
            if args.apply:
                if config.exists(): print(f"Refusing to overwrite {config}", file=sys.stderr); return 4
                config.parent.mkdir(parents=True, exist_ok=True); config.write_text(json.dumps(proposed, indent=2) + "\n")
                data["created"] = str(config)
        if args.format == "json": print(json.dumps(data, indent=2))
        else:
            print(LOGO); print(f"Antness {VERSION}: {args.command} — {root}")
            print(json.dumps(data, indent=2))
        return 0 if args.command != "doctor" or data["status"] == "ok" else 5
    if args.command == "report":
        result_dir = root / ".antness" / "results"
        reports = sorted(result_dir.glob("*.json"), reverse=True) if result_dir.is_dir() else []
        if not reports:
            print("No Antness results found.", file=sys.stderr); return 4
        try: report = json.loads(reports[0].read_text())
        except (OSError, json.JSONDecodeError) as e:
            print(f"Invalid report {reports[0]}: {e}", file=sys.stderr); return 4
        label = report.get("workflow") or f"{report.get('track', 'unknown')} {report.get('operation', 'operation')}"
        print(json.dumps(report, indent=2) if args.format == "json" else f"{report['status']}: {label} ({report['validated_on']}) — {report['result_file']}")
        return 0 if report.get("status") == "ok" else 1
    if args.command == "workflow":
        if config_errors:
            print("Invalid Antness configuration:\n- " + "\n- ".join(config_errors), file=sys.stderr); return 4
        workflows = data["configuration"].get("workflows", {})
        steps = workflows.get(args.name)
        if steps is None:
            print(f"Unknown workflow '{args.name}'. Configured workflows: {', '.join(sorted(workflows)) or '(none)'}", file=sys.stderr); return 4
        plan = [{"track": step["track"], "operation": step["operation"], "target": args.target} for step in steps]
        if args.dry_run:
            outcome = {"workflow": args.name, "status": "planned", "steps": plan, "validated_on": "host"}
            print(json.dumps(outcome, indent=2) if args.format == "json" else "\n".join(f"{i + 1}. {x['track']} {x['operation']}" for i, x in enumerate(plan)))
            return 0
        outcomes = []
        overall_start = datetime.now(timezone.utc).isoformat()
        exit_code = 0
        for step in plan:
            step_code, step_result = run_operation(root, data["configuration"], step["track"], step["operation"], step["target"])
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
        print(json.dumps(workflow_result, indent=2) if args.format == "json" else f"{workflow_result['status']}: workflow {args.name} ({len(outcomes)}/{len(steps)} steps); evidence: {workflow_result['result_file']}")
        return exit_code
    if args.command in ("build", "test"):
        track = args.track or (detected["tracks"][0] if len(detected["tracks"]) == 1 else None)
        if not track:
            print("Select --track mcu or --track linux (project detection is ambiguous or empty).", file=sys.stderr); return 4
        if config_errors:
            print("Invalid Antness configuration:\n- " + "\n- ".join(config_errors), file=sys.stderr); return 4
        track_config = data["configuration"].get("tracks", {}).get(track, {})
        operation_spec = track_config.get(args.command)
        # Keep established MCU build behavior when no project command is configured.
        if track == "mcu" and args.command == "build" and operation_spec is None:
            tool = Path(__file__).parent / "mcu/tools/build/scripts/build_cli.py"
            if not tool.is_file(): print(f"Missing MCU build adapter: {tool}", file=sys.stderr); return 5
            command = [sys.executable, str(tool), "build", "--workspace", str(root)] + (args.args or [])
            return subprocess.run(command).returncode
        if operation_spec is None:
            print(f"No {track}.{args.command} configured in {config}; Antness will not guess a command.", file=sys.stderr); return 4
        try:
            exit_code, result = run_operation(root, data["configuration"], track, args.command, args.target)
        except (OSError, ValueError) as e:
            print(str(e), file=sys.stderr); return 4
        if args.format == "json": print(json.dumps(result, indent=2))
        else: print(f"{result['status']}: {track} {args.command} ({result['validated_on']}) in {result['duration_ms']} ms\nEvidence: {result['result_file']}\nLog: {result['log']}")
        return exit_code
    print("This operation requires a configured Antness workflow; use 'antness init' and inspect the configuration first.", file=sys.stderr)
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
