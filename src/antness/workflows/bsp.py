"""Plan-only, evidence-oriented Embedded Linux BSP workflows."""

from __future__ import annotations

from typing import ClassVar

from antness.workflows.contracts import (
    WorkflowApprovalRequirement,
    WorkflowCapabilityReference,
    WorkflowInput,
    WorkflowOutput,
    WorkflowResourceClaim,
    WorkflowStep,
    WorkflowValueDeclaration,
)
from antness.workflows.host import _HostCommandWorkflowDefinition

_MAX_COMMAND_BYTES = 4096
_MAX_EVIDENCE_BYTES = 4096


class EmbeddedLinuxBSPWorkflowDefinition(_HostCommandWorkflowDefinition):
    """Workflow contract that accepts only Embedded Linux host operations."""

    track_error: ClassVar[str] = "Embedded Linux BSP workflows require track 'linux'"
    expected_track = "linux"


def linux_bsp_build_workflow() -> EmbeddedLinuxBSPWorkflowDefinition:
    """Return a Yocto/BSP host build plan behind read-only project checks."""
    return _bsp_workflow("build", "linux.bsp.build", "build_evidence")


def linux_bsp_test_workflow() -> EmbeddedLinuxBSPWorkflowDefinition:
    """Return a host-only BSP test plan behind read-only project checks."""
    return _bsp_workflow("test", "linux.bsp.test", "test_evidence")


def _bsp_workflow(
    action: str,
    workflow_id: str,
    workflow_output: str,
) -> EmbeddedLinuxBSPWorkflowDefinition:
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
            step_id=f"bsp_{action}",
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
    return EmbeddedLinuxBSPWorkflowDefinition(
        workflow_id=workflow_id,
        inputs=inputs,
        steps=steps,
        outputs=(
            WorkflowOutput(
                name=workflow_output,
                source_step_id=f"bsp_{action}",
                source_output_name="evidence_reference",
                value_type="string",
                max_bytes=_MAX_EVIDENCE_BYTES,
            ),
        ),
    )
