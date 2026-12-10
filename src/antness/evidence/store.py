"""Local, versioned SQLite persistence for bounded engineering evidence."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Self
from uuid import uuid4

from antness.agents.validation import ProviderValidationRecord
from antness.core.models import (
    ApprovalDecision,
    ApprovalRequest,
    Artifact,
    OperationEvent,
    OperationRequest,
    OperationResult,
    TargetIdentity,
    ValidationEvidence,
)
from antness.workflows.checkpoints import WorkflowCheckpoint

SCHEMA_VERSION = 2
DEFAULT_BUSY_TIMEOUT_MS = 5_000
MAX_RECORD_BYTES = 1_048_576
MAX_EXPORT_ROWS = 10_000
MAX_EXPORT_BYTES = 10_485_760
MAX_PRUNE_BATCH = 1_000
MAX_DEVICE_LEASE_SECONDS = 86_400
_SECRET_KEY = re.compile(
    r"(?:password|passwd|secret|credential|private.?key|api.?key|authorization|cookie|"
    r"access.?token|refresh.?token|(?:^|[_-])token(?:$|[_-]))",
    re.IGNORECASE,
)
_BEARER_TOKEN = re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/-]+=*")
_ASSIGNED_SECRET = re.compile(
    r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|authorization|cookie)\b\s*(?:[=:]|\s)\s*)[^\s,;&]+"
)
_URL_PASSWORD = re.compile(r"(://[^:/@\s]+:)[^@/\s]+(@)")
_BASIC_AUTH = re.compile(r"(?i)(\bauthorization\s*:\s*basic\s+)[A-Za-z0-9+/=]+")
_COOKIE_HEADER = re.compile(r"(?i)(\b(?:set-cookie|cookie)\s*:\s*)[^\r\n]+")
_PRIVATE_KEY_BLOCK = re.compile(
    r"(?ms)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)


class EvidenceStoreError(RuntimeError):
    """A persistence operation failed and was not silently discarded."""


class EvidenceStoreCorruptError(EvidenceStoreError):
    """The configured database failed SQLite integrity validation."""


class EvidenceStoreVersionError(EvidenceStoreError):
    """The database was created by a newer unsupported SDK schema."""


class EvidenceStoreValidationError(EvidenceStoreError):
    """A record is invalid, oversized, or contains an invalid relationship."""


class EvidenceStoreConflictError(EvidenceStoreError):
    """A target already has a live reservation or a lease check failed."""


class DeviceLeaseConflictError(EvidenceStoreError):
    """Another unexpired lease currently owns this target."""


@dataclass(frozen=True, slots=True)
class DeviceLease:
    """A persisted, expiring lease for one configured target."""

    lease_id: str
    project_id: str
    target_id: str
    owner_principal: str
    operation_id: str
    created_at: datetime
    expires_at: datetime


class EvidenceStore:
    """Persist engineering records in a local SQLite database.

    Connections are short-lived and per operation. This keeps thread ownership
    explicit while SQLite serializes writers using its normal locking rules.
    Corrupt or newer stores fail closed; the store never deletes or recreates them.
    """

    __slots__ = ("_busy_timeout_ms", "_path")

    def __init__(self, path: str | Path, *, busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS) -> None:
        if type(busy_timeout_ms) is not int or not 1 <= busy_timeout_ms <= 60_000:
            raise ValueError("busy_timeout_ms must be between 1 and 60000")
        raw_path = str(path)
        if not raw_path or raw_path == ":memory:":
            raise ValueError("EvidenceStore requires an explicit persistent database path")
        self._path = Path(path).expanduser().absolute()
        self._busy_timeout_ms = busy_timeout_ms
        try:
            self._prepare_database_file()
            with closing(self._connect()) as connection:
                self._migrate(connection)
                self._check_integrity(connection)
        except EvidenceStoreError:
            raise
        except sqlite3.DatabaseError as error:
            raise EvidenceStoreCorruptError(f"evidence database could not be opened safely: {error}") from error
        except OSError as error:
            raise EvidenceStoreError(f"evidence database is unavailable: {error}") from error

    @property
    def path(self) -> Path:
        """Return the explicit local database path."""
        return self._path

    def put_project(self, project_id: str, data: Mapping[str, Any]) -> None:
        _validate_id(project_id, "project_id")
        payload = self._encode(data)
        with self._transaction() as connection:
            connection.execute(
                """INSERT INTO projects(project_id, payload_json) VALUES (?, ?)
                   ON CONFLICT(project_id) DO UPDATE SET payload_json=excluded.payload_json""",
                (project_id, payload),
            )

    def put_target(self, target: TargetIdentity, *, project_id: str) -> None:
        if not isinstance(target, TargetIdentity):
            raise TypeError("target must be a validated TargetIdentity")
        _validate_id(project_id, "project_id")
        payload = self._encode(target.model_dump(mode="json"))
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT project_id FROM targets WHERE target_id = ?", (target.target_id,)
            ).fetchone()
            if existing is not None and existing["project_id"] != project_id:
                raise EvidenceStoreValidationError("target ID is already bound to another project")
            connection.execute(
                """INSERT INTO targets(target_id, project_id, payload_json) VALUES (?, ?, ?)
                   ON CONFLICT(target_id) DO UPDATE SET
                     payload_json=excluded.payload_json""",
                (target.target_id, project_id, payload),
            )

    def acquire_device_lease(
        self,
        *,
        project_id: str,
        target_id: str,
        owner_principal: str,
        operation_id: str,
        ttl_seconds: int,
    ) -> DeviceLease:
        """Atomically reserve one target until the bounded lease expires."""
        _validate_id(project_id, "project_id")
        _validate_id(target_id, "target_id")
        _validate_id(operation_id, "operation_id")
        _validate_principal(owner_principal)
        _validate_lease_ttl(ttl_seconds)
        created_at = _normalize_utc()
        expires_at = created_at + timedelta(seconds=ttl_seconds)
        lease_id = f"lease-{uuid4().hex}"
        lease = DeviceLease(
            lease_id=lease_id,
            project_id=project_id,
            target_id=target_id,
            owner_principal=owner_principal,
            operation_id=operation_id,
            created_at=created_at,
            expires_at=expires_at,
        )
        created_text = created_at.isoformat(timespec="microseconds")
        expires_text = expires_at.isoformat(timespec="microseconds")
        with self._transaction() as connection:
            self._require_target_project(connection, target_id, project_id)
            existing = connection.execute(
                "SELECT * FROM device_leases WHERE target_id = ?", (target_id,)
            ).fetchone()
            if existing is not None:
                existing_expiry = datetime.fromisoformat(existing["expires_at"])
                if existing_expiry > created_at:
                    raise DeviceLeaseConflictError(
                        f"target {target_id!r} already has an active lease"
                    )
                self._expire_device_lease(connection, existing, created_text)
            history_payload = self._encode(_lease_payload(lease, status="active"))
            connection.execute(
                """INSERT INTO device_reservations(
                       reservation_id, project_id, target_id, payload_json
                   ) VALUES (?, ?, ?, ?)""",
                (lease_id, project_id, target_id, history_payload),
            )
            connection.execute(
                """INSERT INTO device_leases(
                       lease_id, project_id, target_id, owner_principal,
                       operation_id, created_at, expires_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    lease_id,
                    project_id,
                    target_id,
                    owner_principal,
                    operation_id,
                    created_text,
                    expires_text,
                ),
            )
        return lease

    def renew_device_lease(
        self,
        lease_id: str,
        *,
        owner_principal: str,
        ttl_seconds: int,
    ) -> DeviceLease:
        """Extend an active lease without changing its target or owner."""
        _validate_id(lease_id, "lease_id")
        _validate_principal(owner_principal)
        _validate_lease_ttl(ttl_seconds)
        renewed_at = _normalize_utc()
        expires_at = renewed_at + timedelta(seconds=ttl_seconds)
        renewed_text = renewed_at.isoformat(timespec="microseconds")
        expires_text = expires_at.isoformat(timespec="microseconds")
        expired = False
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM device_leases WHERE lease_id = ?", (lease_id,)
            ).fetchone()
            if row is None:
                raise EvidenceStoreValidationError("device lease is not active")
            if row["owner_principal"] != owner_principal:
                raise EvidenceStoreValidationError("device lease owner does not match")
            if datetime.fromisoformat(row["expires_at"]) <= renewed_at:
                self._expire_device_lease(connection, row, renewed_text)
                expired = True
            else:
                connection.execute(
                    "UPDATE device_leases SET expires_at = ? WHERE lease_id = ?",
                    (expires_text, lease_id),
                )
                history = self._reservation_payload(connection, lease_id)
                history.update(expires_at=expires_text, updated_at=renewed_text)
                connection.execute(
                    "UPDATE device_reservations SET payload_json = ? WHERE reservation_id = ?",
                    (self._encode(history), lease_id),
                )
        if expired:
            raise EvidenceStoreValidationError("device lease has expired")
        return DeviceLease(
            lease_id=row["lease_id"],
            project_id=row["project_id"],
            target_id=row["target_id"],
            owner_principal=row["owner_principal"],
            operation_id=row["operation_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=expires_at,
        )

    def release_device_lease(
        self,
        lease_id: str,
        *,
        owner_principal: str,
    ) -> bool:
        """Release an owner's active lease; return false when it is absent or expired."""
        _validate_id(lease_id, "lease_id")
        _validate_principal(owner_principal)
        released_at = _normalize_utc()
        released_text = released_at.isoformat(timespec="microseconds")
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM device_leases WHERE lease_id = ?", (lease_id,)
            ).fetchone()
            if row is None:
                return False
            if row["owner_principal"] != owner_principal:
                raise EvidenceStoreValidationError("device lease owner does not match")
            if datetime.fromisoformat(row["expires_at"]) <= released_at:
                self._expire_device_lease(connection, row, released_text)
                return False
            history = self._reservation_payload(connection, lease_id)
            history.update(status="released", released_at=released_text, updated_at=released_text)
            connection.execute(
                "UPDATE device_reservations SET payload_json = ? WHERE reservation_id = ?",
                (self._encode(history), lease_id),
            )
            connection.execute("DELETE FROM device_leases WHERE lease_id = ?", (lease_id,))
        return True

    def get_active_device_lease(
        self,
        target_id: str,
    ) -> DeviceLease | None:
        """Return a live target lease, expiring stale state as part of the read."""
        _validate_id(target_id, "target_id")
        checked_at = _normalize_utc()
        checked_text = checked_at.isoformat(timespec="microseconds")
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM device_leases WHERE target_id = ?", (target_id,)
            ).fetchone()
            if row is None:
                return None
            if datetime.fromisoformat(row["expires_at"]) <= checked_at:
                self._expire_device_lease(connection, row, checked_text)
                return None
            return _device_lease_from_row(row)

    def _reservation_payload(
        self, connection: sqlite3.Connection, lease_id: str
    ) -> dict[str, Any]:
        row = connection.execute(
            "SELECT payload_json FROM device_reservations WHERE reservation_id = ?",
            (lease_id,),
        ).fetchone()
        if row is None:
            raise EvidenceStoreCorruptError("active device lease has no reservation history")
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError as error:
            raise EvidenceStoreCorruptError("device reservation history is invalid JSON") from error
        if not isinstance(payload, dict):
            raise EvidenceStoreCorruptError("device reservation history must be an object")
        return payload

    def _expire_device_lease(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        expired_at: str,
    ) -> None:
        history = self._reservation_payload(connection, row["lease_id"])
        history.update(status="expired", expired_at=expired_at, updated_at=expired_at)
        connection.execute(
            "UPDATE device_reservations SET payload_json = ? WHERE reservation_id = ?",
            (self._encode(history), row["lease_id"]),
        )
        connection.execute("DELETE FROM device_leases WHERE lease_id = ?", (row["lease_id"],))

    def save_operation(
        self,
        request: OperationRequest,
        *,
        project_id: str,
        result: OperationResult | None = None,
    ) -> None:
        _validate_id(project_id, "project_id")
        if result is not None and (
            result.operation_id != request.operation_id or result.operation != request.operation
        ):
            raise EvidenceStoreValidationError("operation result identity differs from its request")
        if result is not None:
            if result.backend != request.backend:
                raise EvidenceStoreValidationError("operation result backend differs from its request")
            if isinstance(result.target, TargetIdentity):
                target_matches = result.target == request.target
            elif isinstance(result.target, str):
                target_matches = request.target is not None and result.target == request.target.target_id
            else:
                target_matches = request.target is None
            if not target_matches:
                raise EvidenceStoreValidationError("operation result target differs from its request")
        request_json = self._encode(request.model_dump(mode="json"))
        parameters_sha256 = _canonical_parameters_sha256(request.parameters)
        result_json = self._encode(result.model_dump(mode="json")) if result is not None else None
        status = result.status.value if result is not None else "pending"
        target_id = request.target.target_id if request.target is not None else None
        with self._transaction() as connection:
            self._require_target_project(connection, target_id, project_id)
            existing = connection.execute(
                """SELECT project_id, request_json, result_json, parameters_sha256
                   FROM operations WHERE operation_id = ?""",
                (request.operation_id,),
            ).fetchone()
            if existing is not None and (
                existing["project_id"] != project_id
                or existing["request_json"] != request_json
                or existing["parameters_sha256"] != parameters_sha256
            ):
                raise EvidenceStoreValidationError("operation ID is already bound to different request data")
            if existing is not None and existing["result_json"] not in (None, result_json) and result_json is not None:
                raise EvidenceStoreValidationError("operation result is already recorded with different data")
            connection.execute(
                """INSERT INTO operations(
                     operation_id, project_id, target_id, status, request_json, parameters_sha256, result_json
                   ) VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(operation_id) DO UPDATE SET
                     status=CASE WHEN excluded.result_json IS NULL THEN operations.status ELSE excluded.status END,
                     result_json=COALESCE(excluded.result_json, operations.result_json)""",
                (
                    request.operation_id,
                    project_id,
                    target_id,
                    status,
                    request_json,
                    parameters_sha256,
                    result_json,
                ),
            )

    def save_event(self, event: OperationEvent) -> None:
        payload = self._encode(event.model_dump(mode="json"))
        with self._transaction() as connection:
            connection.execute(
                """INSERT INTO operation_events(event_id, operation_id, sequence, event_type, timestamp, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    event.event_id,
                    event.operation_id,
                    event.sequence,
                    event.event_type.value,
                    event.timestamp.isoformat(),
                    payload,
                ),
            )

    def save_artifact(self, artifact_id: str, artifact: Artifact, *, project_id: str) -> None:
        _validate_id(artifact_id, "artifact_id")
        _validate_id(project_id, "project_id")
        payload = self._encode(artifact.model_dump(mode="json"))
        with self._transaction() as connection:
            target_id = artifact.target.target_id if artifact.target is not None else None
            operation = connection.execute(
                "SELECT project_id, target_id FROM operations WHERE operation_id = ?",
                (artifact.producing_operation_id,),
            ).fetchone()
            if operation is None or operation["project_id"] != project_id:
                raise EvidenceStoreValidationError("artifact producer operation does not belong to this project")
            if operation["target_id"] != target_id:
                raise EvidenceStoreValidationError("artifact target differs from its producing operation")
            connection.execute(
                """INSERT INTO artifacts(artifact_id, project_id, target_id, operation_id, sha256, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    artifact_id,
                    project_id,
                    target_id,
                    artifact.producing_operation_id,
                    artifact.sha256,
                    payload,
                ),
            )

    def save_approval_request(self, request: ApprovalRequest, *, project_id: str) -> None:
        _validate_id(project_id, "project_id")
        payload = self._encode(request.model_dump(mode="json"))
        with self._transaction() as connection:
            operation = connection.execute(
                """SELECT project_id, target_id, request_json, parameters_sha256
                   FROM operations WHERE operation_id = ?""",
                (request.operation_id,),
            ).fetchone()
            if operation is None or operation["project_id"] != project_id:
                raise EvidenceStoreValidationError("approval operation does not belong to this project")
            if operation["target_id"] != request.target.target_id:
                raise EvidenceStoreValidationError("approval target differs from its operation")
            operation_request = OperationRequest.model_validate_json(operation["request_json"])
            if (
                request.operation != operation_request.operation
                or request.backend != operation_request.backend
                or request.target != operation_request.target
                or request.requester_principal != operation_request.requesting_principal
                or request.timeout_seconds != operation_request.timeout_seconds
                or request.parameters_sha256 != operation["parameters_sha256"]
            ):
                raise EvidenceStoreValidationError(
                    "approval binding differs from the stored operation request"
                )
            if request.artifact_sha256 is not None:
                matches = connection.execute(
                    """SELECT 1 FROM artifacts
                       WHERE project_id = ? AND target_id = ? AND sha256 = ? LIMIT 2""",
                    (project_id, request.target.target_id, request.artifact_sha256),
                ).fetchall()
                if len(matches) != 1:
                    raise EvidenceStoreValidationError(
                        "approval artifact must identify exactly one stored artifact for its target"
                    )
            connection.execute(
                """INSERT INTO approval_requests(
                     approval_id, project_id, operation_id, target_id, expires_at, payload_json
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    request.approval_id,
                    project_id,
                    request.operation_id,
                    request.target.target_id,
                    request.expires_at.astimezone(UTC).isoformat(),
                    payload,
                ),
            )

    def save_approval_decision(self, decision: ApprovalDecision) -> None:
        payload = self._encode(decision.model_dump(mode="json"))
        with self._transaction() as connection:
            connection.execute(
                """INSERT INTO approval_decisions(decision_id, approval_id, outcome, payload_json)
                   VALUES (?, ?, ?, ?)""",
                (decision.decision_id, decision.approval_id, decision.outcome.value, payload),
            )

    def save_validation_evidence(
        self,
        evidence: ValidationEvidence,
        *,
        project_id: str,
        operation_id: str | None = None,
    ) -> None:
        _validate_id(project_id, "project_id")
        if operation_id is not None:
            _validate_id(operation_id, "operation_id")
        payload = self._encode(evidence.model_dump(mode="json"))
        with self._transaction() as connection:
            if operation_id is not None:
                operation = connection.execute(
                    "SELECT project_id FROM operations WHERE operation_id = ?", (operation_id,)
                ).fetchone()
                if operation is None or operation["project_id"] != project_id:
                    raise EvidenceStoreValidationError("validation operation does not belong to this project")
            connection.execute(
                """INSERT INTO validation_evidence(evidence_id, project_id, operation_id, status, payload_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (evidence.evidence_id, project_id, operation_id, evidence.status, payload),
            )
            for artifact_id in evidence.artifact_ids:
                connection.execute(
                    "INSERT INTO validation_artifacts(evidence_id, project_id, artifact_id) VALUES (?, ?, ?)",
                    (evidence.evidence_id, project_id, artifact_id),
                )

    def save_provider_validation_evidence(
        self,
        evidence: ProviderValidationRecord,
        *,
        project_id: str,
        operation_id: str | None = None,
    ) -> None:
        """Persist provider provenance under a source-specific evidence category.

        The record is an operator-supplied validation report, not proof that a
        provider was contacted or that its output is safe to execute.
        """
        if not isinstance(evidence, ProviderValidationRecord):
            raise TypeError("evidence must be a validated ProviderValidationRecord")
        self.save_validation_evidence(
            evidence.to_validation_evidence(),
            project_id=project_id,
            operation_id=operation_id,
        )

    def save_record(
        self,
        record_type: str,
        record_id: str,
        data: Mapping[str, Any],
        *,
        project_id: str,
        parent_id: str | None = None,
        target_id: str | None = None,
    ) -> None:
        """Persist a bounded reservation, workflow, step, or agent-session record."""
        table_by_type = {
            "reservation": ("device_reservations", "reservation_id"),
            "workflow_run": ("workflow_runs", "run_id"),
            "workflow_step": ("workflow_steps", "step_id"),
            "agent_session": ("agent_sessions", "session_id"),
        }
        spec = table_by_type.get(record_type)
        if spec is None:
            raise EvidenceStoreValidationError(f"unsupported auxiliary record type: {record_type}")
        table, id_column = spec
        _validate_id(record_id, "record_id")
        _validate_id(project_id, "project_id")
        payload = self._encode(data)
        parent_column = "run_id" if record_type == "workflow_step" else None
        status = data.get("status", "pending")
        if record_type in {"workflow_run", "agent_session"} and not isinstance(status, str):
            raise EvidenceStoreValidationError(f"{record_type} status must be text")
        if record_type == "workflow_step" and parent_id is None:
            raise EvidenceStoreValidationError("workflow steps require a parent workflow run")
        if parent_id is not None:
            _validate_id(parent_id, "parent_id")
        if record_type == "reservation" and target_id is None:
            raise EvidenceStoreValidationError("device reservations require a registered target")
        if target_id is not None:
            _validate_id(target_id, "target_id")
        columns = [id_column, "project_id"]
        values: list[str | None] = [record_id, project_id]
        if record_type == "reservation":
            columns.append("target_id")
            values.append(target_id)
        if record_type in {"workflow_run", "agent_session"}:
            columns.append("status")
            values.append(status)
        if parent_column is not None:
            columns.append(parent_column)
            values.append(parent_id)
        columns.append("payload_json")
        values.append(payload)
        placeholders = ", ".join("?" for _ in columns)
        column_sql = ", ".join(columns)
        with self._transaction() as connection:
            if record_type == "reservation":
                self._require_target_project(connection, target_id, project_id)
            connection.execute(
                f"INSERT INTO {table}({column_sql}) VALUES ({placeholders})",
                values,
            )

    def save_workflow_checkpoint(self, checkpoint: WorkflowCheckpoint) -> None:
        """Atomically persist one monotonic, complete workflow checkpoint snapshot."""
        if not isinstance(checkpoint, WorkflowCheckpoint):
            raise TypeError("checkpoint must be a validated WorkflowCheckpoint")
        header = checkpoint.model_dump(mode="json", exclude={"steps"})
        header_json = self._encode(header)
        step_rows = [
            (
                hashlib.sha256(f"{checkpoint.run_id}\0{step.step_id}".encode()).hexdigest(),
                self._encode(step.model_dump(mode="json")),
            )
            for step in checkpoint.steps
        ]

        with self._transaction() as connection:
            project = connection.execute(
                "SELECT 1 FROM projects WHERE project_id = ?", (checkpoint.project_id,)
            ).fetchone()
            if project is None:
                raise EvidenceStoreValidationError("workflow checkpoint project is not registered")

            current_row = connection.execute(
                "SELECT project_id FROM workflow_runs WHERE run_id = ?", (checkpoint.run_id,)
            ).fetchone()
            if current_row is None:
                if checkpoint.sequence != 0:
                    raise EvidenceStoreConflictError("initial workflow checkpoint sequence must be zero")
                connection.execute(
                    "INSERT INTO workflow_runs(run_id, project_id, status, payload_json) VALUES (?, ?, ?, ?)",
                    (checkpoint.run_id, checkpoint.project_id, checkpoint.status, header_json),
                )
            else:
                if current_row["project_id"] != checkpoint.project_id:
                    raise EvidenceStoreConflictError("workflow run is bound to another project")
                current = self._read_workflow_checkpoint(connection, checkpoint.run_id)
                if current is None:
                    raise EvidenceStoreCorruptError("workflow run disappeared during checkpoint save")
                if (
                    current.workflow_id != checkpoint.workflow_id
                    or current.workflow_sha256 != checkpoint.workflow_sha256
                ):
                    raise EvidenceStoreConflictError("workflow run identity cannot change")
                if checkpoint.sequence < current.sequence:
                    raise EvidenceStoreConflictError("workflow checkpoint sequence is stale")
                if checkpoint.sequence == current.sequence:
                    if checkpoint == current:
                        return
                    raise EvidenceStoreConflictError("conflicting workflow checkpoint at the same sequence")
                connection.execute(
                    "UPDATE workflow_runs SET status = ?, payload_json = ? WHERE run_id = ? AND project_id = ?",
                    (checkpoint.status, header_json, checkpoint.run_id, checkpoint.project_id),
                )
                connection.execute(
                    "DELETE FROM workflow_steps WHERE run_id = ? AND project_id = ?",
                    (checkpoint.run_id, checkpoint.project_id),
                )

            connection.executemany(
                "INSERT INTO workflow_steps(step_id, project_id, run_id, payload_json) VALUES (?, ?, ?, ?)",
                [
                    (storage_id, checkpoint.project_id, checkpoint.run_id, payload)
                    for storage_id, payload in step_rows
                ],
            )

    def load_workflow_checkpoint(self, run_id: str) -> WorkflowCheckpoint | None:
        """Load and validate one complete workflow checkpoint snapshot."""
        _validate_id(run_id, "run_id")
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN")
                checkpoint = self._read_workflow_checkpoint(connection, run_id)
                connection.commit()
                return checkpoint
        except EvidenceStoreError:
            raise
        except sqlite3.DatabaseError as error:
            raise EvidenceStoreError(f"could not load workflow checkpoint: {error}") from error

    @staticmethod
    def _read_workflow_checkpoint(
        connection: sqlite3.Connection, run_id: str
    ) -> WorkflowCheckpoint | None:
        row = connection.execute(
            "SELECT project_id, status, payload_json FROM workflow_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        try:
            header = json.loads(row["payload_json"])
            if not isinstance(header, dict):
                raise TypeError("workflow checkpoint header is not an object")
            if header.get("run_id") != run_id or header.get("project_id") != row["project_id"]:
                raise ValueError("workflow checkpoint identity does not match its row")
            if header.get("status") != row["status"]:
                raise ValueError("workflow checkpoint status does not match its row")
            steps = connection.execute(
                "SELECT payload_json FROM workflow_steps WHERE run_id = ? AND project_id = ? ORDER BY rowid",
                (run_id, row["project_id"]),
            ).fetchall()
            payloads = [json.loads(step["payload_json"]) for step in steps]
            payload = json.dumps({**header, "steps": payloads}, ensure_ascii=False)
            checkpoint = WorkflowCheckpoint.model_validate_json(payload)
            if len(checkpoint.steps) != len(steps):
                raise ValueError("workflow checkpoint step records are incomplete")
            return checkpoint
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise EvidenceStoreCorruptError(f"stored workflow checkpoint is invalid: {error}") from error

    def reserve_target(
        self,
        *,
        reservation_id: str,
        project_id: str,
        target_id: str,
        owner: str,
        expires_at: datetime,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Atomically acquire an expiring exclusive lease for a registered target."""
        for value, label in ((reservation_id, "reservation_id"), (project_id, "project_id"),
                             (target_id, "target_id"), (owner, "owner")):
            _validate_id(value, label)
        current = now or datetime.now(UTC)
        if current.tzinfo is None or expires_at.tzinfo is None:
            raise EvidenceStoreValidationError("lease timestamps must include a timezone")
        current = current.astimezone(UTC)
        expiry = expires_at.astimezone(UTC)
        if expiry <= current:
            raise EvidenceStoreValidationError("lease expiry must be in the future")
        payload = {"status": "active", "owner": owner, "created_at": current.isoformat(),
                   "expires_at": expiry.isoformat()}
        encoded = self._encode(payload)
        with self._transaction() as connection:
            self._require_target_project(connection, target_id, project_id)
            rows = connection.execute(
                "SELECT reservation_id, payload_json FROM device_reservations WHERE target_id = ?",
                (target_id,),
            ).fetchall()
            for row in rows:
                record = json.loads(row["payload_json"])
                if record.get("status") != "active":
                    continue
                try:
                    active_until = datetime.fromisoformat(record["expires_at"])
                except (KeyError, TypeError, ValueError) as error:
                    raise EvidenceStoreCorruptError("stored device lease has an invalid expiry") from error
                if active_until.tzinfo is None:
                    raise EvidenceStoreCorruptError("stored device lease expiry has no timezone")
                if active_until.astimezone(UTC) > current:
                    raise EvidenceStoreConflictError("target already has an active reservation")
                expired = {**record, "status": "expired", "expired_at": current.isoformat()}
                connection.execute(
                    "UPDATE device_reservations SET payload_json = ? WHERE reservation_id = ?",
                    (self._encode(expired), row["reservation_id"]),
                )
            connection.execute(
                "INSERT INTO device_reservations(reservation_id, project_id, target_id, payload_json) "
                "VALUES (?, ?, ?, ?)",
                (reservation_id, project_id, target_id, encoded),
            )
        return payload

    def release_target(
        self, *, reservation_id: str, owner: str, now: datetime | None = None
    ) -> bool:
        """Release a lease only for its owner; missing, expired, or foreign leases return false."""
        _validate_id(reservation_id, "reservation_id")
        _validate_id(owner, "owner")
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            raise EvidenceStoreValidationError("lease timestamp must include a timezone")
        current = current.astimezone(UTC)
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT payload_json FROM device_reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if row is None:
                return False
            record = json.loads(row["payload_json"])
            if record.get("status") != "active" or record.get("owner") != owner:
                return False
            try:
                expiry = datetime.fromisoformat(record["expires_at"])
            except (KeyError, TypeError, ValueError) as error:
                raise EvidenceStoreCorruptError("stored device lease has an invalid expiry") from error
            if expiry.tzinfo is None:
                raise EvidenceStoreCorruptError("stored device lease expiry has no timezone")
            released = expiry.astimezone(UTC) > current
            status = "released" if released else "expired"
            stamp_key = "released_at" if released else "expired_at"
            record = {**record, "status": status, stamp_key: current.isoformat()}
            connection.execute(
                "UPDATE device_reservations SET payload_json = ? WHERE reservation_id = ?",
                (self._encode(record), reservation_id),
            )
            return released

    def get(self, record_type: str, record_id: str) -> dict[str, Any] | None:
        table_spec = {
            "project": ("projects", "project_id"),
            "target": ("targets", "target_id"),
            "operation": ("operations", "operation_id"),
            "event": ("operation_events", "event_id"),
            "artifact": ("artifacts", "artifact_id"),
            "approval_request": ("approval_requests", "approval_id"),
            "approval_decision": ("approval_decisions", "decision_id"),
            "validation_evidence": ("validation_evidence", "evidence_id"),
            "reservation": ("device_reservations", "reservation_id"),
            "workflow_run": ("workflow_runs", "run_id"),
            "workflow_step": ("workflow_steps", "step_id"),
            "agent_session": ("agent_sessions", "session_id"),
        }
        spec = table_spec.get(record_type)
        if spec is None:
            raise EvidenceStoreValidationError(f"unsupported record type: {record_type}")
        table, id_column = spec
        _validate_id(record_id, "record_id")
        try:
            with closing(self._connect()) as connection:
                row = connection.execute(
                    f"SELECT * FROM {table} WHERE {id_column} = ?", (record_id,)
                ).fetchone()
        except sqlite3.DatabaseError as error:
            raise EvidenceStoreError(f"could not read evidence record: {error}") from error
        return dict(row) if row is not None else None

    def export_sanitized(self, *, project_id: str | None = None, limit: int = MAX_EXPORT_ROWS) -> str:
        """Export a bounded deterministic JSON snapshot with identifiers sanitized."""
        if type(limit) is not int or not 1 <= limit <= MAX_EXPORT_ROWS:
            raise ValueError(f"limit must be between 1 and {MAX_EXPORT_ROWS}")
        if project_id is not None:
            _validate_id(project_id, "project_id")
        tables = (
            "projects", "targets", "operations", "operation_events", "artifacts",
            "approval_requests", "approval_decisions", "device_reservations", "device_leases", "workflow_runs",
            "workflow_steps", "agent_sessions", "validation_evidence", "validation_artifacts",
        )
        exported: dict[str, list[dict[str, Any]]] = {}
        total = 0
        export_bytes = 4_096
        payload_columns = {
            "projects": ("payload_json",),
            "targets": ("payload_json",),
            "operations": ("request_json", "result_json"),
            "operation_events": ("payload_json",),
            "artifacts": ("payload_json",),
            "approval_requests": ("payload_json",),
            "approval_decisions": ("payload_json",),
            "device_reservations": ("payload_json",),
            "device_leases": (),
            "workflow_runs": ("payload_json",),
            "workflow_steps": ("payload_json",),
            "agent_sessions": ("payload_json",),
            "validation_evidence": ("payload_json",),
            "validation_artifacts": (),
        }
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN")
                for table in tables:
                    # Guard against externally modified rows before asking SQLite to materialize them.
                    for column in payload_columns[table]:
                        maximum = connection.execute(
                            f"SELECT COALESCE(MAX(length({column})), 0) FROM {table}"
                        ).fetchone()[0]
                        if maximum > MAX_RECORD_BYTES:
                            raise EvidenceStoreValidationError(
                                f"stored {table} data exceeds the bounded record size"
                            )
                    if project_id is not None and table == "projects":
                        query = "SELECT * FROM projects WHERE project_id = ? ORDER BY rowid LIMIT ?"
                        parameters: tuple[str | int, ...] = (project_id, limit + 1 - total)
                    elif project_id is not None:
                        project_filters = {
                            "targets": "SELECT * FROM targets WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "operations": "SELECT * FROM operations WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "operation_events": "SELECT e.* FROM operation_events e JOIN operations o USING(operation_id) WHERE o.project_id = ? ORDER BY e.rowid LIMIT ?",
                            "artifacts": "SELECT * FROM artifacts WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "approval_requests": "SELECT * FROM approval_requests WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "approval_decisions": "SELECT d.* FROM approval_decisions d JOIN approval_requests a USING(approval_id) WHERE a.project_id = ? ORDER BY d.rowid LIMIT ?",
                            "device_reservations": "SELECT * FROM device_reservations WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "device_leases": "SELECT * FROM device_leases WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "workflow_runs": "SELECT * FROM workflow_runs WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "workflow_steps": "SELECT * FROM workflow_steps WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "agent_sessions": "SELECT * FROM agent_sessions WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "validation_evidence": "SELECT * FROM validation_evidence WHERE project_id = ? ORDER BY rowid LIMIT ?",
                            "validation_artifacts": "SELECT * FROM validation_artifacts WHERE project_id = ? ORDER BY rowid LIMIT ?",
                        }
                        query = project_filters[table]
                        parameters = (project_id, limit + 1 - total)
                    else:
                        query = f"SELECT * FROM {table} ORDER BY rowid LIMIT ?"
                        parameters = (limit + 1 - total,)
                    cursor = connection.execute(query, parameters)
                    safe_rows: list[dict[str, Any]] = []
                    while row := cursor.fetchone():
                        if total >= limit:
                            raise EvidenceStoreValidationError(
                                "sanitized export exceeds configured record limit"
                            )
                        item = {key: self._sanitize_export(value) for key, value in dict(row).items()}
                        item_bytes = len(
                            json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                        )
                        export_bytes += item_bytes + 1
                        if export_bytes > MAX_EXPORT_BYTES:
                            raise EvidenceStoreValidationError(
                                "sanitized export exceeds configured byte limit"
                            )
                        safe_rows.append(item)
                        total += 1
                    exported[table] = safe_rows
                connection.commit()
        except sqlite3.DatabaseError as error:
            raise EvidenceStoreError(f"could not export evidence: {error}") from error
        return json.dumps(exported, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def prune_oldest(self, *, max_records_per_history: int = MAX_EXPORT_ROWS) -> dict[str, int]:
        """Trim old independent history while preserving active operations and leases.

        Projects, targets, artifacts, reservations, and operation records are retained
        because they may anchor current configuration, approvals, or recovery. Related
        event/evidence/approval/workflow/session history is removed child-first.
        """
        if type(max_records_per_history) is not int or not 1 <= max_records_per_history <= 1_000_000:
            raise ValueError("max_records_per_history must be between 1 and 1000000")
        removed: dict[str, int] = {}
        with self._transaction() as connection:
            validation_ids = self._oldest_ids(
                connection,
                "validation_evidence",
                "evidence_id",
                max_records_per_history,
                where="status IN ('passed', 'failed', 'skipped') AND "
                "(operation_id IS NULL OR operation_id IN "
                "(SELECT operation_id FROM operations WHERE status NOT IN ('pending', 'running')))" 
            )
            if validation_ids:
                placeholders = ", ".join("?" for _ in validation_ids)
                connection.execute(
                    f"DELETE FROM validation_artifacts WHERE evidence_id IN ({placeholders})",
                    validation_ids,
                )
                connection.execute(
                    f"DELETE FROM validation_evidence WHERE evidence_id IN ({placeholders})",
                    validation_ids,
                )
            removed["validation_evidence"] = len(validation_ids)

            approval_ids = self._oldest_ids(
                connection,
                "approval_requests",
                "approval_id",
                max_records_per_history,
                where="expires_at <= ? OR EXISTS "
                "(SELECT 1 FROM approval_decisions d WHERE d.approval_id = approval_requests.approval_id "
                "AND d.outcome = 'denied')",
                parameters=(datetime.now(UTC).isoformat(),),
            )
            if approval_ids:
                placeholders = ", ".join("?" for _ in approval_ids)
                decision_cursor = connection.execute(
                    f"DELETE FROM approval_decisions WHERE approval_id IN ({placeholders})",
                    approval_ids,
                )
                connection.execute(
                    f"DELETE FROM approval_requests WHERE approval_id IN ({placeholders})",
                    approval_ids,
                )
            else:
                decision_cursor = None
            removed["approval_requests"] = len(approval_ids)
            removed["approval_decisions"] = decision_cursor.rowcount if decision_cursor else 0

            workflow_ids = self._oldest_ids(
                connection,
                "workflow_runs",
                "run_id",
                max_records_per_history,
                where="status IN ('completed', 'success', 'failed', 'cancelled', 'timed_out', 'denied')",
            )
            if workflow_ids:
                placeholders = ", ".join("?" for _ in workflow_ids)
                step_cursor = connection.execute(
                    f"DELETE FROM workflow_steps WHERE run_id IN ({placeholders})", workflow_ids
                )
                connection.execute(
                    f"DELETE FROM workflow_runs WHERE run_id IN ({placeholders})", workflow_ids
                )
            else:
                step_cursor = None
            removed["workflow_runs"] = len(workflow_ids)
            removed["workflow_steps"] = step_cursor.rowcount if step_cursor else 0

            for table, id_column in (
                ("operation_events", "event_id"),
                ("agent_sessions", "session_id"),
            ):
                if table == "operation_events":
                    where = "operation_id IN " \
                        "(SELECT operation_id FROM operations WHERE status NOT IN ('pending', 'running'))"
                    parameters: tuple[str, ...] = ()
                else:
                    where = "status IN ('completed', 'success', 'failed', 'cancelled', 'expired')"
                    parameters = ()
                ids = self._oldest_ids(
                    connection,
                    table,
                    id_column,
                    max_records_per_history,
                    where=where,
                    parameters=parameters,
                )
                if ids:
                    placeholders = ", ".join("?" for _ in ids)
                    connection.execute(f"DELETE FROM {table} WHERE {id_column} IN ({placeholders})", ids)
                removed[table] = len(ids)
        return removed

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self._path,
            timeout=self._busy_timeout_ms / 1000,
            isolation_level=None,
        )
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
            connection.execute("PRAGMA synchronous = FULL")
            return connection
        except sqlite3.DatabaseError:
            connection.close()
            raise

    def _prepare_database_file(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            file_descriptor = os.open(self._path, flags, 0o600)
        except FileExistsError:
            try:
                metadata = self._path.lstat()
            except OSError as error:
                raise EvidenceStoreError(f"cannot inspect evidence database path: {error}") from error
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
                raise EvidenceStoreError("evidence database path must be a regular non-symlink file")
            if os.name == "posix":
                os.chmod(self._path, 0o600, follow_symlinks=False)
            else:
                os.chmod(self._path, stat.S_IREAD | stat.S_IWRITE)
            return
        except OSError as error:
            raise EvidenceStoreError(f"cannot create evidence database safely: {error}") from error
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(file_descriptor, 0o600)
            elif os.name == "posix":
                raise EvidenceStoreError("cannot restrict evidence database permissions on this platform")
            else:
                os.chmod(self._path, stat.S_IREAD | stat.S_IWRITE)
        finally:
            os.close(file_descriptor)

    def _migrate(self, connection: sqlite3.Connection) -> None:
        try:
            connection.execute("BEGIN EXCLUSIVE")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                connection.rollback()
                raise EvidenceStoreVersionError(
                    f"evidence schema {version} is newer than supported schema {SCHEMA_VERSION}"
                )
            if version == SCHEMA_VERSION:
                connection.commit()
                return
            if version not in (0, 1):
                connection.rollback()
                raise EvidenceStoreVersionError(
                    f"no migration path is registered from evidence schema {version}"
                )
            statements = (
                "CREATE TABLE projects(project_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL)",
                """CREATE TABLE targets(
                    target_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, payload_json TEXT NOT NULL,
                    UNIQUE(project_id, target_id),
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT)""",
                """CREATE TABLE operations(
                    operation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, target_id TEXT,
                    status TEXT NOT NULL,
                    request_json TEXT NOT NULL, parameters_sha256 TEXT NOT NULL, result_json TEXT,
                    UNIQUE(project_id, operation_id), UNIQUE(project_id, operation_id, target_id),
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, target_id) REFERENCES targets(project_id, target_id) ON DELETE RESTRICT)""",
                """CREATE TABLE operation_events(
                    event_id TEXT PRIMARY KEY, operation_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                    event_type TEXT NOT NULL, timestamp TEXT NOT NULL, payload_json TEXT NOT NULL,
                    UNIQUE(operation_id, sequence),
                    FOREIGN KEY(operation_id) REFERENCES operations(operation_id) ON DELETE RESTRICT)""",
                """CREATE TABLE artifacts(
                    artifact_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, target_id TEXT,
                    operation_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL, payload_json TEXT NOT NULL,
                    UNIQUE(project_id, artifact_id),
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, target_id) REFERENCES targets(project_id, target_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, operation_id, target_id) REFERENCES operations(project_id, operation_id, target_id) ON DELETE RESTRICT)""",
                """CREATE TABLE approval_requests(
                    approval_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, operation_id TEXT NOT NULL,
                    target_id TEXT NOT NULL, expires_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, target_id) REFERENCES targets(project_id, target_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, operation_id, target_id) REFERENCES operations(project_id, operation_id, target_id) ON DELETE RESTRICT)""",
                """CREATE TABLE approval_decisions(
                    decision_id TEXT PRIMARY KEY, approval_id TEXT NOT NULL UNIQUE, outcome TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(approval_id) REFERENCES approval_requests(approval_id) ON DELETE RESTRICT)""",
                """CREATE TABLE device_reservations(
                    reservation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, target_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, target_id) REFERENCES targets(project_id, target_id) ON DELETE RESTRICT)""",
                """CREATE TABLE workflow_runs(
                    run_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    UNIQUE(run_id, project_id),
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT)""",
                """CREATE TABLE workflow_steps(
                    step_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(run_id, project_id) REFERENCES workflow_runs(run_id, project_id) ON DELETE RESTRICT)""",
                """CREATE TABLE agent_sessions(
                    session_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT)""",
                """CREATE TABLE validation_evidence(
                    evidence_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, operation_id TEXT,
                    status TEXT NOT NULL, payload_json TEXT NOT NULL,
                    UNIQUE(project_id, evidence_id),
                    FOREIGN KEY(project_id) REFERENCES projects(project_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, operation_id) REFERENCES operations(project_id, operation_id) ON DELETE RESTRICT)""",
                """CREATE TABLE validation_artifacts(
                    evidence_id TEXT NOT NULL, project_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
                    PRIMARY KEY(evidence_id, artifact_id),
                    FOREIGN KEY(project_id, evidence_id) REFERENCES validation_evidence(project_id, evidence_id) ON DELETE RESTRICT,
                    FOREIGN KEY(project_id, artifact_id) REFERENCES artifacts(project_id, artifact_id) ON DELETE RESTRICT)""",
                "CREATE INDEX idx_operations_project ON operations(project_id)",
                "CREATE INDEX idx_events_operation ON operation_events(operation_id, sequence)",
                "CREATE INDEX idx_artifacts_project ON artifacts(project_id)",
                "CREATE INDEX idx_artifacts_sha256 ON artifacts(sha256)",
                "CREATE INDEX idx_validation_project ON validation_evidence(project_id)",
            )
            if version == 0:
                for statement in statements:
                    connection.execute(statement)
                connection.execute("PRAGMA user_version = 1")
                version = 1
            if version == 1:
                connection.execute(
                    """CREATE TABLE device_leases(
                        lease_id TEXT PRIMARY KEY,
                        project_id TEXT NOT NULL,
                        target_id TEXT NOT NULL UNIQUE,
                        owner_principal TEXT NOT NULL,
                        operation_id TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        FOREIGN KEY(project_id, target_id) REFERENCES targets(project_id, target_id) ON DELETE RESTRICT,
                        FOREIGN KEY(lease_id) REFERENCES device_reservations(reservation_id) ON DELETE RESTRICT)"""
                )
                connection.execute("CREATE INDEX idx_device_leases_expiry ON device_leases(expires_at)")
                connection.execute("PRAGMA user_version = 2")
            connection.commit()
        except EvidenceStoreError:
            raise
        except sqlite3.DatabaseError as error:
            connection.rollback()
            raise EvidenceStoreError(f"evidence schema migration failed: {error}") from error

    @staticmethod
    def _check_integrity(connection: sqlite3.Connection) -> None:
        try:
            integrity_cursor = connection.execute("PRAGMA quick_check")
            check = integrity_cursor.fetchone()
            extra_check = integrity_cursor.fetchone()
        except sqlite3.DatabaseError as error:
            raise EvidenceStoreCorruptError(f"evidence integrity check failed: {error}") from error
        if check is None or check[0] != "ok" or extra_check is not None:
            raise EvidenceStoreCorruptError("evidence integrity check reported database corruption")
        try:
            foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
        except sqlite3.DatabaseError as error:
            raise EvidenceStoreCorruptError(f"evidence foreign-key check failed: {error}") from error
        if foreign_key_error is not None:
            raise EvidenceStoreCorruptError("evidence database contains foreign-key violations")

    @staticmethod
    def _encode(value: Mapping[str, Any]) -> str:
        if not isinstance(value, Mapping):
            raise EvidenceStoreValidationError("evidence payload must be a JSON object")
        safe = _sanitize(value)
        try:
            encoded = json.dumps(
                safe, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        except (TypeError, ValueError) as error:
            raise EvidenceStoreValidationError(f"evidence payload is not valid JSON: {error}") from error
        if len(encoded.encode("utf-8")) > MAX_RECORD_BYTES:
            raise EvidenceStoreValidationError("evidence record exceeds the 1 MiB size limit")
        return encoded

    @staticmethod
    def _sanitize_export(value: Any) -> Any:
        if isinstance(value, str):
            if not value.startswith(("{", "[")):
                return _sanitize(value, export=True)
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return value
            return _sanitize(parsed, export=True)
        return value

    def _transaction(self) -> _Transaction:
        return _Transaction(self)

    @staticmethod
    def _require_target_project(
        connection: sqlite3.Connection,
        target_id: str | None,
        project_id: str,
    ) -> None:
        if target_id is None:
            return
        target = connection.execute(
            "SELECT project_id FROM targets WHERE target_id = ?", (target_id,)
        ).fetchone()
        if target is None or target["project_id"] != project_id:
            raise EvidenceStoreValidationError("target does not belong to this project")

    @staticmethod
    def _oldest_ids(
        connection: sqlite3.Connection,
        table: str,
        id_column: str,
        keep: int,
        *,
        where: str = "1 = 1",
        parameters: tuple[str, ...] = (),
    ) -> list[str]:
        count = connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {where}", parameters
        ).fetchone()[0]
        excess = min(max(0, count - keep), MAX_PRUNE_BATCH)
        if not excess:
            return []
        rows = connection.execute(
            f"SELECT {id_column} FROM {table} WHERE {where} ORDER BY rowid LIMIT ?",
            (*parameters, excess),
        ).fetchall()
        return [row[0] for row in rows]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        return None


class _Transaction:
    __slots__ = ("_connection", "_store")

    def __init__(self, store: EvidenceStore) -> None:
        self._store = store
        self._connection: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        try:
            self._connection = self._store._connect()
            self._connection.execute("BEGIN IMMEDIATE")
            return self._connection
        except sqlite3.DatabaseError as error:
            if self._connection is not None:
                self._connection.close()
            raise EvidenceStoreError(f"could not start evidence transaction: {error}") from error

    def __exit__(self, exc_type: object, exc: object, _traceback: object) -> Literal[False]:
        assert self._connection is not None
        try:
            if exc_type is None:
                self._connection.commit()
            else:
                self._connection.rollback()
        except sqlite3.DatabaseError as error:
            self._connection.rollback()
            raise EvidenceStoreError(f"evidence transaction failed: {error}") from error
        finally:
            self._connection.close()
        if isinstance(exc, sqlite3.IntegrityError):
            raise EvidenceStoreValidationError(f"evidence relationship or uniqueness conflict: {exc}") from exc
        if isinstance(exc, sqlite3.DatabaseError):
            raise EvidenceStoreError(f"evidence database operation failed: {exc}") from exc
        return False


def _sanitize(value: Any, *, export: bool = False) -> Any:
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            key_text = str(key)
            if _SECRET_KEY.search(key_text) or (export and key_text.casefold() == "serial_number"):
                result[key_text] = "[REDACTED]"
            else:
                result[key_text] = _sanitize(item, export=export)
        return result
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, export=export) for item in value]
    if isinstance(value, str):
        sanitized = _PRIVATE_KEY_BLOCK.sub("[REDACTED PRIVATE KEY]", value)
        sanitized = _URL_PASSWORD.sub(r"\1[REDACTED]\2", sanitized)
        sanitized = _BASIC_AUTH.sub(r"\1[REDACTED]", sanitized)
        sanitized = _COOKIE_HEADER.sub(r"\1[REDACTED]", sanitized)
        sanitized = _BEARER_TOKEN.sub(r"\1[REDACTED]", sanitized)
        return _ASSIGNED_SECRET.sub(r"\1[REDACTED]", sanitized)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    raise EvidenceStoreValidationError(f"unsupported JSON value type: {type(value).__name__}")


def _validate_id(value: str, field: str) -> None:
    if not isinstance(value, str) or not value or len(value) > 128 or "\x00" in value:
        raise EvidenceStoreValidationError(f"{field} must be non-empty text of at most 128 characters")


def _validate_principal(value: str) -> None:
    if not isinstance(value, str) or not value or len(value) > 256 or "\x00" in value:
        raise EvidenceStoreValidationError("owner_principal must be non-empty text of at most 256 characters")


def _validate_lease_ttl(value: int) -> None:
    if type(value) is not int or not 1 <= value <= MAX_DEVICE_LEASE_SECONDS:
        raise ValueError(f"ttl_seconds must be between 1 and {MAX_DEVICE_LEASE_SECONDS}")


def _normalize_utc() -> datetime:
    """Read the production clock internally so callers cannot falsify lease expiry."""
    return datetime.now(UTC)


def _lease_payload(lease: DeviceLease, *, status: str) -> dict[str, Any]:
    return {
        "lease_id": lease.lease_id,
        "project_id": lease.project_id,
        "target_id": lease.target_id,
        "owner_principal": lease.owner_principal,
        "operation_id": lease.operation_id,
        "created_at": lease.created_at.isoformat(timespec="microseconds"),
        "expires_at": lease.expires_at.isoformat(timespec="microseconds"),
        "status": status,
    }


def _device_lease_from_row(row: sqlite3.Row) -> DeviceLease:
    return DeviceLease(
        lease_id=row["lease_id"],
        project_id=row["project_id"],
        target_id=row["target_id"],
        owner_principal=row["owner_principal"],
        operation_id=row["operation_id"],
        created_at=datetime.fromisoformat(row["created_at"]),
        expires_at=datetime.fromisoformat(row["expires_at"]),
    )


def _canonical_parameters_sha256(parameters: Mapping[str, Any]) -> str:
    try:
        encoded = json.dumps(
            parameters,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError) as error:
        raise EvidenceStoreValidationError("operation parameters cannot be canonicalized") from error
    return hashlib.sha256(encoded).hexdigest()
