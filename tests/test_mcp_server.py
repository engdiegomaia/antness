"""Host contract tests for the optional policy-enforced MCP stdio server."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import anyio
import pytest
from pydantic import BaseModel

pytest.importorskip("mcp.server")

from mcp import Client

from antness.application.mcp import MCPPolicyDenied, execute_mcp_operation
from antness.mcp_server import create_server


def test_mcp_server_registers_only_fixed_project_tools(tmp_path: Path) -> None:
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


def test_mcp_tool_calls_persist_only_bounded_evidence_metadata(tmp_path: Path) -> None:
    config_dir = tmp_path / ".antness"
    config_dir.mkdir()
    (config_dir / "project.json").write_text(
        json.dumps({"schema_version": 1, "project": {"name": "demo"}, "tracks": {"linux": {}}}),
        encoding="utf-8",
    )

    server = create_server(tmp_path)
    for name in ("project_inspect", "project_validate", "project_diagnose"):
        tool = server._tool_manager.get_tool(name)
        assert tool is not None
        tool.fn()

    database = config_dir / "state" / "evidence.sqlite3"
    assert database.is_file()
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT request_json, result_json FROM operations ORDER BY operation_id"
        ).fetchall()
        event_types = connection.execute(
            "SELECT operation_id, event_type FROM operation_events ORDER BY operation_id, sequence"
        ).fetchall()
        (reservation_count,) = connection.execute("SELECT count(*) FROM device_reservations").fetchone()

    assert len(rows) == 3
    assert all(json.loads(result_json)["status"] == "success" for _, result_json in rows)
    assert all(json.loads(request_json)["requesting_principal"] == "agent:mcp" for request_json, _ in rows)
    expected = ["operation_created", "operation_started", "operation_completed"]
    for request_json, _ in rows:
        operation_id = json.loads(request_json)["operation_id"]
        assert [event for event_id, event in event_types if event_id == operation_id] == expected
    assert reservation_count == 0


def test_mcp_evidence_stores_result_digest_instead_of_contents(tmp_path: Path) -> None:
    class SensitiveResult(BaseModel):
        configuration: dict[str, str]

    secret_fixture = "synthetic-secret-that-must-not-be-persisted"
    value = execute_mcp_operation(
        tmp_path,
        "project.inspect",
        lambda: SensitiveResult(configuration={"credential": secret_fixture}),
    )

    assert value.configuration["credential"] == secret_fixture
    evidence = (tmp_path / ".antness" / "state" / "evidence.sqlite3").read_bytes()
    assert secret_fixture.encode() not in evidence

    with sqlite3.connect(tmp_path / ".antness" / "state" / "evidence.sqlite3") as connection:
        (result_json,) = connection.execute("SELECT result_json FROM operations").fetchone()
    result = json.loads(result_json)
    canonical = json.dumps(
        value.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    assert result["details"]["result_sha256"] == hashlib.sha256(canonical).hexdigest()
    assert result["details"]["result_bytes"] == len(canonical)
    assert "configuration" not in result["details"]


def test_mcp_risk_classification_failure_denies_before_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from antness.policy import risk

    dispatched = False

    class DenyingRiskEngine:
        @staticmethod
        def classify(_request: object) -> None:
            raise risk.TargetRequiredError("registered policy requires a target")

    monkeypatch.setattr("antness.application.mcp.DEFAULT_RISK_ENGINE", DenyingRiskEngine())

    def dispatch() -> None:
        nonlocal dispatched
        dispatched = True

    with pytest.raises(MCPPolicyDenied, match="registered risk policy"):
        execute_mcp_operation(tmp_path, "project.inspect", dispatch)

    assert dispatched is False
    assert not (tmp_path / ".antness" / "state").exists()


def test_mcp_evidence_rejects_state_symlink_before_dispatch(tmp_path: Path) -> None:
    config_dir = tmp_path / ".antness"
    config_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (config_dir / "state").symlink_to(outside, target_is_directory=True)
    dispatched = False

    def dispatch() -> None:
        nonlocal dispatched
        dispatched = True

    with pytest.raises(MCPPolicyDenied, match="state directory symlink"):
        execute_mcp_operation(tmp_path, "project.inspect", dispatch)

    assert dispatched is False
    assert list(outside.iterdir()) == []
