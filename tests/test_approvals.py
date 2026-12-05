"""Host-only tests for target-bound, one-time approval decisions."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from antness.core.models import (
    ApprovalOutcome,
    Capability,
    OperationRequest,
    RiskLevel,
    TargetIdentity,
)
from antness.core.registry import CapabilityRegistry, OperationDefinition
from antness.evidence.artifacts import ArtifactRegistry
from antness.policy.approvals import (
    ApprovalAlreadyConsumedError,
    ApprovalAuthorizationError,
    ApprovalBindingError,
    ApprovalEngine,
    ApprovalExpiredError,
    ApprovalPolicyError,
    ApprovalStateError,
)
from antness.policy.risk import RiskClassification, RiskEngine

NOW = datetime(2026, 12, 4, 21, tzinfo=UTC)


class FakeClock:
    def __init__(self) -> None:
        self.value = NOW
        self.monotonic_value = 1000.0

    def __call__(self) -> datetime:
        return self.value

    def monotonic(self) -> float:
        return self.monotonic_value


class HumanAuthority:
    """Explicit test authority standing in for a separately trusted human channel."""

    def __init__(self, *, allowed: bool = True) -> None:
        self.allowed = allowed

    def authorize(self, request, approver_principal, outcome) -> bool:
        return self.allowed and approver_principal.startswith("human:")


def target() -> TargetIdentity:
    return TargetIdentity(target_id="board-42", kind="board", vendor="Example", model="Board")


def world(
    risk: RiskLevel = RiskLevel.R3,
    *,
    authority: HumanAuthority | None = None,
    artifact_registry: ArtifactRegistry | None = None,
    clock: FakeClock | None = None,
    max_approvals: int = 10_000,
) -> tuple[ApprovalEngine, OperationRequest, RiskClassification, FakeClock]:
    capability = Capability(
        name="antness.test.hardware",
        version="1.0",
        operations=("hardware.reset",),
        risk=risk,
        description="Test target-bound operation.",
    )
    definition = OperationDefinition(
        capability=capability,
        required_parameters=frozenset({"mode"}),
        allowed_parameters=frozenset({"mode"}),
        parameter_types={"mode": int},
    )
    risk_engine = RiskEngine(CapabilityRegistry((definition,)))
    request = OperationRequest(
        operation_id="op_reset_42",
        operation="hardware.reset",
        parameters={"mode": 1},
        target=target(),
        backend="test-probe",
        requesting_principal="agent:firmware-engineer",
        correlation_id="corr_reset_42",
        created_at=NOW,
        timeout_seconds=120,
    )
    engine_clock = clock or FakeClock()
    approvals = ApprovalEngine(
        risk_engine,
        authority=authority,
        artifact_registry=artifact_registry,
        clock=engine_clock,
        monotonic_clock=engine_clock.monotonic,
        max_approvals=max_approvals,
    )
    return approvals, request, risk_engine.classify(request), engine_clock


def approved(
    approvals: ApprovalEngine,
    request: OperationRequest,
    classification: RiskClassification,
    *,
    artifact_sha256: str | None = None,
) -> str:
    approval = approvals.request_approval(request, artifact_sha256=artifact_sha256)
    approvals.record_decision(
        approval.approval_id,
        approver_principal="human:operator",
        outcome=ApprovalOutcome.APPROVED,
    )
    return approval.approval_id


def test_request_binds_operation_target_timeout_artifact_and_policy(tmp_path) -> None:
    artifact_path = tmp_path / "firmware.bin"
    artifact_path.write_bytes(b"approved build output")
    artifact_registry = ArtifactRegistry(tmp_path)
    artifact = artifact_registry.register(
        "firmware.bin",
        artifact_type="bin",
        producing_operation_id="op_reset_42",
        target=target(),
    )
    approvals, request, classification, _clock = world(
        authority=HumanAuthority(),
        artifact_registry=artifact_registry,
    )

    approval = approvals.request_approval(request, artifact_sha256=artifact.sha256)

    assert approval.operation_id == request.operation_id
    assert approval.operation == request.operation
    assert approval.requester_principal == request.requesting_principal
    assert approval.parameters_sha256 == classification.parameters_sha256
    assert approval.target == request.target
    assert approval.backend == request.backend
    assert approval.artifact_sha256 == artifact.sha256
    assert approval.policy_revision == classification.policy_revision
    assert approval.timeout_seconds == request.timeout_seconds
    assert approval.expires_at - approval.created_at == timedelta(minutes=5)
    assert approval.nonce


@pytest.mark.parametrize("risk", [RiskLevel.R0, RiskLevel.R1, RiskLevel.R4])
def test_request_generation_rejects_risk_outside_supported_approval_range(risk: RiskLevel) -> None:
    approvals, request, _classification, _clock = world(risk, authority=HumanAuthority())

    with pytest.raises(ApprovalPolicyError):
        approvals.request_approval(request)


def test_r4_remains_denied_even_with_an_authority() -> None:
    approvals, request, _classification, _clock = world(RiskLevel.R4, authority=HumanAuthority())

    with pytest.raises(ApprovalPolicyError, match="R4"):
        approvals.request_approval(request)


def test_untrusted_default_channel_and_requester_self_approval_are_rejected() -> None:
    approvals, request, _classification, _clock = world()
    approval = approvals.request_approval(request)

    with pytest.raises(ApprovalAuthorizationError):
        approvals.record_decision(
            approval.approval_id,
            approver_principal="human:operator",
            outcome=ApprovalOutcome.APPROVED,
        )

    trusted, trusted_request, _trusted_classification, _clock = world(authority=HumanAuthority())
    trusted_approval = trusted.request_approval(trusted_request)
    with pytest.raises(ApprovalAuthorizationError):
        trusted.record_decision(
            trusted_approval.approval_id,
            approver_principal=trusted_request.requesting_principal,
            outcome=ApprovalOutcome.APPROVED,
        )
    with pytest.raises(ApprovalAuthorizationError):
        trusted.record_decision(
            trusted_approval.approval_id,
            approver_principal="agent:second-agent",
            outcome=ApprovalOutcome.APPROVED,
        )


def test_denial_is_recorded_but_never_consumable() -> None:
    approvals, request, _classification, _clock = world(authority=HumanAuthority())
    approval = approvals.request_approval(request)
    decision = approvals.record_decision(
        approval.approval_id,
        approver_principal="human:operator",
        outcome=ApprovalOutcome.DENIED,
        reason="Target is reserved for another task.",
    )

    assert decision.outcome is ApprovalOutcome.DENIED
    with pytest.raises(ApprovalAuthorizationError, match="not approved"):
        approvals.consume(approval.approval_id, request)


def test_approved_decision_is_consumed_once_and_cannot_be_replayed() -> None:
    approvals, request, classification, _clock = world(authority=HumanAuthority())
    approval_id = approved(approvals, request, classification)

    consumed = approvals.consume(approval_id, request)

    assert consumed.decision.outcome is ApprovalOutcome.APPROVED
    with pytest.raises(ApprovalAlreadyConsumedError):
        approvals.consume(approval_id, request)


def test_expired_request_cannot_receive_or_consume_a_decision() -> None:
    approvals, request, _classification, clock = world(authority=HumanAuthority())
    approval = approvals.request_approval(request)
    clock.monotonic_value += 300

    with pytest.raises(ApprovalExpiredError):
        approvals.record_decision(
            approval.approval_id,
            approver_principal="human:operator",
            outcome=ApprovalOutcome.APPROVED,
        )


def test_approved_request_that_expires_before_consumption_is_rejected() -> None:
    approvals, request, _classification, clock = world(authority=HumanAuthority())
    approval = approvals.request_approval(request)
    approvals.record_decision(
        approval.approval_id,
        approver_principal="human:operator",
        outcome=ApprovalOutcome.APPROVED,
    )
    clock.monotonic_value += 300

    with pytest.raises(ApprovalExpiredError):
        approvals.consume(approval.approval_id, request)


def test_wall_clock_rollback_does_not_extend_approval_validity() -> None:
    approvals, request, _classification, clock = world(authority=HumanAuthority())
    approval = approvals.request_approval(request)
    clock.value -= timedelta(days=1)
    clock.monotonic_value += 300

    with pytest.raises(ApprovalExpiredError):
        approvals.record_decision(
            approval.approval_id,
            approver_principal="human:operator",
            outcome=ApprovalOutcome.APPROVED,
        )


def test_expired_and_consumed_records_are_pruned_before_bounded_store_rejects_new_work() -> None:
    approvals, request, classification, clock = world(
        authority=HumanAuthority(),
        max_approvals=1,
    )
    first_id = approved(approvals, request, classification)
    approvals.consume(first_id, request)
    second = approvals.request_approval(request)
    assert second.approval_id != first_id

    clock.monotonic_value += 300
    third = approvals.request_approval(request)
    assert third.approval_id != second.approval_id


@pytest.mark.parametrize(
    "changed_request",
    [
        lambda request: request.model_copy(update={"operation_id": "op_substituted"}),
        lambda request: request.model_copy(update={"requesting_principal": "agent:other"}),
        lambda request: request.model_copy(update={"parameters": {"mode": 2}}),
        lambda request: request.model_copy(update={"target": TargetIdentity(target_id="board-43", kind="board")}),
        lambda request: request.model_copy(update={"backend": "other-probe"}),
        lambda request: request.model_copy(update={"timeout_seconds": 30}),
    ],
    ids=["operation", "requester", "parameters", "target", "backend", "timeout"],
)
def test_request_substitution_fails_consumption(changed_request) -> None:
    approvals, request, classification, _clock = world(authority=HumanAuthority())
    approval_id = approved(approvals, request, classification)
    altered = changed_request(request)
    with pytest.raises(ApprovalBindingError):
        approvals.consume(approval_id, altered)


def test_artifact_substitution_fails_without_consuming_original_approval(tmp_path) -> None:
    artifact_path = tmp_path / "firmware.bin"
    artifact_path.write_bytes(b"approved build output")
    artifact_registry = ArtifactRegistry(tmp_path)
    artifact = artifact_registry.register(
        "firmware.bin",
        artifact_type="bin",
        producing_operation_id="op_reset_42",
        target=target(),
    )
    approvals, request, classification, _clock = world(
        authority=HumanAuthority(),
        artifact_registry=artifact_registry,
    )
    approval_id = approved(approvals, request, classification, artifact_sha256=artifact.sha256)
    with pytest.raises(ApprovalBindingError):
        approvals.consume(approval_id, request, artifact_sha256="c" * 64)
    with approvals.consume(approval_id, request, artifact_sha256=artifact.sha256) as consumed:
        assert consumed.decision.outcome is ApprovalOutcome.APPROVED
        assert consumed.artifact is not None
        artifact_path.write_bytes(b"replaced after consumption")
        consumed.artifact.seek(0)
        expected = b"approved build output"
        assert consumed.artifact.read(len(expected)) == expected


def test_artifact_bound_approval_requires_current_registry_verification(tmp_path) -> None:
    artifact_path = tmp_path / "firmware.bin"
    artifact_path.write_bytes(b"approved build output")
    artifact_registry = ArtifactRegistry(tmp_path)
    artifact = artifact_registry.register(
        "firmware.bin",
        artifact_type="bin",
        producing_operation_id="op_reset_42",
        target=target(),
    )
    approvals, request, _classification, _clock = world(authority=HumanAuthority())

    with pytest.raises(ApprovalBindingError, match="configured ArtifactRegistry"):
        approvals.request_approval(request, artifact_sha256=artifact.sha256)

    approvals, request, classification, _clock = world(
        authority=HumanAuthority(),
        artifact_registry=artifact_registry,
    )
    approval_id = approved(approvals, request, classification, artifact_sha256=artifact.sha256)
    artifact_path.write_bytes(b"substituted build output")

    with pytest.raises(ApprovalBindingError, match="snapshot could not be verified"):
        approvals.consume(approval_id, request, artifact_sha256=artifact.sha256)


def test_trusted_risk_engine_cannot_be_replaced_after_approval_creation() -> None:
    approvals, _request, _classification, _clock = world(authority=HumanAuthority())
    with pytest.raises(AttributeError, match="immutable"):
        approvals._risk_engine = approvals._risk_engine  # type: ignore[misc]
    with pytest.raises(AttributeError, match="immutable"):
        del approvals._risk_engine


def test_duplicate_decision_is_rejected() -> None:
    approvals, request, _classification, _clock = world(authority=HumanAuthority())
    approval = approvals.request_approval(request)
    approvals.record_decision(
        approval.approval_id,
        approver_principal="human:operator",
        outcome=ApprovalOutcome.APPROVED,
    )

    with pytest.raises(ApprovalStateError):
        approvals.record_decision(
            approval.approval_id,
            approver_principal="human:other",
            outcome=ApprovalOutcome.APPROVED,
        )


def test_concurrent_consumption_has_exactly_one_winner() -> None:
    approvals, request, classification, _clock = world(authority=HumanAuthority())
    approval_id = approved(approvals, request, classification)

    def consume_once(_index: int) -> bool:
        try:
            approvals.consume(approval_id, request)
            return True
        except ApprovalAlreadyConsumedError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(consume_once, range(24)))

    assert sum(outcomes) == 1

