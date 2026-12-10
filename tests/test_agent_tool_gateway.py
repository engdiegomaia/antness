"""Host tests for the policy and evidence boundary used by local agent tools."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from antness.application.agent_tools import invoke_agent_tool
from antness.core.models import Capability, RiskLevel
from antness.core.registry import CapabilityRegistry, OperationDefinition
from antness.evidence.store import EvidenceStore
from antness.policy.risk import RiskEngine


def test_gateway_classifies_and_persists_before_returning(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    callback_calls: list[bool] = []

    def callback() -> dict[str, object]:
        callback_calls.append(True)
        return {"configuration_status": "valid"}

    result = invoke_agent_tool(project_root, "project.inspect", {}, callback)

    assert result == {"configuration_status": "valid"}
    assert callback_calls == [True]
    store = EvidenceStore(project_root / ".antness" / "evidence.sqlite3")
    with sqlite3.connect(store.path) as connection:
        record = connection.execute(
            "SELECT status, request_json, result_json FROM operations"
        ).fetchone()
    assert record is not None
    assert record[0] == "success"
    assert json.loads(record[1])["operation"] == "project.inspect"
    assert json.loads(record[2])["details"] == {"tool_result": result}


def test_gateway_rejects_non_mcp_operation_before_callback(tmp_path: Path) -> None:
    callback_calls: list[bool] = []

    with pytest.raises(ValueError, match="not an approved MCP capability"):
        invoke_agent_tool(
            tmp_path,
            "project.initialize",
            {"apply": True},
            lambda: callback_calls.append(True) or {"status": "ok"},
        )

    assert callback_calls == []
    assert not (tmp_path / ".antness" / "evidence.sqlite3").exists()


def test_gateway_rejects_oversized_workflow_name_before_persisting(tmp_path: Path) -> None:
    callback_calls: list[bool] = []

    with pytest.raises(ValueError, match="between 1 and 128"):
        invoke_agent_tool(
            tmp_path,
            "workflow.plan",
            {"name": "x" * 129},
            lambda: callback_calls.append(True) or {"status": "ok"},
        )

    assert callback_calls == []
    assert not (tmp_path / ".antness" / "evidence.sqlite3").exists()


def test_gateway_rejects_elevated_risk_before_callback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = RiskEngine(
        CapabilityRegistry(
            [
                OperationDefinition(
                    capability=Capability(
                        name="antness.project.inspect",
                        version="1.0",
                        operations=("project.inspect",),
                        risk=RiskLevel.R1,
                        description="elevated test operation",
                    )
                )
            ]
        )
    )
    monkeypatch.setattr("antness.application.agent_tools.DEFAULT_RISK_ENGINE", engine)
    callback_calls: list[bool] = []

    with pytest.raises(PermissionError, match="targetless R0"):
        invoke_agent_tool(
            tmp_path,
            "project.inspect",
            {},
            lambda: callback_calls.append(True) or {"status": "ok"},
        )

    assert callback_calls == []
    assert not (tmp_path / ".antness" / "evidence.sqlite3").exists()


def test_gateway_rejects_symlinked_evidence_directory_before_callback(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    outside = tmp_path / "outside"
    project_root.mkdir()
    outside.mkdir()
    os.symlink(outside, project_root / ".antness")
    callback_calls: list[bool] = []

    with pytest.raises(OSError, match="evidence directory"):
        invoke_agent_tool(
            project_root,
            "project.inspect",
            {},
            lambda: callback_calls.append(True) or {"status": "ok"},
        )

    assert callback_calls == []
    assert list(outside.iterdir()) == []


def test_gateway_records_service_failure_without_exposing_exception(tmp_path: Path) -> None:
    def callback() -> dict[str, object]:
        raise RuntimeError("private token=secret-value")

    result = invoke_agent_tool(tmp_path, "project.inspect", {}, callback)

    assert result == {"status": "error", "error": "Antness tool execution failed"}
    store = EvidenceStore(tmp_path / ".antness" / "evidence.sqlite3")
    with sqlite3.connect(store.path) as connection:
        status, result_json = connection.execute(
            "SELECT status, result_json FROM operations"
        ).fetchone()
    assert status == "failed"
    assert "secret-value" not in result_json


def test_workflow_plan_capability_binds_the_name_parameter(tmp_path: Path) -> None:
    from antness.application.policy import classify_local_operation

    classification = classify_local_operation("workflow.plan", {"name": "ci"})

    assert classification.operation == "workflow.plan"
