from __future__ import annotations

import re
from pathlib import Path

import antness.config as config_api
import antness.core as core_api
import antness.plugins as plugin_api
import antness.simulators as simulator_api
import antness.workflows as workflow_api
from antness.cli.parser import build_parser
from antness.plugins.contracts import PLUGIN_API_VERSION, PLUGIN_ENTRY_POINT_GROUP

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_EXPORTS = {
    core_api: {
        "ApprovalDecision",
        "ApprovalRequest",
        "Artifact",
        "Capability",
        "ExecutionContext",
        "OperationError",
        "OperationEvent",
        "OperationRequest",
        "OperationResult",
        "OperationStatus",
        "RiskLevel",
        "TargetIdentity",
        "ValidationEnvironment",
        "ValidationEvidence",
        "migrate_approval_request_v1_0",
    },
    plugin_api: {
        "AntnessPlugin",
        "DiscoveredPlugin",
        "PLUGIN_API_VERSION",
        "PLUGIN_ENTRY_POINT_GROUP",
        "PluginAuthorization",
        "PluginError",
        "PluginManifest",
        "PluginRegistry",
        "is_api_compatible",
        "is_valid_plugin_id",
    },
    workflow_api: {
        "EmbeddedLinuxBSPWorkflowDefinition",
        "MCUFirmwareWorkflowDefinition",
        "TroubleshootingCase",
        "TroubleshootingEvidenceKind",
        "TroubleshootingEvidenceRecord",
        "TroubleshootingEvidenceSelection",
        "TroubleshootingFinding",
        "TroubleshootingHypothesis",
        "TroubleshootingPlan",
        "TroubleshootingPlanningError",
        "TroubleshootingStatus",
        "WorkflowApprovalRequirement",
        "WorkflowBudgetExceeded",
        "WorkflowBudgetGuard",
        "WorkflowBudgetPermit",
        "WorkflowBudgetPolicy",
        "WorkflowBudgetSnapshot",
        "WorkflowCapabilityReference",
        "WorkflowCheckpoint",
        "WorkflowContractError",
        "WorkflowDefinition",
        "WorkflowEvidenceRecordType",
        "WorkflowEvidenceReference",
        "WorkflowInput",
        "WorkflowOutput",
        "WorkflowRecoveryAction",
        "WorkflowRecoveryDecision",
        "WorkflowRecoveryError",
        "WorkflowRecoveryPlan",
        "WorkflowRecoveryPlanner",
        "WorkflowResourceClaim",
        "WorkflowRunStatus",
        "WorkflowSchedule",
        "WorkflowScheduleError",
        "WorkflowScheduler",
        "WorkflowSchemaValidator",
        "WorkflowSideEffectState",
        "WorkflowStep",
        "WorkflowStepCheckpoint",
        "WorkflowStepStatus",
        "WorkflowUsageLimit",
        "WorkflowValueDeclaration",
        "WorkflowValueType",
        "firmware_build_workflow",
        "firmware_test_workflow",
        "linux_bsp_build_workflow",
        "linux_bsp_test_workflow",
        "plan_troubleshooting",
        "record_hypothesis_evidence",
        "workflow_definition_sha256",
    },
    config_api: {
        "BuildTestSettings",
        "ConfigLayer",
        "ConfigOwner",
        "ConfigResolver",
        "ConfigSource",
        "ConfigurationLayers",
        "ConfigurationLoadError",
        "ConfigurationMigrationError",
        "ConfigurationResolutionError",
        "EvidenceSettings",
        "LoadedConfiguration",
        "LocalConfiguration",
        "MigrationResult",
        "ProjectConfiguration",
        "ProjectFacts",
        "ResolvedConfigValue",
        "StateConfiguration",
        "TrackSettings",
        "WorkflowStep",
        "infer_owner",
        "layer_ownership_errors",
        "load_configuration_layers",
        "migrate_document",
    },
    simulator_api: {
        "FaultInjectionDenied",
        "FaultInjectionPlan",
        "FaultInjectionRegistry",
        "FaultInjectionRequest",
        "FaultInjectionTarget",
        "FaultKind",
        "QEMUBackend",
        "QEMUBackendError",
        "RenodeBackend",
        "RenodeBackendError",
        "TwisterCaseResult",
        "TwisterOutcome",
        "TwisterReport",
        "TwisterReportAdapter",
        "TwisterReportError",
        "TwisterSuiteResult",
        "ValidationReport",
        "ValidationReportArtifact",
        "ValidationReportStatus",
        "qemu_machine_scenario_sha256",
        "renode_model_scenario_sha256",
        "validate_fault_injection",
    },
}
EXPECTED_SCHEMAS = {
    "approval_decision.schema.json",
    "approval_request.schema.json",
    "artifact.schema.json",
    "capability.schema.json",
    "execution_context.schema.json",
    "operation_error.schema.json",
    "operation_event.schema.json",
    "operation_request.schema.json",
    "operation_result.schema.json",
    "plugin_manifest.schema.json",
    "target_identity.schema.json",
    "validation_evidence.schema.json",
}


def test_documented_package_surfaces_export_resolvable_names() -> None:
    for module, expected in EXPECTED_EXPORTS.items():
        assert set(module.__all__) == expected
        assert all(hasattr(module, name) for name in expected)


def test_cli_command_inventory_matches_the_documented_surface() -> None:
    expected = {
        "adopt",
        "agent",
        "artifact",
        "build",
        "capabilities",
        "case",
        "clean",
        "container",
        "context",
        "debug",
        "device",
        "diagnose",
        "doctor",
        "dt",
        "evidence",
        "flash",
        "harness",
        "init",
        "mcp",
        "monitor",
        "profile",
        "project",
        "report",
        "setup",
        "simulate",
        "skill",
        "test",
        "update",
        "workflow",
        "yocto",
    }
    help_text = build_parser().format_help()
    command_group = re.search(r"^\s+\{([a-z,]+)\}$", help_text, re.MULTILINE)
    assert command_group is not None
    assert set(command_group.group(1).split(",")) == expected
    documentation = (ROOT / "docs/reference/PUBLIC_API.md").read_text()
    assert all(f"`{command}`" in documentation for command in expected)


def test_repository_and_packaged_contract_schemas_are_identical() -> None:
    source = ROOT / "schemas/contracts"
    packaged = ROOT / "src/antness/schemas"
    source_schemas = {path.name: path.read_bytes() for path in source.glob("*.schema.json")}
    packaged_schemas = {path.name: path.read_bytes() for path in packaged.glob("*.schema.json")}

    assert source_schemas
    assert set(source_schemas) == EXPECTED_SCHEMAS
    assert packaged_schemas == source_schemas
    documentation = (ROOT / "docs/reference/PUBLIC_API.md").read_text()
    assert all(f"`{name.removesuffix('.schema.json')}`" in documentation for name in source_schemas)


def test_plugin_version_and_entrypoint_group_match_public_documentation() -> None:
    documentation = (ROOT / "docs/reference/PUBLIC_API.md").read_text()

    assert PLUGIN_API_VERSION == "1.0.0"
    assert PLUGIN_ENTRY_POINT_GROUP == "antness.plugins.v1"
    assert f"`{PLUGIN_API_VERSION}`" in documentation
    assert f"`{PLUGIN_ENTRY_POINT_GROUP}`" in documentation


def test_mcp_tool_names_and_optional_context_search_are_documented() -> None:
    documentation = (ROOT / "docs/reference/PUBLIC_API.md").read_text()

    assert "`project_inspect`" in documentation
    assert "`project_validate`" in documentation
    assert "`project_diagnose`" in documentation
    assert "`context_search`" in documentation


def test_documentation_states_owner_specific_configuration_precedence() -> None:
    documentation = (ROOT / "docs/reference/PUBLIC_API.md").read_text()

    assert "General values: `CLI > project > local > state > PATH > default`" in documentation
    assert "Project-owned values: `CLI > project > state > default`" in documentation
    assert "Local-owned values: `CLI > local > state > PATH > default`" in documentation
    assert "State-owned values: `CLI > state > default`" in documentation
