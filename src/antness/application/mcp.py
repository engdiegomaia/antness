"""Policy-enforced execution and bounded evidence for MCP-originated operations."""
from __future__ import annotations

import hashlib
import json
import stat
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from antness.core.models import (
    OperationError,
    OperationErrorCode,
    OperationEvent,
    OperationEventType,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    ValidationEnvironment,
)
from antness.evidence.store import EvidenceStore
from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.policy.risk import RiskClassificationError

_MCP_OPERATIONS = frozenset({"project.inspect", "project.validate", "doctor", "context.search"})
_MAX_RESULT_BYTES = 4_000_000


class MCPPolicyDenied(ValueError):
    """An MCP operation does not meet the shared policy and authorization boundary."""


def execute_mcp_operation[T](root: Path, operation: str, dispatch: Callable[[], T]) -> T:
    """Classify a fixed MCP operation, persist call evidence, then dispatch it."""
    if operation not in _MCP_OPERATIONS:
        raise MCPPolicyDenied("operation is not registered for MCP access")

    project_root = root.resolve(strict=True)
    if not project_root.is_dir():
        raise MCPPolicyDenied("MCP project root must be a directory")
    operation_id = f"op_{uuid4().hex}"
    correlation_id = f"corr_{uuid4().hex}"
    started_at = datetime.now(UTC)
    request = OperationRequest(
        operation_id=operation_id,
        operation=operation,
        requesting_principal="agent:mcp",
        correlation_id=correlation_id,
        created_at=started_at,
    )
    try:
        classification = DEFAULT_RISK_ENGINE.classify(request)
    except RiskClassificationError as error:
        raise MCPPolicyDenied("MCP operation was denied by the registered risk policy") from error

    if classification.risk not in (RiskLevel.R0, RiskLevel.R1):
        raise MCPPolicyDenied(
            "MCP has no trusted human approval channel for target-bound or higher-risk operations"
        )
    if request.target is not None:
        raise MCPPolicyDenied("MCP target operations require a separately implemented reservation flow")

    store, project_id = _project_evidence_store(project_root)
    store.put_project(project_id, {"name": project_root.name})
    store.save_operation(request, project_id=project_id)
    _save_event(
        store,
        request,
        0,
        OperationEventType.OPERATION_CREATED,
        {"risk": classification.risk.value, "policy_revision": classification.policy_revision},
    )

    dispatch_started = monotonic()
    _save_event(
        store,
        request,
        1,
        OperationEventType.OPERATION_STARTED,
        {"capability": classification.capability_name},
    )
    try:
        result_value = dispatch()
        result_digest, result_bytes = _digest_result(result_value)
    except Exception as error:
        completed_at = datetime.now(UTC)
        result = _operation_result(
            request,
            classification.risk,
            OperationStatus.FAILED,
            started_at,
            completed_at,
            round((monotonic() - dispatch_started) * 1000),
            errors=(OperationError(code=OperationErrorCode.INTERNAL, message="MCP operation failed"),),
        )
        store.save_operation(request, project_id=project_id, result=result)
        _save_event(
            store,
            request,
            2,
            OperationEventType.OPERATION_FAILED,
            {"error_type": type(error).__name__},
        )
        raise

    completed_at = datetime.now(UTC)
    result = _operation_result(
        request,
        classification.risk,
        OperationStatus.SUCCESS,
        started_at,
        completed_at,
        round((monotonic() - dispatch_started) * 1000),
        details={
            "policy_revision": classification.policy_revision,
            "result_sha256": result_digest,
            "result_bytes": result_bytes,
        },
    )
    store.save_operation(request, project_id=project_id, result=result)
    _save_event(
        store,
        request,
        2,
        OperationEventType.OPERATION_COMPLETED,
        {"result_sha256": result_digest, "result_bytes": result_bytes},
    )
    return result_value


def _project_evidence_store(root: Path) -> tuple[EvidenceStore, str]:
    config_dir = root / ".antness"
    if config_dir.is_symlink():
        raise MCPPolicyDenied("refusing to write MCP evidence through a project configuration symlink")
    try:
        config_dir.mkdir(mode=0o700, exist_ok=True)
    except OSError as error:
        raise MCPPolicyDenied("project evidence directory is unavailable") from error
    if not config_dir.is_dir():
        raise MCPPolicyDenied("project evidence path is not a directory")

    state_dir = config_dir / "state"
    if state_dir.is_symlink():
        raise MCPPolicyDenied("refusing to write MCP evidence through a state directory symlink")
    try:
        state_dir.mkdir(mode=0o700, exist_ok=True)
        resolved_state = state_dir.resolve(strict=True)
        resolved_state.relative_to(root)
    except (OSError, ValueError) as error:
        raise MCPPolicyDenied("project evidence directory escapes the selected project") from error
    if not stat.S_ISDIR(resolved_state.stat().st_mode):
        raise MCPPolicyDenied("project evidence path is not a directory")

    project_id = "project-" + hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:32]
    return EvidenceStore(resolved_state / "evidence.sqlite3"), project_id


def _digest_result(result: Any) -> tuple[str, int]:
    value = result.model_dump(mode="json") if isinstance(result, BaseModel) else result
    digest = hashlib.sha256()
    byte_count = 0
    encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        for chunk in encoder.iterencode(value):
            encoded = chunk.encode("utf-8")
            byte_count += len(encoded)
            if byte_count > _MAX_RESULT_BYTES:
                raise ValueError("MCP result exceeds the evidence digest size limit")
            digest.update(encoded)
    except (TypeError, UnicodeEncodeError, RecursionError) as error:
        raise ValueError("MCP result cannot be safely digested") from error
    return digest.hexdigest(), byte_count


def _operation_result(
    request: OperationRequest,
    risk: RiskLevel,
    status: OperationStatus,
    started_at: datetime,
    completed_at: datetime,
    duration_ms: int,
    *,
    details: dict[str, Any] | None = None,
    errors: tuple[OperationError, ...] = (),
) -> OperationResult:
    return OperationResult(
        operation_id=request.operation_id,
        operation=request.operation,
        status=status,
        risk=risk,
        validated_on=ValidationEnvironment.HOST,
        duration_ms=max(0, duration_ms),
        details=details or {},
        errors=errors,
        started_at=started_at,
        completed_at=completed_at,
    )


def _save_event(
    store: EvidenceStore,
    request: OperationRequest,
    sequence: int,
    event_type: OperationEventType,
    payload: dict[str, Any],
) -> None:
    store.save_event(
        OperationEvent(
            event_id=f"evt_{uuid4().hex}",
            operation_id=request.operation_id,
            sequence=sequence,
            event_type=event_type,
            timestamp=datetime.now(UTC),
            correlation_id=request.correlation_id,
            payload=payload,
        )
    )
