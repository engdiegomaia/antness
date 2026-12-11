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
from antness.context import (
    DocumentIndex,
    DocumentParser,
    DocumentSourceMetadata,
    SQLiteDocumentSearch,
)
from antness.mcp.server import create_server


def configured_context_search(
    tmp_path: Path,
    target_id: str = "board-alpha",
    *,
    shared_with_target: str | None = None,
) -> SQLiteDocumentSearch:
    document_path = tmp_path / "docs" / "board.md"
    document_path.parent.mkdir(parents=True, exist_ok=True)
    document_path.write_text("SPI controller reset and clock reference", encoding="utf-8")
    index = DocumentIndex(tmp_path)
    document = index.index(
        "docs/board.md",
        metadata=DocumentSourceMetadata(
            revision="rev-1", provenance="workspace:docs", license_id="MIT"
        ),
    )
    parsed = DocumentParser(index).parse(document.document_id)
    search = SQLiteDocumentSearch(tmp_path / ".antness" / "state" / "context-search.sqlite3")
    target_ids = (target_id,) if shared_with_target is None else (target_id, shared_with_target)
    search.index_document(document, parsed, target_ids=target_ids)
    return search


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
        "workflow_list",
        "workflow_plan",
    }


def test_mcp_context_search_is_optional_exact_target_scoped_and_bounded(tmp_path: Path) -> None:
    search = configured_context_search(tmp_path)
    server = create_server(tmp_path, context_search=search)
    tool = server._tool_manager.get_tool("context_search")

    assert tool is not None
    result = tool.fn(query="SPI", target_id="board-alpha", limit=5)

    assert result.target_id == "board-alpha"
    assert len(result.results) == 1
    assert result.results[0].target_ids == ("board-alpha",)
    assert result.results[0].excerpt
    assert len(result.results[0].excerpt.encode("utf-8")) <= 2048

    other_server = create_server(tmp_path, context_search=search)
    other_tool = other_server._tool_manager.get_tool("context_search")
    assert other_tool is not None
    assert other_tool.fn(query="SPI", target_id="board-beta", limit=5).results == ()


def test_mcp_context_search_schema_and_digest_only_evidence(tmp_path: Path) -> None:
    search = configured_context_search(tmp_path)

    async def inspect_context_contract() -> None:
        async with Client(create_server(tmp_path, context_search=search)) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert set(tools) == {
                "project_inspect",
                "project_validate",
                "project_diagnose",
                "workflow_list",
                "workflow_plan",
                "context_search",
                "context_document_inspect",
                "context_target_summary",
            }
            context_tool = tools["context_search"]
            assert context_tool.input_schema["required"] == ["query", "target_id"]
            assert context_tool.input_schema["properties"]["limit"]["maximum"] == 20
            context_output = context_tool.output_schema
            assert context_output is not None
            assert context_output["additionalProperties"] is False
            assert context_output["properties"]["results"]["maxItems"] == 20

    anyio.run(inspect_context_contract)
    tool = create_server(tmp_path, context_search=search)._tool_manager.get_tool("context_search")
    assert tool is not None
    tool.fn(query="SPI", target_id="board-alpha", limit=5)

    evidence = (tmp_path / ".antness" / "state" / "evidence.sqlite3").read_bytes()
    assert b"SPI" not in evidence
    assert b"controller reset and clock reference" not in evidence
    with sqlite3.connect(tmp_path / ".antness" / "state" / "evidence.sqlite3") as connection:
        (request_json, result_json) = connection.execute(
            "SELECT request_json, result_json FROM operations ORDER BY operation_id DESC LIMIT 1"
        ).fetchone()
    assert json.loads(request_json)["operation"] == "context.search"
    details = json.loads(result_json)["details"]
    assert set(details) == {
        "requesting_principal",
        "capability",
        "policy_revision",
        "parameter_sha256",
        "result_sha256",
        "result_bytes",
    }
    # The query text is attributable through its digest but never persisted.
    assert "SPI" not in json.dumps(details)


def test_mcp_context_search_hides_other_target_associations(tmp_path: Path) -> None:
    search = configured_context_search(tmp_path, shared_with_target="board-beta")
    tool = create_server(tmp_path, context_search=search)._tool_manager.get_tool("context_search")
    assert tool is not None

    result = tool.fn(query="SPI", target_id="board-alpha", limit=5)

    assert len(result.results) == 1
    assert result.results[0].target_ids == ("board-alpha",)


def test_mcp_context_search_round_trips_through_protocol_client(tmp_path: Path) -> None:
    search = configured_context_search(tmp_path)

    async def call_context_tool() -> None:
        async with Client(
            create_server(tmp_path, context_search=search),
            read_timeout_seconds=2.0,
        ) as client:
            result = await client.call_tool(
                "context_search",
                {"query": "SPI", "target_id": "board-alpha", "limit": 5},
            )
            assert result.is_error is not True
            assert result.structured_content is not None
            assert result.structured_content["target_id"] == "board-alpha"
            assert len(result.structured_content["results"]) == 1

    anyio.run(call_context_tool)


def test_mcp_context_search_rejects_non_project_database_and_invalid_inputs(tmp_path: Path) -> None:
    outside_search = SQLiteDocumentSearch(tmp_path / "outside.sqlite3")
    with pytest.raises(ValueError, match="dedicated project context database"):
        create_server(tmp_path, context_search=outside_search)

    search = configured_context_search(tmp_path)
    tool = create_server(tmp_path, context_search=search)._tool_manager.get_tool("context_search")
    assert tool is not None
    with pytest.raises(ValueError):
        tool.fn(query="x" * 513, target_id="board-alpha", limit=5)
    with pytest.raises(ValueError):
        tool.fn(query="SPI", target_id="board-alpha", limit=21)


def test_mcp_context_search_never_returns_more_than_twenty_matches(tmp_path: Path) -> None:
    document_root = tmp_path / "catalog"
    document_root.mkdir()
    index = DocumentIndex(tmp_path)
    documents = []
    for number in range(25):
        relative_path = f"catalog/board-{number}.md"
        path = tmp_path / relative_path
        path.write_text(f"SPI controller reference {number}", encoding="utf-8")
        document = index.index(
            relative_path,
            metadata=DocumentSourceMetadata(
                revision=f"rev-{number}", provenance="workspace:docs", license_id="MIT"
            ),
        )
        documents.append((document, DocumentParser(index).parse(document.document_id)))
    search = SQLiteDocumentSearch(tmp_path / ".antness" / "state" / "context-search.sqlite3")
    for document, parsed in documents:
        search.index_document(document, parsed, target_ids=("board-alpha",))
    tool = create_server(tmp_path, context_search=search)._tool_manager.get_tool("context_search")
    assert tool is not None

    result = tool.fn(query="SPI", target_id="board-alpha", limit=20)

    assert len(result.results) == 20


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
                "workflow_list",
                "workflow_plan",
            }
            targetless = ("project_inspect", "project_validate", "project_diagnose", "workflow_list")
            assert all(schemas[name].input_schema["properties"] == {} for name in targetless)
            assert set(schemas["workflow_plan"].input_schema["properties"]) == {"name"}
            validate_output = schemas["project_validate"].output_schema
            assert validate_output is not None
            assert validate_output["additionalProperties"] is False
            assert set(validate_output["properties"]) == {
                "project",
                "valid",
                "errors",
            }
            inspect_output = schemas["project_inspect"].output_schema
            assert inspect_output is not None
            assert inspect_output["additionalProperties"] is False
            # No raw configuration value is ever advertised or returned.
            assert set(inspect_output["properties"]) == {
                "project",
                "tracks",
                "frameworks",
                "configuration_status",
                "configuration_errors",
                "configured_tracks",
                "workflows",
            }
            diagnose_output = schemas["project_diagnose"].output_schema
            assert diagnose_output is not None
            assert diagnose_output["additionalProperties"] is False
            assert set(diagnose_output["properties"]) == {
                "project",
                "tracks",
                "frameworks",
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
