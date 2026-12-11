"""Contract tests for the optional Antness MCP adapter."""
from __future__ import annotations

import asyncio
import json
import sqlite3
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
        async with Client(server, read_timeout_seconds=10) as client:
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
        async with Client(server, read_timeout_seconds=10) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            schema = tools["project_inspect"].model_dump()
            result = await client.call_tool("project_inspect", {})
            assert not result.is_error
            assert result.structured_content is not None
            return schema, result.structured_content

    schema, result = asyncio.run(inspect())
    assert schema["input_schema"]["properties"] == {}
    assert result["project"] == project_root.name
    assert result["configuration_status"] == "valid"
    assert result["configured_tracks"] == ["mcu"]
    assert result["workflows"] == ["ci"]


def test_workflow_plan_returns_steps_without_executing_them(tmp_path: Path) -> None:
    _write_project(tmp_path)
    server = create_server(tmp_path)

    async def plan() -> dict[str, object]:
        async with Client(server, read_timeout_seconds=10) as client:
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


def test_every_mcp_handler_persists_its_fixed_r0_operation(tmp_path: Path) -> None:
    _write_project(tmp_path)
    server = create_server(tmp_path)

    async def call_all() -> None:
        async with Client(server, read_timeout_seconds=10) as client:
            calls = (
                ("project_inspect", {}),
                ("project_validate", {}),
                ("project_diagnose", {}),
                ("workflow_list", {}),
                ("workflow_plan", {"name": "ci"}),
            )
            for tool, arguments in calls:
                result = await client.call_tool(tool, arguments)
                assert not result.is_error

    asyncio.run(call_all())
    with sqlite3.connect(tmp_path / ".antness" / "state" / "evidence.sqlite3") as connection:
        rows = connection.execute(
            "SELECT request_json, result_json, status FROM operations"
        ).fetchall()
    requests = [json.loads(request_json) for request_json, _, _ in rows]
    assert sorted(request["operation"] for request in requests) == [
        "doctor",
        "project.inspect",
        "project.validate",
        "workflow.list",
        "workflow.plan",
    ]
    assert all(request["requesting_principal"] == "agent:mcp" for request in requests)
    assert all(request["target"] is None and request["backend"] is None for request in requests)
    assert all(status == "success" for _, _, status in rows)


def test_unknown_workflow_plan_is_a_protocol_error_not_a_planned_result(tmp_path: Path) -> None:
    """A validation failure must not be reported, or recorded, as a successful plan."""
    _write_project(tmp_path)
    server = create_server(tmp_path)

    async def plan() -> bool:
        async with Client(server, read_timeout_seconds=10) as client:
            result = await client.call_tool("workflow_plan", {"name": "missing"})
            return bool(result.is_error)

    assert asyncio.run(plan()) is True
    with sqlite3.connect(tmp_path / ".antness" / "state" / "evidence.sqlite3") as connection:
        (result_json,) = connection.execute("SELECT result_json FROM operations").fetchone()
    result = json.loads(result_json)
    assert result["status"] == "failed"
    assert result["details"]["failure_category"] == "validation_error"


def test_inspection_and_diagnostics_do_not_disclose_build_credentials(tmp_path: Path) -> None:
    ant = tmp_path / ".antness"
    ant.mkdir()
    (ant / "project.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "project": {"name": tmp_path.name},
                "tracks": {
                    "mcu": {
                        "build": {
                            "command": "make TOKEN=command-secret",
                            "environment": {"API_TOKEN": "environment-secret"},
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    server = create_server(tmp_path)

    async def inspect_and_diagnose() -> list[str]:
        async with Client(server, read_timeout_seconds=10) as client:
            results = []
            for name in ("project_inspect", "project_diagnose"):
                result = await client.call_tool(name, {})
                assert result.structured_content is not None
                results.append(json.dumps(result.structured_content))
            return results

    outputs = asyncio.run(inspect_and_diagnose())
    assert all("command-secret" not in output for output in outputs)
    assert all("environment-secret" not in output for output in outputs)
    assert all("API_TOKEN" not in output for output in outputs)
    evidence_bytes = (ant / "state" / "evidence.sqlite3").read_bytes()
    assert b"command-secret" not in evidence_bytes
    assert b"environment-secret" not in evidence_bytes
    assert b"API_TOKEN" not in evidence_bytes


def test_diagnostics_preserve_malformed_project_configuration_error(tmp_path: Path) -> None:
    (tmp_path / "west.yml").touch()
    ant = tmp_path / ".antness"
    ant.mkdir()
    (ant / "project.json").write_text("{", encoding="utf-8")
    server = create_server(tmp_path)

    async def inspect_and_diagnose() -> tuple[dict[str, object], dict[str, object]]:
        async with Client(server, read_timeout_seconds=10) as client:
            inspected = await client.call_tool("project_inspect", {})
            diagnosed = await client.call_tool("project_diagnose", {})
            assert inspected.structured_content is not None
            assert diagnosed.structured_content is not None
            return inspected.structured_content, diagnosed.structured_content

    inspected, diagnosed = asyncio.run(inspect_and_diagnose())
    assert inspected["configuration_status"] == "invalid"
    assert len(inspected["configuration_errors"]) == 1
    assert "cannot parse configuration file project.json" in inspected["configuration_errors"][0]
    assert diagnosed["status"] == "incomplete"
    assert diagnosed["configuration_errors"] == inspected["configuration_errors"]
