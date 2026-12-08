"""Local MCP stdio adapter for the SDK's implemented read-only project tools."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from antness import __version__
from antness.application.mcp import execute_mcp_operation
from antness.application.projects import diagnose_project, inspect_project, validate_config


class ProjectInspectionResult(BaseModel):
    """Stable top-level result for project inspection MCP tools."""

    model_config = ConfigDict(extra="forbid")

    project: str
    tracks: list[str]
    frameworks: list[str]
    configuration: dict[str, Any] | None = None
    configuration_error: str | None = None
    configuration_errors: list[str]


class ProjectValidationResult(BaseModel):
    """Structured project configuration validation outcome."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    errors: list[str]


class ProjectDiagnosticsResult(ProjectInspectionResult):
    """Inspection facts plus host tool availability and diagnostic status."""

    tools: dict[str, str | None]
    status: Literal["ok", "incomplete"]


def _inspection_result(inspection: dict[str, Any]) -> ProjectInspectionResult:
    return ProjectInspectionResult(
        project=inspection["project"],
        tracks=inspection["tracks"],
        frameworks=inspection["frameworks"],
        configuration=inspection.get("configuration"),
        configuration_error=inspection.get("configuration_error"),
        configuration_errors=inspection["configuration_errors"],
    )


def create_server(project_root: Path) -> Any:
    """Create an MCP server scoped to one existing project directory."""
    root = project_root.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("MCP project root must be a directory")
    try:
        from mcp.server import MCPServer
    except ImportError as error:
        raise RuntimeError("MCP support is optional; install antness-sdk[mcp]") from error

    server = MCPServer(
        name="Antness SDK",
        version=__version__,
        instructions=(
            "Project source and configuration inspection tools. These tools do not run project "
            "commands, access targets, or perform hardware operations. Each call records bounded "
            "metadata and a digest (not the result contents) in .antness/state/evidence.sqlite3."
        ),
    )

    @server.tool()
    def project_inspect() -> ProjectInspectionResult:
        """Inspect project markers and its validated Antness configuration."""
        return execute_mcp_operation(
            root,
            "project.inspect",
            lambda: _inspection_result(inspect_project(root)),
        )

    @server.tool()
    def project_validate() -> ProjectValidationResult:
        """Validate the Antness project configuration without writing changes."""
        def validate() -> ProjectValidationResult:
            inspection = inspect_project(root)
            config = inspection.get("configuration")
            errors = (
                [str(inspection["configuration_error"])]
                if "configuration_error" in inspection
                else validate_config(config) if config is not None else inspection["configuration_errors"]
            )
            return ProjectValidationResult(valid=not errors, errors=errors)

        return execute_mcp_operation(root, "project.validate", validate)

    @server.tool()
    def project_diagnose() -> ProjectDiagnosticsResult:
        """Report project markers, configuration status, and host tool availability."""
        return execute_mcp_operation(
            root,
            "doctor",
            lambda: ProjectDiagnosticsResult(**diagnose_project(root)),
        )

    return server


def run_server(project_root: Path) -> None:
    """Run the optional server using MCP stdio only."""
    create_server(project_root).run(transport="stdio")
