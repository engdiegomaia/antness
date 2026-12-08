"""Host tests for bounded workflow checkpoint contracts and persistence."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from antness.evidence import EvidenceStore, EvidenceStoreConflictError, EvidenceStoreValidationError
from antness.workflows.checkpoints import (
    WorkflowCheckpoint,
    WorkflowEvidenceReference,
    WorkflowStepCheckpoint,
)

NOW = datetime(2026, 12, 8, tzinfo=UTC)
WORKFLOW_DIGEST = "a" * 64
EVIDENCE_DIGEST = "b" * 64


def checkpoint(
    *,
    sequence: int = 0,
    status: str = "pending",
    step_state: str = "pending",
    side_effect_state: str = "not_started",
    evidence: tuple[WorkflowEvidenceReference, ...] = (),
) -> WorkflowCheckpoint:
    return WorkflowCheckpoint(
        run_id="run-42",
        project_id="project-42",
        workflow_id="firmware-checks",
        workflow_sha256=WORKFLOW_DIGEST,
        sequence=sequence,
        status=status,
        updated_at=NOW,
        steps=(
            WorkflowStepCheckpoint(
                step_id="build",
                status=step_state,
                side_effect_state=side_effect_state,
                evidence=evidence,
            ),
        ),
    )


def test_checkpoint_contract_round_trips_and_is_immutable() -> None:
    record = checkpoint()

    assert WorkflowCheckpoint.model_validate_json(record.model_dump_json()) == record
    with pytest.raises(ValidationError):
        record.sequence = 1  # type: ignore[misc]
    with pytest.raises(ValidationError):
        record.steps[0].status = "succeeded"  # type: ignore[misc]


def test_checkpoint_contract_preserves_uncertain_side_effects_and_evidence() -> None:
    evidence = WorkflowEvidenceReference(
        record_type="event",
        record_id="event-42",
        sha256=EVIDENCE_DIGEST,
    )
    record = checkpoint(
        sequence=2,
        status="uncertain",
        step_state="uncertain",
        side_effect_state="uncertain",
        evidence=(evidence,),
    )

    assert record.steps[0].side_effect_state == "uncertain"
    assert record.steps[0].evidence == (evidence,)


def test_checkpoint_contract_rejects_unsafe_state_combinations() -> None:
    with pytest.raises(ValidationError, match="uncertain side effect"):
        checkpoint(step_state="pending", side_effect_state="uncertain")

    duplicate = checkpoint().model_dump(mode="json")
    duplicate["steps"].append(duplicate["steps"][0])
    with pytest.raises(ValidationError, match="step IDs must be unique"):
        WorkflowCheckpoint.model_validate_json(json.dumps(duplicate))

    with pytest.raises(ValidationError, match="unfinished or uncertain"):
        checkpoint(status="succeeded")

    with pytest.raises(ValidationError, match="timezone info"):
        WorkflowStepCheckpoint(
            step_id="build",
            status="running",
            started_at=NOW.replace(tzinfo=None),
        )


def test_checkpoint_contract_enforces_aggregate_encoded_size() -> None:
    steps = tuple(
        WorkflowStepCheckpoint(
            step_id=f"step-{step_index}",
            status="pending",
            evidence=tuple(
                WorkflowEvidenceReference(
                    record_type="event",
                    record_id=f"event-{step_index}-{evidence_index}-" + "x" * 96,
                    sha256=EVIDENCE_DIGEST,
                )
                for evidence_index in range(64)
            ),
        )
        for step_index in range(256)
    )

    with pytest.raises(ValidationError, match="encoded byte limit"):
        WorkflowCheckpoint(
            run_id="run-42",
            project_id="project-42",
            workflow_id="firmware-checks",
            workflow_sha256=WORKFLOW_DIGEST,
            sequence=0,
            status="pending",
            updated_at=NOW,
            steps=steps,
        )


def test_store_saves_and_loads_checkpoints_idempotently(tmp_path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-42", {})
    first = checkpoint(
        evidence=(
            WorkflowEvidenceReference(
                record_type="event",
                record_id="event-42",
                sha256=EVIDENCE_DIGEST,
            ),
        )
    )

    store.save_workflow_checkpoint(first)
    store.save_workflow_checkpoint(first)

    assert store.load_workflow_checkpoint("run-42") == first


def test_store_rejects_stale_and_conflicting_checkpoint_sequences(tmp_path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-42", {})
    first = checkpoint()
    second = checkpoint(sequence=1, status="running", step_state="running")
    store.save_workflow_checkpoint(first)
    store.save_workflow_checkpoint(second)

    with pytest.raises(EvidenceStoreConflictError, match="sequence"):
        store.save_workflow_checkpoint(first)
    with pytest.raises(EvidenceStoreConflictError, match="same sequence"):
        store.save_workflow_checkpoint(
            checkpoint(sequence=1, status="running", step_state="succeeded")
        )
    with pytest.raises(EvidenceStoreConflictError, match="identity cannot change"):
        store.save_workflow_checkpoint(
            second.model_copy(update={"workflow_sha256": "c" * 64, "sequence": 2})
        )
    assert store.load_workflow_checkpoint("run-42") == second


def test_store_rolls_back_header_when_step_snapshot_write_fails(tmp_path) -> None:
    store = EvidenceStore(tmp_path / "evidence.sqlite3")
    store.put_project("project-42", {})
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            """CREATE TRIGGER reject_checkpoint_step BEFORE INSERT ON workflow_steps
               BEGIN SELECT RAISE(ABORT, 'checkpoint step rejected'); END"""
        )

    with pytest.raises(EvidenceStoreValidationError, match="relationship or uniqueness conflict"):
        store.save_workflow_checkpoint(checkpoint())

    assert store.load_workflow_checkpoint("run-42") is None
