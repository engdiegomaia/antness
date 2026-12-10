"""Host-only persistence and security tests for the local evidence store."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import antness.evidence.store as store_module
from antness.core.models import (
    ApprovalDecision,
    ApprovalOutcome,
    ApprovalRequest,
    Artifact,
    OperationEvent,
    OperationEventType,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
    ValidationEvidence,
)
from antness.evidence.store import (
    MAX_RECORD_BYTES,
    EvidenceStore,
    EvidenceStoreConflictError,
    EvidenceStoreCorruptError,
    EvidenceStoreError,
    EvidenceStoreValidationError,
    EvidenceStoreVersionError,
)

NOW = datetime(2099, 12, 4, 12, tzinfo=UTC)
TARGET = TargetIdentity(target_id="board-42", kind="board", vendor="Example", model="Board", serial_number="SN-PRIVATE")


def make_request(operation_id: str = "op-42") -> OperationRequest:
    return OperationRequest(
        operation_id=operation_id,
        operation="build",
        parameters={"profile": "debug"},
        target=TARGET,
        backend="cmake",
        requesting_principal="engineer@example.test",
        correlation_id="correlation-42",
        created_at=NOW,
    )


def store_with_operation(path: Path) -> EvidenceStore:
    store = EvidenceStore(path)
    store.put_project("project-42", {"name": "firmware"})
    store.put_target(TARGET, project_id="project-42")
    store.save_operation(make_request(), project_id="project-42")
    return store


def test_migrates_persists_and_reopens_records(tmp_path: Path) -> None:
    database = tmp_path / "state" / "evidence.sqlite3"
    store = store_with_operation(database)
    event = OperationEvent(
        event_id="event-42",
        operation_id="op-42",
        sequence=0,
        event_type=OperationEventType.OPERATION_CREATED,
        timestamp=NOW,
        correlation_id="correlation-42",
        payload={"source": "cli"},
    )
    store.save_event(event)
    assert store.get("operation", "op-42") is not None
    assert json.loads(store.get("event", "event-42")["payload_json"]) == event.model_dump(mode="json")

    reopened = EvidenceStore(database)
    assert reopened.get("operation", "op-42")["status"] == "pending"
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_target_reservations_are_exclusive_expiring_and_owner_released(tmp_path: Path) -> None:
    store = store_with_operation(tmp_path / "evidence.sqlite3")
    expiry = NOW + timedelta(minutes=5)

    lease = store.reserve_target(
        reservation_id="lease-1", project_id="project-42", target_id=TARGET.target_id,
        owner="engineer-a", expires_at=expiry, now=NOW,
    )
    assert lease["status"] == "active"
    with pytest.raises(EvidenceStoreConflictError, match="active reservation"):
        store.reserve_target(
            reservation_id="lease-2", project_id="project-42", target_id=TARGET.target_id,
            owner="engineer-b", expires_at=expiry, now=NOW,
        )
    assert store.release_target(reservation_id="lease-1", owner="engineer-b", now=NOW) is False
    assert store.release_target(reservation_id="lease-1", owner="engineer-a", now=NOW) is True
    assert store.reserve_target(
        reservation_id="lease-2", project_id="project-42", target_id=TARGET.target_id,
        owner="engineer-b", expires_at=expiry, now=NOW,
    )["status"] == "active"


def test_concurrent_target_reservation_has_exactly_one_winner(tmp_path: Path) -> None:
    store = store_with_operation(tmp_path / "evidence.sqlite3")
    expiry = NOW + timedelta(minutes=5)

    def reserve(reservation_id: str) -> str:
        try:
            store.reserve_target(
                reservation_id=reservation_id, project_id="project-42", target_id=TARGET.target_id,
                owner=reservation_id, expires_at=expiry, now=NOW,
            )
        except EvidenceStoreConflictError:
            return "conflict"
        return "acquired"

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(reserve, ("lease-a", "lease-b")))
    assert sorted(outcomes) == ["acquired", "conflict"]


def test_operation_result_can_update_without_mutating_request_identity(tmp_path: Path) -> None:
    store = store_with_operation(tmp_path / "evidence.sqlite3")
    result = OperationResult(
        operation_id="op-42",
        operation="build",
        status=OperationStatus.SUCCESS,
        risk=RiskLevel.R1,
        target=TARGET,
        backend="cmake",
        validated_on=ValidationEnvironment.HOST,
        duration_ms=120,
        started_at=NOW,
        completed_at=NOW + timedelta(seconds=1),
    )
    store.save_operation(make_request(), project_id="project-42", result=result)
    record = store.get("operation", "op-42")
    assert record["status"] == "success"
    assert json.loads(record["result_json"])["duration_ms"] == 120

    changed = make_request()
    changed = changed.model_copy(update={"parameters": {"profile": "release"}})
    with pytest.raises(EvidenceStoreValidationError, match="already bound"):
        store.save_operation(changed, project_id="project-42", result=result)

    mismatched_target = TargetIdentity(target_id="board-other", kind="board")
    result_with_other_target = result.model_copy(update={"target": mismatched_target})
    with pytest.raises(EvidenceStoreValidationError, match="target differs"):
        store.save_operation(make_request(), project_id="project-42", result=result_with_other_target)


def test_foreign_keys_and_event_sequence_are_enforced(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    with pytest.raises(EvidenceStoreValidationError, match="target does not belong"):
        store.save_operation(make_request(), project_id="missing-project")

    store_with_operation(tmp_path / "evidence.sqlite3")
    event = OperationEvent(
        event_id="event-42",
        operation_id="op-42",
        sequence=0,
        event_type=OperationEventType.OPERATION_STARTED,
        timestamp=NOW,
        correlation_id="correlation-42",
    )
    store.save_event(event)
    duplicate_sequence = event.model_copy(update={"event_id": "event-43"})
    with pytest.raises(EvidenceStoreValidationError, match="relationship or uniqueness"):
        store.save_event(duplicate_sequence)


def test_target_cannot_cross_project_boundary(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-42", {})
    store.put_project("project-other", {})
    other_target = TargetIdentity(target_id="board-other", kind="board")
    store.put_target(other_target, project_id="project-other")
    request = make_request().model_copy(update={"target": other_target})
    with pytest.raises(EvidenceStoreValidationError, match="target does not belong"):
        store.save_operation(request, project_id="project-42")


def test_artifact_approval_and_validation_records_use_relationships(tmp_path: Path) -> None:
    store = store_with_operation(tmp_path / "evidence.sqlite3")
    artifact = Artifact(
        path="build/fw.bin",
        artifact_type="bin",
        size_bytes=7,
        sha256="a" * 64,
        producing_operation_id="op-42",
        target=TARGET,
        created_at=NOW,
        toolchain="compiler 1.0",
    )
    store.save_artifact("artifact-42", artifact, project_id="project-42")
    flash_request = OperationRequest(
        operation_id="op-flash",
        operation="flash",
        parameters={"mode": "verified", "password": "must-not-persist"},
        target=TARGET,
        backend="probe-rs",
        requesting_principal="engineer@example.test",
        correlation_id="correlation-flash",
        created_at=NOW,
    )
    store.save_operation(flash_request, project_id="project-42")
    assert "must-not-persist" not in store.get("operation", "op-flash")["request_json"]
    approval = ApprovalRequest(
        approval_id="approval-42",
        operation_id="op-flash",
        requester_principal="engineer@example.test",
        operation="flash",
        parameters_sha256=hashlib.sha256(
            json.dumps(
                flash_request.parameters,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest(),
        target=TARGET,
        backend="probe-rs",
        artifact_sha256=artifact.sha256,
        policy_revision="policy-1",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=2),
        nonce="nonce_123456789abc",
    )
    store.save_approval_request(approval, project_id="project-42")
    mismatched_approval = approval.model_copy(update={"approval_id": "approval-mismatch", "backend": "other-probe"})
    with pytest.raises(EvidenceStoreValidationError, match="binding differs"):
        store.save_approval_request(mismatched_approval, project_id="project-42")
    for suffix, update in (
        ("requester", {"requester_principal": "other@example.test"}),
        ("timeout", {"timeout_seconds": 30}),
        ("parameters", {"parameters_sha256": "c" * 64}),
    ):
        invalid_approval = approval.model_copy(
            update={"approval_id": f"approval-{suffix}", **update}
        )
        with pytest.raises(EvidenceStoreValidationError, match="binding differs"):
            store.save_approval_request(invalid_approval, project_id="project-42")
    pending_approval = approval.model_copy(update={"approval_id": "approval-pending"})
    store.save_approval_request(pending_approval, project_id="project-42")
    store.prune_oldest(max_records_per_history=1)
    assert store.get("approval_request", "approval-42") is not None
    assert store.get("approval_request", "approval-pending") is not None
    decision = ApprovalDecision(
        approval_id="approval-42",
        outcome=ApprovalOutcome.APPROVED,
        approver_principal="human@example.test",
        decided_at=NOW + timedelta(seconds=1),
        decision_id="decision-42",
    )
    store.save_approval_decision(decision)
    with pytest.raises(EvidenceStoreValidationError, match="relationship or uniqueness"):
        store.save_approval_decision(decision.model_copy(update={"decision_id": "decision-43"}))

    evidence = ValidationEvidence(
        evidence_id="validation-42",
        category="unit",
        status="passed",
        environment=ValidationEnvironment.HOST,
        result="all tests passed",
        artifact_ids=("artifact-42",),
        started_at=NOW,
        completed_at=NOW + timedelta(seconds=5),
    )
    missing_artifact_evidence = evidence.model_copy(
        update={"evidence_id": "validation-missing", "artifact_ids": ("missing-artifact",)}
    )
    with pytest.raises(EvidenceStoreValidationError, match="relationship"):
        store.save_validation_evidence(
            missing_artifact_evidence, project_id="project-42", operation_id="op-42"
        )
    store.save_validation_evidence(evidence, project_id="project-42", operation_id="op-42")
    assert store.get("artifact", "artifact-42") is not None
    assert store.get("approval_request", "approval-42") is not None
    assert store.get("approval_decision", "decision-42") is not None
    assert store.get("validation_evidence", "validation-42") is not None


def test_auxiliary_workflow_step_requires_existing_parent(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-42", {})
    store.put_target(TARGET, project_id="project-42")
    with pytest.raises(EvidenceStoreValidationError, match="relationship"):
        store.save_record(
            "workflow_step", "step-42", {"status": "pending"}, project_id="project-42", parent_id="missing"
        )
    store.save_record("workflow_run", "run-42", {"status": "running"}, project_id="project-42")
    store.save_record(
        "workflow_step", "step-42", {"status": "pending"}, project_id="project-42", parent_id="run-42"
    )
    store.save_record(
        "reservation", "reservation-42", {"lease_id": "lease-42"},
        project_id="project-42", target_id="board-42",
    )
    store.save_record("agent_session", "session-42", {"provider": "mock"}, project_id="project-42")
    assert store.get("workflow_step", "step-42") is not None


def test_payload_credentials_are_redacted_and_export_is_project_scoped(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-42", {"name": "private project", "api_key": "never-store-me"})
    store.put_project("project-other", {"name": "other"})
    store.put_target(TARGET, project_id="project-42")
    request = make_request().model_copy(
        update={"parameters": {"nested": {"password": "never-store-me", "token": "never-store-me"}}}
    )
    store.save_operation(request, project_id="project-42")
    exported = json.loads(store.export_sanitized(project_id="project-42"))
    assert len(exported["projects"]) == 1
    output = json.dumps(exported)
    assert "never-store-me" not in output
    assert "SN-PRIVATE" not in output
    assert "[REDACTED]" in output


def test_bearer_tokens_inside_text_are_redacted(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project(
        "project-42",
        {
            "notes": "Authorization: Bearer abc.def.ghi; ?token=opaque123",
            "private_key": "-----BEGIN PRIVATE KEY-----\\nsecret-key\\n-----END PRIVATE KEY-----",
        },
    )
    persisted = store.get("project", "project-42")["payload_json"]
    assert "abc.def.ghi" not in persisted
    assert "opaque123" not in persisted
    assert "secret-key" not in persisted
    assert "[REDACTED]" in persisted


def test_basic_auth_and_cookie_values_are_redacted(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project(
        "project-42",
        {"notes": "Authorization: Basic dXNlcjpwYXNz Cookie: session=secret-value"},
    )
    persisted = store.get("project", "project-42")["payload_json"]
    assert "dXNlcjpwYXNz" not in persisted
    assert "session=secret-value" not in persisted
    assert "[REDACTED]" in persisted


def test_record_and_export_limits_are_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    with pytest.raises(EvidenceStoreValidationError, match="1 MiB"):
        store.put_project("project-42", {"data": "x" * MAX_RECORD_BYTES})
    with pytest.raises(ValueError, match="limit"):
        store.export_sanitized(limit=0)

    store.put_project("project-43", {"data": "x" * 2_000})
    monkeypatch.setattr(store_module, "MAX_EXPORT_BYTES", 5_000)
    with pytest.raises(EvidenceStoreValidationError, match="byte limit"):
        store.export_sanitized()


def test_corrupt_or_newer_database_fails_without_reinitializing(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a sqlite database")
    with pytest.raises(EvidenceStoreCorruptError):
        EvidenceStore(corrupt)
    assert corrupt.read_bytes() == b"not a sqlite database"

    newer = tmp_path / "newer.sqlite3"
    with sqlite3.connect(newer) as connection:
        connection.execute("PRAGMA user_version = 999")
    with pytest.raises(EvidenceStoreVersionError, match="newer"):
        EvidenceStore(newer)

    invalid_fk = tmp_path / "foreign-key-invalid.sqlite3"
    EvidenceStore(invalid_fk)
    with sqlite3.connect(invalid_fk) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            "INSERT INTO targets(target_id, project_id, payload_json) VALUES ('orphan', 'missing', '{}')"
        )
    with pytest.raises(EvidenceStoreCorruptError, match="foreign-key"):
        EvidenceStore(invalid_fk)


def test_database_permissions_are_restricted_and_symlinks_rejected(tmp_path: Path) -> None:
    if os.name != "posix":
        pytest.skip("POSIX permission bits are not the native Windows ACL model")
    database = tmp_path / "evidence.sqlite3"
    EvidenceStore(database)
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    database.chmod(0o644)
    EvidenceStore(database)
    assert stat.S_IMODE(database.stat().st_mode) == 0o600

    link = tmp_path / "evidence-link.sqlite3"
    link.symlink_to(database)
    with pytest.raises(EvidenceStoreError, match="non-symlink"):
        EvidenceStore(link)


def test_concurrent_first_open_serializes_schema_migration(tmp_path: Path) -> None:
    database = tmp_path / "concurrent.sqlite3"
    with ThreadPoolExecutor(max_workers=2) as executor:
        stores = list(executor.map(EvidenceStore, (database, database)))
    for index, store in enumerate(stores):
        store.put_project(f"project-{index}", {"index": index})
    assert all(store.get("project", f"project-{index}") for index, store in enumerate(stores))


def test_raw_record_identifiers_are_bounded(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    with pytest.raises(EvidenceStoreValidationError, match="128 characters"):
        store.put_project("p" * 129, {})


def test_count_retention_prunes_old_history_and_preserves_project_state(tmp_path: Path) -> None:
    store = store_with_operation(tmp_path / "evidence.sqlite3")
    store.save_operation(
        make_request(),
        project_id="project-42",
        result=OperationResult(
            operation_id="op-42",
            operation="build",
            status=OperationStatus.SUCCESS,
            risk=RiskLevel.R1,
            target=TARGET,
            backend="cmake",
            validated_on=ValidationEnvironment.HOST,
            duration_ms=1,
            started_at=NOW,
            completed_at=NOW + timedelta(seconds=1),
        ),
    )
    for index in range(3):
        store.save_event(
            OperationEvent(
                event_id=f"event-{index}",
                operation_id="op-42",
                sequence=index,
                event_type=OperationEventType.OPERATION_PROGRESS,
                timestamp=NOW + timedelta(seconds=index),
                correlation_id="correlation-42",
            )
        )
        store.save_record(
            "workflow_run", f"run-{index}", {"status": "completed"}, project_id="project-42"
        )
        store.save_record(
            "workflow_step", f"step-{index}", {"status": "completed"},
            project_id="project-42", parent_id=f"run-{index}",
        )
        store.save_record(
            "agent_session", f"session-{index}", {"status": "completed"}, project_id="project-42"
        )
        store.save_validation_evidence(
            ValidationEvidence(
                evidence_id=f"validation-{index}",
                category="unit",
                status="passed",
                environment=ValidationEnvironment.HOST,
                result="passed",
                started_at=NOW,
            ),
            project_id="project-42",
            operation_id="op-42",
        )

    active_request = OperationRequest(
        operation_id="op-active",
        operation="build",
        parameters={"profile": "debug"},
        target=TARGET,
        backend="cmake",
        requesting_principal="engineer@example.test",
        correlation_id="correlation-active",
        created_at=NOW,
    )
    store.save_operation(active_request, project_id="project-42")
    store.save_event(
        OperationEvent(
            event_id="event-active",
            operation_id="op-active",
            sequence=0,
            event_type=OperationEventType.OPERATION_STARTED,
            timestamp=NOW,
            correlation_id="correlation-active",
        )
    )
    store.save_validation_evidence(
        ValidationEvidence(
            evidence_id="validation-pending",
            category="integration",
            status="pending",
            environment=ValidationEnvironment.HOST,
            result="awaiting run",
            started_at=NOW,
        ),
        project_id="project-42",
        operation_id="op-active",
    )
    store.save_record("workflow_run", "run-active", {"status": "running"}, project_id="project-42")
    store.save_record(
        "workflow_step", "step-active", {"status": "running"},
        project_id="project-42", parent_id="run-active",
    )
    store.save_record("agent_session", "session-active", {"status": "active"}, project_id="project-42")

    removed = store.prune_oldest(max_records_per_history=1)
    assert removed["operation_events"] == 2
    assert removed["validation_evidence"] == 2
    assert removed["workflow_runs"] == 2
    assert removed["workflow_steps"] == 2
    assert removed["agent_sessions"] == 2
    assert store.get("project", "project-42") is not None
    assert store.get("operation", "op-42") is not None
    assert store.get("event", "event-0") is None
    assert store.get("event", "event-2") is not None
    assert store.get("event", "event-active") is not None
    assert store.get("validation_evidence", "validation-pending") is not None
    assert store.get("workflow_run", "run-active") is not None
    assert store.get("workflow_step", "step-active") is not None
    assert store.get("agent_session", "session-active") is not None


def test_concurrent_project_writes_are_serialized_by_sqlite(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3", busy_timeout_ms=10_000)

    def write_project(index: int) -> None:
        store.put_project(f"project-{index}", {"index": index})

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(write_project, range(24)))
    assert all(store.get("project", f"project-{index}") is not None for index in range(24))
