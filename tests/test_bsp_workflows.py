"""Host contract tests for the plan-only Embedded Linux BSP workflows."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.workflows import (
    EmbeddedLinuxBSPWorkflowDefinition,
    WorkflowContractError,
    WorkflowScheduler,
    WorkflowSchemaValidator,
    linux_bsp_build_workflow,
    linux_bsp_test_workflow,
)


@pytest.mark.parametrize(
    ("factory", "action", "output_name"),
    [
        (linux_bsp_build_workflow, "build", "build_evidence"),
        (linux_bsp_test_workflow, "test", "test_evidence"),
    ],
)
def test_bsp_workflow_plans_match_registered_operations_and_require_policy(
    factory: Callable[[], EmbeddedLinuxBSPWorkflowDefinition],
    action: str,
    output_name: str,
) -> None:
    workflow = factory()

    assert WorkflowSchemaValidator(DEFAULT_RISK_ENGINE.registry).validate(workflow) is workflow
    schedule = WorkflowScheduler().plan(workflow)

    assert schedule.batches == (
        ("toolchain_preflight",),
        ("project_inspection",),
        ("configuration_validation",),
        (f"bsp_{action}",),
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
        any(word in step.operation for word in ("flash", "deploy", "reset", "write"))
        for step in workflow.steps
    )


@pytest.mark.parametrize("factory", [linux_bsp_build_workflow, linux_bsp_test_workflow])
def test_bsp_workflow_inputs_require_linux_nonblank_command_and_bounded_timeout(
    factory: Callable[[], EmbeddedLinuxBSPWorkflowDefinition],
) -> None:
    workflow = factory()
    values = {
        "track": "linux",
        "command": "kas build kas.yml",
        "working_directory": "/workspace/yocto",
        "timeout": 3600,
    }

    assert workflow.validate_inputs(values) == values
    with pytest.raises(WorkflowContractError, match="require track 'linux'"):
        workflow.validate_inputs({**values, "track": "mcu"})
    with pytest.raises(WorkflowContractError, match="command must not be blank"):
        workflow.validate_inputs({**values, "command": " \t"})
    for timeout in (-1, 0, 86_401):
        with pytest.raises(WorkflowContractError, match="timeout must be between"):
            workflow.validate_inputs({**values, "timeout": timeout})
    with pytest.raises(WorkflowContractError, match="exceeds its encoded byte limit"):
        workflow.validate_inputs({**values, "command": "x" * 4097})


def test_bsp_workflow_definition_round_trip_preserves_specialized_input_validation() -> None:
    workflow = linux_bsp_build_workflow()
    restored = EmbeddedLinuxBSPWorkflowDefinition.model_validate_json(workflow.model_dump_json())

    assert restored == workflow
    with pytest.raises(WorkflowContractError, match="require track 'linux'"):
        restored.validate_inputs({"track": "mcu", "command": "kas build kas.yml", "timeout": 10})


@pytest.mark.parametrize(
    ("input_name", "mutation"),
    [
        ("track", lambda item: item.update(required=False)),
        ("command", lambda item: item.update(value_type="integer")),
        ("timeout", lambda item: item.update(max_bytes=65_536)),
    ],
)
def test_bsp_workflow_rejects_serialized_input_declaration_drift(
    input_name: str,
    mutation: Callable[[dict[str, object]], None],
) -> None:
    payload = linux_bsp_build_workflow().model_dump(mode="json")
    declaration = next(item for item in payload["inputs"] if item["name"] == input_name)
    mutation(declaration)

    with pytest.raises(ValidationError, match="host command workflow requires"):
        EmbeddedLinuxBSPWorkflowDefinition.model_validate(payload)
