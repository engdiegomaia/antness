"""Policy-enforced execution and bounded evidence for MCP-originated operations."""
from __future__ import annotations

import hashlib
import json
import shutil
import stat
from collections.abc import Callable, Mapping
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
from antness.mcp.registry import tool_for_operation
from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.policy.risk import RiskClassificationError

_MAX_RESULT_BYTES = 4_000_000
_MAX_PARAMETER_BYTES = 64_000
MCP_PRINCIPAL = "agent:mcp"

#: The one evidence database every MCP invocation writes to, relative to the project.
CANONICAL_EVIDENCE_RELATIVE_PATH = Path(".antness/state/evidence.sqlite3")

#: Evidence locations used by earlier SDK versions. They are adopted, never deleted.
LEGACY_EVIDENCE_RELATIVE_PATHS: tuple[Path, ...] = (Path(".antness/evidence.sqlite3"),)


class MCPPolicyDenied(ValueError):
    """An MCP operation does not meet the shared policy and authorization boundary."""


def execute_mcp_operation[T](
    root: Path,
    operation: str,
    dispatch: Callable[[], T],
    *,
    parameters: Mapping[str, Any] | None = None,
) -> T:
    """Classify one registered MCP operation, persist call evidence, then dispatch it.

    This is the single execution boundary for every MCP tool. Authority fields are not
    caller-supplied: the operation must name a tool in the canonical registry, the
    requesting principal is fixed here, and no target may be bound. An operation name
    that is not registered can therefore never reach a capability.
    """
    supplied = dict(parameters or {})
    _authorize_parameters(operation, supplied)

    project_root = root.resolve(strict=True)
    if not project_root.is_dir():
        raise MCPPolicyDenied("MCP project root must be a directory")
    operation_id = f"op_{uuid4().hex}"
    correlation_id = f"corr_{uuid4().hex}"
    started_at = datetime.now(UTC)
    request = OperationRequest(
        operation_id=operation_id,
        operation=operation,
        parameters=supplied,
        requesting_principal=MCP_PRINCIPAL,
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
    # Parameter values never reach persistence; only their digest does.
    evidence_request = request.model_copy(update={"parameters": {}})
    store.put_project(project_id, {"name": project_root.name})
    store.save_operation(evidence_request, project_id=project_id)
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
        category = _failure_category(error)
        result = _operation_result(
            request,
            classification.risk,
            OperationStatus.FAILED,
            started_at,
            completed_at,
            round((monotonic() - dispatch_started) * 1000),
            details={
                **_call_metadata(classification, supplied),
                "failure_category": category,
            },
            errors=(OperationError(code=OperationErrorCode.INTERNAL, message="MCP operation failed"),),
        )
        store.save_operation(evidence_request, project_id=project_id, result=result)
        _save_event(
            store,
            request,
            2,
            OperationEventType.OPERATION_FAILED,
            {"failure_category": category},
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
            **_call_metadata(classification, supplied),
            "result_sha256": result_digest,
            "result_bytes": result_bytes,
        },
    )
    store.save_operation(evidence_request, project_id=project_id, result=result)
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

    canonical = resolved_state / CANONICAL_EVIDENCE_RELATIVE_PATH.name
    _adopt_legacy_evidence(root, canonical)
    project_id = "project-" + hashlib.sha256(str(root).encode("utf-8")).hexdigest()[:32]
    return EvidenceStore(canonical), project_id


def _adopt_legacy_evidence(root: Path, canonical: Path) -> None:
    """Carry a previous evidence database forward without deleting or replacing one.

    Earlier SDK versions wrote to ``.antness/evidence.sqlite3``. That file is copied
    into the canonical location only when no canonical database exists yet, and the
    original is always left in place.
    """
    if canonical.exists():
        return
    for relative in LEGACY_EVIDENCE_RELATIVE_PATHS:
        legacy = root / relative
        if legacy.is_symlink() or not legacy.is_file():
            continue
        try:
            shutil.copyfile(legacy, canonical)
            canonical.chmod(0o600)
        except OSError as error:
            raise MCPPolicyDenied("previous evidence database could not be carried forward") from error
        return


def _authorize_parameters(operation: str, parameters: Mapping[str, Any]) -> None:
    """Refuse any operation or parameter name outside the canonical tool registry."""
    tool = tool_for_operation(operation)
    if tool is None:
        raise MCPPolicyDenied("operation is not registered for MCP access")
    supplied = set(parameters)
    if not tool.required_parameters <= supplied or not supplied <= tool.accepted_parameters:
        raise MCPPolicyDenied("parameters do not match the registered capability")


def _call_metadata(classification: Any, parameters: Mapping[str, Any]) -> dict[str, Any]:
    """Bounded, non-confidential metadata recorded for every MCP invocation."""
    return {
        "requesting_principal": MCP_PRINCIPAL,
        "capability": classification.capability_name,
        "policy_revision": classification.policy_revision,
        "parameter_sha256": _digest_parameters(parameters),
    }


def _digest_parameters(parameters: Mapping[str, Any]) -> str:
    """Digest parameter values so they are attributable but never persisted."""
    try:
        encoded = json.dumps(
            dict(parameters), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise MCPPolicyDenied("MCP parameters cannot be safely digested") from error
    if len(encoded) > _MAX_PARAMETER_BYTES:
        raise MCPPolicyDenied("MCP parameters exceed the evidence digest size limit")
    return hashlib.sha256(encoded).hexdigest()


def _failure_category(error: BaseException) -> str:
    """Classify a dispatch failure without disclosing its message."""
    if isinstance(error, MCPPolicyDenied):
        return "policy_denied"
    if isinstance(error, ValueError | TypeError):
        return "validation_error"
    return "execution_error"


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
