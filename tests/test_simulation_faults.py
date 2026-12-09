from __future__ import annotations

from typing import Literal

import pytest
from pydantic import ValidationError

from antness.core.models import RiskLevel, TargetIdentity
from antness.simulators import (
    FaultInjectionDenied,
    FaultInjectionRegistry,
    FaultInjectionRequest,
    FaultInjectionTarget,
    FaultKind,
    validate_fault_injection,
)


def target(
    *,
    target_id: str = "sim-1",
    environment: Literal["simulator", "lab"] = "simulator",
    allowed_faults: tuple[FaultKind, ...] = (FaultKind.PACKET_DROP, FaultKind.RESPONSE_DELAY),
    max_duration_ms: int = 1000,
    max_probability: float = 0.5,
) -> FaultInjectionTarget:
    return FaultInjectionTarget(
        target=TargetIdentity(
            target_id=target_id,
            kind="board" if environment == "lab" else "host",
        ),
        environment=environment,
        scenario_ids=("network-retry",),
        allowed_faults=allowed_faults,
        max_duration_ms=max_duration_ms,
        max_probability=max_probability,
    )


def request(
    *,
    target_id: str = "sim-1",
    scenario_id: str = "network-retry",
    fault_kind: FaultKind = FaultKind.PACKET_DROP,
    duration_ms: int = 500,
    probability: float = 0.25,
) -> FaultInjectionRequest:
    return FaultInjectionRequest(
        target_id=target_id,
        scenario_id=scenario_id,
        fault_kind=fault_kind,
        duration_ms=duration_ms,
        probability=probability,
        seed=42,
    )


def test_registered_simulator_target_produces_bounded_r1_plan_only() -> None:
    registry = FaultInjectionRegistry(targets=(target(),))

    plan = validate_fault_injection(registry, request())

    assert plan.target.target_id == "sim-1"
    assert plan.environment == "simulator"
    assert plan.risk is RiskLevel.R1
    assert plan.seed == 42


def test_designated_lab_target_is_classified_r3() -> None:
    registry = FaultInjectionRegistry(targets=(target(target_id="lab-board-1", environment="lab"),))

    plan = validate_fault_injection(registry, request(target_id="lab-board-1"))

    assert plan.environment == "lab"
    assert plan.risk is RiskLevel.R3


def test_registry_binds_environment_to_configured_target_kind() -> None:
    with pytest.raises(ValidationError, match="configured host"):
        FaultInjectionTarget(
            target=TargetIdentity(target_id="sim-board", kind="board"),
            environment="simulator",
            scenario_ids=("network-retry",),
            allowed_faults=(FaultKind.PACKET_DROP,),
            max_duration_ms=100,
            max_probability=0.1,
        )
    with pytest.raises(ValidationError, match="debug probes"):
        FaultInjectionTarget(
            target=TargetIdentity(target_id="lab-probe", kind="probe"),
            environment="lab",
            scenario_ids=("network-retry",),
            allowed_faults=(FaultKind.PACKET_DROP,),
            max_duration_ms=100,
            max_probability=0.1,
        )


def test_unregistered_physical_or_mismatched_targets_are_rejected() -> None:
    registry = FaultInjectionRegistry(targets=(target(),))

    with pytest.raises(FaultInjectionDenied, match="not designated"):
        validate_fault_injection(registry, request(target_id="board-production"))
    with pytest.raises(ValidationError):
        FaultInjectionTarget(
            target=TargetIdentity(target_id="board-production", kind="board"),
            environment="physical",  # type: ignore[arg-type]
            scenario_ids=("network-retry",),
            allowed_faults=(FaultKind.PACKET_DROP,),
            max_duration_ms=100,
            max_probability=0.1,
        )


@pytest.mark.parametrize(
    ("request_changes", "error"),
    [
        ({"scenario_id": "other-scenario"}, "scenario is not designated"),
        ({"fault_kind": FaultKind.RESOURCE_TIMEOUT}, "fault kind is not allowed"),
        ({"duration_ms": 1001}, "duration exceeds"),
        ({"probability": 0.75}, "probability exceeds"),
    ],
)
def test_registry_rejects_unsupported_scenarios_faults_and_limits(
    request_changes: dict[str, object], error: str
) -> None:
    registry = FaultInjectionRegistry(targets=(target(),))
    request_data = request().model_dump()
    request_data.update(request_changes)

    with pytest.raises(FaultInjectionDenied, match=error):
        validate_fault_injection(registry, FaultInjectionRequest.model_validate(request_data))


def test_fault_target_and_registry_reject_duplicates() -> None:
    with pytest.raises(ValidationError, match="scenario IDs must be unique"):
        FaultInjectionTarget(
            target=TargetIdentity(target_id="sim-1", kind="host"),
            environment="simulator",
            scenario_ids=("network-retry", "network-retry"),
            allowed_faults=(FaultKind.PACKET_DROP,),
            max_duration_ms=100,
            max_probability=0.1,
        )
    with pytest.raises(ValidationError, match="target IDs must be unique"):
        FaultInjectionRegistry(targets=(target(), target()))


def test_fault_request_rejects_unbounded_or_nonsoftware_faults() -> None:
    with pytest.raises(ValidationError):
        FaultInjectionRequest(
            target_id="sim-1",
            scenario_id="network-retry",
            fault_kind="power_cut",  # type: ignore[arg-type]
            duration_ms=500,
            probability=0.25,
            seed=42,
        )
    with pytest.raises(ValidationError):
        request(duration_ms=60_001)
    with pytest.raises(ValidationError):
        FaultInjectionRequest(
            target_id="sim-1",
            scenario_id="network-retry",
            fault_kind=FaultKind.PACKET_DROP,
            duration_ms=500,
            probability=1.5,
            seed=42,
        )
    with pytest.raises(ValidationError):
        request(probability=float("nan"))
    with pytest.raises(ValidationError):
        target(max_probability=float("nan"))
