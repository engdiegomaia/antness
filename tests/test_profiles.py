"""DEX-09: composable engineering profiles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.adoption import adopt_project
from antness.application.profiles import ProfileError, load_profiles, resolve_profiles
from antness.application.skill_catalog import bundled_skills
from antness.cli.app import main

EXPECTED = {
    "embedded-linux", "torizon", "yocto", "kernel-driver", "board-bringup", "camera",
    "zephyr", "esp-idf", "stm32", "freertos", "troubleshooting", "mixed-system",
}


def test_bundled_profiles_are_present_and_reference_real_skills() -> None:
    profiles = load_profiles()
    known = {skill.name for skill in bundled_skills()}

    assert EXPECTED <= set(profiles)
    for profile in profiles.values():
        assert set(profile["skills"]) <= known, profile["id"]
        assert set(profile.get("extends", [])) <= set(profiles), profile["id"]


def test_resolution_follows_extends_without_duplicates() -> None:
    resolved = resolve_profiles(["torizon"])

    assert resolved["profiles"] == ["embedded-linux", "torizon"]
    assert "torizon-os" in resolved["skills"]
    assert "device-tree" in resolved["skills"]
    assert len(resolved["skills"]) == len(set(resolved["skills"]))
    assert resolved["tracks"] == ["linux"]


def test_combining_profiles_merges_tracks_and_dedupes() -> None:
    resolved = resolve_profiles(["yocto", "zephyr", "yocto"])

    assert resolved["tracks"] == ["linux", "mcu"]
    assert resolved["skills"].count("hardware-lab-safety") == 1


def test_unknown_profile_is_rejected() -> None:
    with pytest.raises(ProfileError, match="unknown profile"):
        resolve_profiles(["no-such"])


def test_cycles_and_declared_conflicts_are_detected() -> None:
    catalog = {
        "a": {"id": "a", "extends": ["b"], "skills": []},
        "b": {"id": "b", "extends": ["a"], "skills": []},
        "c": {"id": "c", "skills": [], "conflicts": ["d"]},
        "d": {"id": "d", "skills": []},
    }
    with pytest.raises(ProfileError, match="cycle"):
        resolve_profiles(["a"], catalog=catalog)
    with pytest.raises(ProfileError, match="conflict"):
        resolve_profiles(["c", "d"], catalog=catalog)


def test_profiles_declare_no_hardware_facts() -> None:
    forbidden = {"board", "soc", "pins", "memory_map", "ssh_target", "recovery", "voltage"}
    for profile in load_profiles().values():
        assert not forbidden & set(profile), profile["id"]


def test_adopt_with_profile_installs_only_profile_skills(tmp_path: Path) -> None:
    result = adopt_project(tmp_path, action="apply", profiles=["camera"])

    installed = {
        p.parent.name for p in (tmp_path / ".ai/skills").glob("*/*/SKILL.md")
    }
    assert installed == set(resolve_profiles(["camera"])["skills"])
    assert "zephyr-rtos" not in installed
    assert result["profiles"] == ["embedded-linux", "camera"]


def test_cli_profile_list_and_inspect(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = ["--project", str(tmp_path), "--format", "json", "profile"]
    assert main([*base, "list"]) == 0
    assert EXPECTED <= {p["id"] for p in json.loads(capsys.readouterr().out)["profiles"]}
    assert main([*base, "inspect", "yocto"]) == 0
    assert "yocto-openembedded" in json.loads(capsys.readouterr().out)["resolved"]["skills"]
    assert main([*base, "inspect", "nope"]) == 4


def test_cli_init_with_profile(tmp_path: Path) -> None:
    assert main(["--project", str(tmp_path), "init", "--profile", "esp-idf", "--apply"]) == 0
    assert (tmp_path / ".ai/skills/mcu/esp-idf-development/SKILL.md").is_file()
    assert not (tmp_path / ".ai/skills/linux-embedded").exists()
