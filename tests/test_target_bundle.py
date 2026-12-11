"""DEX-19: target-aware context bundles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.knowledge import add_source, index_sources
from antness.application.target_bundle import target_context_bundle
from antness.cli.app import main


def _project(tmp_path: Path) -> Path:
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness/project.json").write_text(json.dumps({
        "schema_version": 1,
        "project": {
            "name": "mixed",
            "targets": [
                {"target_id": "som-a", "kind": "board", "vendor": "ExampleCorp", "model": "Module A"},
                {"target_id": "coproc", "kind": "board"},
            ],
        },
        "tracks": {
            "linux": {"test": {"command": "pytest", "validated_on": "host"}},
            "mcu": {},
        },
        "evidence": {"directory": ".antness/results"},
    }), encoding="utf-8")
    for name, text in (("a1", "SoM A rev 1 pinout"), ("a2", "SoM A rev 2 pinout"), ("c", "Coprocessor UART")):
        folder = tmp_path / "docs" / name
        folder.mkdir(parents=True)
        (folder / "pinout.md").write_text(f"# Pinout\n\n{text}\n", encoding="utf-8")
    add_source(tmp_path, "docs/a1", revision="1.0", targets=["som-a"])
    add_source(tmp_path, "docs/a2", revision="2.0", targets=["som-a"])
    add_source(tmp_path, "docs/c", revision="1.0", targets=["coproc"])
    index_sources(tmp_path)
    return tmp_path


def test_bundle_contains_declared_identity_and_only_target_documents(tmp_path: Path) -> None:
    bundle = target_context_bundle(_project(tmp_path), "som-a")

    assert bundle["target"] == {
        "target_id": "som-a", "kind": "board", "vendor": "ExampleCorp", "model": "Module A",
        "configured": True,
    }
    assert {d["path"] for d in bundle["documents"]} == {"docs/a1/pinout.md", "docs/a2/pinout.md"}
    assert all(d["verified"] for d in bundle["documents"])
    assert "linux.test" in bundle["capabilities"]


def test_conflicting_revisions_are_reported_not_resolved(tmp_path: Path) -> None:
    bundle = target_context_bundle(_project(tmp_path), "som-a")

    assert bundle["conflicts"] == [
        {"document": "pinout.md", "revisions": ["1.0", "2.0"],
         "note": "multiple revisions apply to this target; declare which one is current"},
    ]


def test_unknown_hardware_facts_are_listed(tmp_path: Path) -> None:
    bundle = target_context_bundle(_project(tmp_path), "coproc")

    assert "hardware.soc" in bundle["missing_facts"]
    assert bundle["target"]["vendor"] is None
    assert [d["path"] for d in bundle["documents"]] == ["docs/c/pinout.md"]


def test_changed_document_is_flagged_stale(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / "docs/c/pinout.md").write_text("# Pinout\n\nchanged\n")

    bundle = target_context_bundle(root, "coproc")

    assert bundle["documents"][0]["verified"] is False
    assert "re-run `antness context index`" in bundle["documents"][0]["note"]


def test_unconfigured_target_is_reported(tmp_path: Path) -> None:
    bundle = target_context_bundle(_project(tmp_path), "ghost")

    assert bundle["target"]["configured"] is False
    assert bundle["documents"] == []


def test_cli_context_target(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _project(tmp_path)
    assert main(["--project", str(root), "--format", "json", "context", "target", "som-a"]) == 0
    assert json.loads(capsys.readouterr().out)["target"]["model"] == "Module A"
