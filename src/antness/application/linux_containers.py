"""Container diagnostics: static Compose inspection and read-only runtime report (DEX-26).

Static inspection reads Compose files on the host and never starts anything. It reuses
the bounded Torizon inspector and adds two things: network declarations, and environment
variable *names*. Values are never returned.

Runtime inspection uses the registered read-only Docker diagnostics over SSH. Docker
socket access is root-equivalent, so those diagnostics are a separate, explicitly
confirmed set. ``docker inspect`` is deliberately not used because it returns the
environment.

Neither part deploys, starts, stops, removes, prunes or pushes anything. A valid
configuration is not evidence that a deployment works.
"""
from __future__ import annotations

import re
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.core.models import OperationRequest
from antness.platforms.torizon import TorizonBackend, _load_yaml, _read_text
from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessStatus, redact_text

CONTAINER_SET = ("docker_version", "compose_version", "containers", "container_stats",
                 "docker_networks")
_MAX_LOG_LINES = 200


class ContainerInspectionError(ValueError):
    """The static inspection request cannot be served."""


def _supplement(root: Path, relative: str) -> dict[str, Any]:
    document = _load_yaml(_read_text(root / relative, root=root))
    if not isinstance(document, dict):
        return {}
    raw_services = document.get("services")
    services: dict[Any, Any] = raw_services if isinstance(raw_services, dict) else {}
    per_service = {}
    for name, service in services.items():
        if not isinstance(service, dict):
            continue
        environment = service.get("environment")
        if isinstance(environment, dict):
            env_names = sorted(str(key) for key in environment)
        elif isinstance(environment, list):
            env_names = sorted(str(item).split("=", 1)[0] for item in environment)
        else:
            env_names = []
        service_networks = service.get("networks")
        per_service[str(name)] = {
            "environment_names": env_names,
            "env_files": [str(item) for item in _as_list(service.get("env_file"))],
            "networks": sorted(service_networks) if isinstance(service_networks, (dict, list)) else [],
            "network_mode": service.get("network_mode") if isinstance(service.get("network_mode"), str) else None,
        }
    raw_networks = document.get("networks")
    declared_networks: dict[Any, Any] = raw_networks if isinstance(raw_networks, dict) else {}
    return {
        "networks": {
            str(name): {"driver": spec.get("driver"), "external": bool(spec.get("external"))}
            if isinstance(spec, dict) else {"driver": None, "external": False}
            for name, spec in declared_networks.items()
        },
        "services": per_service,
        "note": "environment values and env_file contents are never read into the report",
    }


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _compose_config_check(root: Path, compose: str, executor: ProcessExecutor) -> dict[str, Any]:
    docker = shutil.which("docker")
    if docker is None:
        return {"status": "not_performed", "reason": "docker CLI is not installed on the host"}
    probe = executor.execute(ProcessRequest(
        argv=[docker, "compose", "version", "--short"], cwd=root, timeout_seconds=20,
        max_output_bytes=4096))
    if probe.status is not ProcessStatus.SUCCESS or probe.exit_code != 0:
        return {"status": "not_performed", "reason": "the docker compose plugin is not available on the host"}
    result = executor.execute(ProcessRequest(
        argv=[docker, "compose", "-f", compose, "config", "--quiet", "--no-interpolate"],
        cwd=root, timeout_seconds=60, max_output_bytes=64_000))
    ok = result.status is ProcessStatus.SUCCESS and result.exit_code == 0
    return {"status": "passed" if ok else "failed", "tool": f"docker compose {probe.stdout.strip()}",
            "messages": redact_text(result.stderr).splitlines()[:50],
            "note": "schema/syntax check only; does not contact a daemon or start services"}


def inspect_compose(workspace: Path, *, project_directory: Path | None = None,
                    executor: ProcessExecutor | None = None) -> dict[str, Any]:
    """Statically inspect the Compose files of a Torizon or generic container project."""
    root = workspace.expanduser().resolve()
    try:
        backend = TorizonBackend(root, project_directory=project_directory)
    except (OSError, ValueError) as error:
        raise ContainerInspectionError(str(error)) from error
    result = backend.execute(OperationRequest(
        operation_id=f"container-{uuid.uuid4().hex}", operation="project.inspect",
        requesting_principal="local-cli", correlation_id=f"container-{uuid.uuid4().hex[:12]}",
        created_at=datetime.now(UTC)))
    if result.errors:
        raise ContainerInspectionError("; ".join(error.message for error in result.errors))
    details = dict(result.details)
    base = Path(str(details.get("project_directory") or root))
    runner = executor or ProcessExecutor()
    files = []
    for entry in details.get("compose", []):
        relative = str(entry["path"])
        files.append({
            **entry,
            "declarations": _supplement(base, relative),
            "config_check": _compose_config_check(base, relative, runner),
        })
    return {
        "status": "ok",
        "workspace": str(root),
        "project_directory": str(base),
        "compose": files,
        "torizoncore_builder": details.get("torizoncore_builder", []),
        "validation_errors": details.get("validation_errors", []),
        "scope": "static configuration only; nothing was started, deployed or contacted",
        "deployment_executed": False,
        "validated_on": "host",
    }


def _rows(text: str, columns: list[str]) -> list[dict[str, str]]:
    rows = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == len(columns):
            rows.append(dict(zip(columns, parts, strict=True)))
    return rows


def _health(status: str) -> str | None:
    match = re.search(r"\((healthy|unhealthy|health: starting)\)", status)
    return match.group(1) if match else None


def container_report(results: list[dict[str, Any]], raw: dict[str, str]) -> dict[str, Any]:
    """Structure runtime Docker diagnostics; list what could not be observed."""
    status = {r["diagnostic"] if r.get("argument") is None else f"{r['diagnostic']}={r['argument']}":
              r["status"] for r in results}
    missing = [f"{name}: {state}" for name, state in status.items() if state != "ok"]
    versions = raw.get("docker_version", "").strip().split("\t")
    containers = _rows(raw.get("containers", ""),
                       ["name", "image", "state", "status", "networks", "mounts", "ports"])
    for row in containers:
        row["health"] = _health(row["status"])  # type: ignore[assignment]
    logs = {}
    for key, text in raw.items():
        if key.startswith("container_logs="):
            lines = text.splitlines()
            logs[key.split("=", 1)[1]] = {"lines": lines[-_MAX_LOG_LINES:], "total": len(lines)}
    return {
        "engine": {"client": versions[0] if versions and versions[0] else None,
                   "server": versions[1] if len(versions) > 1 else None},
        "compose": raw.get("compose_version", "").strip() or None,
        "containers": containers,
        "unhealthy_or_stopped": [c["name"] for c in containers
                                 if c["state"] != "running" or c.get("health") == "unhealthy"],
        "resources": _rows(raw.get("container_stats", ""),
                           ["name", "cpu", "memory", "memory_percent", "pids"]),
        "networks": _rows(raw.get("docker_networks", ""), ["name", "driver", "scope"]),
        "logs": logs,
        "missing_evidence": missing,
        "not_inspected": ["environment values",
                          ("per-container device mappings and limits at runtime (would need "
                           "docker inspect, which exposes the environment)")],
        "conclusion": "runtime observations only; no container was started, stopped or changed",
    }
