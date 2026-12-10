"""Policy and evidence boundary for local agent tool invocations."""
from __future__ import annotations

import hashlib
import stat
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from antness.core.models import (
    OperationError,
    OperationErrorCode,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    ValidationEnvironment,
)
from antness.evidence.store import EvidenceStore
from antness.policy.defaults import DEFAULT_RISK_ENGINE

_MCP_OPERATIONS = frozenset(
    {
        "project.inspect",
        "project.validate",
        "doctor",
        "workflow.list",
        "workflow.plan",
    }
)
_EVIDENCE_DATABASE = ".antness/evidence.sqlite3"


def invoke_agent_tool(
    project_root: Path,
    operation: str,
    parameters: dict[str, Any],
    callback: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Classify and persist one trusted, targetless MCP inspection call.

    Authority fields are deliberately not parameters: the MCP server supplies the
    operation and project scope, while this boundary fixes the requesting principal,
    target, and backend. Protected or newly registered capabilities are denied until
    a trusted approval and target-dispatch flow is explicitly integrated.
    """
    _validate_mcp_arguments(operation, parameters)
    root = project_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("MCP project root must be a directory")

    operation_id = f"op_{uuid4().hex}"
    correlation_id = f"corr_{uuid4().hex}"
    request = OperationRequest(
        operation_id=operation_id,
        operation=operation,
        parameters=parameters,
        requesting_principal="agent:mcp-local",
        correlation_id=correlation_id,
        created_at=datetime.now(UTC),
    )
    classification = DEFAULT_RISK_ENGINE.classify(request)
    if classification.risk is not RiskLevel.R0 or request.target is not None:
        raise PermissionError("MCP tools may invoke only targetless R0 capabilities")

    store = _open_evidence_store(root)
    project_id = "project_" + hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:32]
    store.put_project(project_id, {"root_sha256": hashlib.sha256(str(root).encode("utf-8")).hexdigest()})
    store.save_operation(request, project_id=project_id)

    started_at = datetime.now(UTC)
    started = time.monotonic()
    try:
        result_payload = callback()
    except Exception:  # noqa: BLE001 - persist tool-boundary failures without disclosing them
        completed_at = datetime.now(UTC)
        store.save_operation(
            request,
            project_id=project_id,
            result=OperationResult(
                operation_id=operation_id,
                operation=operation,
                status=OperationStatus.FAILED,
                risk=classification.risk,
                validated_on=ValidationEnvironment.HOST,
                duration_ms=max(0, int((time.monotonic() - started) * 1000)),
                details={"error": "application_service_failed"},
                errors=(
                    OperationError(
                        code=OperationErrorCode.INTERNAL,
                        message="Antness tool execution failed",
                    ),
                ),
                started_at=started_at,
                completed_at=completed_at,
            ),
        )
        return {"status": "error", "error": "Antness tool execution failed"}

    completed_at = datetime.now(UTC)
    failed = result_payload.get("status") == "error"
    store.save_operation(
        request,
        project_id=project_id,
        result=OperationResult(
            operation_id=operation_id,
            operation=operation,
            status=OperationStatus.FAILED if failed else OperationStatus.SUCCESS,
            risk=classification.risk,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
            details={"tool_result": result_payload},
            errors=(
                (
                    OperationError(
                        code=OperationErrorCode.EXECUTION_FAILED,
                        message="Antness tool returned an error",
                    ),
                )
                if failed
                else ()
            ),
            started_at=started_at,
            completed_at=completed_at,
        ),
    )
    return result_payload


def _validate_mcp_arguments(operation: str, parameters: dict[str, Any]) -> None:
    if operation not in _MCP_OPERATIONS:
        raise ValueError("operation is not an approved MCP capability")
    if not isinstance(parameters, dict):
        raise TypeError("MCP tool parameters must be an object")
    expected = {"name"} if operation == "workflow.plan" else set()
    if set(parameters) != expected:
        raise ValueError("MCP tool parameters do not match the registered capability")
    if operation == "workflow.plan":
        name = parameters.get("name")
        if not isinstance(name, str) or not name or len(name) > 128:
            raise ValueError("workflow name must contain between 1 and 128 characters")


def _open_evidence_store(project_root: Path) -> EvidenceStore:
    metadata_directory = project_root / ".antness"
    try:
        metadata = metadata_directory.lstat()
    except FileNotFoundError:
        metadata_directory.mkdir(mode=0o700)
    else:
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise OSError("Antness evidence directory must be a regular directory")
    return EvidenceStore(project_root / _EVIDENCE_DATABASE)
