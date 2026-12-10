"""Host tests for safe, non-executing workflow recovery decisions."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from antness.workflows.checkpoints import (
    WorkflowCheckpoint,
    WorkflowStepCheckpoint,
)
from antness.workflows.contracts import WorkflowDefinition
from antness.workflows.recovery import WorkflowRecoveryError, WorkflowRecoveryPlanner

NOW = datetime(2026, 12, 8, tzinfo=UTC)


def workflow() -> WorkflowDefinition:
    return WorkflowDefinition.model_validate(
        {
            "workflow_id": "firmware-checks",
            "steps": [
                {
                    "step_id": "compile",
                    "operation": "build",
                    "capability": {"name": "antness.build", "version": "1.0"},
                },
                {
                    "step_id": "flash",
                    "operation": "flash",
                    "capability": {"name": "antness.flash", "version": "1.0"},
                    "depends_on": ["compile"],
                },
                {
                    "step_id": "verify",
                    "operation": "test",
                    "capability": {"name": "antness.test", "version": "1.0"},
                    "depends_on": ["flash"],
                },
            ],
        }
    )


def checkpoint(
    definition: WorkflowDefinition,
    states: tuple[WorkflowStepCheckpoint, ...] | None = None,
    *,
    run_id: str = "run-42",
    workflow_id: str | None = None,
    workflow_sha256: str | None = None,
) -> WorkflowCheckpoint:
    return WorkflowCheckpoint(
        run_id=run_id,
        project_id="project-42",
        workflow_id=workflow_id or definition.workflow_id,
        workflow_sha256=workflow_sha256 or workflow_digest(definition),
        sequence=1,
        status="interrupted",
        updated_at=NOW,
        steps=states
        or tuple(WorkflowStepCheckpoint(step_id=item.step_id, status="pending") for item in definition.steps),
    )


def workflow_digest(definition: WorkflowDefinition) -> str:
    encoded = json.dumps(
        definition.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def test_recovery_marks_only_dependency_ready_steps_for_later_scheduling() -> None:
    definition = workflow()
    saved = checkpoint(
        definition,
        (
            WorkflowStepCheckpoint(step_id="compile", status="succeeded"),
            WorkflowStepCheckpoint(step_id="flash", status="pending"),
            WorkflowStepCheckpoint(step_id="verify", status="pending"),
        ),
    )

    plan = WorkflowRecoveryPlanner().plan(definition, saved)

    assert plan.can_resume is True
    assert [(item.step_id, item.action) for item in plan.decisions] == [
        ("compile", "preserve_succeeded"),
        ("flash", "ready"),
        ("verify", "waiting_for_dependencies"),
    ]


def test_failed_step_is_retry_safe_only_when_side_effect_never_started() -> None:
    definition = workflow()
    saved = checkpoint(
        definition,
        (
            WorkflowStepCheckpoint(
                step_id="compile", status="failed", side_effect_state="not_started"
            ),
            WorkflowStepCheckpoint(step_id="flash", status="pending"),
            WorkflowStepCheckpoint(step_id="verify", status="pending"),
        ),
    )

    plan = WorkflowRecoveryPlanner().plan(definition, saved)

    assert plan.can_resume is True
    assert plan.decisions[0].action == "retry_safe"
    assert plan.decisions[1].action == "waiting_for_dependencies"
    assert plan.decisions[2].action == "waiting_for_dependencies"


@pytest.mark.parametrize(
    ("status", "side_effect_state"),
    [("uncertain", "uncertain"), ("running", "not_started"), ("failed", "completed")],
)
def test_recovery_blocks_all_work_when_side_effect_requires_reconciliation(
    status: str, side_effect_state: str
) -> None:
    definition = workflow()
    saved = checkpoint(
        definition,
        (
            WorkflowStepCheckpoint(step_id="compile", status="succeeded"),
            WorkflowStepCheckpoint(
                step_id="flash", status=status, side_effect_state=side_effect_state
            ),
            WorkflowStepCheckpoint(step_id="verify", status="pending"),
        ),
    )

    plan = WorkflowRecoveryPlanner().plan(definition, saved)

    assert plan.can_resume is False
    assert plan.reconciliation_required_step_ids == ("flash",)
    assert plan.decisions[0].action == "preserve_succeeded"
    assert plan.decisions[1].action == "reconcile_required"
    assert plan.decisions[2].action == "blocked_by_reconciliation"
    assert not any(item.action in {"ready", "retry_safe"} for item in plan.decisions)


def test_recovery_requires_exact_workflow_identity_and_complete_step_set() -> None:
    definition = workflow()

    with pytest.raises(WorkflowRecoveryError, match="workflow ID"):
        WorkflowRecoveryPlanner().plan(
            definition,
            checkpoint(definition, workflow_id="different-workflow"),
        )

    with pytest.raises(WorkflowRecoveryError, match="digest"):
        WorkflowRecoveryPlanner().plan(
            definition,
            checkpoint(definition, workflow_sha256="f" * 64),
        )

    incomplete = checkpoint(definition, (WorkflowStepCheckpoint(step_id="compile", status="pending"),))
    with pytest.raises(WorkflowRecoveryError, match="step IDs"):
        WorkflowRecoveryPlanner().plan(definition, incomplete)


def test_recovery_plan_is_immutable_and_performs_no_dispatch() -> None:
    definition = workflow()
    plan = WorkflowRecoveryPlanner().plan(definition, checkpoint(definition))

    with pytest.raises(ValidationError):
        plan.can_resume = False  # type: ignore[misc]
    assert not hasattr(plan, "execute")
