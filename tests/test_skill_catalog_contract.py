"""The bundled skill catalog, its routing index, and the published skill index agree."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

from antness.application.guidance import build_guidance_files
from antness.application.skill_catalog import bundled_skills
from antness.application.skills import validate_skill_catalog

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "src/antness/skill_catalog"


def _catalog_directories() -> dict[str, str]:
    return {path.parent.name: path.parent.parent.name for path in CATALOG.glob("*/*/SKILL.md")}


def test_routing_index_matches_catalog_directories() -> None:
    index = json.loads((CATALOG / "index.json").read_text(encoding="utf-8"))["skills"]

    assert {name: entry["scope"] for name, entry in index.items()} == _catalog_directories()
    assert all(entry["load_when"].strip() for entry in index.values())


def test_every_bundled_skill_is_listed_in_the_published_skill_index() -> None:
    published = (ROOT / "docs/skill-index.md").read_text(encoding="utf-8")

    missing = [name for name in _catalog_directories() if f"| `{name}` |" not in published]

    assert missing == []


def test_bundled_skills_are_exposed_from_package_resources() -> None:
    skills = {skill.name: skill for skill in bundled_skills()}

    assert set(skills) == set(_catalog_directories())
    assert skills["zephyr-rtos"].scope == "mcu"
    assert skills["hardware-board-bringup"].scope == "shared"
    assert skills["linux-device-drivers"].load_when


def test_mcu_guidance_installs_shared_and_mcu_skills_only() -> None:
    files = build_guidance_files("fixture", ["mcu"], [])

    assert PurePosixPath(".ai/skills/mcu/zephyr-rtos/SKILL.md") in files
    assert PurePosixPath(".ai/skills/mcu/freertos/references/synchronization.md") in files
    assert PurePosixPath(".ai/skills/shared/hardware-board-bringup/SKILL.md") in files
    assert not any(path.parts[:3] == (".ai", "skills", "linux-embedded") for path in files)
    readme = files[PurePosixPath(".ai/skills/README.md")].decode("utf-8")
    assert "| `zephyr-rtos` |" in readme
    assert "linux-device-drivers" not in readme
    track = files[PurePosixPath(".ai/tracks/mcu/AGENTS.md")].decode("utf-8")
    assert ".ai/skills/README.md" in track


def test_undetected_track_guidance_installs_the_whole_catalog(tmp_path: Path) -> None:
    files = build_guidance_files("fixture", [], [])
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    result = validate_skill_catalog(tmp_path)

    assert result["valid"] is True, result["errors"]
    assert result["warnings"] == ["README.md: ignored non-directory catalog entry"]
    assert result["skill_count"] == len(_catalog_directories())
