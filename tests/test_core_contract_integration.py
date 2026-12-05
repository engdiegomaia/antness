"""Cross-module tests for the versioned policy, approval, and evidence contracts."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from antness.core.models import (
    ApprovalDecision,
    ApprovalOutcome,
    ApprovalRequest,
    Capability,
    OperationEvent,
    OperationEventType,
    OperationRequest,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
    ValidationEvidence,
)
from antness.core.registry import CapabilityRegistry, OperationDefinition
from antness.evidence.store import EvidenceStore
from antness.policy.approvals import ApprovalEngine
from antness.policy.risk import RiskEngine

NOW = datetime(2026, 12, 4, 21, tzinfo=UTC)


class TestHumanAuthority:
    """Model a separately verified human approval channel for this test."""

    def authorize(
        self,
        request: ApprovalRequest,
        approver_principal: str,
        outcome: ApprovalOutcome,
    ) -> bool:
        return (
            request.requester_principal != approver_principal
            and approver_principal == "human:operator"
            and outcome is ApprovalOutcome.APPROVED
        )


def test_registered_risk_approval_and_evidence_survive_database_reopen(tmp_path: Path) -> None:
    target = TargetIdentity(
        target_id="synthetic-board-42",
        kind="board",
        vendor="Antness test fixture",
        model="synthetic",
    )
    request = OperationRequest(
        operation_id="op-contract-42",
        operation="hardware.reset",
        parameters={"mode": 1},
        target=target,
        backend="test-probe",
        requesting_principal="agent:firmware-engineer",
        correlation_id="corr-contract-42",
        created_at=NOW,
        timeout_seconds=120,
    )
    capability = Capability(
        name="antness.test.hardware",
        version="1.0",
        operations=(request.operation,),
        risk=RiskLevel.R3,
        description="Synthetic operation used to test contract integration.",
    )
    definition = OperationDefinition(
        capability=capability,
        required_parameters=frozenset({"mode"}),
        allowed_parameters=frozenset({"mode"}),
        parameter_types={"mode": int},
    )
    risk_engine = RiskEngine(CapabilityRegistry((definition,)))
    classification = risk_engine.classify(request)
    assert classification.risk is RiskLevel.R3

    approvals = ApprovalEngine(
        risk_engine,
        authority=TestHumanAuthority(),
        clock=lambda: NOW,
        monotonic_clock=lambda: 1_000.0,
    )
    approval = approvals.request_approval(request)
    decision = approvals.record_decision(
        approval.approval_id,
        approver_principal="human:operator",
        outcome=ApprovalOutcome.APPROVED,
    )
    consumed = approvals.consume(approval.approval_id, request)
    assert consumed.decision == decision

    database = tmp_path / "evidence.sqlite3"
    store = EvidenceStore(database)
    store.put_project("project-contract-42", {"kind": "test-fixture"})
    store.put_target(target, project_id="project-contract-42")
    store.save_operation(request, project_id="project-contract-42")
    store.save_approval_request(approval, project_id="project-contract-42")
    store.save_approval_decision(decision)

    events = (
        ("event-contract-created", OperationEventType.OPERATION_CREATED),
        ("event-contract-approval", OperationEventType.APPROVAL_REQUESTED),
        ("event-contract-granted", OperationEventType.APPROVAL_GRANTED),
    )
    for sequence, (event_id, event_type) in enumerate(events):
        store.save_event(
            OperationEvent(
                event_id=event_id,
                operation_id=request.operation_id,
                sequence=sequence,
                event_type=event_type,
                timestamp=NOW,
                correlation_id=request.correlation_id,
                payload={"approval_id": approval.approval_id} if sequence else {},
            )
        )
    evidence = ValidationEvidence(
        evidence_id="evidence-contract-42",
        category="contract",
        status="passed",
        environment=ValidationEnvironment.HOST,
        result=(
            "Host-side risk classification and one-time approval assertions passed; "
            "persistence checks are still in progress."
        ),
        started_at=NOW,
        completed_at=NOW,
    )
    store.save_validation_evidence(
        evidence,
        project_id="project-contract-42",
        operation_id=request.operation_id,
    )

    reopened = EvidenceStore(database)
    stored_operation = reopened.get("operation", request.operation_id)
    stored_approval = reopened.get("approval_request", approval.approval_id)
    stored_decision = reopened.get("approval_decision", decision.decision_id)
    stored_evidence = reopened.get("validation_evidence", evidence.evidence_id)

    assert stored_operation is not None
    assert stored_approval is not None
    assert stored_decision is not None
    assert stored_evidence is not None
    restored_request = OperationRequest.model_validate_json(stored_operation["request_json"])
    restored_approval = type(approval).model_validate_json(stored_approval["payload_json"])
    restored_decision = ApprovalDecision.model_validate_json(stored_decision["payload_json"])
    restored_evidence = ValidationEvidence.model_validate_json(stored_evidence["payload_json"])
    assert restored_request.target == target
    assert restored_approval.parameters_sha256 == classification.parameters_sha256
    assert restored_approval.policy_revision == classification.policy_revision
    assert restored_decision.outcome is ApprovalOutcome.APPROVED
    assert restored_evidence.environment is ValidationEnvironment.HOST
    assert stored_operation["status"] == "pending"  # Approval was consumed; no hardware action ran.

    restored_events = [
        json.loads(reopened.get("event", event_id)["payload_json"])
        for event_id, _event_type in events
    ]
    assert [event["sequence"] for event in restored_events] == [0, 1, 2]
    assert [event["event_type"] for event in restored_events] == [
        "operation_created",
        "approval_requested",
        "approval_granted",
    ]
