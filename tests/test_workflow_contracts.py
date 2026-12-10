"""Host contracts for declarative, bounded workflow definitions."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

import pytest
from pydantic import ValidationError

from antness.core.models import Capability, RiskLevel
from antness.core.registry import CapabilityRegistry, OperationDefinition
from antness.workflows.contracts import (
    WorkflowContractError,
    WorkflowDefinition,
    WorkflowSchemaValidator,
)


@pytest.fixture
def registry() -> CapabilityRegistry:
    return CapabilityRegistry(
        [
            OperationDefinition(
                capability=Capability(
                    name="antness.build",
                    version="2.1",
                    operations=("build",),
                    risk=RiskLevel.R1,
                    description="Build a selected project.",
                )
            ),
            OperationDefinition(
                capability=Capability(
                    name="antness.test",
                    version="1.0",
                    operations=("test",),
                    risk=RiskLevel.R1,
                    description="Test a selected project.",
                )
            ),
        ]
    )


def workflow_data() -> dict[str, object]:
    return {
        "workflow_id": "firmware-checks",
        "inputs": [
            {"name": "track", "value_type": "string", "max_bytes": 16},
            {"name": "revision", "value_type": "integer", "required": False, "max_bytes": 8},
        ],
        "steps": [
            {
                "step_id": "build",
                "operation": "build",
                "capability": {"name": "antness.build", "version": "2.1"},
                "inputs": ["track", "revision"],
                "resources": [{"name": "build-slot", "mode": "shared"}],
                "outputs": [{"name": "artifact", "value_type": "string", "max_bytes": 256}],
            },
            {
                "step_id": "test",
                "operation": "test",
                "capability": {"name": "antness.test", "version": "1.0"},
                "depends_on": ["build"],
                "resources": [
                    {"name": "target:board-alpha", "mode": "exclusive", "target_id": "board-alpha"}
                ],
                "approval": {"mode": "always", "reason": "Run tests on this selected target."},
                "outputs": [{"name": "passed", "value_type": "boolean"}],
            },
        ],
        "outputs": [
            {
                "name": "test_result",
                "source_step_id": "test",
                "source_output_name": "passed",
                "value_type": "boolean",
            }
        ],
    }


def test_workflow_schema_validates_registered_steps_resources_and_outputs(
    registry: CapabilityRegistry,
) -> None:
    workflow = WorkflowDefinition.model_validate(workflow_data())

    assert WorkflowSchemaValidator(registry).validate(workflow) is workflow
    assert workflow.validate_inputs({"track": "mcu", "revision": 4}) == {
        "track": "mcu",
        "revision": 4,
    }
    assert workflow.validate_outputs({"test_result": True}) == {"test_result": True}
    assert WorkflowDefinition.model_validate_json(workflow.model_dump_json()) == workflow
    with pytest.raises(ValidationError):
        workflow.workflow_id = "changed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        workflow.inputs[0].name = "changed"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda data: data["steps"][1].update(depends_on=["missing"]), "unknown step"),
        (lambda data: data["steps"][0].update(inputs=["missing"]), "unknown workflow input"),
        (lambda data: data["outputs"][0].update(source_output_name="missing"), "unknown step output"),
        (lambda data: data["outputs"][0].update(value_type="string"), "output type differs"),
        (lambda data: data["steps"][0].update(depends_on=["build"]), "cannot depend on itself"),
        (
            lambda data: data["steps"][0].update(approval={"mode": "always"}),
            "requires a reason",
        ),
    ],
)
def test_workflow_schema_rejects_invalid_references_and_requirements(
    mutate: object, message: str
) -> None:
    data = workflow_data()
    mutate(data)  # type: ignore[operator]

    with pytest.raises((ValueError, WorkflowContractError), match=message):
        WorkflowDefinition.model_validate(data)


def test_workflow_schema_rejects_dependency_cycles_and_duplicate_ids() -> None:
    cycle = workflow_data()
    cycle["steps"][0]["depends_on"] = ["test"]  # type: ignore[index]
    with pytest.raises(ValueError, match="dependency cycle"):
        WorkflowDefinition.model_validate(cycle)

    duplicate = workflow_data()
    duplicate["steps"][1]["step_id"] = "build"  # type: ignore[index]
    with pytest.raises(ValueError, match="step IDs must be unique"):
        WorkflowDefinition.model_validate(duplicate)


@pytest.mark.parametrize(
    ("capability", "message"),
    [
        ({"name": "antness.other", "version": "2.1"}, "does not match registered capability"),
        ({"name": "antness.build", "version": "2.0"}, "does not match registered capability"),
    ],
)
def test_workflow_schema_requires_exact_registered_capability(
    registry: CapabilityRegistry, capability: dict[str, str], message: str
) -> None:
    data = workflow_data()
    data["steps"][0]["capability"] = capability  # type: ignore[index]
    workflow = WorkflowDefinition.model_validate(data)

    with pytest.raises(WorkflowContractError, match=message):
        WorkflowSchemaValidator(registry).validate(workflow)


def test_workflow_schema_rejects_unregistered_operation(registry: CapabilityRegistry) -> None:
    data = workflow_data()
    data["steps"][0]["operation"] = "deploy"  # type: ignore[index]
    workflow = WorkflowDefinition.model_validate(data)

    with pytest.raises(WorkflowContractError, match="not registered"):
        WorkflowSchemaValidator(registry).validate(workflow)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"revision": 1}, "required workflow input"),
        ({"track": "mcu", "extra": "no"}, "unknown workflow input"),
        ({"track": "mcu", "revision": True}, "does not match integer"),
        ({"track": "mcu", "revision": 2**80}, "exceeds its encoded byte limit"),
    ],
)
def test_workflow_runtime_inputs_are_strict_and_bounded(
    values: Mapping[str, object], message: str
) -> None:
    workflow = WorkflowDefinition.model_validate(workflow_data())

    with pytest.raises(WorkflowContractError, match=message):
        workflow.validate_inputs(values)


def test_workflow_runtime_inputs_enforce_aggregate_bytes() -> None:
    data = workflow_data()
    data["inputs"] = [
        {"name": f"value-{index}", "value_type": "string", "max_bytes": 65_536}
        for index in range(17)
    ]
    data["steps"][0]["inputs"] = []  # type: ignore[index]
    workflow = WorkflowDefinition.model_validate(data)

    with pytest.raises(WorkflowContractError, match="aggregate workflow input byte limit"):
        workflow.validate_inputs({f"value-{index}": "x" * 65_000 for index in range(17)})


def test_workflow_runtime_objects_are_copied_from_mapping_implementations() -> None:
    data = workflow_data()
    data["inputs"].append({"name": "options", "value_type": "object"})  # type: ignore[union-attr]
    data["steps"][0]["inputs"].append("options")  # type: ignore[index, union-attr]
    workflow = WorkflowDefinition.model_validate(data)

    result = workflow.validate_inputs(
        {"track": "mcu", "revision": 4, "options": MappingProxyType({"enabled": True})}
    )

    assert result["options"] == {"enabled": True}
    assert type(result["options"]) is dict


def test_workflow_runtime_values_reject_non_json_numbers_and_objects() -> None:
    data = workflow_data()
    data["inputs"].append({"name": "ratio", "value_type": "number"})  # type: ignore[union-attr]
    data["steps"][0]["inputs"].append("ratio")  # type: ignore[index, union-attr]
    workflow = WorkflowDefinition.model_validate(data)

    with pytest.raises(WorkflowContractError, match="non-finite"):
        workflow.validate_inputs({"track": "mcu", "revision": 4, "ratio": float("nan")})

    data["inputs"][-1] = {"name": "items", "value_type": "array"}  # type: ignore[index]
    data["steps"][0]["inputs"][-1] = "items"  # type: ignore[index]
    array_workflow = WorkflowDefinition.model_validate(data)
    with pytest.raises(WorkflowContractError, match="not JSON-compatible"):
        array_workflow.validate_inputs(
            {"track": "mcu", "revision": 4, "items": [object()]}
        )


def test_required_workflow_output_cannot_bind_optional_step_output() -> None:
    data = workflow_data()
    data["steps"][1]["outputs"][0]["required"] = False  # type: ignore[index]

    with pytest.raises(ValueError, match="source is optional"):
        WorkflowDefinition.model_validate(data)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({}, "required workflow output"),
        ({"test_result": "passed"}, "does not match boolean"),
        ({"test_result": True, "extra": False}, "unknown workflow output"),
    ],
)
def test_workflow_runtime_outputs_are_strict(
    values: Mapping[str, object], message: str
) -> None:
    workflow = WorkflowDefinition.model_validate(workflow_data())

    with pytest.raises(WorkflowContractError, match=message):
        workflow.validate_outputs(values)
