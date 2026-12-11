"""Host tests for bounded, non-executing Agent Skills validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.guidance import build_guidance_files
from antness.application.skills import SkillCatalogError, validate_skill_catalog
from antness.cli.app import main


def write_skill(
    root: Path,
    name: str,
    *,
    category: str = "shared",
    extra: str = "",
    body: str = "",
) -> Path:
    skill_dir = root / ".ai" / "skills" / category / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    track_line = (
        "" if "track:" in extra else f"track: {category if category != 'shared' else 'shared'}\n"
    )
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill used for validation.\n"
        f"{track_line}{extra}---\n{body}",
        encoding="utf-8",
    )
    return skill_dir


def test_validates_generated_project_catalog_without_checkout_assets(tmp_path: Path) -> None:
    for relative, content in build_guidance_files("qualification-fixture", ["mcu"], []).items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    root = tmp_path
    result = validate_skill_catalog(root)

    assert result["valid"] is True
    assert result["skill_count"] == 0
    assert result["script_execution"] == "not-performed"
    assert all(not skill["scripts"] for skill in result["skills"])


def test_validates_local_skill_dependencies_and_inventories_scripts(tmp_path: Path) -> None:
    write_skill(tmp_path, "helper")
    primary = write_skill(
        tmp_path,
        "primary",
        extra="compatibility: Requires Python 3.12 or newer.\n"
        "dependencies:\n  - helper\nmetadata:\n  author: test-suite\n",
        body="Read the [guide](references/guide.md).\n",
    )
    reference = primary / "references" / "guide.md"
    reference.parent.mkdir()
    reference.write_text("Local guidance.", encoding="utf-8")
    scripts = primary / "scripts"
    scripts.mkdir()
    script = scripts / "must-not-run.py"
    script.write_text("raise SystemExit('script was executed')\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | 0o100)

    result = validate_skill_catalog(tmp_path)

    assert result["valid"] is True
    primary_result = next(skill for skill in result["skills"] if skill["name"] == "primary")
    assert primary_result["dependencies"] == ["helper"]
    assert primary_result["resources"] == ["references/guide.md"]
    assert primary_result["scripts"] == [
        {"path": "scripts/must-not-run.py", "size_bytes": script.stat().st_size, "executable": True}
    ]
    assert result["script_execution"] == "not-performed"


def test_rejects_invalid_scope_unknown_dependency_and_escaping_resource(tmp_path: Path) -> None:
    write_skill(
        tmp_path,
        "unsafe",
        category="mcu",
        extra="track: linux-embedded\ndependencies:\n  - absent-skill\n",
        body="See [outside](../../../../outside.md).\n",
    )

    result = validate_skill_catalog(tmp_path)

    assert result["valid"] is False
    assert any("scope is incompatible" in error for error in result["errors"])
    assert any("unknown skill dependency 'absent-skill'" in error for error in result["errors"])
    assert any("missing or escaping resource" in error for error in result["errors"])


def test_malformed_scope_values_are_reported_without_crashing(tmp_path: Path) -> None:
    write_skill(tmp_path, "bad-scope", extra="scope:\n  - {}\n")

    result = validate_skill_catalog(tmp_path)

    assert result["valid"] is False
    assert any("scope must be a scope name or list" in error for error in result["errors"])


def test_rejects_duplicate_yaml_keys_and_dependency_cycles(tmp_path: Path) -> None:
    write_skill(tmp_path, "first", extra="dependencies:\n  - second\n")
    write_skill(tmp_path, "second", extra="dependencies:\n  - first\n")
    duplicate = write_skill(tmp_path, "duplicate")
    (duplicate / "SKILL.md").write_text(
        "---\nname: duplicate\nname: overwritten\ndescription: duplicate\n---\n",
        encoding="utf-8",
    )

    result = validate_skill_catalog(tmp_path)

    assert result["valid"] is False
    assert any("invalid YAML frontmatter" in error for error in result["errors"])
    assert any("dependency cycle" in error for error in result["errors"])


def test_rejects_symlinked_script_directory_without_following_it(tmp_path: Path) -> None:
    skill_dir = write_skill(tmp_path, "linked-scripts")
    outside = tmp_path / "outside-scripts"
    outside.mkdir()
    (outside / "outside.py").write_text("pass\n", encoding="utf-8")
    try:
        (skill_dir / "scripts").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("host does not support directory symlinks")

    result = validate_skill_catalog(tmp_path)

    assert result["valid"] is False
    assert any("scripts must be a regular directory" in error for error in result["errors"])


def test_cli_skill_validate_emits_json_and_nonzero_for_invalid_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_skill(tmp_path, "bad", extra="unknown_field: true\n")

    exit_code = main(["--project", str(tmp_path), "--format", "json", "skill", "validate"])

    captured = capsys.readouterr()
    assert exit_code == 4
    payload = json.loads(captured.out)
    assert payload["valid"] is False
    assert any("unsupported frontmatter fields" in error for error in payload["errors"])
    assert captured.err == ""


def test_missing_yaml_dependency_returns_clear_install_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    original_import = builtins.__import__

    def no_yaml_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "yaml":
            raise ImportError("blocked for test")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_yaml_import)
    with pytest.raises(SkillCatalogError, match=r"antness-sdk\[skills\]"):
        validate_skill_catalog(tmp_path)
