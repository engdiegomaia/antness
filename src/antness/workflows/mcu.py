"""Plan-only, evidence-oriented MCU firmware workflows."""

from __future__ import annotations

from collections.abc import Mapping

from antness.workflows.contracts import (
    WorkflowApprovalRequirement,
    WorkflowCapabilityReference,
    WorkflowContractError,
    WorkflowDefinition,
    WorkflowInput,
    WorkflowOutput,
    WorkflowResourceClaim,
    WorkflowStep,
    WorkflowValueDeclaration,
)

_MAX_COMMAND_BYTES = 4096
_MAX_EVIDENCE_BYTES = 4096
_MAX_MCU_COMMAND_TIMEOUT_SECONDS = 86_400


class MCUFirmwareWorkflowDefinition(WorkflowDefinition):
    """Workflow contract with MCU-specific command and timeout input checks."""

    def validate_inputs(self, values: Mapping[str, object]) -> dict[str, object]:
        """Validate common workflow values and MCU host-operation constraints."""
        copied = super().validate_inputs(values)
        if copied["track"] != "mcu":
            raise WorkflowContractError("MCU firmware workflows require track 'mcu'")
        command = copied["command"]
        if not isinstance(command, str) or not command.strip():
            raise WorkflowContractError("MCU firmware workflow command must not be blank")
        timeout = copied["timeout"]
        if type(timeout) is not int or not 1 <= timeout <= _MAX_MCU_COMMAND_TIMEOUT_SECONDS:
            raise WorkflowContractError(
                f"MCU firmware workflow timeout must be between 1 and "
                f"{_MAX_MCU_COMMAND_TIMEOUT_SECONDS} seconds"
            )
        return copied


def firmware_build_workflow() -> MCUFirmwareWorkflowDefinition:
    """Return a host build plan preceded by read-only MCU project checks."""
    return _firmware_workflow("build", "firmware.build", "build_evidence")


def firmware_test_workflow() -> MCUFirmwareWorkflowDefinition:
    """Return a host test plan preceded by read-only MCU project checks."""
    return _firmware_workflow("test", "firmware.test", "test_evidence")


def _firmware_workflow(
    action: str,
    workflow_id: str,
    workflow_output: str,
) -> MCUFirmwareWorkflowDefinition:
    inputs = (
        WorkflowInput(name="track", value_type="string", max_bytes=8),
        WorkflowInput(name="command", value_type="string", max_bytes=_MAX_COMMAND_BYTES),
        WorkflowInput(
            name="working_directory",
            value_type="string",
            required=False,
            max_bytes=_MAX_COMMAND_BYTES,
        ),
        WorkflowInput(name="timeout", value_type="integer", max_bytes=8),
    )
    steps = (
        WorkflowStep(
            step_id="toolchain_preflight",
            operation="doctor",
            capability=WorkflowCapabilityReference(name="antness.doctor", version="1.0"),
            outputs=(
                WorkflowValueDeclaration(
                    name="report",
                    value_type="string",
                    max_bytes=_MAX_EVIDENCE_BYTES,
                ),
            ),
        ),
        WorkflowStep(
            step_id="project_inspection",
            operation="project.inspect",
            capability=WorkflowCapabilityReference(name="antness.project.inspect", version="1.0"),
            depends_on=("toolchain_preflight",),
            outputs=(
                WorkflowValueDeclaration(
                    name="report",
                    value_type="string",
                    max_bytes=_MAX_EVIDENCE_BYTES,
                ),
            ),
        ),
        WorkflowStep(
            step_id="configuration_validation",
            operation="project.validate",
            capability=WorkflowCapabilityReference(name="antness.project.validate", version="1.0"),
            depends_on=("project_inspection",),
            outputs=(
                WorkflowValueDeclaration(
                    name="report",
                    value_type="string",
                    max_bytes=_MAX_EVIDENCE_BYTES,
                ),
            ),
        ),
        WorkflowStep(
            step_id=f"firmware_{action}",
            operation=action,
            capability=WorkflowCapabilityReference(name=f"antness.host.{action}", version="1.0"),
            depends_on=("configuration_validation",),
            inputs=("track", "command", "working_directory", "timeout"),
            resources=(WorkflowResourceClaim(name="workspace", mode="exclusive"),),
            approval=WorkflowApprovalRequirement(mode="policy"),
            outputs=(
                WorkflowValueDeclaration(
                    name="evidence_reference",
                    value_type="string",
                    max_bytes=_MAX_EVIDENCE_BYTES,
                ),
            ),
        ),
    )
    return MCUFirmwareWorkflowDefinition(
        workflow_id=workflow_id,
        inputs=inputs,
        steps=steps,
        outputs=(
            WorkflowOutput(
                name=workflow_output,
                source_step_id=f"firmware_{action}",
                source_output_name="evidence_reference",
                value_type="string",
                max_bytes=_MAX_EVIDENCE_BYTES,
            ),
        ),
    )
