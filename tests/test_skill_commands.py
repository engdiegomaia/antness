"""DEX-08: discover, inspect, install and update bundled skills from the installed SDK."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.skill_commands import (
    SkillCommandError,
    inspect_skill,
    install_skill,
    list_skills,
    search_skills,
    update_skills,
)
from antness.cli.app import main

SKILL_MD = ".ai/skills/linux-embedded/device-tree/SKILL.md"


def test_list_reports_catalog_with_digests_and_install_state(tmp_path: Path) -> None:
    result = list_skills(tmp_path)

    by_name = {item["name"]: item for item in result["skills"]}
    assert by_name["device-tree"]["scope"] == "linux-embedded"
    assert by_name["device-tree"]["digest"].startswith("sha256:")
    assert by_name["device-tree"]["installed"] == "not_installed"


def test_search_matches_name_description_and_routing(tmp_path: Path) -> None:
    names = [item["name"] for item in search_skills(tmp_path, "yocto")["skills"]]

    assert "yocto-openembedded" in names
    assert "zephyr-rtos" not in names


def test_search_rejects_empty_or_oversized_query(tmp_path: Path) -> None:
    with pytest.raises(SkillCommandError):
        search_skills(tmp_path, "  ")
    with pytest.raises(SkillCommandError):
        search_skills(tmp_path, "x" * 300)


def test_inspect_returns_metadata_files_and_references(tmp_path: Path) -> None:
    result = inspect_skill(tmp_path, "freertos")

    assert result["skill"]["scope"] == "mcu"
    assert "references/synchronization.md" in result["skill"]["files"]
    assert result["skill"]["description"]
    assert result["skill"]["license"] == "unknown"


def test_unknown_skill_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SkillCommandError, match="unknown skill"):
        inspect_skill(tmp_path, "../etc")


def test_install_writes_skill_and_records_ownership(tmp_path: Path) -> None:
    result = install_skill(tmp_path, "device-tree", dry_run=False)

    assert result["status"] == "ok"
    assert (tmp_path / SKILL_MD).is_file()
    manifest = json.loads((tmp_path / ".antness/install-manifest.json").read_text())
    assert SKILL_MD in manifest["files"]
    assert list_skills(tmp_path)["skills"][0]["installed"] in {"installed", "not_installed"}
    states = {s["name"]: s["installed"] for s in list_skills(tmp_path)["skills"]}
    assert states["device-tree"] == "installed"


def test_install_dry_run_writes_nothing(tmp_path: Path) -> None:
    result = install_skill(tmp_path, "device-tree", dry_run=True)

    assert result["mutations"] == []
    assert not (tmp_path / ".ai").exists()


def test_install_preserves_user_edited_skill(tmp_path: Path) -> None:
    target = tmp_path / SKILL_MD
    target.parent.mkdir(parents=True)
    target.write_text("team version\n", encoding="utf-8")

    install_skill(tmp_path, "device-tree", dry_run=False)

    assert target.read_text(encoding="utf-8") == "team version\n"
    states = {s["name"]: s["installed"] for s in list_skills(tmp_path)["skills"]}
    assert states["device-tree"] == "modified"


def test_update_reports_conflict_for_edited_managed_skill(tmp_path: Path) -> None:
    install_skill(tmp_path, "device-tree", dry_run=False)
    (tmp_path / SKILL_MD).write_text("edited\n", encoding="utf-8")

    result = update_skills(tmp_path, dry_run=False)

    assert result["status"] == "conflict"
    assert SKILL_MD in result["conflicts"]
    assert (tmp_path / SKILL_MD).read_text(encoding="utf-8") == "edited\n"


def test_update_is_noop_when_current(tmp_path: Path) -> None:
    install_skill(tmp_path, "device-tree", dry_run=False)

    result = update_skills(tmp_path, dry_run=False)

    assert result["status"] == "ok"
    assert result["mutations"] == []


def test_cli_skill_list_search_inspect_install(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["--project", str(tmp_path), "--format", "json", "skill"]
    assert main([*base, "list"]) == 0
    assert json.loads(capsys.readouterr().out)["skills"]
    assert main([*base, "search", "zephyr"]) == 0
    assert any(s["name"] == "zephyr-rtos" for s in json.loads(capsys.readouterr().out)["skills"])
    assert main([*base, "inspect", "zephyr-rtos"]) == 0
    assert json.loads(capsys.readouterr().out)["skill"]["name"] == "zephyr-rtos"
    assert main([*base, "install", "zephyr-rtos"]) == 0
    assert (tmp_path / ".ai/skills/mcu/zephyr-rtos/SKILL.md").is_file()
    assert main([*base, "inspect", "no-such-skill"]) == 4
