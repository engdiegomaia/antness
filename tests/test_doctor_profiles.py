"""DEX-09: doctor consumes engineering profiles (explicit or declared in target_facts)."""

from __future__ import annotations

import json
from pathlib import Path

from antness.application.doctor import diagnose


def _checks(report: dict) -> list[dict]:  # type: ignore[type-arg]
    return [check | {"section": s["section"]} for s in report["sections"] for check in s["checks"]]


def _project(root: Path, profiles: list[str]) -> None:
    (root / ".antness").mkdir()
    (root / ".antness/project.json").write_text(json.dumps({
        "schema_version": 1, "project": {"name": "p"}, "tracks": {"linux": {}},
        "targets": [{"target_id": "v1", "kind": "board", "vendor": "Toradex", "model": "Verdin iMX8M Plus"}],
        "target_facts": {"v1": {"profiles": profiles}},
    }))


def test_declared_target_profiles_are_checked(tmp_path: Path) -> None:
    _project(tmp_path, ["verdin"])
    profile = next(c for c in _checks(diagnose(tmp_path)) if c["name"] == "profiles")
    assert profile["severity"] == "OK" and profile["provenance"] == "target_facts"
    assert "verdin" in profile["observed"]


def test_explicit_profile_overrides_declared_and_unknown_is_an_error(tmp_path: Path) -> None:
    _project(tmp_path, ["verdin"])
    explicit = next(c for c in _checks(diagnose(tmp_path, ["zephyr"])) if c["name"] == "profiles")
    assert explicit["provenance"] == "--profile" and "zephyr" in explicit["observed"]

    report = diagnose(tmp_path, ["no-such-profile"])
    error = next(c for c in _checks(report) if c["name"] == "profiles")
    assert error["severity"] == "ERROR" and report["severity_counts"]["ERROR"] >= 1


def test_profile_tools_are_reported_without_duplicating_core_toolchains(tmp_path: Path) -> None:
    _project(tmp_path, ["verdin"])
    names = [c["name"] for c in _checks(diagnose(tmp_path)) if c["section"] == "Toolchain availability"]
    assert len(names) == len(set(names))


def test_no_profiles_means_no_profile_checks(tmp_path: Path) -> None:
    assert not [c for c in _checks(diagnose(tmp_path)) if c["name"] == "profiles"]
