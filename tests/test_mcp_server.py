"""Contract tests for the optional Antness MCP adapter."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from mcp import Client

from antness.mcp.server import create_server


def _write_project(root: Path) -> None:
    ant = root / ".antness"
    ant.mkdir()
    (ant / "project.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "project": {"name": root.name},
                "tracks": {"mcu": {"build": {"command": "cmake --build build"}}},
                "workflows": {"ci": [{"track": "mcu", "operation": "build"}]},
            }
        ),
        encoding="utf-8",
    )


def test_server_exposes_only_read_only_inspection_and_planning_tools(tmp_path: Path) -> None:
    server = create_server(tmp_path)

    async def list_tools() -> list[str]:
        async with Client(server) as client:
            response = await client.list_tools()
            return sorted(tool.name for tool in response.tools)

    assert asyncio.run(list_tools()) == [
        "project_diagnose",
        "project_inspect",
        "project_validate",
        "workflow_list",
        "workflow_plan",
    ]


def test_project_tools_are_bound_to_server_root(tmp_path: Path) -> None:
    project_root = tmp_path / "chosen-project"
    project_root.mkdir()
    _write_project(project_root)
    server = create_server(project_root)

    async def inspect() -> tuple[dict[str, object], dict[str, object]]:
        async with Client(server) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            schema = tools["project_inspect"].model_dump()
            result = await client.call_tool("project_inspect", {})
            assert not result.is_error
            assert result.structured_content is not None
            return schema, result.structured_content

    schema, result = asyncio.run(inspect())
    assert schema["input_schema"]["properties"] == {}
    assert result["project"] == project_root.name
    assert result["configuration"]["project"]["name"] == project_root.name


def test_workflow_plan_returns_steps_without_executing_them(tmp_path: Path) -> None:
    _write_project(tmp_path)
    server = create_server(tmp_path)

    async def plan() -> dict[str, object]:
        async with Client(server) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert "target" not in tools["workflow_plan"].input_schema["properties"]
            result = await client.call_tool("workflow_plan", {"name": "ci"})
            assert not result.is_error
            assert result.structured_content is not None
            return result.structured_content

    result = asyncio.run(plan())
    assert result == {
        "workflow": "ci",
        "status": "planned",
        "steps": [{"track": "mcu", "operation": "build", "target": None}],
        "validated_on": "host",
    }


def test_unknown_workflow_plan_returns_structured_error(tmp_path: Path) -> None:
    _write_project(tmp_path)
    server = create_server(tmp_path)

    async def plan() -> dict[str, object]:
        async with Client(server) as client:
            result = await client.call_tool("workflow_plan", {"name": "missing"})
            assert not result.is_error
            assert result.structured_content is not None
            return result.structured_content

    assert asyncio.run(plan()) == {
        "workflow": "missing",
        "status": "error",
        "error": "Unknown workflow 'missing'.",
    }
