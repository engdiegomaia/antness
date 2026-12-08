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


def test_mcp_contract_negotiates_and_advertises_safe_tools(tmp_path: Path) -> None:
    async def inspect_contract() -> None:
        async with Client(create_server(tmp_path)) as client:
            assert client.protocol_version
            listed = await client.list_tools()

        assert {tool.name for tool in listed.tools} == {
            "project_inspect",
            "project_validate",
            "project_diagnose",
        }
        assert all(tool.input_schema["properties"] == {} for tool in listed.tools)
        assert all(tool.output_schema for tool in listed.tools)

    anyio.run(inspect_contract)
