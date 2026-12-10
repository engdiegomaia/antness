"""Host tests for the optional MCP stdio CLI entry point."""
from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from antness.cli import app
from antness.cli.exit_codes import ExitCode


def _invoke(*args: str) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with (
        patch.object(sys, "argv", ["antness", *args]),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        code = app.main()
    return code, stdout.getvalue(), stderr.getvalue()


def test_mcp_dispatch_starts_without_project_inspection_or_banner(tmp_path: Path) -> None:
    with (
        patch("antness.mcp.server.serve") as serve,
        patch("antness.cli.app.inspect_project", side_effect=AssertionError("project inspected in CLI")),
    ):
        code, stdout, stderr = _invoke("--project", str(tmp_path), "mcp", "serve")

    assert code == ExitCode.SUCCESS
    assert stdout == ""
    assert stderr == ""
    serve.assert_called_once_with(tmp_path.resolve())


def test_mcp_rejects_missing_project_before_starting_server(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with patch("antness.mcp.server.serve") as serve:
        code, stdout, stderr = _invoke("--project", str(missing), "mcp", "serve")

    assert code == ExitCode.INVALID_REQUEST
    assert stdout == ""
    assert "existing directory" in stderr
    serve.assert_not_called()


def test_mcp_missing_optional_sdk_reports_only_to_stderr(tmp_path: Path) -> None:
    real_import = __import__

    def import_without_mcp(name: str, *args: object, **kwargs: object) -> object:
        if name == "antness.mcp.server":
            raise ModuleNotFoundError("No module named 'mcp'", name="mcp")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=import_without_mcp):
        code, stdout, stderr = _invoke("--project", str(tmp_path), "--format", "json", "mcp", "serve")

    assert code == ExitCode.UNAVAILABLE
    assert stdout == ""
    assert "install antness-sdk[mcp]" in stderr


def test_mcp_does_not_hide_internal_adapter_import_errors(tmp_path: Path) -> None:
    real_import = __import__

    def import_with_internal_error(name: str, *args: object, **kwargs: object) -> object:
        if name == "antness.mcp.server":
            raise ModuleNotFoundError("No module named 'mcp.server'", name="mcp.server")
        return real_import(name, *args, **kwargs)

    with (
        patch("builtins.__import__", side_effect=import_with_internal_error),
        pytest.raises(ModuleNotFoundError, match="mcp.server"),
    ):
        _invoke("--project", str(tmp_path), "mcp", "serve")

