"""Host-only tests for the compatibility CLI application service."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from antness.cli import app


class CliAppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, *args):
        with (
            patch.object(sys, "argv", ["antness", *map(str, args)]),
            contextlib.redirect_stdout(self.stdout),
            contextlib.redirect_stderr(self.stderr),
        ):
            try:
                return app.main()
            except SystemExit as exc:
                return int(exc.code)

    def write_config(self, value):
        config = self.root / ".antness" / "project.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps(value), encoding="utf-8")
        return config

    def test_config_validation_accepts_build_and_workflow(self):
        config = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {"mcu": {"build": {"command": "make", "timeout": 10}}},
            "workflows": {"ci": [{"track": "mcu", "operation": "build"}]},
        }
        self.assertEqual(app.validate_config(config), [])
        self.assertEqual(app.validate_config([]), ["configuration: expected an object"])

    def test_device_reservation_cli_acquires_exclusive_lease_and_releases_it(self):
        self.write_config({
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {"mcu": {}},
            "targets": [{"target_id": "board-a", "kind": "board"}],
        })

        self.assertEqual(
            self.invoke("--project", self.root, "--format", "json", "device", "reserve", "board-a"), 0
        )
        reservation = json.loads(self.stdout.getvalue())["reservation"]
        self.assertEqual(reservation["status"], "active")

        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.assertEqual(
            self.invoke("--project", self.root, "--format", "json", "device", "reserve", "board-a"), 4
        )

        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.assertEqual(
            self.invoke(
                "--project", self.root, "--format", "json", "device", "release",
                reservation["reservation_id"],
            ), 0
        )
        self.assertEqual(json.loads(self.stdout.getvalue())["status"], "released")

    def test_config_validation_rejects_unknown_track_and_bad_working_directory(self):
        config = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {"other": {}},
        }
        errors = app.validate_config(config)
        self.assertTrue(any("unsupported track(s)" in error for error in errors))
        invalid_build = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {"mcu": {"build": {"command": "make", "working_directory": "/tmp"}}},
        }
        errors = app.validate_config(invalid_build)
        self.assertTrue(any("working_directory" in error for error in errors))
        invalid_workflow = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {"mcu": {"build": {"command": "make"}}},
            "workflows": {"ci": [{"track": "other", "operation": "test"}]},
        }
        errors = app.validate_config(invalid_workflow)
        self.assertTrue(any("workflows.ci[0].track" in error for error in errors))
        invalid_version = dict(config, schema_version=4)
        self.assertTrue(any("schema_version" in error for error in app.validate_config(invalid_version)))

    def test_config_validation_rejects_invalid_process_environment_and_bounds(self):
        config = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {
                "mcu": {
                    "build": {
                        "command": "make",
                        "timeout": True,
                        "environment": {"BAD=KEY": "value"},
                        "inherit_environment": "yes",
                        "max_output_bytes": 20_000_001,
                    }
                }
            },
        }

        errors = app.validate_config(config)

        self.assertTrue(any("timeout" in error for error in errors))
        self.assertTrue(any("environment" in error for error in errors))
        self.assertTrue(any("inherit_environment" in error for error in errors))
        self.assertTrue(any("max_output_bytes" in error for error in errors))

    def test_config_validation_rejects_absolute_evidence_directory(self):
        config = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "tracks": {"mcu": {}},
            "evidence": {"directory": "/tmp/outside-project"},
        }

        self.assertTrue(any("evidence.directory" in error for error in app.validate_config(config)))

    def test_detect_reports_supported_project_markers(self):
        (self.root / "prj.conf").touch()
        (self.root / "conf").mkdir()
        (self.root / "conf/local.conf").touch()
        result = app.detect(self.root)
        self.assertEqual(result["tracks"], ["mcu", "linux"])
        self.assertIn("zephyr", result["frameworks"])
        self.assertIn("yocto", result["frameworks"])

    def test_redact_removes_common_secret_values(self):
        self.assertEqual(app.redact("token=abc123 password: topsecret"),
                         "token=[REDACTED] password: [REDACTED]")

    def test_project_inspection_json_and_doctor_status(self):
        (self.root / "prj.conf").touch()
        code = self.invoke("--project", self.root, "--format", "json", "project", "inspect")
        self.assertEqual(code, 0)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["tracks"], ["mcu"])
        self.assertEqual(set(result), {"project", "tracks", "frameworks"})

        self.stdout = io.StringIO()
        code = self.invoke("--project", self.root, "--format", "json", "doctor")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.stdout.getvalue())["status"], "ok")

    def test_init_preview_apply_and_conflict(self):
        (self.root / "prj.conf").touch()
        code = self.invoke("--project", self.root, "--format", "json", "init")
        self.assertEqual(code, 0)
        self.assertFalse((self.root / ".antness").exists())

        self.stdout = io.StringIO()
        code = self.invoke("--project", self.root, "--format", "json", "init", "--apply")
        self.assertEqual(code, 0)
        config = self.root / ".antness" / "project.json"
        self.assertTrue(config.is_file())

        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.assertEqual(self.invoke("--project", self.root, "init", "--apply"), 4)
        self.assertIn("Refusing to overwrite", self.stderr.getvalue())

    def test_init_apply_refuses_escaping_antness_symlink_without_external_write(self):
        outside_temp = tempfile.TemporaryDirectory()
        self.addCleanup(outside_temp.cleanup)
        outside = Path(outside_temp.name)
        try:
            (self.root / ".antness").symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"directory symlinks unavailable: {error}")

        code = self.invoke("--project", self.root, "--format", "json", "init", "--apply")

        self.assertEqual(code, 4)
        self.assertFalse((outside / "project.json").exists())
        self.assertIn("Refusing to overwrite", self.stdout.getvalue())

    def test_init_apply_reports_when_safe_directory_creation_is_unavailable(self):
        (self.root / ".antness").mkdir()

        with patch("antness.application.projects.os.open"):
            code = self.invoke("--project", self.root, "--format", "json", "init", "--apply")

        self.assertEqual(code, 4)
        self.assertFalse((self.root / ".antness" / "project.json").exists())
        self.assertIn("descriptor-relative", self.stdout.getvalue())

    def test_build_runs_vector_command_and_writes_evidence(self):
        (self.root / "prj.conf").touch()
        command = f'{sys.executable} -c "print(\'token=redact-me\')"'
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
        })
        code = self.invoke("--project", self.root, "--track", "mcu", "--format", "json", "build")
        self.assertEqual(code, 0)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["validated_on"], "host")
        log = (self.root / result["log"]).read_text(encoding="utf-8")
        _, output = log.split("\n", 1)
        self.assertIn("[REDACTED]", output)
        self.assertNotIn("redact-me", output)

    def test_wrong_owner_local_configuration_blocks_build_before_process_execution(self):
        (self.root / "prj.conf").touch()
        marker = self.root / "should-not-run.txt"
        command = f'{sys.executable} -c "from pathlib import Path; Path(\'{marker}\').touch()"'
        self.write_config(
            {
                "schema_version": 1,
                "project": {"name": self.root.name},
                "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
            }
        )
        local_path = self.root / ".antness" / "local.json"
        local_path.write_text('{"board":"wrong-layer"}', encoding="utf-8")

        code = self.invoke("--project", self.root, "--track", "mcu", "build")

        self.assertEqual(code, 4)
        self.assertFalse(marker.exists())
        self.assertIn("project fact belongs in project.json", self.stderr.getvalue())

    def test_unsupported_project_schema_blocks_build_without_traceback(self):
        (self.root / "prj.conf").touch()
        marker = self.root / "should-not-run.txt"
        command = f'{sys.executable} -c "from pathlib import Path; Path(\'{marker}\').touch()"'
        self.write_config(
            {
                "schema_version": 2,
                "project": {"name": self.root.name},
                "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
            }
        )

        code = self.invoke("--project", self.root, "--track", "mcu", "build")

        self.assertEqual(code, 4)
        self.assertFalse(marker.exists())
        self.assertIn("project.json migration failed", self.stderr.getvalue())
        self.assertNotIn("Traceback", self.stderr.getvalue())

    def test_configured_text_build_streams_redacted_output(self):
        (self.root / "prj.conf").touch()
        command = f'{sys.executable} -c "print(\'token=stream-secret\')"'
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
        })

        code = self.invoke("--project", self.root, "--track", "mcu", "build")

        self.assertEqual(code, 0)
        output = self.stdout.getvalue()
        self.assertIn("token=[REDACTED]", output)
        self.assertNotIn("stream-secret", output)
        self.assertIn("ok: mcu build", output)

    def test_configured_nonzero_process_code_is_preserved_in_evidence(self):
        (self.root / "prj.conf").touch()
        command = f'{sys.executable} -c "raise SystemExit(7)"'
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
        })

        code = self.invoke("--project", self.root, "--track", "mcu", "--format", "json", "build")

        self.assertEqual(code, 1)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["returncode"], 7)
        self.assertEqual(result["exit_code"], 7)

    def test_evidence_path_escape_is_rejected_before_process_execution(self):
        (self.root / "prj.conf").touch()
        marker = self.root / "should-not-exist.txt"
        command = f'{sys.executable} -c "from pathlib import Path; Path(\'{marker}\').touch()"'
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
            "evidence": {"directory": "../outside-project"},
        })

        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "build"), 4)
        self.assertFalse(marker.exists())
        self.assertIn("evidence.directory escapes", self.stderr.getvalue())

    def test_build_missing_track_configuration_and_adapter(self):
        (self.root / "prj.conf").touch()
        self.write_config({"schema_version": 1, "project": {"name": self.root.name}, "tracks": {"mcu": {}}})
        with patch.object(app, "_find_mcu_build_adapter", return_value=None):
            self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "build"), 5)
        self.assertIn("not installed", self.stderr.getvalue())

    def test_legacy_mcu_build_adapter_uses_executor_and_keeps_json_clean(self):
        (self.root / "prj.conf").touch()
        self.write_config({"schema_version": 1, "project": {"name": self.root.name}, "tracks": {"mcu": {}}})
        adapter = self.root / "fake-build-adapter.py"
        adapter.write_text("print('token=adapter-secret')\n", encoding="utf-8")
        with patch.object(app, "_find_mcu_build_adapter", return_value=adapter):
            code = self.invoke("--project", self.root, "--track", "mcu", "--format", "json", "build")

        self.assertEqual(code, 0)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["validated_on"], "host")
        self.assertIn("token=[REDACTED]", result["stdout"])
        self.assertNotIn("adapter-secret", self.stdout.getvalue())

    def test_configured_build_error_and_escaping_working_directory_fail_closed(self):
        (self.root / "prj.conf").touch()
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": "missing-antness-build-command", "timeout": 5}}},
        })
        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "build"), 4)

        self.stderr = io.StringIO()
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": "make", "working_directory": "../escape"}}},
        })
        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "build"), 4)
        self.assertIn("escapes the project", self.stderr.getvalue())

    def test_timeout_result_and_failed_report(self):
        (self.root / "prj.conf").touch()
        command = f'{sys.executable} -c "import time; time.sleep(2)"'
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": command, "timeout": 1}}},
        })
        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "--format", "json", "build"), 1)
        result = json.loads(self.stdout.getvalue())
        self.assertEqual(result["status"], "timeout")
        self.stdout = io.StringIO()
        self.assertEqual(self.invoke("--project", self.root, "--format", "json", "report"), 1)

    def test_workflow_executes_only_configured_host_command(self):
        (self.root / "prj.conf").touch()
        command = f'{sys.executable} -c "print(\'workflow-ok\')"'
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": command, "timeout": 5}}},
            "workflows": {"compile": [{"track": "mcu", "operation": "build"}]},
        })
        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "--format", "json",
                                     "workflow", "run", "compile"), 0)
        workflow = json.loads(self.stdout.getvalue())
        self.assertEqual(workflow["status"], "ok")
        self.assertEqual(workflow["steps"][0]["status"], "ok")

    def test_report_requires_and_reads_evidence(self):
        self.assertEqual(self.invoke("--project", self.root, "report"), 4)
        self.stderr = io.StringIO()
        result_dir = self.root / ".antness" / "results"
        result_dir.mkdir(parents=True)
        (result_dir / "001.json").write_text(json.dumps({
            "status": "ok", "track": "mcu", "operation": "build", "validated_on": "host",
            "result_file": ".antness/results/001.json",
        }), encoding="utf-8")
        self.stdout = io.StringIO()
        self.assertEqual(self.invoke("--project", self.root, "--format", "json", "report"), 0)
        self.assertEqual(json.loads(self.stdout.getvalue())["operation"], "build")

    def test_workflow_plan_and_missing_name(self):
        self.write_config({
            "schema_version": 1,
            "project": {"name": self.root.name},
            "tracks": {"mcu": {"build": {"command": "make"}}},
            "workflows": {"compile": [{"track": "mcu", "operation": "build"}]},
        })
        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "workflow", "run", "unknown"), 4)
        self.stderr = io.StringIO()
        self.stdout = io.StringIO()
        self.assertEqual(self.invoke("--project", self.root, "--track", "mcu", "--format", "json",
                                     "workflow", "run", "compile", "--dry-run"), 0)
        plan = json.loads(self.stdout.getvalue())
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["validated_on"], "host")


if __name__ == "__main__":
    unittest.main()
