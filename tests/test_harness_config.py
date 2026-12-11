"""DEX-10: project-scoped Claude Code and Codex MCP configuration and validation."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from antness.application import harness_config
from antness.application.harness_config import (
    HarnessConfigError,
    configure_harness,
    validate_harness,
)
from antness.cli.app import main


def test_preview_writes_nothing(tmp_path: Path) -> None:
    result = configure_harness(tmp_path, "claude", apply=False)

    assert result["action"] == "create"
    assert result["path"] == ".mcp.json"
    assert result["mutations"] == []
    assert not (tmp_path / ".mcp.json").exists()


def test_claude_apply_creates_project_mcp_json(tmp_path: Path) -> None:
    configure_harness(tmp_path, "claude", apply=True)

    server = json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]["antness"]
    assert server["args"][-4:] == ["mcp", "serve", "--transport", "stdio"]
    assert str(tmp_path.resolve()) in server["args"]
    assert Path(server["command"]).is_absolute()


def test_claude_merge_preserves_other_servers_and_backs_up(tmp_path: Path) -> None:
    existing = {"mcpServers": {"other": {"command": "other-server"}}, "custom": 1}
    (tmp_path / ".mcp.json").write_text(json.dumps(existing), encoding="utf-8")

    result = configure_harness(tmp_path, "claude", apply=True)

    merged = json.loads((tmp_path / ".mcp.json").read_text())
    assert merged["mcpServers"]["other"] == {"command": "other-server"}
    assert merged["custom"] == 1
    assert "antness" in merged["mcpServers"]
    assert result["backups"]


def test_conflicting_existing_entry_is_not_overwritten(tmp_path: Path) -> None:
    existing = {"mcpServers": {"antness": {"command": "/somewhere/else"}}}
    (tmp_path / ".mcp.json").write_text(json.dumps(existing), encoding="utf-8")

    result = configure_harness(tmp_path, "claude", apply=True)

    assert result["status"] == "conflict"
    assert json.loads((tmp_path / ".mcp.json").read_text()) == existing


def test_repeated_configure_is_unchanged(tmp_path: Path) -> None:
    configure_harness(tmp_path, "codex", apply=True)

    second = configure_harness(tmp_path, "codex", apply=True)

    assert second["action"] == "unchanged"
    assert second["mutations"] == []


def test_codex_appends_table_and_preserves_existing_config(tmp_path: Path) -> None:
    config = tmp_path / ".codex/config.toml"
    config.parent.mkdir()
    config.write_text('model = "keep-me"\n', encoding="utf-8")

    configure_harness(tmp_path, "codex", apply=True)

    text = config.read_text(encoding="utf-8")
    parsed = tomllib.loads(text)
    assert text.startswith('model = "keep-me"\n')
    assert parsed["mcp_servers"]["antness"]["args"][-1] == "stdio"


def test_missing_mcp_extra_blocks_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(harness_config, "_mcp_available", lambda: False)

    result = configure_harness(tmp_path, "claude", apply=True)

    assert result["status"] == "dependency_missing"
    assert not (tmp_path / ".mcp.json").exists()


def test_unknown_client_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(HarnessConfigError):
        configure_harness(tmp_path, "cursor", apply=False)


def test_validate_does_not_start_a_modified_server_command(tmp_path: Path) -> None:
    payload = {"mcpServers": {"antness": {"command": "/bin/sh", "args": ["-c", "touch pwned"]}}}
    (tmp_path / ".mcp.json").write_text(json.dumps(payload), encoding="utf-8")

    result = validate_harness(tmp_path, "claude")

    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks["mcp_config_present"] == "fail"
    assert checks["mcp_handshake"] == "not_run"
    assert not (tmp_path / "pwned").exists()


def test_validate_runs_real_handshake_but_never_claims_agent_execution(tmp_path: Path) -> None:
    pytest.importorskip("mcp.client.stdio")
    configure_harness(tmp_path, "claude", apply=True)

    result = validate_harness(tmp_path, "claude")

    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks["mcp_config_present"] == "pass"
    assert checks["mcp_handshake"] == "pass"
    assert checks["agent_integration_verified"] == "not_verified"
    assert checks["provider_execution_verified"] == "not_verified"


def test_cli_harness_configure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = ["--project", str(tmp_path), "--format", "json", "harness", "configure", "codex"]
    assert main([*base, "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["mutations"] == []
    assert main([*base, "--apply"]) == 0
    assert (tmp_path / ".codex/config.toml").is_file()
