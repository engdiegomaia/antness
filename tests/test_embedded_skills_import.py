from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_importer() -> ModuleType:
    path = ROOT / "scripts/import_embedded_skills.py"
    spec = importlib.util.spec_from_file_location("import_embedded_skills", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


importer = _load_importer()


def _write_skill(source: Path, name: str, description: str = "Use for tests.") -> Path:
    skill = source / name
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n\n"
        "See [ref](references/ref.md).\n",
        encoding="utf-8",
    )
    (skill / "references/ref.md").write_text("# Ref\n", encoding="utf-8")
    return skill


def _manifest(path: Path, skills: dict[str, dict[str, object]]) -> Path:
    path.write_text(
        json.dumps({"source": {"repository": "embedded-skills", "commit": None}, "skills": skills}),
        encoding="utf-8",
    )
    return path


def test_apply_copies_references_and_injects_track(tmp_path: Path) -> None:
    # Arrange
    source = tmp_path / "upstream"
    _write_skill(source, "alpha")
    catalog = tmp_path / "catalog"
    manifest = _manifest(tmp_path / "m.json", {"alpha": {"scope": "mcu"}})

    # Act
    report = importer.run(source, catalog, manifest, check=False)

    # Assert
    text = (catalog / "mcu/alpha/SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: alpha\ndescription: Use for tests.\ntrack: mcu\n---\n")
    assert (catalog / "mcu/alpha/references/ref.md").read_text(encoding="utf-8") == "# Ref\n"
    assert report.changed == ["alpha"]
    assert report.ok


def test_check_reports_drift_without_writing(tmp_path: Path) -> None:
    source = tmp_path / "upstream"
    _write_skill(source, "alpha")
    catalog = tmp_path / "catalog"
    manifest = _manifest(tmp_path / "m.json", {"alpha": {"scope": "shared"}})

    report = importer.run(source, catalog, manifest, check=True)

    assert report.changed == ["alpha"]
    assert not report.ok
    assert not catalog.exists()


def test_check_passes_after_apply_and_removes_stale_files(tmp_path: Path) -> None:
    source = tmp_path / "upstream"
    _write_skill(source, "alpha")
    catalog = tmp_path / "catalog"
    manifest = _manifest(tmp_path / "m.json", {"alpha": {"scope": "linux-embedded"}})
    stale = catalog / "linux-embedded/alpha/references/old.md"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale", encoding="utf-8")

    importer.run(source, catalog, manifest, check=False)
    report = importer.run(source, catalog, manifest, check=True)

    assert not stale.exists()
    assert report.ok
    assert report.unchanged == ["alpha"]


def test_description_override_replaces_upstream_description(tmp_path: Path) -> None:
    source = tmp_path / "upstream"
    _write_skill(source, "alpha", description="x" * 1100)
    catalog = tmp_path / "catalog"
    manifest = _manifest(
        tmp_path / "m.json",
        {"alpha": {"scope": "mcu", "description_override": ["Short line one.", "Line two."]}},
    )

    importer.run(source, catalog, manifest, check=False)

    text = (catalog / "mcu/alpha/SKILL.md").read_text(encoding="utf-8")
    assert "description: >-\n  Short line one.\n  Line two.\ntrack: mcu\n---\n" in text
    assert "xxxx" not in text


def test_overlong_description_without_override_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "upstream"
    _write_skill(source, "alpha", description="x" * 1100)
    manifest = _manifest(tmp_path / "m.json", {"alpha": {"scope": "mcu"}})

    with pytest.raises(importer.ImportErrorDetail, match="1024"):
        importer.run(source, tmp_path / "catalog", manifest, check=False)


def test_unmapped_and_missing_skills_fail_the_check(tmp_path: Path) -> None:
    source = tmp_path / "upstream"
    _write_skill(source, "alpha")
    _write_skill(source, "beta")
    manifest = _manifest(
        tmp_path / "m.json", {"alpha": {"scope": "mcu"}, "gamma": {"scope": "mcu"}}
    )

    report = importer.run(source, tmp_path / "catalog", manifest, check=True)

    assert report.unmapped == ["beta"]
    assert report.missing == ["gamma"]
    assert not report.ok


def test_unknown_scope_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "upstream"
    _write_skill(source, "alpha")
    manifest = _manifest(tmp_path / "m.json", {"alpha": {"scope": "desktop"}})

    with pytest.raises(importer.ImportErrorDetail, match="scope"):
        importer.run(source, tmp_path / "catalog", manifest, check=True)


def test_repository_manifest_matches_catalog_layout() -> None:
    manifest = json.loads((ROOT / "scripts/embedded-skills.json").read_text(encoding="utf-8"))

    for name, entry in manifest["skills"].items():
        skill_md = ROOT / "src/antness/skill_catalog" / entry["scope"] / name / "SKILL.md"
        assert skill_md.is_file(), name
        assert f"\ntrack: {entry['scope']}\n" in skill_md.read_text(encoding="utf-8")
