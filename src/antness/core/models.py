"""Versioned, strict data contracts for Antness operations and evidence."""
from __future__ import annotations

import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Literal, NoReturn, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Literal["1.0"] = "1.0"
_IDENTIFIER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_SHA256_PATTERN = r"^[a-f0-9]{64}$"


class FrozenDict(dict[str, Any]):
    """JSON-serializable dict that rejects mutation after contract validation."""

    def __init__(self, value: Mapping[str, Any] | None = None) -> None:
        dict.__init__(self, value or {})

    def _immutable(self, *_args: object, **_kwargs: object) -> NoReturn:
        raise TypeError("contract mappings are immutable")

    __setitem__ = _immutable
    __delitem__ = _immutable
    clear = _immutable
    pop = _immutable

    def popitem(self) -> tuple[str, Any]:
        self._immutable()

    setdefault = _immutable
    update = _immutable
    __ior__ = _immutable


def _freeze_json(value: Any) -> Any:
    if isinstance(value, dict):
        return FrozenDict({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


class ContractModel(BaseModel):
    """Base for versioned wire models: reject extras and freeze data snapshots."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
        validate_default=True,
    )

    schema_version: Literal["1.0"] = SCHEMA_VERSION

    def model_post_init(self, _context: Any) -> None:
        for name, value in self.__dict__.items():
            object.__setattr__(self, name, _freeze_json(value))


class OperationStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    DENIED = "denied"
    UNAVAILABLE = "unavailable"


class RiskLevel(StrEnum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"


class ValidationEnvironment(StrEnum):
    HOST = "host"
    SIMULATOR = "simulator"
    TARGET_BUILD = "target_build"
    HARDWARE = "hardware"


class OperationErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    NOT_FOUND = "not_found"
    UNSUPPORTED = "unsupported"
    POLICY_DENIED = "policy_denied"
    APPROVAL_REQUIRED = "approval_required"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    DEPENDENCY_MISSING = "dependency_missing"
    EXECUTION_FAILED = "execution_failed"
    ARTIFACT_INVALID = "artifact_invalid"
    TARGET_MISMATCH = "target_mismatch"
    INTERNAL = "internal"


class OperationEventType(StrEnum):
    OPERATION_CREATED = "operation_created"
    OPERATION_STARTED = "operation_started"
    OPERATION_PROGRESS = "operation_progress"
    OPERATION_OUTPUT = "operation_output"
    OPERATION_COMPLETED = "operation_completed"
    OPERATION_FAILED = "operation_failed"
    OPERATION_CANCELLED = "operation_cancelled"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_DENIED = "approval_denied"
    DEVICE_DISCOVERED = "device_discovered"
    DEVICE_RESERVED = "device_reserved"
    DEVICE_RELEASED = "device_released"
    ARTIFACT_CREATED = "artifact_created"
    WORKFLOW_CHECKPOINTED = "workflow_checkpointed"


class ApprovalOutcome(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"


class TargetIdentity(ContractModel):
    """Stable configured identity for a logical or physical operation target."""

    target_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    kind: Literal["board", "probe", "host", "network"]
    vendor: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    serial_number: str | None = Field(default=None, max_length=128, repr=False)


class Artifact(ContractModel):
    path: str = Field(min_length=1, max_length=2048)
    artifact_type: str = Field(min_length=1, max_length=64, pattern=_IDENTIFIER_PATTERN)
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=_SHA256_PATTERN)
    producing_operation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    target: TargetIdentity | None = None
    created_at: AwareDatetime
    toolchain: str | None = Field(default=None, max_length=256)
    build_configuration_sha256: str | None = Field(default=None, pattern=_SHA256_PATTERN)


class OperationError(ContractModel):
    code: OperationErrorCode
    message: str = Field(min_length=1, max_length=4096)
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=FrozenDict)


class ExecutionContext(ContractModel):
    execution_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    project_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    principal: str = Field(min_length=1, max_length=256)
    project_root: str = Field(min_length=1, max_length=4096)
    target: TargetIdentity | None = None
    capabilities: tuple[str, ...] = ()
    correlation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)


class OperationRequest(ContractModel):
    operation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    operation: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    parameters: dict[str, Any] = Field(default_factory=FrozenDict)
    target: TargetIdentity | None = None
    backend: str | None = Field(default=None, max_length=128, pattern=_IDENTIFIER_PATTERN)
    requesting_principal: str = Field(min_length=1, max_length=256)
    correlation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    created_at: AwareDatetime
    timeout_seconds: int = Field(default=1800, ge=1, le=86400)


class OperationResult(ContractModel):
    schema_version: Literal["1.1"] = "1.1"  # type: ignore[assignment]  # Details are added in 1.1.
    operation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    operation: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    status: OperationStatus
    risk: RiskLevel
    target: TargetIdentity | str | None = None
    backend: str | None = Field(default=None, max_length=128, pattern=_IDENTIFIER_PATTERN)
    validated_on: ValidationEnvironment
    duration_ms: int = Field(ge=0)
    artifacts: tuple[Artifact, ...] = ()
    details: dict[str, Any] = Field(default_factory=FrozenDict)
    warnings: tuple[str, ...] = ()
    errors: tuple[OperationError, ...] = ()
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    exit_code: int | None = None

    @model_validator(mode="after")
    def validate_completion_time(self) -> Self:
        if (
            self.completed_at is not None
            and self.started_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError("completed_at cannot precede started_at")
        return self


def migrate_operation_result_v1_0(payload: Mapping[str, Any]) -> OperationResult:
    """Explicitly migrate the strict 1.0 result contract to details-bearing 1.1."""
    if not isinstance(payload, Mapping):
        raise TypeError("legacy operation result must be a mapping")
    if payload.get("schema_version") != "1.0":
        raise ValueError("operation result migration requires schema_version 1.0")
    legacy_fields = {
        "schema_version",
        "operation_id",
        "operation",
        "status",
        "risk",
        "target",
        "backend",
        "validated_on",
        "duration_ms",
        "artifacts",
        "warnings",
        "errors",
        "started_at",
        "completed_at",
        "exit_code",
    }
    extra = sorted(
        repr(key)
        for key in payload
        if not isinstance(key, str) or key not in legacy_fields
    )
    if extra:
        raise ValueError(f"legacy operation result has unsupported field(s): {', '.join(extra)}")
    migrated = dict(payload)
    migrated["schema_version"] = "1.1"
    migrated["details"] = {}
    return OperationResult.model_validate_json(json.dumps(migrated))


class OperationEvent(ContractModel):
    event_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    operation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    sequence: int = Field(ge=0)
    event_type: OperationEventType
    timestamp: AwareDatetime
    correlation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    payload: dict[str, Any] = Field(default_factory=FrozenDict)


class ApprovalRequest(ContractModel):
    schema_version: Literal["1.1"] = "1.1"  # type: ignore[assignment]  # Per-contract version migration.
    approval_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    operation_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    requester_principal: str = Field(min_length=1, max_length=256)
    operation: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    parameters_sha256: str = Field(pattern=_SHA256_PATTERN)
    target: TargetIdentity
    backend: str | None = Field(default=None, max_length=128, pattern=_IDENTIFIER_PATTERN)
    artifact_sha256: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    policy_revision: str = Field(min_length=1, max_length=128)
    timeout_seconds: int = Field(default=1800, ge=1, le=86400)
    created_at: AwareDatetime
    expires_at: AwareDatetime
    nonce: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def validate_expiration(self) -> Self:
        if self.expires_at <= self.created_at:
            raise ValueError("approval expiry must follow creation time")
        return self


def migrate_approval_request_v1_0(payload: Mapping[str, Any]) -> ApprovalRequest:
    """Explicitly migrate the strict 1.0 approval request to contract 1.1."""
    if not isinstance(payload, Mapping):
        raise TypeError("legacy approval request must be a mapping")
    if payload.get("schema_version") != "1.0":
        raise ValueError("approval request migration requires schema_version 1.0")
    legacy_fields = {
        "schema_version",
        "approval_id",
        "operation_id",
        "requester_principal",
        "operation",
        "parameters_sha256",
        "target",
        "backend",
        "artifact_sha256",
        "policy_revision",
        "created_at",
        "expires_at",
        "nonce",
    }
    extra = sorted(
        repr(key)
        for key in payload
        if not isinstance(key, str) or key not in legacy_fields
    )
    if extra:
        raise ValueError(f"legacy approval request has unsupported field(s): {', '.join(extra)}")
    migrated = dict(payload)
    migrated["schema_version"] = "1.1"
    migrated["timeout_seconds"] = 1800
    return ApprovalRequest.model_validate_json(json.dumps(migrated))


class ApprovalDecision(ContractModel):
    approval_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    outcome: ApprovalOutcome
    approver_principal: str = Field(min_length=1, max_length=256)
    decided_at: AwareDatetime
    decision_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    reason: str | None = Field(default=None, max_length=2048)


class Capability(ContractModel):
    name: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    version: str = Field(min_length=1, max_length=64)
    operations: tuple[str, ...] = Field(min_length=1)
    risk: RiskLevel
    platforms: tuple[str, ...] = ()
    required_dependencies: tuple[str, ...] = ()
    description: str = Field(min_length=1, max_length=2048)


class ValidationEvidence(ContractModel):
    evidence_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER_PATTERN)
    category: str = Field(min_length=1, max_length=64, pattern=_IDENTIFIER_PATTERN)
    status: Literal["passed", "failed", "skipped", "pending"]
    environment: ValidationEnvironment
    command: str | None = Field(default=None, max_length=4096)
    result: str = Field(min_length=1, max_length=4096)
    artifact_ids: tuple[str, ...] = ()
    started_at: AwareDatetime
    completed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_completion_time(self) -> Self:
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("completed_at cannot precede started_at")
        return self


CONTRACT_MODELS: tuple[type[ContractModel], ...] = (
    OperationRequest,
    OperationResult,
    OperationEvent,
    OperationError,
    ExecutionContext,
    TargetIdentity,
    Artifact,
    ApprovalRequest,
    ApprovalDecision,
    Capability,
    ValidationEvidence,
)


def contract_schemas() -> dict[str, dict[str, Any]]:
    """Generate deterministic draft 2020-12 JSON Schemas from the model contracts."""
    schemas = {}
    for model in CONTRACT_MODELS:
        schema = model.model_json_schema(mode="validation")
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        schemas[model.__name__] = schema
    return schemas
