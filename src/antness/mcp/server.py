"""Read-only MCP server adapters for existing Antness project services."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server import MCPServer

from antness.application.projects import diagnose_project, inspect_project, validate_config


def create_server(project_root: Path) -> MCPServer:
    """Create a server whose tools are scoped to one selected project directory."""
    root = project_root.resolve()
    server = MCPServer(
        "Antness SDK",
        instructions=(
            "Provides read-only Antness project inspection and workflow planning. "
            "Planning never runs a workflow."
        ),
    )

    @server.tool()
    def project_inspect() -> dict[str, Any]:
        """Inspect known project markers and the selected Antness configuration."""
        return inspect_project(root)

    @server.tool()
    def project_validate() -> dict[str, Any]:
        """Validate the selected project's Antness configuration."""
        inspected = inspect_project(root)
        if "configuration_error" in inspected:
            return {
                "project": root.name,
                "valid": False,
                "errors": [str(inspected["configuration_error"])],
            }
        configuration = inspected.get("configuration")
        if not isinstance(configuration, dict):
            errors = list(inspected.get("configuration_errors", []))
        else:
            errors = validate_config(configuration)
        return {"project": root.name, "valid": not errors, "errors": errors}

    @server.tool()
    def project_diagnose() -> dict[str, Any]:
        """Diagnose project markers, local build tools, and configuration status."""
        return diagnose_project(root)

    @server.tool()
    def workflow_list() -> dict[str, Any]:
        """List configured workflows in the selected project without running them."""
        inspected = inspect_project(root)
        workflows = _workflows(inspected)
        if isinstance(workflows, str):
            return {"status": "error", "error": workflows}
        return {"workflows": sorted(workflows), "validated_on": "host"}

    @server.tool()
    def workflow_plan(name: str) -> dict[str, Any]:
        """Plan a configured workflow without executing any step."""
        inspected = inspect_project(root)
        workflows = _workflows(inspected)
        if isinstance(workflows, str):
            return {"workflow": name, "status": "error", "error": workflows}
        steps = workflows.get(name)
        if steps is None:
            return {
                "workflow": name,
                "status": "error",
                "error": f"Unknown workflow '{name}'.",
            }
        plan = [
            {"track": step["track"], "operation": step["operation"], "target": None}
            for step in steps
        ]
        return {
            "workflow": name,
            "status": "planned",
            "steps": plan,
            "validated_on": "host",
        }

    return server


def _workflows(inspected: dict[str, Any]) -> dict[str, list[dict[str, str]]] | str:
    """Return configured workflows or a user-safe inspection error."""
    if "configuration_error" in inspected:
        return f"Invalid Antness configuration: {inspected['configuration_error']}"
    errors = inspected.get("configuration_errors", [])
    if errors and errors != [".antness/project.json is missing"]:
        return "Invalid Antness configuration: " + "; ".join(str(error) for error in errors)
    configuration = inspected.get("configuration", {})
    workflows = configuration.get("workflows", {}) if isinstance(configuration, dict) else {}
    if not isinstance(workflows, dict):
        return "Invalid Antness configuration: workflows must be an object"
    return workflows


def serve(project_root: Path) -> None:
    """Serve the selected project adapter over the SDK-managed stdio transport."""
    create_server(project_root).run("stdio")
