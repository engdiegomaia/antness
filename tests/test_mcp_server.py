"""Host contract tests for the optional read-only MCP stdio server."""
from __future__ import annotations

import json
from pathlib import Path

import anyio
import pytest

pytest.importorskip("mcp.server")

from mcp import Client

from antness.mcp_server import create_server


def test_mcp_server_registers_only_read_only_project_tools(tmp_path: Path) -> None:
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness" / "project.json").write_text(
        json.dumps({"schema_version": 1, "project": {"name": "demo"}, "tracks": {"linux": {}}}),
        encoding="utf-8",
    )

    server = create_server(tmp_path)
    tools = anyio.run(server.list_tools)

    assert {tool.name for tool in tools} == {
        "project_inspect",
        "project_validate",
        "project_diagnose",
    }


def test_mcp_contract_negotiates_and_advertises_strict_tool_schemas(tmp_path: Path) -> None:
    config_dir = tmp_path / ".antness"
    config_dir.mkdir()
    (config_dir / "project.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "project": {"name": "demo"},
                "tracks": {"linux": {}},
            }
        ),
        encoding="utf-8",
    )

    async def inspect_contract() -> None:
        async with Client(create_server(tmp_path)) as client:
            assert client.protocol_version == "2026-07-28"
            listed = await client.list_tools()
            schemas = {tool.name: tool for tool in listed.tools}

            assert set(schemas) == {
                "project_inspect",
                "project_validate",
                "project_diagnose",
            }
            assert all(tool.input_schema["properties"] == {} for tool in schemas.values())
            assert all(tool.output_schema["additionalProperties"] is False for tool in schemas.values())
            assert set(schemas["project_validate"].output_schema["properties"]) == {
                "valid",
                "errors",
            }
            assert set(schemas["project_inspect"].output_schema["properties"]) == {
                "project",
                "tracks",
                "frameworks",
                "configuration",
                "configuration_error",
                "configuration_errors",
            }
            assert set(schemas["project_diagnose"].output_schema["properties"]) == {
                "project",
                "tracks",
                "frameworks",
                "configuration",
                "configuration_error",
                "configuration_errors",
                "tools",
                "status",
            }

    anyio.run(inspect_contract)
