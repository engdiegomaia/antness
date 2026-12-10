"""Read-only harness detection contract tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.harness import detect_harnesses
from antness.cli.app import main


def test_detection_is_stable_and_does_not_read_or_write_configuration(tmp_path: Path) -> None:
    project = tmp_path / "project"
    home = tmp_path / "home"
    project.mkdir()
    home.mkdir()
    (project / "AGENTS.md").write_text("user-owned project instructions", encoding="utf-8")
    (project / "GEMINI.md").write_text("user-owned gemini setup", encoding="utf-8")
    (home / ".codex").mkdir()
    which = lambda name: "/usr/bin/" + name if name == "codex" else None

    before = {path: path.read_bytes() for path in (project / "AGENTS.md", project / "GEMINI.md")}
    first = detect_harnesses(project, home=home, which=which)
    second = detect_harnesses(project, home=home, which=which)

    assert first == second
    assert first["status"] == "ok"
    assert first["configuration_contents_read"] is False
    assert first["mutations"] == []
    assert first["detected_count"] == 2
    by_id = {harness["id"]: harness for harness in first["harnesses"]}
    assert by_id["gemini-cli"]["detected"] is True
    assert by_id["openai-codex"]["detected"] is True
    assert all(path.read_bytes() == value for path, value in before.items())
    assert sorted(path.name for path in project.iterdir()) == ["AGENTS.md", "GEMINI.md"]


def test_detection_reports_symlinks_without_following_them(tmp_path: Path) -> None:
    project = tmp_path / "project"
    home = tmp_path / "home"
    project.mkdir()
    home.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("leave this file alone", encoding="utf-8")
    (project / "GEMINI.md").symlink_to(outside)

    result = detect_harnesses(project, home=home, which=lambda _: None)

    gemini = next(item for item in result["harnesses"] if item["id"] == "gemini-cli")
    assert gemini["detected"] is False
    assert gemini["markers"][0]["state"] == "symlink"
    assert outside.read_text(encoding="utf-8") == "leave this file alone"


def test_detection_requires_existing_project_directory(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        detect_harnesses(tmp_path / "missing", which=lambda _: None)

    file_path = tmp_path / "not-a-directory"
    file_path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="existing directory"):
        detect_harnesses(file_path, which=lambda _: None)


def test_detection_finds_copilot_editor_extension_without_reading_its_files(tmp_path: Path) -> None:
    project = tmp_path / "project"
    home = tmp_path / "home"
    project.mkdir()
    extensions = home / ".vscode" / "extensions"
    copilot = extensions / "github.copilot-chat-1.2.3"
    copilot.mkdir(parents=True)
    configuration = copilot / "package.json"
    configuration.write_text("user-owned extension data", encoding="utf-8")

    result = detect_harnesses(project, home=home, which=lambda _: None)

    entry = next(item for item in result["harnesses"] if item["id"] == "github-copilot")
    assert entry["detected"] is True
    assert configuration.read_text(encoding="utf-8") == "user-owned extension data"


def test_harness_detect_cli_returns_json_and_preserves_existing_entrypoint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    instructions = project / "CLAUDE.md"
    instructions.write_text("keep these user instructions", encoding="utf-8")

    assert main(["--project", str(project), "--format", "json", "harness", "detect"]) == 0

    result = json.loads(capsys.readouterr().out)
    claude = next(item for item in result["harnesses"] if item["id"] == "claude-code")
    assert claude["detected"] is True
    assert instructions.read_text(encoding="utf-8") == "keep these user instructions"


def test_harness_detect_cli_reports_missing_project_as_invalid_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "missing-project"

    assert main(["--project", str(missing), "--format", "json", "harness", "detect"]) == 4

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert result["error"]["code"] == "INVALID_REQUEST"
    assert "Harness discovery could not run" in result["error"]["message"]
