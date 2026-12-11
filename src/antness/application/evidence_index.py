"""Unified, read-only evidence query service (DEX-33).

Evidence already exists in several places, and each keeps its original form and
provenance. This module reads and normalizes it without rewriting it:

- ``.antness/results/**``: operation results, diagnostics reports, Yocto build results
  and engineering reports (legacy JSON);
- ``.antness/runs/*/run.json``: workflow runs;
- ``.antness/state/evidence.sqlite3``: runtime/MCP operations and validation evidence,
  opened read-only.

Every record separates the environment that was *requested* or *declared* from the
environment where execution happened and the environment that was actually
*observed*. Only a trusted adapter can report an observed ``hardware``, which today
means a completed SSH diagnostics run. A user-configured ``validated_on`` on a host
command remains a declaration: ``validation_status`` is ``not_verified`` and it can
never satisfy physical qualification.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ORIGINS = ("actual_execution", "operator_reported", "mock", "static_analysis", "simulation",
           "hardware_observation")
_STORE = ".antness/state/evidence.sqlite3"
_MAX_SCAN = 5000
MAX_PAGE = 200


@dataclass(frozen=True)
class EvidenceRecord:
    evidence_id: str
    kind: str
    origin: str
    source: str
    status: str | None
    created_at: str | None
    target_id: str | None = None
    operation: str | None = None
    workflow_run: str | None = None
    requested_environment: str | None = None
    execution_environment: str = "host"
    observed_validation_environment: str = "host"
    validation_status: str = "not_verified"
    sha256: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def satisfies_physical_qualification(self) -> bool:
        return (self.origin == "hardware_observation" and self.observed_validation_environment == "hardware"
                and self.validation_status == "passed")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_id(relative: str) -> str:
    return "R-" + hashlib.sha256(relative.encode()).hexdigest()[:12]


def _validation(status: str | None, requested: str | None, observed: str) -> str:
    if requested not in {None, "host", observed}:
        return "not_verified"
    if status in {"ok", "completed", "passed", "succeeded"}:
        return "passed"
    if status in {"failed", "timeout", "error", "partial"}:
        return "failed"
    return "not_verified"


def _from_result(root: Path, path: Path) -> EvidenceRecord | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    relative = path.relative_to(root).as_posix()
    status = data.get("status")
    common: dict[str, Any] = {"evidence_id": _file_id(relative), "source": relative, "status": status, "sha256": _digest(path)}
    if isinstance(data.get("results"), list) and "target_id" in data:
        # Produced by the SSH diagnostics adapter: observation happened only if a command answered.
        answered = any(isinstance(r, dict) and r.get("status") == "ok" for r in data["results"])
        observed = "hardware" if data.get("validated_on") == "hardware" and answered else "none"
        return EvidenceRecord(**common, kind="diagnostics",
                              origin="hardware_observation" if observed == "hardware" else "actual_execution",
                              created_at=data.get("started_at"), target_id=data.get("target_id"),
                              operation="linux.diagnose", requested_environment="hardware",
                              execution_environment="host->ssh", observed_validation_environment=observed,
                              validation_status=_validation(status, "hardware", observed) if observed == "hardware"
                              else "not_verified",
                              details={"results": {r.get("diagnostic"): r.get("status") for r in data["results"]
                                                   if isinstance(r, dict)}})
    if data.get("kind") == "simulation":
        return EvidenceRecord(**common, kind="simulation", origin="simulation", created_at=data.get("started_at"),
                              operation=f"simulate.{data.get('scenario')}", requested_environment="simulator",
                              execution_environment="host->simulator", observed_validation_environment="simulator",
                              validation_status="passed" if status == "passed" else "failed",
                              details={"log": data.get("serial_log"), "artifact": data.get("artifact"),
                                       "artifact_sha256": data.get("artifact_sha256")})
    if data.get("kind") == "mcu":
        # Written by the guarded MCU backend; hardware is observed only when the tool
        # itself reported data from the device and the operation succeeded.
        seen = data.get("validated_on") == "hardware" and status == "success"
        return EvidenceRecord(**common, kind="mcu", origin="hardware_observation" if seen else "actual_execution",
                              created_at=data.get("started_at"), target_id=data.get("target_id"),
                              operation=data.get("operation"), requested_environment="hardware",
                              execution_environment="host->probe/serial",
                              observed_validation_environment="hardware" if seen else "none",
                              validation_status="passed" if seen else "not_verified",
                              details={"risk": data.get("risk"), "errors": data.get("errors")})
    if "argv" in data and "kas" in " ".join(map(str, data["argv"])):
        return EvidenceRecord(**common, kind="build", origin="actual_execution",
                              created_at=data.get("started_at"), operation="yocto.build",
                              requested_environment="host", observed_validation_environment="host",
                              validation_status=_validation(status, "host", "host"),
                              details={"failure": data.get("failure")})
    if "operation" in data and "track" in data:
        declared = data.get("validated_on")
        return EvidenceRecord(**common, kind="operation", origin="actual_execution",
                              created_at=data.get("started_at"), target_id=data.get("target"),
                              operation=str(data["operation"]), requested_environment=declared,
                              observed_validation_environment="host",
                              validation_status=_validation(status, declared, "host"),
                              details={"track": data.get("track"), "log": data.get("log"),
                                       "exit_code": data.get("exit_code"), "declared_by": "configuration"})
    if "objective" in data and "evidence_references" in data:
        return EvidenceRecord(**common, kind="report", origin="actual_execution",
                              created_at=data.get("generated_at"), operation="report",
                              observed_validation_environment="host", validation_status="not_verified")
    return None


def _from_run(root: Path, path: Path) -> EvidenceRecord | None:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    observed = run.get("validated_on", "host")
    return EvidenceRecord(
        evidence_id=f"run:{run['run_id']}", kind="workflow", origin="actual_execution",
        source=path.relative_to(root).as_posix(), status=run.get("status"), created_at=run.get("created_at"),
        operation=f"workflow.{run.get('workflow_id')}", workflow_run=run["run_id"], requested_environment="host",
        observed_validation_environment=observed, validation_status=_validation(run.get("status"), "host", "host"),
        sha256=_digest(path),
        details={"steps": {k: v.get("status") for k, v in run.get("steps", {}).items()},
                 "evidence_files": [v["evidence_file"] for v in run.get("steps", {}).values()
                                    if v.get("evidence_file")]})


def _from_store(root: Path) -> Iterator[EvidenceRecord]:
    path = root / _STORE
    if not path.is_file():
        return
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return
    connection.row_factory = sqlite3.Row
    try:
        for row in connection.execute(
                "SELECT operation_id, target_id, status, result_json FROM operations LIMIT ?", (_MAX_SCAN,)):
            result = json.loads(row["result_json"]) if row["result_json"] else {}
            observed = "host"
            origin = "mock" if (result.get("backend") or "").startswith("mock") else "actual_execution"
            yield EvidenceRecord(
                evidence_id=f"op:{row['operation_id']}", kind="operation", origin=origin, source=_STORE,
                status=row["status"], created_at=result.get("started_at"), target_id=row["target_id"],
                operation=result.get("operation"), requested_environment=result.get("validated_on"),
                observed_validation_environment=observed,
                validation_status=_validation(row["status"], result.get("validated_on"), observed),
                details={"backend": result.get("backend"), "risk": result.get("risk")})
        for row in connection.execute(
                "SELECT evidence_id, operation_id, status, payload_json FROM validation_evidence LIMIT ?",
                (_MAX_SCAN,)):
            payload = json.loads(row["payload_json"])
            environment = payload.get("environment")
            yield EvidenceRecord(
                evidence_id=f"val:{row['evidence_id']}", kind="validation", origin="operator_reported",
                source=_STORE, status=row["status"], created_at=payload.get("started_at"),
                operation=payload.get("category"), requested_environment=environment,
                observed_validation_environment="none", validation_status="not_verified",
                details={"result": payload.get("result"), "operation_id": row["operation_id"]})
    except sqlite3.Error:
        return
    finally:
        connection.close()


def collect(root: Path) -> list[EvidenceRecord]:
    """Every record Antness can find for this project, newest first."""
    root = root.resolve()
    records: list[EvidenceRecord] = []
    results = root / ".antness/results"
    if results.is_dir():
        for path in sorted(results.rglob("*.json"))[:_MAX_SCAN]:
            record = _from_result(root, path)
            if record is not None:
                records.append(record)
    runs = root / ".antness/runs"
    if runs.is_dir():
        for path in sorted(runs.glob("*/run.json"))[:_MAX_SCAN]:
            run_record = _from_run(root, path)
            if run_record is not None:
                records.append(run_record)
    records.extend(_from_store(root))
    return sorted(records, key=lambda r: r.created_at or "", reverse=True)


def query(root: Path, *, kind: str | None = None, target: str | None = None, operation: str | None = None,
          status: str | None = None, environment: str | None = None, workflow: str | None = None,
          origin: str | None = None, since: str | None = None, until: str | None = None,
          limit: int = 50, offset: int = 0) -> dict[str, Any]:
    if not 1 <= limit <= MAX_PAGE or offset < 0:
        raise ValueError(f"limit must be 1..{MAX_PAGE} and offset >= 0")
    matches = [r for r in collect(root)
               if (kind is None or r.kind == kind) and (target is None or r.target_id == target)
               and (operation is None or (r.operation or "").startswith(operation))
               and (status is None or r.status == status)
               and (environment is None or r.observed_validation_environment == environment)
               and (workflow is None or r.workflow_run == workflow)
               and (origin is None or r.origin == origin)
               and (since is None or (r.created_at or "") >= since)
               and (until is None or (r.created_at or "") <= until)]
    page = matches[offset:offset + limit]
    return {"total": len(matches), "offset": offset, "limit": limit,
            "next_offset": offset + limit if offset + limit < len(matches) else None,
            "records": [r.as_dict() for r in page]}


def find(root: Path, evidence_id: str) -> EvidenceRecord:
    for record in collect(root):
        if record.evidence_id == evidence_id:
            return record
    raise KeyError(evidence_id)
