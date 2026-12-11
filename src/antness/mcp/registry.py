"""The canonical registry of MCP tools exposed by the Antness SDK.

This is the single source of truth for which MCP tools exist, which registered
capability each one dispatches, and which parameters it accepts. The server builds
its tool surface from this registry, and the application execution boundary refuses
any operation that is not listed here. A caller-supplied operation name can therefore
never reach a capability that was not deliberately exposed.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class McpToolSpec:
    """One MCP tool, its backing capability, and its accepted parameter names."""

    name: str
    operation: str
    summary: str
    required_parameters: frozenset[str] = field(default_factory=frozenset)
    optional_parameters: frozenset[str] = field(default_factory=frozenset)
    optional_dependency: bool = False

    @property
    def accepted_parameters(self) -> frozenset[str]:
        return self.required_parameters | self.optional_parameters


MCP_TOOLS: tuple[McpToolSpec, ...] = (
    McpToolSpec(
        name="project_inspect",
        operation="project.inspect",
        summary="Inspect project markers and its validated Antness configuration.",
    ),
    McpToolSpec(
        name="project_validate",
        operation="project.validate",
        summary="Validate the Antness project configuration without writing changes.",
    ),
    McpToolSpec(
        name="project_diagnose",
        operation="doctor",
        summary="Report project markers, configuration status, and host tool availability.",
    ),
    McpToolSpec(
        name="workflow_list",
        operation="workflow.list",
        summary="List configured workflows in the selected project without running them.",
    ),
    McpToolSpec(
        name="workflow_plan",
        operation="workflow.plan",
        summary="Plan a configured workflow without executing any step.",
        required_parameters=frozenset({"name"}),
    ),
    McpToolSpec(
        name="context_search",
        operation="context.search",
        summary="Search only documents explicitly associated with one exact target ID.",
        required_parameters=frozenset({"query", "target_id"}),
        optional_parameters=frozenset({"limit"}),
        optional_dependency=True,
    ),
    McpToolSpec(
        name="context_document_inspect",
        operation="context.document_inspect",
        summary="Show catalog metadata (never content) of one document associated with a target.",
        required_parameters=frozenset({"document_id", "target_id"}),
        optional_dependency=True,
    ),
    McpToolSpec(
        name="context_target_summary",
        operation="context.target_summary",
        summary="List documents declared for one target, their revisions and unknown metadata.",
        required_parameters=frozenset({"target_id"}),
        optional_dependency=True,
    ),
)

TOOLS_BY_OPERATION: dict[str, McpToolSpec] = {tool.operation: tool for tool in MCP_TOOLS}
TOOLS_BY_NAME: dict[str, McpToolSpec] = {tool.name: tool for tool in MCP_TOOLS}

REGISTERED_OPERATIONS: frozenset[str] = frozenset(TOOLS_BY_OPERATION)


def tool_for_operation(operation: str) -> McpToolSpec | None:
    """Return the registered tool backing an operation, or None when unregistered."""
    return TOOLS_BY_OPERATION.get(operation)
