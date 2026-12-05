from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import replace
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from antness.plugins import PluginAuthorization, PluginError, PluginManifest, PluginRegistry
from antness.plugins import registry as plugin_registry


def manifest_data(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "schema_version": "1.0",
        "plugin_id": "demo-plugin",
        "display_name": "Demo Plugin",
        "version": "1.2.3",
        "api_min_version": "1.0.0",
        "api_max_version_exclusive": "2.0.0",
        "capabilities": ["project.inspect"],
        "required_dependencies": [],
        "supported_platforms": ["any"],
    }
    value.update(overrides)
    return value


class FakeDistribution:
    def __init__(self, contents: str) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.metadata = {"Name": "demo-plugin-dist"}
        self.version = "1.2.3"
        self.contents = contents
        self.manifest_path = self.root / "antness_plugins" / "demo-plugin.json"
        self.manifest_path.parent.mkdir(parents=True)
        self.manifest_path.write_text(contents, encoding="utf-8")
        self.files = ["antness_plugins/demo-plugin.json"]

    def locate_file(self, filename: str) -> Path:
        return self.root / filename


class FakeEntryPoint:
    group = "antness.plugins.v1"
    value = "demo_plugin:factory"

    def __init__(self, name: str, distribution: FakeDistribution, factory: Any = None) -> None:
        self.name = name
        self.dist = distribution
        self.factory = factory
        self.load_count = 0

    def load(self) -> Any:
        self.load_count += 1
        return self.factory


class FakeEntryPoints(list[FakeEntryPoint]):
    def select(self, *, group: str) -> FakeEntryPoints:
        return FakeEntryPoints(entry for entry in self if entry.group == group)


class FakePlugin:
    def __init__(self, manifest: PluginManifest) -> None:
        self.manifest = manifest


def install_fake_entry_point(monkeypatch: pytest.MonkeyPatch, entry_point: FakeEntryPoint) -> None:
    monkeypatch.setattr(plugin_registry.metadata, "entry_points", lambda: FakeEntryPoints([entry_point]))


def authorize(entry_point: FakeEntryPoint) -> dict[str, PluginAuthorization]:
    return {
        entry_point.name: PluginAuthorization(
            distribution_name=entry_point.dist.metadata["Name"],
            distribution_version=entry_point.dist.version,
            entry_point_value=entry_point.value,
            manifest_sha256=hashlib.sha256(entry_point.dist.contents.encode("utf-8")).hexdigest(),
        )
    }


def test_manifest_requires_valid_versioned_contract() -> None:
    manifest = PluginManifest.model_validate(manifest_data())

    assert manifest.schema_version == "1.0"
    assert manifest.plugin_id == "demo-plugin"
    with pytest.raises(ValidationError, match="api_min_version"):
        PluginManifest.model_validate(manifest_data(api_min_version="2.0.0"))
    with pytest.raises(ValidationError, match="string_pattern_mismatch"):
        PluginManifest.model_validate(manifest_data(version="1.2"))
    with pytest.raises(ValidationError, match="unique"):
        PluginManifest.model_validate(manifest_data(capabilities=["project.inspect", "project.inspect"]))


def test_plugin_manifest_schema_matches_source_and_packaged_resources() -> None:
    root = Path(__file__).parents[1]
    schema = PluginManifest.model_json_schema(mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    checked_in = json.loads((root / "schemas/contracts/plugin_manifest.schema.json").read_text(encoding="utf-8"))
    packaged = json.loads((root / "src/antness/schemas/plugin_manifest.schema.json").read_text(encoding="utf-8"))

    assert checked_in == schema
    assert packaged == schema
    assert schema["additionalProperties"] is False


def test_discovery_reads_manifest_without_loading_plugin_code(monkeypatch: pytest.MonkeyPatch) -> None:
    distribution = FakeDistribution(json.dumps(manifest_data()))
    entry_point = FakeEntryPoint("demo-plugin", distribution)
    install_fake_entry_point(monkeypatch, entry_point)

    plugins = PluginRegistry().discover()

    assert len(plugins) == 1
    assert plugins[0].manifest.plugin_id == "demo-plugin"
    assert plugins[0].distribution_name == "demo-plugin-dist"
    assert not hasattr(plugins[0], "entry_point")
    assert distribution.manifest_path.is_file()
    assert entry_point.load_count == 0


def test_load_requires_explicit_authorization_before_entry_point_load(monkeypatch: pytest.MonkeyPatch) -> None:
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data())))
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match="not authorized"):
        PluginRegistry().load("demo-plugin")

    assert entry_point.load_count == 0


@pytest.mark.parametrize(
    "manifest_overrides,platform,error",
    [
        ({"api_min_version": "2.0.0", "api_max_version_exclusive": "3.0.0"}, "linux", "does not support"),
        ({"supported_platforms": ["win32"]}, "linux", "does not support platform"),
    ],
)
def test_load_checks_api_and_platform_before_import(
    monkeypatch: pytest.MonkeyPatch,
    manifest_overrides: dict[str, object],
    platform: str,
    error: str,
) -> None:
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data(**manifest_overrides))))
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match=error):
        PluginRegistry(authorize(entry_point), platform=platform).load("demo-plugin")

    assert entry_point.load_count == 0


def test_load_checks_required_distributions_before_import(monkeypatch: pytest.MonkeyPatch) -> None:
    entry_point = FakeEntryPoint(
        "demo-plugin",
        FakeDistribution(json.dumps(manifest_data(required_dependencies=["missing-dependency"]))),
    )
    install_fake_entry_point(monkeypatch, entry_point)

    def missing_distribution(_name: str) -> None:
        raise metadata.PackageNotFoundError

    monkeypatch.setattr(plugin_registry.metadata, "distribution", missing_distribution)
    with pytest.raises(PluginError, match="missing required distributions"):
        PluginRegistry(authorize(entry_point), platform="linux").load("demo-plugin")

    assert entry_point.load_count == 0


def test_authorized_load_returns_plugin_with_matching_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = PluginManifest.model_validate(manifest_data())
    plugin = FakePlugin(manifest)
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data())), lambda: plugin)
    install_fake_entry_point(monkeypatch, entry_point)

    loaded = PluginRegistry(authorize(entry_point), platform="linux").load("demo-plugin")

    assert loaded is plugin
    assert entry_point.load_count == 1


@pytest.mark.parametrize(
    "pin_field,pin_value",
    [
        ("distribution_name", "replacement-distribution"),
        ("distribution_version", "9.9.9"),
        ("entry_point_value", "replacement_plugin:factory"),
        ("manifest_sha256", "0" * 64),
    ],
)
def test_load_requires_exact_authorized_distribution_pin(
    monkeypatch: pytest.MonkeyPatch, pin_field: str, pin_value: str
) -> None:
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data())))
    install_fake_entry_point(monkeypatch, entry_point)
    original_pin = authorize(entry_point)["demo-plugin"]
    pin = replace(original_pin, **{pin_field: pin_value})

    with pytest.raises(PluginError, match="does not match its authorized distribution pin"):
        PluginRegistry({"demo-plugin": pin}, platform="linux").load("demo-plugin")

    assert entry_point.load_count == 0


def test_discovery_rejects_duplicate_ids_from_multiple_distributions(monkeypatch: pytest.MonkeyPatch) -> None:
    first = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data())))
    second = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data())))
    monkeypatch.setattr(
        plugin_registry.metadata,
        "entry_points",
        lambda: FakeEntryPoints([first, second]),
    )

    with pytest.raises(PluginError, match="Duplicate Antness plugin entry-point id"):
        PluginRegistry().discover()
    assert first.load_count == 0
    assert second.load_count == 0


def test_discovery_rejects_symlinked_manifest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    distribution = FakeDistribution(json.dumps(manifest_data()))
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(manifest_data()), encoding="utf-8")
    distribution.manifest_path.unlink()
    distribution.manifest_path.symlink_to(outside)
    entry_point = FakeEntryPoint("demo-plugin", distribution)
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match="Cannot safely read"):
        PluginRegistry().discover()


def test_discovery_fails_closed_without_distribution_file_list(monkeypatch: pytest.MonkeyPatch) -> None:
    distribution = FakeDistribution(json.dumps(manifest_data()))
    distribution.files = None
    entry_point = FakeEntryPoint("demo-plugin", distribution)
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match="Cannot safely read"):
        PluginRegistry().discover()


def test_discovery_rejects_oversized_manifest_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    oversized = json.dumps(manifest_data(display_name="x" * (plugin_registry.MAX_PLUGIN_MANIFEST_BYTES + 1)))
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(oversized))
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match="Cannot safely read"):
        PluginRegistry().discover()


def test_invalid_manifest_error_does_not_echo_untrusted_contents(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "secret-value-should-not-appear"
    contents = json.dumps(manifest_data(display_name=secret * 10))
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(contents))
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError) as error:
        PluginRegistry().discover()

    assert "schema validation failed" in str(error.value)
    assert secret not in str(error.value)


def test_plugin_exception_type_is_reported_without_exception_message(monkeypatch: pytest.MonkeyPatch) -> None:
    entry_point = FakeEntryPoint("demo-plugin", FakeDistribution(json.dumps(manifest_data())))

    def explode() -> None:
        raise RuntimeError("secret-value")

    entry_point.factory = explode
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError) as error:
        PluginRegistry(authorize(entry_point), platform="linux").load("demo-plugin")

    assert "RuntimeError" in str(error.value)
    assert "secret-value" not in str(error.value)


def test_discovery_rejects_invalid_id_before_reading_a_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    distribution = FakeDistribution(json.dumps(manifest_data()))
    entry_point = FakeEntryPoint("../runtime", distribution)
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match="Invalid Antness plugin entry-point id"):
        PluginRegistry().discover()

    assert distribution.manifest_path.is_file()


def test_discovery_rejects_manifest_id_substitution(monkeypatch: pytest.MonkeyPatch) -> None:
    entry_point = FakeEntryPoint(
        "demo-plugin",
        FakeDistribution(json.dumps(manifest_data(plugin_id="another-plugin"))),
    )
    install_fake_entry_point(monkeypatch, entry_point)

    with pytest.raises(PluginError, match="does not match entry point"):
        PluginRegistry().discover()

    assert entry_point.load_count == 0
