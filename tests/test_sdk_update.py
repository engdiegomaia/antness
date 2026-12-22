from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from antness.application.sdk_update import SDKUpdateError, fetch_sdk_updates
from antness.cli.app import main
from antness.cli.exit_codes import ExitCode


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(("git", *args), cwd=cwd, check=True, capture_output=True, text=True)


def test_fetch_sdk_updates_fetches_tags_from_configured_remote(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    source = tmp_path / "source"
    checkout = tmp_path / "checkout"
    remote.mkdir()
    source.mkdir()
    _git("init", "--bare", str(remote), cwd=remote.parent)
    _git("init", cwd=source)
    _git("config", "user.email", "test@example.invalid", cwd=source)
    _git("config", "user.name", "Test", cwd=source)
    (source / "README").write_text("sdk", encoding="utf-8")
    _git("add", "README", cwd=source)
    _git("commit", "-m", "initial", cwd=source)
    _git("tag", "v0.1", cwd=source)
    _git("remote", "add", "origin", str(remote), cwd=source)
    _git("push", "origin", "HEAD", "--tags", cwd=source)
    _git("clone", str(remote), str(checkout), cwd=tmp_path)
    _git("tag", "-d", "v0.1", cwd=checkout)

    result = fetch_sdk_updates(checkout=checkout)

    assert result == {
        "status": "ok",
        "checkout": str(checkout.resolve()),
        "remote": "origin",
        "fetched": True,
    }
    assert "v0.1" in subprocess.run(
        ("git", "tag"), cwd=checkout, check=True, capture_output=True, text=True
    ).stdout.splitlines()


def test_fetch_sdk_updates_rejects_an_unconfigured_remote(tmp_path: Path) -> None:
    _git("init", cwd=tmp_path)

    with pytest.raises(SDKUpdateError, match="not configured"):
        fetch_sdk_updates(checkout=tmp_path, remote="missing")


def test_fetch_sdk_updates_rejects_a_missing_checkout(tmp_path: Path) -> None:
    with pytest.raises(SDKUpdateError, match="checkout not found"):
        fetch_sdk_updates(checkout=tmp_path / "missing")


def test_update_cli_emits_json_without_project_inspection(monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = io.StringIO()
    result = {"status": "ok", "checkout": "/sdk", "remote": "origin", "fetched": True}
    with (
        patch("antness.application.sdk_update.fetch_sdk_updates", return_value=result) as fetch,
        patch("antness.cli.app.inspect_project", side_effect=AssertionError("unexpected inspection")),
        patch.object(sys, "stdout", stdout),
    ):
        code = main(["--format", "json", "update", "--checkout", "/sdk"])

    assert code == ExitCode.SUCCESS
    assert json.loads(stdout.getvalue()) == result
    fetch.assert_called_once()


def test_update_cli_formats_fetch_errors_as_operation_failures() -> None:
    stdout = io.StringIO()
    with (
        patch(
            "antness.application.sdk_update.fetch_sdk_updates",
            side_effect=SDKUpdateError("remote unavailable"),
        ),
        patch.object(sys, "stdout", stdout),
    ):
        code = main(["--format", "json", "update", "--checkout", "/sdk"])

    assert code == ExitCode.OPERATION_FAILED
    payload = json.loads(stdout.getvalue())
    assert payload["status"] == "error"
    assert "remote unavailable" in payload["error"]["message"]

