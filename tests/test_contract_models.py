"""Versioned core-model and generated JSON Schema contracts."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from antness.core.models import (
    CONTRACT_MODELS,
    ApprovalDecision,
    ApprovalOutcome,
    ApprovalRequest,
    Artifact,
    Capability,
    ExecutionContext,
    OperationError,
    OperationErrorCode,
    OperationEvent,
    OperationEventType,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
    ValidationEvidence,
    contract_schemas,
    migrate_approval_request_v1_0,
    migrate_operation_result_v1_0,
)

ROOT = Path(__file__).parents[1]
SCHEMA_DIRECTORY = ROOT / "schemas" / "contracts"
PACKAGE_SCHEMA_DIRECTORY = ROOT / "src" / "antness" / "schemas"
NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
HASH = "a" * 64


def identifier_schema_name(model_name: str) -> str:
    words = []
    for index, char in enumerate(model_name):
        if char.isupper() and index:
            words.append("_")
        words.append(char.lower())
    return "".join(words) + ".schema.json"


def target() -> TargetIdentity:
    return TargetIdentity(target_id="board-1", kind="board", vendor="Example", model="Board A")


def test_all_contract_schemas_match_models_and_packaged_copies() -> None:
    generated = contract_schemas()
    assert len(generated) == 11
    assert set(generated) == {model.__name__ for model in CONTRACT_MODELS}

    for model_name, expected in generated.items():
        model = next(model for model in CONTRACT_MODELS if model.__name__ == model_name)
        filename = identifier_schema_name(model_name)
        checkout_schema = json.loads((SCHEMA_DIRECTORY / filename).read_text(encoding="utf-8"))
        package_schema = json.loads((PACKAGE_SCHEMA_DIRECTORY / filename).read_text(encoding="utf-8"))
        assert checkout_schema == expected
        assert package_schema == expected
        assert checkout_schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert checkout_schema["additionalProperties"] is False
        assert checkout_schema["properties"]["schema_version"]["const"] == model.model_fields["schema_version"].default


def test_operation_request_round_trip_rejects_unknown_fields_and_versions() -> None:
    source = {"nested": {"values": [1, 2]}}
    request = OperationRequest(
        operation_id="op_001",
        operation="build",
        parameters=source,
        target=target(),
        requesting_principal="human:local",
        correlation_id="corr_1",
        created_at=NOW,
    )

    serialized = request.model_dump_json()
    restored = OperationRequest.model_validate_json(serialized)
    assert restored == request
    assert request.schema_version == "1.0"
    source["nested"]["values"].append(3)
    assert request.parameters["nested"]["values"] == (1, 2)
    with pytest.raises(TypeError, match="immutable"):
        request.parameters["nested"]["changed"] = True
    with pytest.raises(ValidationError):
        OperationRequest.model_validate({**request.model_dump(), "unexpected": True})
    with pytest.raises(ValidationError):
        OperationRequest.model_validate({**request.model_dump(), "schema_version": "2.0"})


def test_operation_result_serializes_typed_nested_errors_artifacts_and_status() -> None:
    artifact = Artifact(
        path="build/app.elf",
        artifact_type="elf",
        size_bytes=1024,
        sha256=HASH,
        producing_operation_id="op_001",
        target=target(),
        created_at=NOW,
        toolchain="arm-none-eabi-gcc 14.2",
    )
    error = OperationError(code=OperationErrorCode.EXECUTION_FAILED, message="compiler failed")
    result = OperationResult(
        operation_id="op_001",
        operation="build",
        status=OperationStatus.FAILED,
        risk=RiskLevel.R1,
        target=target(),
        backend="zephyr",
        validated_on=ValidationEnvironment.HOST,
        duration_ms=234,
        artifacts=(artifact,),
        errors=(error,),
        started_at=NOW,
        completed_at=NOW + timedelta(seconds=1),
        exit_code=2,
    )

    payload = json.loads(result.model_dump_json())
    assert payload["schema_version"] == "1.1"
    assert payload["status"] == "failed"
    assert payload["risk"] == "R1"
    assert payload["artifacts"][0]["sha256"] == HASH
    assert payload["errors"][0]["code"] == "execution_failed"
    with pytest.raises(ValidationError, match="completed_at"):
        OperationResult.model_validate({**result.model_dump(), "completed_at": NOW - timedelta(seconds=1)})


def test_documented_operation_result_example_validates_as_versioned_json() -> None:
    result = OperationResult.model_validate_json(
        json.dumps(
            {
                "schema_version": "1.1",
                "operation_id": "op_001",
                "operation": "build",
                "status": "success",
                "target": "stm32h743",
                "backend": "zephyr",
                "risk": "R1",
                "validated_on": "host",
                "duration_ms": 12450,
                "artifacts": [],
                "warnings": [],
                "errors": [],
            }
        )
    )

    assert result.target == "stm32h743"
    assert result.status is OperationStatus.SUCCESS


def test_operation_result_v1_0_requires_explicit_migration() -> None:
    legacy = {
        "schema_version": "1.0",
        "operation_id": "op_001",
        "operation": "build",
        "status": "success",
        "risk": "R1",
        "target": "stm32h743",
        "backend": "zephyr",
        "validated_on": "host",
        "duration_ms": 12,
        "artifacts": [],
        "warnings": [],
        "errors": [],
    }

    migrated = migrate_operation_result_v1_0(legacy)

    assert migrated.schema_version == "1.1"
    assert migrated.details == {}
    with pytest.raises(ValueError, match="unsupported field"):
        migrate_operation_result_v1_0({**legacy, "unexpected": True})


def test_target_artifact_and_operation_bounds_fail_deterministically() -> None:
    with pytest.raises(ValidationError):
        TargetIdentity(target_id="../device", kind="board")
    with pytest.raises(ValidationError):
        Artifact(
            path="firmware.bin",
            artifact_type="bin",
            size_bytes=-1,
            sha256="not-a-hash",
            producing_operation_id="op_1",
            created_at=NOW,
        )
    with pytest.raises(ValidationError):
        OperationRequest(
            operation_id="op_1",
            operation="flash",
            requesting_principal="human",
            correlation_id="corr_1",
            created_at=NOW,
            timeout_seconds=86401,
        )


def test_approval_request_is_target_bound_hashed_and_expires_after_creation() -> None:
    approval = ApprovalRequest(
        approval_id="approval_1",
        operation_id="op_1",
        requester_principal="agent:firmware-engineer",
        operation="flash",
        parameters_sha256=HASH,
        target=target(),
        artifact_sha256="b" * 64,
        policy_revision="sha256:policy-1",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
        nonce="non-reusable-approval-nonce-01",
    )
    decision = ApprovalDecision(
        approval_id=approval.approval_id,
        outcome=ApprovalOutcome.DENIED,
        approver_principal="human:operator",
        decided_at=NOW + timedelta(seconds=2),
        decision_id="decision_1",
    )
    assert decision.model_dump(mode="json")["outcome"] == "denied"
    assert approval.schema_version == "1.1"
    with pytest.raises(ValidationError, match="expiry"):
        ApprovalRequest.model_validate({**approval.model_dump(), "expires_at": NOW})


def test_approval_request_v1_0_migrates_explicitly_to_v1_1_with_default_timeout() -> None:
    current = ApprovalRequest(
        approval_id="approval_1",
        operation_id="op_1",
        requester_principal="agent:firmware-engineer",
        operation="flash",
        parameters_sha256=HASH,
        target=target(),
        policy_revision="sha256:policy-1",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
        nonce="non-reusable-approval-nonce-01",
    )
    legacy = current.model_dump(mode="json")
    legacy["schema_version"] = "1.0"
    legacy.pop("timeout_seconds")

    migrated = migrate_approval_request_v1_0(legacy)

    assert migrated.schema_version == "1.1"
    assert migrated.timeout_seconds == 1800
    with pytest.raises(ValueError, match="unsupported field"):
        migrate_approval_request_v1_0({**legacy, "new_field": True})
    with pytest.raises(ValueError, match="unsupported field"):
        migrate_approval_request_v1_0({**legacy, 5: "invalid key"})


def test_events_context_capability_and_validation_evidence_are_versioned() -> None:
    event = OperationEvent(
        event_id="event_1",
        operation_id="op_1",
        sequence=0,
        event_type=OperationEventType.OPERATION_STARTED,
        timestamp=NOW,
        correlation_id="corr_1",
        payload={"phase": "compile"},
    )
    context = ExecutionContext(
        execution_id="execution_1",
        project_id="project_1",
        principal="human:operator",
        project_root="/workspace/firmware",
        target=target(),
        capabilities=("build", "test"),
        correlation_id="corr_1",
    )
    capability = Capability(
        name="zephyr.build",
        version="1.0",
        operations=("build",),
        risk=RiskLevel.R1,
        platforms=("linux", "windows"),
        description="Build a configured Zephyr workspace.",
    )
    evidence = ValidationEvidence(
        evidence_id="evidence_1",
        category="contract",
        status="passed",
        environment=ValidationEnvironment.HOST,
        command="pytest -q",
        result="All contract tests passed.",
        started_at=NOW,
        completed_at=NOW + timedelta(seconds=3),
    )

    assert event.model_dump(mode="json")["event_type"] == "operation_started"
    assert context.model_dump(mode="json")["target"]["target_id"] == "board-1"
    assert capability.model_dump(mode="json")["operations"] == ["build"]
    assert evidence.model_dump(mode="json")["environment"] == "host"
    with pytest.raises(ValidationError, match="completed_at"):
        ValidationEvidence.model_validate({**evidence.model_dump(), "completed_at": NOW - timedelta(seconds=1)})
