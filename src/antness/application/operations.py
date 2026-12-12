"""Application services for configured build and test operations."""
from __future__ import annotations

import json
import shlex
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Any

from antness.application.policy import classify_local_operation
from antness.runtime.process import (
    OutputCallback,
    ProcessExecutor,
    ProcessRequest,
    ProcessStatus,
    redact_text,
)

redact = redact_text


def run_operation(
    root: Path,
    config: dict[str, Any],
    track: str,
    operation: str,
    target: str | None,
    on_output: OutputCallback | None = None,
    cancellation: Event | None = None,
    policy_track: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Run a configured command and persist bounded operation evidence.

    ``policy_track`` classifies the command when ``track`` is only an evidence label, as
    for the components of a mixed-system declaration.
    """
    spec = config["tracks"][track][operation]
    classification = classify_local_operation(
        operation,
        {
            "track": policy_track or track,
            "command": spec.get("command"),
            "working_directory": spec.get("working_directory", "."),
            "timeout": spec.get("timeout", 1800),
        },
    )
    root = root.resolve()
    command = shlex.split(spec["command"])
    cwd = (root / spec.get("working_directory", ".")).resolve()
    if cwd != root and root not in cwd.parents:
        raise ValueError(f"tracks.{track}.{operation}.working_directory escapes the project")
    if not cwd.is_dir():
        raise ValueError(f"working directory does not exist: {cwd}")
    evidence = config.get("evidence", {})
    if not isinstance(evidence, dict):
        raise TypeError("evidence configuration must be an object")
    evidence_directory = evidence.get("directory", ".antness/results")
    if (
        not isinstance(evidence_directory, str)
        or not evidence_directory
        or "\x00" in evidence_directory
        or Path(evidence_directory).is_absolute()
    ):
        raise ValueError("evidence.directory must be a non-empty relative path")
    result_dir = (root / evidence_directory).resolve()
    if result_dir != root and root not in result_dir.parents:
        raise ValueError("evidence.directory escapes the project")
    result_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    process = ProcessExecutor().execute(
        ProcessRequest(
            argv=command,
            cwd=cwd,
            timeout_seconds=spec.get("timeout", 1800),
            environment=spec.get("environment", {}),
            inherit_environment=spec.get("inherit_environment", True),
            max_output_bytes=spec.get("max_output_bytes", 200_000),
            on_output=on_output,
            cancellation=cancellation,
        )
    )
    if process.status is ProcessStatus.NOT_FOUND:
        raise FileNotFoundError(process.error_message or "configured executable not found")
    if process.status is ProcessStatus.PERMISSION_DENIED:
        raise PermissionError(process.error_message or "configured executable permission denied")
    if process.status is ProcessStatus.LAUNCH_ERROR:
        raise OSError(process.error_message or "configured process could not start")
    status = {
        ProcessStatus.SUCCESS: "ok",
        ProcessStatus.FAILED: "failed",
        ProcessStatus.CRASHED: "failed",
        ProcessStatus.TIMED_OUT: "timeout",
        ProcessStatus.CANCELLED: "cancelled",
        ProcessStatus.NOT_FOUND: "error",
        ProcessStatus.PERMISSION_DENIED: "error",
        ProcessStatus.LAUNCH_ERROR: "error",
    }[process.status]
    exit_code = process.exit_code
    duration = process.duration_ms
    stdout, stderr = process.stdout, process.stderr
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    log_path = result_dir / f"{stamp}-{track}-{operation}.log"
    display_command = " ".join(shlex.quote(argument) for argument in process.argv)
    log_path.write_text(f"$ {display_command}\n{stdout}\n{stderr}", encoding="utf-8")
    result: dict[str, Any] = {
        "operation": operation,
        "risk": classification.risk.value,
        "policy_revision": classification.policy_revision,
        "track": track,
        "target": target,
        # Declared by configuration; the command itself always executed on the host.
        "validated_on": spec.get("validated_on", "host"),
        "validated_on_source": "configuration",
        "execution_environment": "host",
        "command": list(process.argv),
        "working_directory": str(cwd.relative_to(root)),
        "started_at": started,
        "duration_ms": duration,
        "returncode": process.returncode,
        "exit_code": exit_code,
        "status": status,
        "error_code": process.error_code.value if process.error_code else None,
        "error": process.error_message,
        "side_effect_state": process.side_effect_state,
        "stdout_truncated": process.stdout_truncated,
        "stderr_truncated": process.stderr_truncated,
        "output_events_dropped": process.output_events_dropped,
        "output_delivery_incomplete": process.output_delivery_incomplete,
        "warnings": list(process.warnings),
        "log": str(log_path.relative_to(root)),
    }
    result_path = result_dir / f"{stamp}-{track}-{operation}.json"
    result["result_file"] = str(result_path.relative_to(root))
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return (0 if status == "ok" else 1), result


def load_latest_report(root: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Load the most recent operation report, returning user-facing errors."""
    result_dir = root / ".antness" / "results"
    reports = sorted(result_dir.glob("*.json"), reverse=True) if result_dir.is_dir() else []
    if not reports:
        return None, "No Antness results found."
    try:
        report = json.loads(reports[0].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return None, f"Invalid report {reports[0]}: {error}"
    if not isinstance(report, dict):
        return None, f"Invalid report {reports[0]}: expected a JSON object"
    return report, None
