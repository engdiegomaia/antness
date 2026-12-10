"""Pure conservative recovery planning for persisted workflow checkpoints."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel
from antness.workflows.checkpoints import WorkflowCheckpoint
from antness.workflows.contracts import WorkflowDefinition

WorkflowRecoveryAction = Literal[
    "preserve_succeeded",
    "preserve_skipped",
    "ready",
    "retry_safe",
    "waiting_for_dependencies",
    "reconcile_required",
    "blocked_by_reconciliation",
]


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


def workflow_definition_sha256(workflow: WorkflowDefinition) -> str:
    """Return the canonical digest that checkpoints must bind before recovery."""
    if not isinstance(workflow, WorkflowDefinition):
        raise TypeError("workflow must be a validated WorkflowDefinition")
    encoded = json.dumps(
        workflow.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class WorkflowRecoveryError(ValueError):
    """A checkpoint cannot be safely associated with this workflow definition."""


class WorkflowRecoveryDecision(ContractModel):
    """One non-executing per-step recovery classification."""

    step_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    action: WorkflowRecoveryAction


class WorkflowRecoveryPlan(ContractModel):
    """Immutable bounded recovery classification; contains no operation request."""

    run_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    workflow_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    can_resume: bool
    decisions: Annotated[
        tuple[WorkflowRecoveryDecision, ...], BeforeValidator(_as_tuple)
    ] = Field(min_length=1, max_length=256)
    reconciliation_required_step_ids: Annotated[
        tuple[str, ...], BeforeValidator(_as_tuple)
    ] = Field(default=(), max_length=256)

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        step_ids = [item.step_id for item in self.decisions]
        if len(set(step_ids)) != len(step_ids):
            raise ValueError("recovery decision step IDs must be unique")
        required = tuple(
            item.step_id for item in self.decisions if item.action == "reconcile_required"
        )
        if self.reconciliation_required_step_ids != required:
            raise ValueError("reconciliation IDs must match the step decisions")
        if self.can_resume != (not required):
            raise ValueError("can_resume must be false while reconciliation is required")
        encoded = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 262_144:
            raise ValueError("workflow recovery plan exceeds its encoded byte limit")
        return self

    @property
    def ready_step_ids(self) -> tuple[str, ...]:
        """Return steps eligible for later scheduling, never dispatched here."""
        return tuple(item.step_id for item in self.decisions if item.action == "ready")

    @property
    def retry_safe_step_ids(self) -> tuple[str, ...]:
        """Return failed/cancelled steps whose side effects are explicitly not started."""
        return tuple(item.step_id for item in self.decisions if item.action == "retry_safe")


class WorkflowRecoveryPlanner:
    """Classify persisted step states without invoking or reconciling operations."""

    __slots__ = ()

    def plan(
        self,
        workflow: WorkflowDefinition,
        checkpoint: WorkflowCheckpoint,
    ) -> WorkflowRecoveryPlan:
        """Validate checkpoint binding and return conservative per-step decisions."""
        if not isinstance(workflow, WorkflowDefinition):
            raise TypeError("workflow must be a validated WorkflowDefinition")
        if not isinstance(checkpoint, WorkflowCheckpoint):
            raise TypeError("checkpoint must be a validated WorkflowCheckpoint")
        if checkpoint.workflow_id != workflow.workflow_id:
            raise WorkflowRecoveryError("checkpoint workflow ID does not match the definition")
        if checkpoint.workflow_sha256 != workflow_definition_sha256(workflow):
            raise WorkflowRecoveryError("checkpoint workflow digest does not match the definition")

        steps = {step.step_id: step for step in workflow.steps}
        states = {step.step_id: step for step in checkpoint.steps}
        if steps.keys() != states.keys():
            raise WorkflowRecoveryError("checkpoint step IDs do not match the workflow definition")

        reconcile = {
            step_id
            for step_id, state in states.items()
            if state.status in {"running", "uncertain"}
            or (
                state.status not in {"succeeded", "skipped"}
                and state.side_effect_state in {"completed", "uncertain"}
            )
            or (state.status == "skipped" and state.side_effect_state != "not_started")
        }
        completed = {
            step_id for step_id, state in states.items() if state.status in {"succeeded", "skipped"}
        }

        decisions: list[WorkflowRecoveryDecision] = []
        for step in workflow.steps:
            state = states[step.step_id]
            if step.step_id in reconcile:
                action: WorkflowRecoveryAction = "reconcile_required"
            elif reconcile and state.status not in {"succeeded", "skipped"}:
                action = "blocked_by_reconciliation"
            elif state.status == "succeeded":
                action = "preserve_succeeded"
            elif state.status == "skipped":
                action = "preserve_skipped"
            elif not set(step.depends_on).issubset(completed):
                action = "waiting_for_dependencies"
            elif state.status == "pending":
                action = "ready"
            elif state.status in {"failed", "cancelled"}:
                action = "retry_safe"
            else:
                # The checkpoint model constrains states; this remains a fail-closed guard.
                action = "reconcile_required"
                reconcile.add(step.step_id)
            decisions.append(WorkflowRecoveryDecision(step_id=step.step_id, action=action))

        required = tuple(item.step_id for item in decisions if item.action == "reconcile_required")
        if required:
            decisions = [
                item
                if item.action in {"reconcile_required", "preserve_succeeded", "preserve_skipped"}
                else item.model_copy(update={"action": "blocked_by_reconciliation"})
                for item in decisions
            ]
        return WorkflowRecoveryPlan(
            run_id=checkpoint.run_id,
            workflow_id=workflow.workflow_id,
            can_resume=not required,
            decisions=tuple(decisions),
            reconciliation_required_step_ids=required,
        )
