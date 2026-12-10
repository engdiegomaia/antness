"""Ownership contracts for generated harness pointer files."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from antness.application import harness_management
from antness.application.harness_management import (
    HarnessManagementError,
    manage_harnesses,
)
from antness.cli.app import main


def test_preview_and_diff_are_read_only_and_report_unmanaged_conflicts(tmp_path: Path) -> None:
    (tmp_path / "GEMINI.md").write_text("user-authored instructions\n", encoding="utf-8")
    before = (tmp_path / "GEMINI.md").read_bytes()

    preview = manage_harnesses(tmp_path, "preview")
    diff = manage_harnesses(tmp_path, "diff")

    assert preview["status"] == "conflict"
    assert preview["conflicts"] == ["GEMINI.md"]
    gemini = next(item for item in diff["operations"] if item["path"] == "GEMINI.md")
    assert gemini["action"] == "conflict"
    assert "user-authored instructions" in gemini["diff"]
    assert preview["mutations"] == diff["mutations"] == []
    assert (tmp_path / "GEMINI.md").read_bytes() == before
    assert not (tmp_path / ".antness").exists()


def test_update_creates_adapters_manifest_and_preserves_unrelated_entries(tmp_path: Path) -> None:
    manifest_path = tmp_path / ".antness" / "install-manifest.json"
    manifest_path.parent.mkdir()
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "files": {".ai/skills/user.md": {"installed": "sha256:user"}},
            }
        ),
        encoding="utf-8",
    )

    result = manage_harnesses(tmp_path, "update")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    repeat = manage_harnesses(tmp_path, "preview")

    assert result["status"] == "ok"
    assert set(result["mutations"]) == {
        "GEMINI.md",
        ".github/copilot-instructions.md",
        ".antness/install-manifest.json",
    }
    assert manifest["files"][".ai/skills/user.md"] == {"installed": "sha256:user"}
    assert manifest["files"]["GEMINI.md"]["mode"] == "copy"
    assert {item["action"] for item in repeat["operations"]} == {"unchanged"}


def test_update_adopts_exact_generated_pointers_without_rewriting_them(tmp_path: Path) -> None:
    gemini = tmp_path / "GEMINI.md"
    gemini.write_bytes(harness_management._POINTERS["GEMINI.md"])
    original_inode = gemini.stat().st_ino

    preview = manage_harnesses(tmp_path, "preview")
    updated = manage_harnesses(tmp_path, "update")

    assert (
        next(item for item in preview["operations"] if item["path"] == "GEMINI.md")["action"]
        == "adopt"
    )
    assert updated["status"] == "ok"
    assert "GEMINI.md" not in updated["mutations"]
    assert gemini.stat().st_ino == original_inode


def test_update_refuses_user_edits_before_any_partial_write(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "copilot-instructions.md").write_text(
        "user-owned Copilot instructions", encoding="utf-8"
    )

    result = manage_harnesses(tmp_path, "update")

    assert result["status"] == "conflict"
    assert result["mutations"] == []
    assert not (tmp_path / "GEMINI.md").exists()
    assert not (tmp_path / ".antness").exists()
    assert (tmp_path / ".github" / "copilot-instructions.md").read_text(encoding="utf-8") == (
        "user-owned Copilot instructions"
    )


def test_update_backups_managed_changes_then_uninstall_preserves_other_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manage_harnesses(tmp_path, "update")
    gemini_path = tmp_path / "GEMINI.md"
    monkeypatch.setitem(harness_management._POINTERS, "GEMINI.md", b"new generated content\n")

    update = manage_harnesses(tmp_path, "update")
    manifest = json.loads(
        (tmp_path / ".antness" / "install-manifest.json").read_text(encoding="utf-8")
    )
    uninstall = manage_harnesses(tmp_path, "uninstall")

    assert update["status"] == "ok"
    assert any(path.endswith("/GEMINI.md") for path in update["backups"])
    assert gemini_path.exists() is False
    assert uninstall["status"] == "ok"
    assert not (tmp_path / ".github" / "copilot-instructions.md").exists()
    remaining = json.loads(
        (tmp_path / ".antness" / "install-manifest.json").read_text(encoding="utf-8")
    )
    assert remaining["files"] == {}
    assert manifest["files"]["GEMINI.md"]["installed"].startswith("sha256:")


def test_uninstall_preserves_modified_adapter_and_manifest(tmp_path: Path) -> None:
    manage_harnesses(tmp_path, "update")
    gemini_path = tmp_path / "GEMINI.md"
    gemini_path.write_text("user changed this after install", encoding="utf-8")
    manifest_path = tmp_path / ".antness" / "install-manifest.json"
    original_manifest = manifest_path.read_bytes()

    result = manage_harnesses(tmp_path, "uninstall")

    assert result["status"] == "conflict"
    assert result["mutations"] == []
    assert gemini_path.read_text(encoding="utf-8") == "user changed this after install"
    assert (tmp_path / ".github" / "copilot-instructions.md").exists()
    assert manifest_path.read_bytes() == original_manifest


def test_symlinked_adapter_parent_and_manifest_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".github").symlink_to(outside, target_is_directory=True)

    with pytest.raises(HarnessManagementError, match="real directory"):
        manage_harnesses(tmp_path, "preview")

    other = tmp_path / "other"
    other.mkdir()
    (other / ".antness").symlink_to(outside, target_is_directory=True)
    with pytest.raises(HarnessManagementError, match="real directory"):
        manage_harnesses(other, "manifest")


def test_harness_install_cli_supports_preview_and_update(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--project", str(tmp_path), "--format", "json", "harness", "install"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["action"] == "preview"
    assert preview["mutations"] == []
    assert not (tmp_path / "GEMINI.md").exists()

    assert (
        main(
            [
                "--project",
                str(tmp_path),
                "--format",
                "json",
                "harness",
                "install",
                "--action",
                "update",
            ]
        )
        == 0
    )
    updated = json.loads(capsys.readouterr().out)
    assert updated["action"] == "update"
    assert (tmp_path / "GEMINI.md").is_file()


def test_text_preview_and_diff_show_planned_adapter_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--project", str(tmp_path), "harness", "install"]) == 0
    preview = capsys.readouterr().out
    assert "create: GEMINI.md" in preview
    assert "create: .github/copilot-instructions.md" in preview
    assert not (tmp_path / "GEMINI.md").exists()

    (tmp_path / "GEMINI.md").write_text("custom entrypoint", encoding="utf-8")
    assert main(["--project", str(tmp_path), "harness", "install", "--action", "diff"]) == 4
    diff = capsys.readouterr().out
    assert "Preserved conflicts: GEMINI.md" in diff
    assert "custom entrypoint" in diff


def test_manifest_action_rejects_non_regular_or_oversized_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / ".antness" / "install-manifest.json"
    manifest.parent.mkdir()
    manifest.write_text("x" * (1024 * 1024 + 1), encoding="utf-8")

    with pytest.raises(HarnessManagementError, match="regular non-symlink"):
        manage_harnesses(tmp_path, "manifest")


def test_sync_script_creates_missing_pointers_then_preserves_user_modification(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "AGENTS.md").write_text("canonical instructions", encoding="utf-8")
    for directory in (".ai/skills", ".ai/agents", ".ai/rules"):
        (project / directory).mkdir(parents=True)
    script = Path(__file__).resolve().parents[1] / "scripts" / "sync-agent-configs.sh"

    installed = subprocess.run(
        ["bash", str(script), str(project)], check=False, capture_output=True
    )
    assert installed.returncode == 0
    gemini = project / "GEMINI.md"
    copilot = project / ".github" / "copilot-instructions.md"
    assert gemini.is_file() and copilot.is_file()
    assert gemini.read_bytes() == harness_management._POINTERS["GEMINI.md"]
    assert copilot.read_bytes() == harness_management._POINTERS[".github/copilot-instructions.md"]
    gemini.write_text("user-edited Gemini instructions", encoding="utf-8")
    copilot.unlink()

    rejected = subprocess.run(["bash", str(script), str(project)], check=False, capture_output=True)

    assert rejected.returncode == 2
    assert gemini.read_text(encoding="utf-8") == "user-edited Gemini instructions"
    assert not copilot.exists()
