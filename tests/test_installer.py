"""Integration checks for conflict-safe installation."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
INSTALLER = ROOT / "install.sh"
sys.path.insert(0, str(ROOT / "scripts"))
import install_environment


class InstallerTests(unittest.TestCase):
    def test_dry_run_does_not_create_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "new-project"
            result = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy", "--dry-run"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Dry run complete", result.stdout)
            self.assertFalse(target.exists())

    def test_unmanaged_conflict_aborts_without_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            owned_path = target / ".ai" / "README.md"
            owned_path.parent.mkdir(parents=True)
            owned_path.write_text("user instructions\n", encoding="utf-8")
            result = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("Conflicts detected; no files were changed", result.stderr)
            self.assertEqual(owned_path.read_text(encoding="utf-8"), "user instructions\n")
            self.assertFalse((target / ".antness/install-manifest.json").exists())

    def test_symlinked_destination_parent_cannot_escape_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "project"
            outside = root / "outside"
            target.mkdir()
            outside.mkdir()
            (target / ".ai").symlink_to(outside, target_is_directory=True)
            result = subprocess.run(
                [str(INSTALLER), str(target), "--track", "linux", "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("parent symlink escapes install root", result.stderr)
            self.assertEqual(list(outside.iterdir()), [])

    def test_copy_install_is_idempotent_and_detects_user_edits(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            first = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue((target / "AGENTS.md").is_file())
            manifest = json.loads((target / ".antness/install-manifest.json").read_text())
            self.assertEqual(manifest["schema_version"], 1)

            second = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("unchanged", second.stdout)

            managed_file = target / ".ai/README.md"
            managed_file.write_text("user edit\n", encoding="utf-8")
            third = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(third.returncode, 2)
            self.assertEqual(managed_file.read_text(encoding="utf-8"), "user edit\n")

    def test_link_install_and_managed_update_keep_a_backup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.txt"
            source.write_text("first\n", encoding="utf-8")
            destination = root / "project" / "source.txt"
            install_root = root / "project"
            manifest = Path(".antness/install-manifest.json")

            operations, conflicts = install_environment.make_plan(
                install_root, [(source, destination, "source")], "link", manifest
            )
            self.assertFalse(conflicts)
            install_environment.apply_plan(install_root, operations, manifest, "test", [])
            self.assertTrue(destination.is_symlink())

            # Replan in copy mode after a previously managed link. The old link is
            # backed up, and the new regular file becomes the managed representation.
            source.write_text("second\n", encoding="utf-8")
            operations, conflicts = install_environment.make_plan(
                install_root, [(source, destination, "source")], "copy", manifest
            )
            self.assertFalse(conflicts)
            self.assertEqual(operations[0]["action"], "update")
            install_environment.apply_plan(install_root, operations, manifest, "test", [])
            self.assertFalse(destination.is_symlink())
            self.assertEqual(destination.read_text(encoding="utf-8"), "second\n")
            backups = list((install_root / ".antness/backups").rglob("source.txt"))
            self.assertEqual(len(backups), 1)
            self.assertTrue(backups[0].is_symlink())
            self.assertEqual(backups[0].resolve(), source.resolve())

    def test_backup_symlink_cannot_write_outside_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.txt"
            source.write_text("first\n", encoding="utf-8")
            install_root = root / "project"
            destination = install_root / "source.txt"
            manifest = Path(".antness/install-manifest.json")
            operations, conflicts = install_environment.make_plan(
                install_root, [(source, destination, "source")], "copy", manifest
            )
            self.assertFalse(conflicts)
            install_environment.apply_plan(install_root, operations, manifest, "test", [])

            source.write_text("updated\n", encoding="utf-8")
            outside = root / "outside"
            outside.mkdir()
            (install_root / ".antness/backups").symlink_to(outside, target_is_directory=True)
            operations, conflicts = install_environment.make_plan(
                install_root, [(source, destination, "source")], "copy", manifest
            )
            self.assertTrue(any("backup path escapes install root" in item for item in conflicts))
            self.assertEqual(destination.read_text(encoding="utf-8"), "first\n")
            self.assertEqual(list(outside.iterdir()), [])

    def test_source_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            secret = root / "private.txt"
            secret.write_text("do not install\n", encoding="utf-8")
            source_link = root / "skill-reference"
            source_link.symlink_to(secret)
            with self.assertRaisesRegex(install_environment.InstallError, "refusing symlink"):
                install_environment.add_tree([], source_link, root / "target", Path(".ai"))

    def test_dangling_source_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_link = root / "dangling"
            source_link.symlink_to(root / "missing")
            with self.assertRaisesRegex(install_environment.InstallError, "refusing symlink"):
                install_environment.add_tree([], source_link, root / "target", Path(".ai"))

    def test_failed_apply_rolls_back_files_created_earlier_in_batch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            install_root = root / "project"
            source_a = root / "a.txt"
            source_b = root / "b.txt"
            source_a.write_text("a\n", encoding="utf-8")
            source_b.write_text("b\n", encoding="utf-8")
            blocked_parent = install_root / "blocked"
            blocked_parent.parent.mkdir(parents=True)
            blocked_parent.write_text("not a directory\n", encoding="utf-8")
            manifest = Path(".antness/install-manifest.json")
            entries = [
                (source_a, install_root / "first.txt", "source"),
                (source_b, blocked_parent / "second.txt", "source"),
            ]
            operations, conflicts = install_environment.make_plan(
                install_root, entries, "copy", manifest
            )
            self.assertFalse(conflicts)
            changes = []
            with self.assertRaises(FileExistsError):
                install_environment.apply_plan(install_root, operations, manifest, "test", changes)
            install_environment.rollback_changes(changes)
            self.assertFalse((install_root / "first.txt").exists())
            self.assertFalse((install_root / ".antness/install-manifest.json").exists())

    def test_uninstall_preview_and_apply_remove_only_unchanged_managed_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "project"
            installed = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)
            unmanaged = target / "my-board-notes.txt"
            unmanaged.write_text("keep this file\n", encoding="utf-8")

            preview = subprocess.run(
                [str(INSTALLER), str(target), "--uninstall", "--dry-run"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertIn("remove", preview.stdout)
            self.assertTrue((target / ".ai/README.md").is_file())

            removed = subprocess.run(
                [str(INSTALLER), str(target), "--uninstall"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertFalse((target / ".ai/README.md").exists())
            self.assertEqual(unmanaged.read_text(encoding="utf-8"), "keep this file\n")
            manifest = json.loads(
                (target / ".antness/install-manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["files"], {})
            backups = list((target / ".antness/backups").rglob("README.md"))
            self.assertTrue(backups)

    def test_uninstall_preserves_modified_managed_files_and_does_not_partially_apply(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            installed = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)
            managed = target / ".ai/README.md"
            managed.write_text("local edit\n", encoding="utf-8")

            result = subprocess.run(
                [str(INSTALLER), str(target), "--uninstall"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("Modified managed files were preserved", result.stderr)
            self.assertEqual(managed.read_text(encoding="utf-8"), "local edit\n")
            self.assertTrue((target / "mcu/tools/README.md").exists())
            manifest = json.loads(
                (target / ".antness/install-manifest.json").read_text(encoding="utf-8")
            )
            self.assertIn(".ai/README.md", manifest["files"])

    def test_uninstall_rejects_manifest_path_traversal(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            manifest_path = Path(".antness/install-manifest.json")
            manifest_file = target / manifest_path
            manifest_file.parent.mkdir(parents=True)
            manifest_file.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "files": {"../outside.txt": {"installed": "sha256:" + "0" * 64}},
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(install_environment.InstallError, "unsafe managed path"):
                install_environment.uninstall_plan(target, manifest_path)

    def test_uninstall_rejects_windows_alternate_data_stream_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            manifest_path = Path(".antness/install-manifest.json")
            manifest_file = target / manifest_path
            manifest_file.parent.mkdir(parents=True)
            manifest_file.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "files": {"nested/notes.txt:stream": {"installed": "sha256:" + "0" * 64}},
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(install_environment.InstallError, "unsafe managed path"):
                install_environment.uninstall_plan(target, manifest_path)

    def test_uninstall_user_removes_only_entries_from_its_own_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "project"
            user_root = root / "user-ai"
            environment = dict(os.environ, AI_CONFIG_DIR=str(user_root))
            installed = subprocess.run(
                [str(INSTALLER), str(target), "--mode", "copy", "--user"],
                capture_output=True,
                text=True,
                check=False,
                env=environment,
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)
            managed_user_file = user_root / "roles/firmware-engineer.md"
            self.assertTrue(managed_user_file.is_file())

            removed = subprocess.run(
                [str(INSTALLER), str(target), "--uninstall", "--user"],
                capture_output=True,
                text=True,
                check=False,
                env=environment,
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertFalse(managed_user_file.exists())
            user_manifest = json.loads(
                (user_root / install_environment.MANIFEST_NAME).read_text(encoding="utf-8")
            )
            self.assertEqual(user_manifest["files"], {})

    def test_manifest_schema_version_must_be_an_integer(self):
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "manifest.json"
            manifest.write_text(json.dumps({"schema_version": True, "files": {}}), encoding="utf-8")
            with self.assertRaisesRegex(install_environment.InstallError, "Unsupported"):
                install_environment.load_manifest(manifest)

    def test_uninstall_failure_restores_earlier_removed_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            install_root = root / "project"
            source = root / "source.txt"
            source.write_text("managed content\n", encoding="utf-8")
            destination = install_root / "source.txt"
            manifest = Path(".antness/install-manifest.json")
            operations, conflicts = install_environment.make_plan(
                install_root, [(source, destination, "source")], "copy", manifest
            )
            self.assertFalse(conflicts)
            install_environment.apply_plan(install_root, operations, manifest, "test", [])
            removals, conflicts = install_environment.uninstall_plan(install_root, manifest)
            self.assertFalse(conflicts)
            blocked_parent = install_root / "blocked"
            blocked_parent.write_text("not a directory\n", encoding="utf-8")
            removals.append(
                {
                    "action": "remove",
                    "destination": blocked_parent / "second.txt",
                    "relative": "blocked/second.txt",
                    "installed": "sha256:" + "0" * 64,
                }
            )

            changes = []
            with self.assertRaises(install_environment.InstallError):
                install_environment.apply_uninstall_plan(install_root, manifest, removals, changes)
            install_environment.rollback_changes(changes)
            self.assertEqual(destination.read_text(encoding="utf-8"), "managed content\n")


if __name__ == "__main__":
    unittest.main()
