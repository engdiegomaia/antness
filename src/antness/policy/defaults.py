"""Trusted operation capabilities implemented by the current SDK release."""
from __future__ import annotations

from antness.core.models import Capability, RiskLevel
from antness.core.registry import CapabilityRegistry, OperationDefinition, RiskCondition
from antness.policy.risk import RiskEngine


def build_default_risk_engine() -> RiskEngine:
    """Build the immutable policy snapshot for implemented local SDK operations."""
    definitions = (
        OperationDefinition(
            capability=Capability(
                name="antness.project.initialize",
                version="1.0",
                operations=("project.initialize",),
                risk=RiskLevel.R0,
                description="Preview or initialize local Antness project configuration.",
            ),
            allowed_parameters=frozenset({"apply"}),
            parameter_types={"apply": bool},
            risk_conditions=(RiskCondition("apply", True, RiskLevel.R1),),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.environment.setup",
                version="1.0",
                operations=("environment.setup",),
                risk=RiskLevel.R0,
                description="Report the local environment; optionally create project.json.",
            ),
            allowed_parameters=frozenset({"apply"}),
            parameter_types={"apply": bool},
            risk_conditions=(RiskCondition("apply", True, RiskLevel.R1),),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.project.adopt",
                version="1.0",
                operations=("project.adopt",),
                risk=RiskLevel.R0,
                description="Preview, apply, or remove Antness-managed guidance in a project.",
            ),
            allowed_parameters=frozenset({"action"}),
            parameter_types={"action": str},
            risk_conditions=(
                RiskCondition("action", "apply", RiskLevel.R1),
                RiskCondition("action", "uninstall", RiskLevel.R1),
            ),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.project.inspect",
                version="1.0",
                operations=("project.inspect",),
                risk=RiskLevel.R0,
                description="Inspect project files and configuration without writing.",
            ),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.project.validate",
                version="1.0",
                operations=("project.validate",),
                risk=RiskLevel.R0,
                description="Validate project configuration without executing project commands.",
            ),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.doctor",
                version="1.0",
                operations=("doctor",),
                risk=RiskLevel.R0,
                description="Inspect local project markers and tool availability.",
            ),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.context.search",
                version="1.0",
                operations=("context.search",),
                risk=RiskLevel.R0,
                description=(
                    "Search pre-indexed project context using a bounded query and exact target filter."
                ),
            ),
            required_parameters=frozenset({"query", "target_id"}),
            allowed_parameters=frozenset({"query", "target_id", "limit"}),
            parameter_types={"query": str, "target_id": str, "limit": int},
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.context.document_inspect",
                version="1.0",
                operations=("context.document_inspect",),
                risk=RiskLevel.R0,
                description="Return catalog metadata of one target-associated document.",
            ),
            required_parameters=frozenset({"document_id", "target_id"}),
            allowed_parameters=frozenset({"document_id", "target_id"}),
            parameter_types={"document_id": str, "target_id": str},
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.context.target_summary",
                version="1.0",
                operations=("context.target_summary",),
                risk=RiskLevel.R0,
                description="Summarize documents declared for one target.",
            ),
            required_parameters=frozenset({"target_id"}),
            allowed_parameters=frozenset({"target_id"}),
            parameter_types={"target_id": str},
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.context.index",
                version="1.0",
                operations=("context.index",),
                risk=RiskLevel.R0,
                description="Index declared local documents into the project search database.",
            ),
            allowed_parameters=frozenset({"dry_run"}),
            parameter_types={"dry_run": bool},
            risk_conditions=(RiskCondition("dry_run", False, RiskLevel.R1),),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.linux.diagnose",
                version="1.0",
                operations=("linux.diagnose",),
                risk=RiskLevel.R2,
                description="Run registered read-only SSH diagnostics on a configured target.",
            ),
            allowed_parameters=frozenset({"dry_run"}),
            parameter_types={"dry_run": bool},
            risk_conditions=(RiskCondition("dry_run", True, RiskLevel.R0),),
        ),
        _host_operation("build", "Build a configured MCU or embedded Linux project."),
        _host_operation("test", "Run configured host or simulator project tests."),
        OperationDefinition(
            capability=Capability(
                name="antness.linux.ssh.diagnostics",
                version="1.0",
                operations=("diagnostics",),
                risk=RiskLevel.R2,
                platforms=("linux",),
                description="Collect one registered read-only diagnostic from an authorized Linux target over SSH.",
            ),
            required_parameters=frozenset({"diagnostic"}),
            allowed_parameters=frozenset(
                {
                    "diagnostic",
                    "hostname",
                    "port",
                    "username",
                    "known_hosts_sha256",
                    "identity_sha256",
                    "connect_timeout_seconds",
                    "max_output_bytes",
                }
            ),
            parameter_types={
                "diagnostic": str,
                "hostname": str,
                "port": int,
                "username": str,
                "known_hosts_sha256": str,
                "identity_sha256": str,
                "connect_timeout_seconds": int,
                "max_output_bytes": int,
            },
            parameter_values={
                "diagnostic": frozenset(
                    {
                        "kernel",
                        "os_release",
                        "uptime",
                        "memory",
                        "storage",
                        "peripherals_usb",
                        "peripherals_iio",
                        "peripherals_i2c",
                        "peripherals_spi",
                        "network_interfaces",
                        "media_video",
                        "media_sound",
                    }
                )
            },
            target_required=True,
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.workflow.plan",
                version="1.0",
                operations=("workflow.list",),
                risk=RiskLevel.R0,
                description="List or plan configured workflow steps without executing them.",
            ),
        ),
        OperationDefinition(
            capability=Capability(
                name="antness.workflow.plan",
                version="1.0",
                operations=("workflow.plan",),
                risk=RiskLevel.R0,
                description="Plan configured workflow steps without executing them.",
            ),
            required_parameters=frozenset({"name"}),
            allowed_parameters=frozenset({"name"}),
            parameter_types={"name": str},
        ),
    )
    return RiskEngine(CapabilityRegistry(definitions))


def _host_operation(operation: str, description: str) -> OperationDefinition:
    return OperationDefinition(
        capability=Capability(
            name=f"antness.host.{operation}",
            version="1.0",
            operations=(operation,),
            risk=RiskLevel.R1,
            platforms=("host",),
            description=description,
        ),
        required_parameters=frozenset({"track", "command"}),
        allowed_parameters=frozenset({"track", "command", "working_directory", "timeout"}),
        parameter_types={
            "track": str,
            "command": str,
            "working_directory": str,
            "timeout": int,
        },
        # "system" covers the components of a mixed-system declaration (DEX-39): the same
        # configured host command, at the same risk, attributed to its component in evidence.
        parameter_values={"track": frozenset({"mcu", "linux", "system"})},
    )


DEFAULT_RISK_ENGINE = build_default_risk_engine()
