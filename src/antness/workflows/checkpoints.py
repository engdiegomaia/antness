"""Strict bounded contracts for persisted workflow execution snapshots."""

from __future__ import annotations

import json
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BeforeValidator, Field, model_validator

from antness.core.models import ContractModel

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_SHA256 = r"^[a-f0-9]{64}$"
_MAX_CHECKPOINT_BYTES = 1_048_576

WorkflowRunStatus = Literal[
    "pending", "running", "succeeded", "failed", "cancelled", "interrupted", "uncertain"
]
WorkflowStepStatus = Literal[
    "pending", "running", "succeeded", "failed", "cancelled", "skipped", "uncertain"
]
WorkflowSideEffectState = Literal["not_started", "completed", "uncertain"]
WorkflowEvidenceRecordType = Literal[
    "operation", "event", "artifact", "approval_request", "approval_decision", "validation_evidence"
]


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


class WorkflowEvidenceReference(ContractModel):
    """Reference to an existing evidence-store record, identified by content digest."""

    record_type: WorkflowEvidenceRecordType
    record_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    sha256: str = Field(pattern=_SHA256)


class WorkflowStepCheckpoint(ContractModel):
    """Persisted status and side-effect certainty for one declared step."""

    step_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    status: WorkflowStepStatus
    side_effect_state: WorkflowSideEffectState = "not_started"
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    evidence: Annotated[
        tuple[WorkflowEvidenceReference, ...], BeforeValidator(_as_tuple)
    ] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def validate_state_and_timestamps(self) -> Self:
        if self.side_effect_state == "uncertain" and self.status != "uncertain":
            raise ValueError("uncertain side effect requires uncertain step status")
        if self.status == "uncertain" and self.side_effect_state != "uncertain":
            raise ValueError("uncertain step status requires uncertain side effect")
        if self.status == "pending" and self.side_effect_state != "not_started":
            raise ValueError("pending step cannot have completed or uncertain side effects")
        if (
            self.started_at is not None
            and self.completed_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError("step completed_at cannot precede started_at")
        references = [(item.record_type, item.record_id) for item in self.evidence]
        if len(set(references)) != len(references):
            raise ValueError("step evidence references must be unique")
        return self


class WorkflowCheckpoint(ContractModel):
    """Immutable bounded snapshot persisted atomically for one workflow run."""

    run_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    project_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    workflow_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    workflow_sha256: str = Field(pattern=_SHA256)
    sequence: int = Field(ge=0)
    status: WorkflowRunStatus
    updated_at: AwareDatetime
    steps: Annotated[
        tuple[WorkflowStepCheckpoint, ...], BeforeValidator(_as_tuple)
    ] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def validate_unique_steps_and_size(self) -> Self:
        step_ids = [item.step_id for item in self.steps]
        if len(set(step_ids)) != len(step_ids):
            raise ValueError("workflow checkpoint step IDs must be unique")
        if self.status == "succeeded" and any(
            item.status not in {"succeeded", "skipped"} for item in self.steps
        ):
            raise ValueError("successful workflow cannot contain unfinished or uncertain steps")
        if any(item.side_effect_state == "uncertain" for item in self.steps) and self.status not in {
            "uncertain",
            "interrupted",
        }:
            raise ValueError("uncertain step side effects require uncertain or interrupted workflow status")
        encoded = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > _MAX_CHECKPOINT_BYTES:
            raise ValueError("workflow checkpoint exceeds its encoded byte limit")
        return self
