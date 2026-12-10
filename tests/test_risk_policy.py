"""Deterministic policy classification over trusted operation capabilities."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from antness.core.models import Capability, OperationRequest, RiskLevel, TargetIdentity
from antness.core.registry import (
    CapabilityRegistry,
    CapabilityRegistryError,
    OperationDefinition,
    RiskCondition,
    UnknownCapabilityError,
)
from antness.policy.defaults import build_default_risk_engine
from antness.policy.risk import (
    InvalidOperationParametersError,
    RiskEngine,
    TargetRequiredError,
    classify_parameters,
)

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def request(
    operation: str,
    parameters: dict[str, object] | None = None,
    *,
    target: TargetIdentity | None = None,
) -> OperationRequest:
    return OperationRequest(
        operation_id="op_policy_test",
        operation=operation,
        parameters=parameters or {},
        target=target,
        requesting_principal="human:test",
        correlation_id="corr_policy_test",
        created_at=NOW,
    )


def definition(
    operation: str,
    risk: RiskLevel,
    *,
    conditions: tuple[RiskCondition, ...] = (),
) -> OperationDefinition:
    return OperationDefinition(
        capability=Capability(
            name=f"antness.test.{operation.replace('.', '_')}",
            version="1.0",
            operations=(operation,),
            risk=risk,
            description="Test capability.",
        ),
        required_parameters=frozenset({"apply"}),
        allowed_parameters=frozenset({"apply"}),
        parameter_types={"apply": bool},
        risk_conditions=conditions,
    )


def test_default_policy_assigns_registered_risk_and_only_elevates_apply() -> None:
    engine = build_default_risk_engine()

    assert engine.classify(request("build", {"track": "mcu", "command": "west build"})).risk is RiskLevel.R1
    assert engine.classify(request("project.initialize", {"apply": False})).risk is RiskLevel.R0
    assert engine.classify(request("project.initialize", {"apply": True})).risk is RiskLevel.R1
    assert engine.classify(request("project.inspect")).risk is RiskLevel.R0


def test_ssh_diagnostics_are_registered_as_target_bound_r2_operations() -> None:
    engine = build_default_risk_engine()
    target = TargetIdentity(target_id="linux-board-1", kind="network")

    for diagnostic in (
        "kernel",
        "os_release",
        "uptime",
        "memory",
        "storage",
        "peripherals_usb",
        "peripherals_iio",
        "peripherals_i2c",
        "peripherals_spi",
        "network_interfaces",
        "media_video",
        "media_sound",
    ):
        assert engine.classify(
            request("diagnostics", {"diagnostic": diagnostic}, target=target)
        ).risk is RiskLevel.R2
    assert engine.classify(
        request(
            "diagnostics",
            {
                "diagnostic": "kernel",
                "hostname": "board.example",
                "port": 22,
                "username": "engineer",
                "known_hosts_sha256": "a" * 64,
                "identity_sha256": "b" * 64,
                "connect_timeout_seconds": 10,
                "max_output_bytes": 128_000,
            },
            target=target,
        )
    ).risk is RiskLevel.R2
    with pytest.raises(InvalidOperationParametersError, match="unsupported"):
        engine.classify(request("diagnostics", {"diagnostic": "kernel; id"}, target=target))
    with pytest.raises(TargetRequiredError):
        engine.classify(request("diagnostics", {"diagnostic": "kernel"}))


@pytest.mark.parametrize(
    "diagnostic",
    [
        "peripherals_usb",
        "peripherals_iio",
        "peripherals_i2c",
        "peripherals_spi",
        "network_interfaces",
        "media_video",
        "media_sound",
    ],
)
def test_added_linux_diagnostics_remain_registered_target_bound_r2_operations(
    diagnostic: str,
) -> None:
    engine = build_default_risk_engine()
    target = TargetIdentity(target_id="linux-board-1", kind="network")

    assert engine.classify(
        request("diagnostics", {"diagnostic": diagnostic}, target=target)
    ).risk is RiskLevel.R2


def test_unknown_operations_fail_closed_and_duplicate_registrations_are_rejected() -> None:
    engine = build_default_risk_engine()
    with pytest.raises(UnknownCapabilityError, match="unregistered operation"):
        engine.classify(request("flash"))

    entry = definition("sample.operation", RiskLevel.R1)
    with pytest.raises(CapabilityRegistryError, match="duplicate operation"):
        CapabilityRegistry((entry, entry))


def test_registry_and_parameter_constraints_are_immutable() -> None:
    types = {"apply": bool}
    entry = OperationDefinition(
        capability=Capability(
            name="antness.test.immutable",
            version="1.0",
            operations=("sample.operation",),
            risk=RiskLevel.R1,
            description="Test capability.",
        ),
        allowed_parameters=frozenset({"apply"}),
        parameter_types=types,
    )
    registry = CapabilityRegistry((entry,))
    engine = RiskEngine(registry)
    types["other"] = str

    with pytest.raises(TypeError):
        entry.parameter_types["other"] = str  # type: ignore[index]
    with pytest.raises(AttributeError, match="immutable"):
        registry.policy_revision = "downgraded"  # type: ignore[misc]
    with pytest.raises(AttributeError, match="immutable"):
        del registry.policy_revision
    with pytest.raises(AttributeError, match="immutable"):
        del registry._definitions
    with pytest.raises(AttributeError):
        engine.registry = CapabilityRegistry(())  # type: ignore[misc]
    assert engine.classify(request("sample.operation", {"apply": True})).risk is RiskLevel.R1


def test_policy_revision_is_stable_across_registration_and_condition_order() -> None:
    first = definition(
        "sample.operation",
        RiskLevel.R0,
        conditions=(
            RiskCondition("apply", True, RiskLevel.R2),
            RiskCondition("apply", False, RiskLevel.R1),
        ),
    )
    reordered = definition(
        "sample.operation",
        RiskLevel.R0,
        conditions=(
            RiskCondition("apply", False, RiskLevel.R1),
            RiskCondition("apply", True, RiskLevel.R2),
        ),
    )
    other = definition("other.operation", RiskLevel.R1)
    assert CapabilityRegistry((first, other)).policy_revision == CapabilityRegistry((other, reordered)).policy_revision


@pytest.mark.parametrize(
    ("parameters", "message"),
    [
        ({}, "missing required"),
        ({"apply": True, "unexpected": 1}, "unrecognized"),
        ({"apply": 1}, "must be bool"),
    ],
)
def test_registered_parameter_contract_rejects_missing_extra_and_wrong_types(
    parameters: dict[str, object], message: str
) -> None:
    engine = RiskEngine(CapabilityRegistry((definition("sample.operation", RiskLevel.R1),)))
    with pytest.raises(InvalidOperationParametersError, match=message):
        engine.classify(request("sample.operation", parameters))


def test_registered_parameter_values_are_enforced_with_exact_types() -> None:
    entry = OperationDefinition(
        capability=Capability(
            name="antness.test.values",
            version="1.0",
            operations=("sample.operation",),
            risk=RiskLevel.R1,
            description="Test capability.",
        ),
        allowed_parameters=frozenset({"mode"}),
        required_parameters=frozenset({"mode"}),
        parameter_types={"mode": int},
        parameter_values={"mode": frozenset({1})},
    )
    engine = RiskEngine(CapabilityRegistry((entry,)))
    assert engine.classify(request("sample.operation", {"mode": 1})).risk is RiskLevel.R1
    with pytest.raises(InvalidOperationParametersError, match="unsupported value"):
        engine.classify(request("sample.operation", {"mode": 2}))


@pytest.mark.parametrize("risk", [RiskLevel.R2, RiskLevel.R3, RiskLevel.R4])
def test_higher_risk_operations_require_a_validated_target(risk: RiskLevel) -> None:
    engine = RiskEngine(CapabilityRegistry((definition("sample.operation", risk),)))
    with pytest.raises(TargetRequiredError, match="requires a validated target"):
        engine.classify(request("sample.operation", {"apply": True}))

    target = TargetIdentity(target_id="board-1", kind="board")
    classified = engine.classify(request("sample.operation", {"apply": True}, target=target))
    assert classified.risk is risk
    assert classified.target_id == "board-1"


@pytest.mark.parametrize("risk", [RiskLevel.R2, RiskLevel.R3, RiskLevel.R4])
def test_high_risk_capability_cannot_disable_target_binding(risk: RiskLevel) -> None:
    entry = OperationDefinition(
        capability=Capability(
            name="antness.test.no_target_override",
            version="1.0",
            operations=("sample.operation",),
            risk=risk,
            description="Test capability.",
        ),
        target_required=False,
    )
    engine = RiskEngine(CapabilityRegistry((entry,)))

    with pytest.raises(TargetRequiredError):
        engine.classify(request("sample.operation"))


def test_risk_conditions_never_lower_the_registered_base_risk() -> None:
    entry = definition(
        "sample.operation",
        RiskLevel.R3,
        conditions=(RiskCondition("apply", True, RiskLevel.R0),),
    )
    engine = RiskEngine(CapabilityRegistry((entry,)))
    target = TargetIdentity(target_id="board-1", kind="board")
    assert engine.classify(request("sample.operation", {"apply": True}, target=target)).risk is RiskLevel.R3


def test_operation_request_cannot_accept_caller_supplied_risk() -> None:
    with pytest.raises(ValidationError):
        OperationRequest.model_validate(
            {
                "operation_id": "op_1",
                "operation": "build",
                "parameters": {"track": "mcu", "command": "west build"},
                "risk": "R0",
                "requesting_principal": "agent:untrusted",
                "correlation_id": "corr_1",
                "created_at": NOW,
            }
        )


def test_parameter_canonical_hash_is_order_independent_and_rejects_unsafe_values() -> None:
    assert classify_parameters({"b": 2, "a": 1}) == classify_parameters({"a": 1, "b": 2})
    with pytest.raises(InvalidOperationParametersError, match="not finite"):
        classify_parameters({"value": float("nan")})
    with pytest.raises(InvalidOperationParametersError, match="unsupported type"):
        classify_parameters({"value": object()})
    cyclic: list[object] = []
    cyclic.append(cyclic)
    with pytest.raises(InvalidOperationParametersError, match="cycles"):
        classify_parameters({"value": cyclic})
    nested: object = None
    for _ in range(40):
        nested = [nested]
    with pytest.raises(InvalidOperationParametersError, match="nesting depth"):
        classify_parameters({"value": nested})

