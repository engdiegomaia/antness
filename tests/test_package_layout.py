"""Checks the source-layout compatibility boundary and packaged resources."""

import json
import subprocess
import sys
import tempfile
import unittest
from importlib.resources import files
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import antness
from antness.cli.app import _find_mcu_build_adapter


class PackageLayoutTests(unittest.TestCase):
    def test_legacy_entry_point_uses_package_version(self):
        package_init = Path(__file__).parents[1] / "src" / "antness" / "__init__.py"
        spec = spec_from_file_location("package_init_check", package_init)
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(antness.VERSION, module.__version__)

    def test_branding_resources_are_available_from_package(self):
        resources = Path(__file__).parents[1] / "assets" / "branding"
        for name in ("logo-unicode.txt", "logo-ascii.txt"):
            with self.subTest(resource=name):
                self.assertTrue((resources / name).is_file())

    def test_contract_schemas_are_packaged_resources(self):
        self.assertTrue(
            (files("antness.schemas") / "operation_request.schema.json").is_file()
        )

    def test_source_checkout_keeps_legacy_mcu_adapter(self):
        self.assertIsNotNone(_find_mcu_build_adapter())

    def test_root_script_and_module_entrypoints_match(self):
        repository = Path(__file__).parents[1]
        root_script = repository / "antness.py"
        for arguments in (("--version",), ("--help",)):
            with self.subTest(arguments=arguments):
                legacy = subprocess.run(
                    [sys.executable, str(root_script), *arguments],
                    cwd=repository,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                module = subprocess.run(
                    [sys.executable, "-m", "antness", *arguments],
                    cwd=repository,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(legacy.returncode, module.returncode)
                self.assertEqual(legacy.stdout, module.stdout)
                self.assertEqual(legacy.stderr, module.stderr)

    def test_imported_compatibility_entrypoint_delegates_same_main(self):
        entrypoint = Path(__file__).parents[1] / "antness.py"
        spec = spec_from_file_location("antness_legacy_compat", entrypoint)
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        from antness.cli.app import main

        self.assertIs(module.main, main)

    def test_root_and_module_entrypoints_return_same_json_project_output(self):
        repository = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / ".antness" / "project.json"
            config.parent.mkdir()
            config.write_text(
                json.dumps({"schema_version": 1, "project": {"name": "compat"}, "tracks": {"mcu": {}}}),
                encoding="utf-8",
            )
            legacy = subprocess.run(
                [sys.executable, str(repository / "antness.py"), "project", "inspect", "--project", directory, "--format", "json"],
                cwd=repository,
                capture_output=True,
                text=True,
                check=False,
            )
            module = subprocess.run(
                [sys.executable, "-m", "antness", "project", "inspect", "--project", directory, "--format", "json"],
                cwd=repository,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(legacy.returncode, module.returncode)
        self.assertEqual(json.loads(legacy.stdout), json.loads(module.stdout))
        self.assertEqual(legacy.stderr, module.stderr)


if __name__ == "__main__":
    unittest.main()
