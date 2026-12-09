"""Allowlisted, plan-only fault injection contracts for simulation and test labs."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel, RiskLevel, TargetIdentity

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_MAX_TARGETS = 128
_MAX_SCENARIOS_PER_TARGET = 64
_MAX_FAULT_DURATION_MS = 60_000


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


FaultIdentifier = Annotated[str, Field(min_length=1, max_length=128, pattern=_IDENTIFIER)]


class FaultKind(StrEnum):
    """Supported software-level faults; physical power and memory faults are excluded."""

    PACKET_DROP = "packet_drop"
    RESPONSE_DELAY = "response_delay"
    CORRUPT_PAYLOAD = "corrupt_payload"
    RESOURCE_TIMEOUT = "resource_timeout"


class FaultInjectionTarget(ContractModel):
    """Trusted entry designating a configured simulation or lab fault target."""

    target: TargetIdentity
    environment: Literal["simulator", "lab"]
    scenario_ids: Annotated[tuple[FaultIdentifier, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1, max_length=_MAX_SCENARIOS_PER_TARGET
    )
    allowed_faults: Annotated[tuple[FaultKind, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1, max_length=len(FaultKind)
    )
    max_duration_ms: int = Field(ge=1, le=_MAX_FAULT_DURATION_MS)
    max_probability: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def validate_unique_designations(self) -> Self:
        if self.environment == "simulator" and self.target.kind != "host":
            raise ValueError("simulator fault targets must identify a configured host")
        if self.environment == "lab" and self.target.kind == "probe":
            raise ValueError("debug probes cannot be fault injection targets")
        if len(self.scenario_ids) != len(set(self.scenario_ids)):
            raise ValueError("fault target scenario IDs must be unique")
        if len(self.allowed_faults) != len(set(self.allowed_faults)):
            raise ValueError("fault target fault kinds must be unique")
        if not math.isfinite(self.max_probability):
            raise ValueError("fault target probability limit must be finite")
        return self


class FaultInjectionRegistry(ContractModel):
    """Immutable bounded allowlist supplied by trusted application configuration."""

    targets: Annotated[tuple[FaultInjectionTarget, ...], BeforeValidator(_as_tuple)] = Field(
        max_length=_MAX_TARGETS
    )

    @model_validator(mode="after")
    def validate_unique_targets(self) -> Self:
        target_ids = [item.target.target_id for item in self.targets]
        if len(target_ids) != len(set(target_ids)):
            raise ValueError("fault injection target IDs must be unique")
        return self


class FaultInjectionRequest(ContractModel):
    """Bounded request for a supported software fault on a designated target."""

    target_id: FaultIdentifier
    scenario_id: FaultIdentifier
    fault_kind: FaultKind
    duration_ms: int = Field(ge=1, le=_MAX_FAULT_DURATION_MS)
    probability: float = Field(gt=0, le=1)
    seed: int = Field(ge=0, le=0xFFFF_FFFF)

    @model_validator(mode="after")
    def validate_finite_probability(self) -> Self:
        if not math.isfinite(self.probability):
            raise ValueError("fault injection probability must be finite")
        return self


class FaultInjectionPlan(ContractModel):
    """Validated fault plan metadata; it is not an execution or authorization token."""

    target: TargetIdentity
    environment: Literal["simulator", "lab"]
    scenario_id: FaultIdentifier
    fault_kind: FaultKind
    duration_ms: int = Field(ge=1, le=_MAX_FAULT_DURATION_MS)
    probability: float = Field(gt=0, le=1)
    seed: int = Field(ge=0, le=0xFFFF_FFFF)
    risk: RiskLevel

    @model_validator(mode="after")
    def validate_finite_probability(self) -> Self:
        if not math.isfinite(self.probability):
            raise ValueError("fault plan probability must be finite")
        return self


class FaultInjectionDenied(ValueError):
    """The request does not match a designated target and its fault policy."""


def validate_fault_injection(
    registry: FaultInjectionRegistry,
    request: FaultInjectionRequest,
) -> FaultInjectionPlan:
    """Validate one request against trusted target metadata without executing it."""
    if not isinstance(registry, FaultInjectionRegistry):
        raise TypeError("fault validation requires a trusted FaultInjectionRegistry")
    if not isinstance(request, FaultInjectionRequest):
        raise TypeError("fault validation requires a FaultInjectionRequest")
    target = next(
        (item for item in registry.targets if item.target.target_id == request.target_id), None
    )
    if target is None:
        raise FaultInjectionDenied("fault injection target is not designated")
    if request.scenario_id not in target.scenario_ids:
        raise FaultInjectionDenied("scenario is not designated for this fault target")
    if request.fault_kind not in target.allowed_faults:
        raise FaultInjectionDenied("fault kind is not allowed for this target")
    if request.duration_ms > target.max_duration_ms:
        raise FaultInjectionDenied("fault duration exceeds the designated target limit")
    if request.probability > target.max_probability:
        raise FaultInjectionDenied("fault probability exceeds the designated target limit")
    risk = RiskLevel.R1 if target.environment == "simulator" else RiskLevel.R3
    return FaultInjectionPlan(
        target=target.target,
        environment=target.environment,
        scenario_id=request.scenario_id,
        fault_kind=request.fault_kind,
        duration_ms=request.duration_ms,
        probability=request.probability,
        seed=request.seed,
        risk=risk,
    )
