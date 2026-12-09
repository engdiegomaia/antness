"""Host contract tests for the plan-only MCU workflow catalog."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.workflows import (
    MCUFirmwareWorkflowDefinition,
    WorkflowContractError,
    WorkflowDefinition,
    WorkflowScheduler,
    WorkflowSchemaValidator,
    firmware_build_workflow,
    firmware_test_workflow,
)


@pytest.mark.parametrize(
    ("factory", "action", "output_name"),
    [
        (firmware_build_workflow, "build", "build_evidence"),
        (firmware_test_workflow, "test", "test_evidence"),
    ],
)
def test_mcu_workflow_plans_match_registered_operations_and_require_policy(
    factory: Callable[[], WorkflowDefinition], action: str, output_name: str
) -> None:
    workflow = factory()

    assert isinstance(workflow, WorkflowDefinition)
    assert WorkflowSchemaValidator(DEFAULT_RISK_ENGINE.registry).validate(workflow) is workflow
    schedule = WorkflowScheduler().plan(workflow)

    assert schedule.batches == (
        ("toolchain_preflight",),
        ("project_inspection",),
        ("configuration_validation",),
        (f"firmware_{action}",),
    )
    assert workflow.outputs[0].name == output_name
    action_step = workflow.steps[-1]
    assert action_step.approval.mode == "policy"
    assert action_step.resources[0].name == "workspace"
    assert action_step.resources[0].mode == "exclusive"
    assert {step.operation for step in workflow.steps} == {
        "doctor",
        "project.inspect",
        "project.validate",
        action,
    }
    assert not any(
        "flash" in step.operation or "deploy" in step.operation for step in workflow.steps
    )


@pytest.mark.parametrize("factory", [firmware_build_workflow, firmware_test_workflow])
def test_mcu_workflow_input_contract_is_bounded_and_preserves_caller_values(
    factory: Callable[[], MCUFirmwareWorkflowDefinition],
) -> None:
    workflow = factory()
    values = {
        "track": "mcu",
        "command": "west build -b native_sim examples/mcu/zephyr-native-sim/app",
        "working_directory": "/workspace/firmware",
        "timeout": 120,
    }

    assert workflow.validate_inputs(values) == values
    with pytest.raises(WorkflowContractError, match="exceeds its encoded byte limit"):
        workflow.validate_inputs({**values, "command": "x" * 4097})
    with pytest.raises(WorkflowContractError, match="does not match integer"):
        workflow.validate_inputs({**values, "timeout": True})
    with pytest.raises(WorkflowContractError, match="require track 'mcu'"):
        workflow.validate_inputs({**values, "track": "linux"})
    with pytest.raises(WorkflowContractError, match="command must not be blank"):
        workflow.validate_inputs({**values, "command": " \t"})
    for timeout in (-1, 0, 86_401):
        with pytest.raises(WorkflowContractError, match="timeout must be between"):
            workflow.validate_inputs({**values, "timeout": timeout})
    assert workflow.validate_inputs({**values, "timeout": 86_400})["timeout"] == 86_400


def test_mcu_workflow_definitions_round_trip_through_the_existing_contract() -> None:
    for workflow in (firmware_build_workflow(), firmware_test_workflow()):
        restored = MCUFirmwareWorkflowDefinition.model_validate_json(workflow.model_dump_json())
        assert restored == workflow


def test_mcu_workflow_rejects_serialized_track_declaration_drift() -> None:
    payload = firmware_build_workflow().model_dump(mode="json")
    track = next(item for item in payload["inputs"] if item["name"] == "track")
    track["required"] = False

    with pytest.raises(ValidationError, match="host command workflow requires"):
        MCUFirmwareWorkflowDefinition.model_validate(payload)


def test_mcu_workflow_final_evidence_output_is_required_and_bounded() -> None:
    workflow = firmware_build_workflow()

    with pytest.raises(WorkflowContractError, match="required workflow output"):
        workflow.validate_outputs({})
    assert workflow.validate_outputs({"build_evidence": "evidence:build:123"}) == {
        "build_evidence": "evidence:build:123"
    }
