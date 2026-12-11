"""DEX-07: adopting Antness into an existing project without discarding user content."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application import adoption
from antness.application.adoption import AdoptionError, adopt_project
from antness.cli.app import main

SKILL = ".ai/skills/mcu/zephyr-rtos/SKILL.md"


def _actions(result: dict[str, object]) -> dict[str, str]:
    return {item["path"]: item["action"] for item in result["operations"]}  # type: ignore[index, union-attr]


def test_preview_on_clean_project_plans_files_and_writes_nothing(tmp_path: Path) -> None:
    result = adopt_project(tmp_path, action="preview", track="mcu")

    actions = _actions(result)
    assert result["status"] == "ok"
    assert actions["AGENTS.md"] == "create"
    assert actions[SKILL] == "create"
    assert actions[".antness/project.json"] == "create"
    assert result["mutations"] == []
    assert list(tmp_path.iterdir()) == []


def test_apply_creates_files_and_records_ownership(tmp_path: Path) -> None:
    result = adopt_project(tmp_path, action="apply", track="mcu")

    assert result["status"] == "ok"
    assert (tmp_path / SKILL).is_file()
    manifest = json.loads((tmp_path / ".antness/install-manifest.json").read_text())
    assert SKILL in manifest["files"]
    assert ".antness/project.json" not in manifest["files"]


def test_repeated_apply_is_idempotent(tmp_path: Path) -> None:
    adopt_project(tmp_path, action="apply", track="mcu")

    second = adopt_project(tmp_path, action="apply", track="mcu")

    assert second["mutations"] == []
    assert set(_actions(second).values()) <= {"unchanged", "preserve"}


def test_existing_agents_md_is_preserved_and_fragment_is_proposed(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# Team rules\n", encoding="utf-8")

    result = adopt_project(tmp_path, action="apply", track="linux")

    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "# Team rules\n"
    assert _actions(result)["AGENTS.md"] == "preserve"
    assert (tmp_path / ".ai/ANTNESS.md").is_file()
    assert any(".ai/ANTNESS.md" in hint for hint in result["suggestions"])


def test_existing_project_configuration_and_custom_skill_are_preserved(tmp_path: Path) -> None:
    config = tmp_path / ".antness/project.json"
    config.parent.mkdir()
    config.write_text('{"schema_version": 1, "project": {"name": "keep"}}\n', encoding="utf-8")
    custom = tmp_path / ".ai/skills/mcu/team-rtos/SKILL.md"
    custom.parent.mkdir(parents=True)
    custom.write_text("custom\n", encoding="utf-8")

    result = adopt_project(tmp_path, action="apply", track="mcu")

    assert "keep" in config.read_text(encoding="utf-8")
    assert custom.read_text(encoding="utf-8") == "custom\n"
    assert "mcu/team-rtos" in result["inventory"]["project_skills"]


def test_unmanaged_differing_file_is_preserved_not_overwritten(tmp_path: Path) -> None:
    target = tmp_path / SKILL
    target.parent.mkdir(parents=True)
    target.write_text("local edit\n", encoding="utf-8")

    result = adopt_project(tmp_path, action="apply", track="mcu")

    assert _actions(result)[SKILL] == "preserve"
    assert target.read_text(encoding="utf-8") == "local edit\n"


def test_modified_managed_file_blocks_apply(tmp_path: Path) -> None:
    adopt_project(tmp_path, action="apply", track="mcu")
    (tmp_path / SKILL).write_text("edited after install\n", encoding="utf-8")

    result = adopt_project(tmp_path, action="apply", track="mcu")

    assert result["status"] == "conflict"
    assert SKILL in result["conflicts"]
    assert result["mutations"] == []


def test_existing_agent_configurations_are_inventoried(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("claude\n", encoding="utf-8")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".claude").mkdir()

    result = adopt_project(tmp_path, action="preview", track="mcu")

    assert {"CLAUDE.md", ".codex/", ".claude/"} <= set(result["inventory"]["agent_configuration"])


def test_symlinked_guidance_directory_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / ".ai").symlink_to(outside, target_is_directory=True)

    with pytest.raises(AdoptionError):
        adopt_project(project, action="apply", track="mcu")
    assert list(outside.iterdir()) == []


def test_uninstall_removes_unmodified_managed_files_and_keeps_edits(tmp_path: Path) -> None:
    adopt_project(tmp_path, action="apply", track="mcu")
    edited = tmp_path / ".ai/skills/mcu/freertos/SKILL.md"
    edited.write_text("mine now\n", encoding="utf-8")

    result = adopt_project(tmp_path, action="uninstall", track="mcu")

    assert result["status"] == "ok"
    assert not (tmp_path / SKILL).exists()
    assert edited.read_text(encoding="utf-8") == "mine now\n"
    assert (tmp_path / ".antness/project.json").is_file()


def test_partial_write_failure_rolls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_write = adoption._atomic_write
    calls = {"count": 0}

    def failing_write(root: Path, path: Path, content: bytes) -> None:
        calls["count"] += 1
        if calls["count"] == 5:
            raise OSError("disk full")
        real_write(root, path, content)

    monkeypatch.setattr(adoption, "_atomic_write", failing_write)

    with pytest.raises(OSError):
        adopt_project(tmp_path, action="apply", track="mcu")
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / ".antness/install-manifest.json").exists()


def test_cli_adopt_preview_and_apply(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--project", str(tmp_path), "--format", "json", "adopt", "--track", "mcu"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["action"] == "preview"
    assert not (tmp_path / "AGENTS.md").exists()

    assert main(["--project", str(tmp_path), "adopt", "--track", "mcu", "--apply"]) == 0
    assert (tmp_path / "AGENTS.md").is_file()
