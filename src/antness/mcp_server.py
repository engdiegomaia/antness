"""Local MCP stdio adapter for the SDK's implemented read-only project tools."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from antness import __version__
from antness.application.projects import diagnose_project, inspect_project, validate_config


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
            "Read-only project inspection tools. These tools do not run project commands, "
            "access targets, change files, or perform hardware operations."
        ),
    )

    @server.tool()
    def project_inspect() -> dict[str, Any]:
        """Inspect project markers and its validated Antness configuration."""
        return inspect_project(root)

    @server.tool()
    def project_validate() -> dict[str, Any]:
        """Validate the Antness project configuration without writing changes."""
        inspection = inspect_project(root)
        config = inspection.get("configuration")
        errors = (
            [str(inspection["configuration_error"])]
            if "configuration_error" in inspection
            else validate_config(config) if config is not None else inspection["configuration_errors"]
        )
        return {"valid": not errors, "errors": errors}

    @server.tool()
    def project_diagnose() -> dict[str, Any]:
        """Report project markers, configuration status, and host tool availability."""
        return diagnose_project(root)

    return server


def run_server(project_root: Path) -> None:
    """Run the optional server using MCP stdio only."""
    create_server(project_root).run(transport="stdio")
