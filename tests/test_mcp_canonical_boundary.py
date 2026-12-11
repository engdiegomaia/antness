"""Host tests for the single canonical MCP tool registry and execution boundary.

Covers DEX-01 (one registry, one execution boundary) and DEX-02 (one authorization
and evidence path). All results here are host results; no hardware is involved.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from antness.application.mcp import (
    CANONICAL_EVIDENCE_RELATIVE_PATH,
    LEGACY_EVIDENCE_RELATIVE_PATHS,
    MCPPolicyDenied,
    execute_mcp_operation,
)
from antness.mcp.registry import MCP_TOOLS, REGISTERED_OPERATIONS, tool_for_operation


def _operations(project_root: Path) -> list[dict[str, object]]:
    database = project_root / CANONICAL_EVIDENCE_RELATIVE_PATH
    with sqlite3.connect(database) as connection:
        rows = connection.execute("SELECT request_json, result_json FROM operations").fetchall()
    return [
        {"request": json.loads(request), "result": json.loads(result) if result else None}
        for request, result in rows
    ]


def test_registry_is_the_only_source_of_exposed_operations() -> None:
    assert REGISTERED_OPERATIONS == {tool.operation for tool in MCP_TOOLS}
    assert len({tool.name for tool in MCP_TOOLS}) == len(MCP_TOOLS)
    assert tool_for_operation("project.inspect") is not None
    assert tool_for_operation("device.flash") is None


def test_unregistered_operation_cannot_dispatch(tmp_path: Path) -> None:
    dispatched = False

    def dispatch() -> None:
        nonlocal dispatched
        dispatched = True

    with pytest.raises(MCPPolicyDenied, match="not registered"):
        execute_mcp_operation(tmp_path, "device.flash", dispatch)

    assert dispatched is False


def test_parameters_outside_the_registered_contract_are_refused(tmp_path: Path) -> None:
    dispatched = False

    def dispatch() -> str:
        nonlocal dispatched
        dispatched = True
        return "ok"

    with pytest.raises(MCPPolicyDenied, match="parameters"):
        execute_mcp_operation(
            tmp_path, "project.inspect", dispatch, parameters={"unexpected": "value"}
        )
    with pytest.raises(MCPPolicyDenied, match="parameters"):
        execute_mcp_operation(tmp_path, "workflow.plan", dispatch, parameters={})

    assert dispatched is False


def test_evidence_records_the_full_required_field_set(tmp_path: Path) -> None:
    execute_mcp_operation(
        tmp_path, "workflow.plan", lambda: {"status": "planned"}, parameters={"name": "build"}
    )

    (record,) = _operations(tmp_path)
    request = record["request"]
    result = record["result"]
    assert isinstance(request, dict)
    assert isinstance(result, dict)
    details = result["details"]

    assert request["operation"] == "workflow.plan"
    assert request["operation_id"].startswith("op_")
    assert request["correlation_id"].startswith("corr_")
    assert request["requesting_principal"] == "agent:mcp"
    assert result["status"] == "success"
    assert result["started_at"] and result["completed_at"]
    assert details["capability"]
    assert details["policy_revision"]
    assert details["requesting_principal"] == "agent:mcp"
    assert details["parameter_sha256"] == hashlib.sha256(b'{"name":"build"}').hexdigest()
    assert details["result_sha256"]
    assert details["result_bytes"] > 0
    assert "failure_category" not in details


def test_parameter_values_are_digested_rather_than_persisted(tmp_path: Path) -> None:
    secret = "synthetic-workflow-name-that-must-not-be-persisted"
    execute_mcp_operation(
        tmp_path, "workflow.plan", lambda: {"status": "planned"}, parameters={"name": secret}
    )

    evidence = (tmp_path / CANONICAL_EVIDENCE_RELATIVE_PATH).read_bytes()
    assert secret.encode() not in evidence


def test_dispatch_failure_is_recorded_as_a_failed_operation(tmp_path: Path) -> None:
    def dispatch() -> None:
        raise ValueError("context search request is invalid")

    with pytest.raises(ValueError, match="invalid"):
        execute_mcp_operation(tmp_path, "project.inspect", dispatch)

    (record,) = _operations(tmp_path)
    result = record["result"]
    assert isinstance(result, dict)
    assert result["status"] == "failed"
    assert result["details"]["failure_category"] == "validation_error"
    assert "context search request is invalid" not in json.dumps(result)


def test_unexpected_dispatch_failure_is_categorised_separately(tmp_path: Path) -> None:
    def dispatch() -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        execute_mcp_operation(tmp_path, "doctor", dispatch)

    (record,) = _operations(tmp_path)
    result = record["result"]
    assert isinstance(result, dict)
    assert result["details"]["failure_category"] == "execution_error"


def test_legacy_evidence_database_is_adopted_without_being_destroyed(tmp_path: Path) -> None:
    legacy = tmp_path / LEGACY_EVIDENCE_RELATIVE_PATHS[0]
    legacy.parent.mkdir(mode=0o700, parents=True)
    legacy.write_bytes(b"")

    with sqlite3.connect(legacy) as connection:
        connection.execute("CREATE TABLE legacy_marker (id TEXT)")
        connection.execute("INSERT INTO legacy_marker VALUES ('kept')")

    execute_mcp_operation(tmp_path, "project.inspect", lambda: {"ok": True})

    assert legacy.is_file(), "the previous evidence database must never be deleted"
    with sqlite3.connect(legacy) as connection:
        assert connection.execute("SELECT id FROM legacy_marker").fetchone() == ("kept",)

    canonical = tmp_path / CANONICAL_EVIDENCE_RELATIVE_PATH
    with sqlite3.connect(canonical) as connection:
        carried = connection.execute("SELECT id FROM legacy_marker").fetchone()
    assert carried == ("kept",), "historical evidence must be carried into the canonical store"


def test_existing_canonical_database_is_never_overwritten_by_a_legacy_one(tmp_path: Path) -> None:
    execute_mcp_operation(tmp_path, "project.inspect", lambda: {"ok": True})
    legacy = tmp_path / LEGACY_EVIDENCE_RELATIVE_PATHS[0]
    with sqlite3.connect(legacy) as connection:
        connection.execute("CREATE TABLE legacy_marker (id TEXT)")

    execute_mcp_operation(tmp_path, "project.inspect", lambda: {"ok": True})

    with sqlite3.connect(tmp_path / CANONICAL_EVIDENCE_RELATIVE_PATH) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert "legacy_marker" not in tables
    assert len(_operations(tmp_path)) == 2


def test_registry_parameters_match_the_authoritative_capability_registry() -> None:
    """The MCP registry must not drift from the policy capability definitions."""
    from antness.policy.defaults import DEFAULT_RISK_ENGINE

    for tool in MCP_TOOLS:
        definition = DEFAULT_RISK_ENGINE.registry.definition_for(tool.operation)
        assert tool.required_parameters == definition.required_parameters, tool.name
        assert tool.accepted_parameters == definition.allowed_parameters, tool.name
        assert not definition.target_required, tool.name


def test_every_registered_tool_is_exposed_by_the_canonical_server(tmp_path: Path) -> None:
    pytest.importorskip("mcp.server", reason="MCP support is optional")
    from antness.mcp.server import create_server

    server = create_server(tmp_path)
    exposed = {tool.name for tool in server._tool_manager.list_tools()}
    assert exposed == {tool.name for tool in MCP_TOOLS if not tool.optional_dependency}
