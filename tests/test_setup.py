"""DEX-05: non-destructive environment setup planning."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from antness.application import setup as setup_app
from antness.application.setup import SetupError, plan_setup
from antness.cli.app import main


@pytest.fixture(autouse=True)
def _no_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("setup must not execute processes")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)


def test_preview_reports_environment_and_writes_nothing(tmp_path: Path) -> None:
    result = plan_setup(tmp_path, profiles=["yocto"], apply=False)

    assert result["host"]["python"]
    assert result["sdk"]["install_mode"] in {"source-checkout", "editable", "installed"}
    assert {"bitbake", "kas"} <= {tool["name"] for tool in result["tools"]}
    assert result["actions"] == [{"action": "create", "path": ".antness/project.json"}]
    assert result["mutations"] == []
    assert list(tmp_path.iterdir()) == []


def test_apply_creates_configuration_with_profile_tracks(tmp_path: Path) -> None:
    result = plan_setup(tmp_path, profiles=["zephyr"], apply=True)

    config = json.loads((tmp_path / ".antness/project.json").read_text())
    assert config["tracks"] == {"mcu": {}}
    assert result["mutations"] == [".antness/project.json"]


def test_repeated_apply_preserves_existing_configuration(tmp_path: Path) -> None:
    plan_setup(tmp_path, profiles=["zephyr"], apply=True)
    before = (tmp_path / ".antness/project.json").read_bytes()

    second = plan_setup(tmp_path, profiles=["yocto"], apply=True)

    assert (tmp_path / ".antness/project.json").read_bytes() == before
    assert second["actions"] == [{"action": "preserve", "path": ".antness/project.json"}]
    assert second["mutations"] == []


def test_missing_tools_produce_actionable_guidance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup_app.shutil, "which", lambda _name: None)

    result = plan_setup(tmp_path, profiles=["esp-idf"], apply=False)

    idf = next(tool for tool in result["tools"] if tool["name"] == "idf.py")
    assert idf["status"] == "missing"
    assert any("idf.py" in line for line in result["guidance"])
    assert all("sudo" not in line for line in result["guidance"])


def test_found_tools_record_path_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup_app.shutil, "which", lambda name: f"/opt/bin/{name}")

    result = plan_setup(tmp_path, profiles=None, apply=False)

    git = next(tool for tool in result["tools"] if tool["name"] == "git")
    assert git == {
        "name": "git", "status": "found", "path": "/opt/bin/git",
        "provenance": "PATH", "required_by": ["core"],
    }


def test_unknown_profile_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SetupError):
        plan_setup(tmp_path, profiles=["nope"], apply=False)


def test_cli_setup_dry_run_and_apply(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = ["--project", str(tmp_path), "--format", "json", "setup", "--profile", "torizon"]
    assert main([*base, "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["mutations"] == []
    assert main([*base, "--apply"]) == 0
    assert (tmp_path / ".antness/project.json").is_file()
