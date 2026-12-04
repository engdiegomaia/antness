"""Coverage for the shared runtime contracts and deterministic local discovery."""

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / "runtime"))

from antness_runtime import bootstrap, config, discover, proc, result


class BootstrapTests(unittest.TestCase):
    def test_finds_runtime_from_a_nested_tool_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            start = root / "mcu" / "tools" / "probe"
            start.mkdir(parents=True)
            runtime = root / "shared" / "runtime" / "antness_runtime"
            runtime.mkdir(parents=True)
            (runtime / "__init__.py").touch()
            with patch.object(sys, "path", []):
                self.assertEqual(bootstrap.add_runtime_to_path(start), root)
                self.assertIn(str(root / "shared" / "runtime"), sys.path)

    def test_missing_runtime_fails_with_actionable_message(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            self.assertRaisesRegex(SystemExit, "cannot find shared/runtime"),
        ):
            bootstrap.add_runtime_to_path(Path(temp))


class DiscoveryTests(unittest.TestCase):
    def test_which_tool_prefers_path_then_extra_directory(self):
        with patch.object(discover.shutil, "which", return_value="/usr/bin/tool"):
            self.assertEqual(discover.which_tool("tool"), "/usr/bin/tool")
        with tempfile.TemporaryDirectory() as temp:
            tool = Path(temp) / "probe"
            tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            tool.chmod(0o755)
            with patch.object(discover.shutil, "which", return_value=None):
                self.assertEqual(discover.which_tool("probe", [temp]), str(tool))
                tool.chmod(0o644)
                self.assertIsNone(discover.which_tool("probe", [temp]))

    def test_windows_jlink_search_uses_known_install_path(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            expected = base / "SEGGER" / "JLink"
            expected.mkdir(parents=True)
            tool = expected / "JLink.exe"
            tool.write_text("", encoding="utf-8")
            tool.chmod(0o755)
            with (
                patch.object(discover, "IS_WINDOWS", True),
                patch.dict(os.environ, {"ProgramFiles": temp}),
                patch.object(discover.shutil, "which", return_value=None),
            ):
                self.assertEqual(discover.which_tool("JLink.exe"), str(tool))

    def test_legacy_uart_filter(self):
        self.assertTrue(discover._is_legacy_uart(SimpleNamespace(device="/dev/ttyS4", vid=None, pid=None)))
        self.assertFalse(discover._is_legacy_uart(SimpleNamespace(device="/dev/ttyUSB0", vid=None, pid=None)))
        self.assertFalse(discover._is_legacy_uart(SimpleNamespace(device="/dev/ttyS4", vid=1, pid=2)))

    def test_pyserial_metadata_is_preserved_and_legacy_uart_skipped(self):
        ports = types.ModuleType("serial.tools.list_ports")
        ports.comports = lambda: [
            SimpleNamespace(device="/dev/ttyS0", vid=None, pid=None),
            SimpleNamespace(device="/dev/ttyUSB7", description="USB probe", manufacturer="Acme",
                            serial_number="SN7", vid=0x1234, pid=0x5678),
        ]
        tools = types.ModuleType("serial.tools")
        tools.list_ports = ports
        serial = types.ModuleType("serial")
        serial.__path__ = []
        serial.tools = tools
        with patch.dict(sys.modules, {"serial": serial, "serial.tools": tools,
                                      "serial.tools.list_ports": ports}):
            found = discover.list_serial_ports()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["source"], "pyserial")
        self.assertEqual(found[0]["vid_pid"], "1234:5678")
        self.assertEqual(found[0]["serial_number"], "SN7")

    def test_by_id_fallback_and_stable_id_match(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            device = root / "ttyUSB9"
            device.touch()
            link = root / "usb-Acme_Probe"
            link.symlink_to(device)
            original_is_dir = Path.is_dir
            original_iterdir = Path.iterdir

            def is_dir(path):
                return str(path) == "/dev/serial/by-id" or original_is_dir(path)

            def iterdir(path):
                if str(path) == "/dev/serial/by-id":
                    return iter([link])
                return original_iterdir(path)

            original_import = __import__

            def import_without_serial(name, *args, **kwargs):
                if name == "serial.tools":
                    raise ImportError("pyserial unavailable in this test")
                return original_import(name, *args, **kwargs)

            with (
                patch("builtins.__import__", side_effect=import_without_serial),
                patch.object(Path, "is_dir", is_dir),
                patch.object(Path, "iterdir", iterdir),
            ):
                found = discover.list_serial_ports()
                self.assertEqual(discover._stable_id_for(str(device)), str(link))
            self.assertEqual(found[0]["source"], "by-id")
            self.assertEqual(found[0]["device"], str(device))

    def test_unstable_device_glob_fallback(self):
        original_import = __import__

        def import_without_serial(name, *args, **kwargs):
            if name == "serial.tools":
                raise ImportError("pyserial unavailable in this test")
            return original_import(name, *args, **kwargs)

        def fake_glob(path, pattern):
            if str(path) == "/dev" and pattern == "ttyUSB*":
                return [Path("/dev/ttyUSB3")]
            return []

        with (
            patch("builtins.__import__", side_effect=import_without_serial),
            patch.object(Path, "is_dir", return_value=False),
            patch.object(Path, "glob", fake_glob),
        ):
            found = discover.list_serial_ports()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["source"], "glob")
        self.assertEqual(found[0]["stable_id"], "")

    def test_port_fallback_and_resolution_do_not_guess(self):
        fake_ports = [
            {"device": "/dev/ttyUSB0", "stable_id": "usb:one", "description": "first"},
            {"device": "/dev/ttyUSB1", "stable_id": "usb:two", "description": "second"},
        ]
        with patch.object(discover, "list_serial_ports", return_value=fake_ports):
            self.assertIsNone(discover.resolve_serial_port(None)["resolved"])
            self.assertEqual(discover.resolve_serial_port("usb:two")["resolved"], "/dev/ttyUSB1")
            self.assertEqual(discover.resolve_serial_port("first")["resolved"], "/dev/ttyUSB0")
            self.assertIsNone(discover.resolve_serial_port("missing")["resolved"])
        with patch.object(discover, "list_serial_ports", return_value=fake_ports[:1]):
            self.assertEqual(discover.resolve_serial_port(None)["resolved"], "/dev/ttyUSB0")
        with patch.object(discover, "list_serial_ports", return_value=[]):
            self.assertIn("no serial devices", discover.resolve_serial_port(None)["error"])


class ProcessTests(unittest.TestCase):
    def test_run_preserves_success_output_environment_and_stdin(self):
        completed = proc.run(
            [sys.executable, "-c", "import os,sys; print(os.environ['ANTNESS_TEST']); print(sys.stdin.read())"],
            env={"ANTNESS_TEST": "present"}, stdin_text="input-data",
        )
        self.assertTrue(completed.ok)
        self.assertIn("present", completed.stdout)
        self.assertIn("input-data", completed.stdout)
        self.assertIn("-c", completed.as_details()["command"])

    def test_run_returns_nonzero_result_and_tail(self):
        completed = proc.run([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)"])
        self.assertFalse(completed.ok)
        self.assertEqual(completed.returncode, 7)
        self.assertIn("err", completed.tail())
        self.assertEqual(completed.as_details(full_output=True)["output"], completed.stdout + completed.stderr)

    def test_timeout_and_missing_executable_are_structured(self):
        timed_out = proc.run([sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.02)
        self.assertTrue(timed_out.timed_out)
        self.assertEqual(timed_out.returncode, 124)
        missing = proc.run(["antness-command-that-does-not-exist"])
        self.assertEqual(missing.returncode, 127)
        self.assertIn("executable not found", missing.stderr)

    def test_capture_is_bounded(self):
        with patch.object(proc, "MAX_CAPTURE", 12):
            completed = proc.run([sys.executable, "-c", "print('x' * 100)"])
        self.assertLessEqual(len(completed.stdout), 12)


class ConfigurationEdgeTests(unittest.TestCase):
    def test_find_workspace_uses_antness_git_and_agents_markers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            nested = root / "a" / "b"
            nested.mkdir(parents=True)
            (root / ".antness").mkdir()
            self.assertEqual(config.find_workspace(nested), root)
            (root / ".antness").rmdir()
            (root / ".git").mkdir()
            self.assertEqual(config.find_workspace(nested), root)
            (root / ".git").rmdir()
            (root / "AGENTS.md").touch()
            self.assertEqual(config.find_workspace(nested), root)

    def test_read_rejects_invalid_and_non_object_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(config.ConfigError):
                config._read(path)
            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(config.ConfigError, "JSON object"):
                config._read(path)
            path.write_text("", encoding="utf-8")
            self.assertEqual(config._read(path), {})

    def test_resolver_layers_provenance_tool_and_writeback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            root.joinpath(".antness").mkdir()
            project = {"build": {"board": "project", "openocd_exe": "/project/tool"}}
            local = {"build": {"tool": "/local/tool"}}
            state = {"build": {"fallback": "state", "tool2": "/state/tool"}}
            for path, data in ((config.project_config_path(root), project),
                               (config.local_config_path(root), local),
                               (config.state_path(root), state)):
                path.write_text(json.dumps(data), encoding="utf-8")
            resolver = config.Resolver("build", workspace=root)
            self.assertEqual(resolver.resolve("fallback", layers=("state", "default")), "state")
            self.assertEqual(resolver.resolve_tool("tool", cli="/cli/tool"), "/cli/tool")
            self.assertEqual(resolver.resolve_tool("tool2"), "/state/tool")
            with patch.object(discover, "which_tool", return_value="/path/tool"):
                self.assertEqual(resolver.resolve_tool("tool3", candidates=["make"]), "/path/tool")
            resolver.remember_project(board="confirmed")
            resolver.commit(state={"last_build": "ok"})
            self.assertEqual(json.loads(config.project_config_path(root).read_text())["build"]["board"], "confirmed")
            self.assertEqual(json.loads(config.state_path(root).read_text())["build"]["last_build"], "ok")

    def test_operation_mode_uses_environment_then_local_and_defaults_safely(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".antness").mkdir()
            (config.local_config_path(root)).write_text(json.dumps({"probe": {"operation_mode": 3}}))
            resolver = config.Resolver("probe", workspace=root)
            self.assertEqual(resolver.operation_mode, 3)
            with patch.dict(os.environ, {"EMBEDDED_AGENTIC_OPERATION_MODE": "1"}):
                self.assertEqual(resolver.operation_mode, 1)
            with patch.dict(os.environ, {"EMBEDDED_AGENTIC_OPERATION_MODE": "invalid"}):
                self.assertEqual(resolver.operation_mode, 2)


class ResultTests(unittest.TestCase):
    def test_optional_fields_and_human_rendering(self):
        item = result.Result(
            status="ok", action="build", summary="done", backend="cmake", risk="R1",
            details={"count": 2, "nested": [1]}, warnings=["warning"],
            next_steps=["inspect"], duration_ms=4, parameter_context={"board": "project"},
        )
        data = item.to_dict()
        self.assertEqual(data["backend"], "cmake")
        self.assertEqual(data["warnings"], ["warning"])
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result._human(item)
        self.assertIn("backend: cmake", stdout.getvalue())
        self.assertIn("warn: warning", stderr.getvalue())
        self.assertIn("board<-project", stderr.getvalue())

    def test_all_unknown_statuses_fail_closed(self):
        unknown = result.Result(status="unrecognized", action="x", summary="x")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(result.emit(unknown), 1)
        for status, expected in (("ok", 0), ("confirmation_required", 3), ("blocked", 4), ("error", 1)):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(result.emit(result.Result(status=status, action="x", summary="x"), as_json=False), expected)

    def test_timer_records_elapsed_duration(self):
        with result.Timer() as timer:
            time.sleep(0.001)
        self.assertIsNotNone(timer.ms)
        self.assertGreaterEqual(timer.ms or 0, 0)


if __name__ == "__main__":
    unittest.main()
