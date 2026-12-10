"""Host contract tests for bounded plan-only troubleshooting workflows."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from antness.core.models import RiskLevel
from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.workflows import (
    TroubleshootingCase,
    TroubleshootingEvidenceKind,
    TroubleshootingEvidenceRecord,
    TroubleshootingFinding,
    TroubleshootingHypothesis,
    TroubleshootingPlanningError,
    WorkflowScheduler,
    WorkflowSchemaValidator,
    plan_troubleshooting,
    record_hypothesis_evidence,
)


def _case() -> TroubleshootingCase:
    return TroubleshootingCase(
        case_id="startup-failure",
        track="mcu",
        symptom="The application does not reach its ready state.",
        hypotheses=(
            TroubleshootingHypothesis(
                hypothesis_id="missing-toolchain",
                statement="The configured compiler is unavailable.",
                evidence_requests=(TroubleshootingEvidenceKind.TOOLCHAIN,),
            ),
            TroubleshootingHypothesis(
                hypothesis_id="invalid-project-config",
                statement="The project configuration is invalid.",
                evidence_requests=(
                    TroubleshootingEvidenceKind.PROJECT,
                    TroubleshootingEvidenceKind.CONFIGURATION,
                ),
            ),
            TroubleshootingHypothesis(
                hypothesis_id="stale-project-files",
                statement="The project markers do not identify a supported backend.",
                evidence_requests=(TroubleshootingEvidenceKind.PROJECT,),
            ),
        ),
    )


def test_troubleshooting_plan_selects_registered_bounded_evidence_deterministically() -> None:
    case = _case()
    plan = plan_troubleshooting(case, max_operations=2)
    restored = type(plan).model_validate_json(plan.model_dump_json())

    assert restored == plan
    assert (
        WorkflowSchemaValidator(DEFAULT_RISK_ENGINE.registry).validate(plan.workflow)
        is plan.workflow
    )
    assert WorkflowScheduler().plan(plan.workflow).batches == (
        ("gather_toolchain", "gather_project"),
    )
    assert [(item.kind, item.operation) for item in plan.selected] == [
        (TroubleshootingEvidenceKind.TOOLCHAIN, "doctor"),
        (TroubleshootingEvidenceKind.PROJECT, "project.inspect"),
    ]
    assert plan.selected[1].hypothesis_ids == (
        "invalid-project-config",
        "stale-project-files",
    )
    assert [(item.kind, item.operation) for item in plan.deferred] == [
        (TroubleshootingEvidenceKind.CONFIGURATION, "project.validate"),
    ]
    assert {step.operation for step in plan.workflow.steps} == {"doctor", "project.inspect"}
    assert all(step.resources[0].mode == "shared" for step in plan.workflow.steps)
    assert all(
        DEFAULT_RISK_ENGINE.registry.definition_for(item.operation).capability.risk == RiskLevel.R0
        for item in plan.selected
    )


def test_troubleshooting_plan_rejects_unregistered_serialized_workflow_steps() -> None:
    payload = json.loads(plan_troubleshooting(_case()).model_dump_json())
    payload["workflow"]["steps"][0]["operation"] = "diagnostics"

    with pytest.raises(ValidationError, match="exactly the selected safe operations"):
        type(plan_troubleshooting(_case())).model_validate_json(json.dumps(payload))


def test_troubleshooting_evidence_updates_immutable_hypothesis_status() -> None:
    original = _case()
    first = record_hypothesis_evidence(
        original,
        "missing-toolchain",
        TroubleshootingEvidenceRecord(
            reference_id="validation:toolchain:1",
            finding=TroubleshootingFinding.SUPPORTS,
        ),
    )
    second = record_hypothesis_evidence(
        first,
        "missing-toolchain",
        TroubleshootingEvidenceRecord(
            reference_id="validation:toolchain:2",
            finding=TroubleshootingFinding.CONTRADICTS,
        ),
    )

    assert original.hypotheses[0].status == "open"
    assert first.hypotheses[0].status == "supported"
    assert second.hypotheses[0].status == "inconclusive"
    assert len(second.hypotheses[0].evidence) == 2
    with pytest.raises(TroubleshootingPlanningError, match="already recorded"):
        record_hypothesis_evidence(second, "missing-toolchain", second.hypotheses[0].evidence[0])
    with pytest.raises(TroubleshootingPlanningError, match="unknown hypothesis"):
        record_hypothesis_evidence(
            original,
            "unknown",
            TroubleshootingEvidenceRecord(
                reference_id="validation:unknown:1",
                finding=TroubleshootingFinding.INCONCLUSIVE,
            ),
        )


@pytest.mark.parametrize("limit", [0, 4, True])
def test_troubleshooting_planner_rejects_unbounded_or_invalid_operation_limits(limit: int) -> None:
    with pytest.raises(TroubleshootingPlanningError, match="max_operations"):
        plan_troubleshooting(_case(), max_operations=limit)


def test_troubleshooting_case_rejects_duplicate_hypothesis_ids() -> None:
    hypothesis = _case().hypotheses[0]
    with pytest.raises(ValueError, match="IDs must be unique"):
        TroubleshootingCase(
            case_id="duplicate-hypotheses",
            track="linux",
            symptom="Configuration inspection failed.",
            hypotheses=(hypothesis, hypothesis),
        )
