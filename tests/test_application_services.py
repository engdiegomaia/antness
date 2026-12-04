"""Host-only contracts for project application services."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from antness.application.operations import run_operation
from antness.application.projects import diagnose_project, initialize_project, inspect_project


class ProjectApplicationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_inspect_returns_project_facts_and_missing_configuration(self) -> None:
        (self.root / "prj.conf").touch()

        result = inspect_project(self.root)

        self.assertEqual(result["project"], self.root.name)
        self.assertEqual(result["tracks"], ["mcu"])
        self.assertEqual(result["configuration_errors"], [".antness/project.json is missing"])
        self.assertNotIn("configuration", result)

    def test_inspection_validates_all_layers_without_rewriting_legacy_files(self) -> None:
        config_dir = self.root / ".antness"
        config_dir.mkdir()
        (config_dir / "project.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "project": {"name": "sample"},
                    "tracks": {"mcu": {}},
                }
            ),
            encoding="utf-8",
        )
        local_path = config_dir / "local.json"
        state_path = config_dir / "state.json"
        local_path.write_text('{"tools":{"west_exe":"/opt/west"}}', encoding="utf-8")
        state_path.write_text('{"build":{"last_target":"board-1"}}', encoding="utf-8")
        before = (local_path.read_bytes(), state_path.read_bytes())

        result = inspect_project(self.root)

        self.assertEqual(result["configuration_errors"], [])
        self.assertNotIn("configuration_error", result)
        self.assertEqual((local_path.read_bytes(), state_path.read_bytes()), before)

    def test_inspection_rejects_wrong_owner_values_from_local_layer(self) -> None:
        config_dir = self.root / ".antness"
        config_dir.mkdir()
        (config_dir / "project.json").write_text(
            json.dumps({"schema_version": 1, "project": {"name": "sample"}, "tracks": {}}),
            encoding="utf-8",
        )
        (config_dir / "local.json").write_text('{"board":"wrong-layer"}', encoding="utf-8")

        result = inspect_project(self.root)

        self.assertIn("configuration_error", result)
        self.assertIn("project fact belongs in project.json", result["configuration_error"])

    def test_inspection_converts_deeply_nested_local_json_to_configuration_error(self) -> None:
        config_dir = self.root / ".antness"
        config_dir.mkdir()
        (config_dir / "project.json").write_text(
            json.dumps({"schema_version": 1, "project": {"name": "sample"}, "tracks": {}}),
            encoding="utf-8",
        )
        (config_dir / "local.json").write_text(
            "{" + '"nested":[' * 1100 + "0" + "]" * 1100 + "}", encoding="utf-8"
        )

        result = inspect_project(self.root)

        self.assertIn("configuration_error", result)
        self.assertIn("cannot parse configuration file local.json", result["configuration_error"])

    def test_initialize_preview_does_not_write_and_apply_refuses_conflict(self) -> None:
        (self.root / "sdkconfig").touch()

        preview = initialize_project(self.root)

        self.assertEqual(preview["proposed_configuration"]["tracks"], {"mcu": {}})
        self.assertEqual(preview["risk"], "R0")
        self.assertTrue(preview["policy_revision"].startswith("sha256:"))
        config_path = self.root / ".antness" / "project.json"
        self.assertFalse(config_path.exists())

        applied = initialize_project(self.root, apply=True)
        self.assertEqual(applied["created"], str(config_path))
        self.assertEqual(json.loads(config_path.read_text(encoding="utf-8")), preview["proposed_configuration"])
        self.assertEqual(applied["risk"], "R1")
        self.assertEqual(applied["policy_revision"], preview["policy_revision"])
        self.assertIn("conflict", initialize_project(self.root, apply=True))

    def test_initialization_policy_failure_happens_before_writing(self) -> None:
        with (
            patch("antness.application.projects.classify_local_operation", side_effect=ValueError("denied")),
            self.assertRaisesRegex(ValueError, "denied"),
        ):
            initialize_project(self.root, apply=True)

        self.assertFalse((self.root / ".antness").exists())

    def test_build_policy_rejects_invalid_track_before_process_or_evidence(self) -> None:
        config = {
            "tracks": {
                "other": {
                    "build": {"command": "touch should-not-run", "working_directory": ".", "timeout": 5}
                }
            }
        }
        with self.assertRaisesRegex(ValueError, "unsupported value"):
            run_operation(self.root, config, "other", "build", None)

        self.assertFalse((self.root / "should-not-run").exists())
        self.assertFalse((self.root / ".antness" / "results").exists())

    def test_unregistered_build_operation_fails_before_evidence_directory_creation(self) -> None:
        config = {"tracks": {"mcu": {"flash": {"command": "touch should-not-run"}}}}
        with self.assertRaisesRegex(ValueError, "unregistered operation"):
            run_operation(self.root, config, "mcu", "flash", None)

        self.assertFalse((self.root / "should-not-run").exists())
        self.assertFalse((self.root / ".antness" / "results").exists())

    def test_initialize_apply_refuses_escaping_or_dangling_config_directory_symlinks(self) -> None:
        outside_temp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_temp.cleanup)
        outside = Path(outside_temp.name)
        try:
            (self.root / ".antness").symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"directory symlinks unavailable: {error}")

        result = initialize_project(self.root, apply=True)

        self.assertIn("conflict", result)
        self.assertFalse((outside / "project.json").exists())

        (self.root / ".antness").unlink()
        (self.root / ".antness").symlink_to(outside / "missing", target_is_directory=True)
        result = initialize_project(self.root, apply=True)
        self.assertIn("conflict", result)
        self.assertFalse((outside / "missing").exists())

    def test_initialize_apply_fails_closed_without_safe_directory_relative_creation(self) -> None:
        (self.root / ".antness").mkdir()

        with patch("antness.application.projects.os.open"):
            result = initialize_project(self.root, apply=True)

        self.assertIn("conflict", result)
        self.assertIn("descriptor-relative", result["conflict_reason"])
        self.assertFalse((self.root / ".antness" / "project.json").exists())

    def test_diagnostics_are_deterministic_about_tools_and_incomplete_projects(self) -> None:
        with patch("antness.application.projects.shutil.which", return_value=None):
            result = diagnose_project(self.root)

        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["tools"], {name: None for name in ("python3", "west", "idf.py", "bitbake", "cmake", "pytest")})
        self.assertEqual(result["configuration_errors"], [])


if __name__ == "__main__":
    unittest.main()
