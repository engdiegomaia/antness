"""Integration tests that drive the real `antness mcp serve` process over STDIO.

These exercise the actual CLI entry point as a child process and speak the real MCP
protocol to it, rather than calling Python functions in-process. Validated on host only;
no target or hardware is involved.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp.client.stdio", reason="MCP support is optional; install antness-sdk[mcp]")

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from antness.mcp.registry import MCP_TOOLS

CLIENT_TIMEOUT_SECONDS = 30


def _project(root: Path) -> Path:
    config = root / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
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
    return root


def _server_parameters(project_root: Path) -> StdioServerParameters:
    repository_source = str(Path(__file__).resolve().parents[1] / "src")
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        [repository_source, *([environment["PYTHONPATH"]] if environment.get("PYTHONPATH") else [])]
    )
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "antness",
            "--project",
            str(project_root),
            "mcp",
            "serve",
            "--transport",
            "stdio",
        ],
        env=environment,
    )


async def _negotiate(project_root: Path) -> dict[str, object]:
    async with (
        stdio_client(_server_parameters(project_root)) as (read, write),
        ClientSession(read, write) as session,
    ):
        with anyio.fail_after(CLIENT_TIMEOUT_SECONDS):
            initialized = await session.initialize()
            listed = await session.list_tools()
            planned = await session.call_tool("workflow_plan", {"name": "ci"})
            rejected = await session.call_tool("workflow_plan", {"name": "missing"})
        return {
            "server_name": initialized.server_info.name,
            "protocol_version": initialized.protocol_version,
            "tools": sorted(tool.name for tool in listed.tools),
            "planned": planned.structured_content,
            "rejected_is_error": bool(rejected.is_error),
        }


def test_real_cli_process_negotiates_and_enumerates_canonical_tools(tmp_path: Path) -> None:
    outcome = anyio.run(_negotiate, _project(tmp_path))

    assert outcome["server_name"] == "Antness SDK"
    assert outcome["protocol_version"]
    # STDOUT carried only protocol messages: a banner would have broken the handshake.
    expected = sorted(tool.name for tool in MCP_TOOLS if not tool.optional_dependency)
    assert outcome["tools"] == expected


def test_real_cli_process_plans_without_executing_and_rejects_unknown_workflows(
    tmp_path: Path,
) -> None:
    outcome = anyio.run(_negotiate, _project(tmp_path))

    assert outcome["planned"] == {
        "workflow": "ci",
        "status": "planned",
        "steps": [{"track": "mcu", "operation": "build", "target": None}],
        "validated_on": "host",
    }
    assert outcome["rejected_is_error"] is True
    assert (tmp_path / ".antness" / "state" / "evidence.sqlite3").is_file()
