"""Configuration migration and read-only loader coverage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.config.loader import (
    ConfigurationLoadError,
    load_configuration_layers,
)
from antness.config.migrations import ConfigLayer, migrate_document
from antness.config.models import ConfigurationLayers


def project_document() -> dict[str, object]:
    return {
        "schema_version": 1,
        "project": {"name": "loader-test"},
        "tracks": {"mcu": {}},
        "workflows": {},
    }


def workspace(tmp_path: Path, *, project: object | None = None) -> Path:
    config = tmp_path / ".antness"
    config.mkdir()
    (config / "project.json").write_text(
        json.dumps(project if project is not None else project_document()), encoding="utf-8"
    )
    return tmp_path


def test_migration_is_explicit_idempotent_and_does_not_mutate_input() -> None:
    legacy = {"tools": {"west_exe": "/opt/west"}}

    first = migrate_document(ConfigLayer.LOCAL, legacy)
    second = migrate_document(ConfigLayer.LOCAL, first.document)

    assert legacy == {"tools": {"west_exe": "/opt/west"}}
    assert first.document == {"tools": {"west_exe": "/opt/west"}, "schema_version": 1}
    assert first.migration_id == "local_unversioned_to_v1"
    assert second.document == first.document
    assert second.changed is False


@pytest.mark.parametrize("layer", [ConfigLayer.LOCAL, ConfigLayer.STATE])
def test_migration_rejects_unsupported_versions(layer: ConfigLayer) -> None:
    with pytest.raises(ValueError, match="unsupported schema_version"):
        migrate_document(layer, {"schema_version": 2})


def test_loader_requires_project_but_treats_missing_local_and_state_as_empty(tmp_path: Path) -> None:
    root = workspace(tmp_path)

    loaded = load_configuration_layers(root)

    assert loaded.layers.local.model_dump(exclude_none=True) == {}
    assert loaded.layers.state.model_dump(exclude_none=True) == {}
    assert loaded.migrations == ()
    assert load_configuration_layers(root, migrate_legacy=True).migrations == ()

    (root / ".antness" / "project.json").unlink()
    with pytest.raises(ConfigurationLoadError, match="required configuration file is missing"):
        load_configuration_layers(root)


def test_loader_migrates_legacy_documents_only_when_requested_and_never_writes(
    tmp_path: Path,
) -> None:
    root = workspace(tmp_path)
    config = root / ".antness"
    local_path = config / "local.json"
    state_path = config / "state.json"
    local_path.write_text('{"tools":{"west_exe":"/opt/west"}}', encoding="utf-8")
    state_path.write_text('{"build":{"last_target":"board-1"}}', encoding="utf-8")
    before = (local_path.read_bytes(), state_path.read_bytes())

    legacy = load_configuration_layers(root)
    migrated = load_configuration_layers(root, migrate_legacy=True)

    assert legacy.layers.local.schema_version is None
    assert legacy.layers.state.schema_version is None
    assert legacy.migrations == ()
    assert migrated.layers.local.schema_version == 1
    assert migrated.layers.state.schema_version == 1
    assert [record.migration_id for record in migrated.migrations] == [
        "local_unversioned_to_v1",
        "state_unversioned_to_v1",
    ]
    assert (local_path.read_bytes(), state_path.read_bytes()) == before


@pytest.mark.parametrize("contents", ["{", "[]", '{"schema_version":1,"schema_version":1}'])
def test_loader_rejects_malformed_non_object_or_duplicate_json_keys(
    tmp_path: Path, contents: str
) -> None:
    root = workspace(tmp_path)
    (root / ".antness" / "local.json").write_text(contents, encoding="utf-8")

    with pytest.raises(ConfigurationLoadError):
        load_configuration_layers(root)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_loader_rejects_nonstandard_json_numeric_constants(
    tmp_path: Path, constant: str
) -> None:
    root = workspace(tmp_path)
    project_path = root / ".antness" / "project.json"
    project_path.write_text(
        '{"schema_version":1,"project":{"name":"bad-number"},'
        f'"tracks":{{}},"metadata":{{"limit":{constant}}}}}',
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationLoadError, match="non-standard JSON numeric constant"):
        load_configuration_layers(root)


def test_loader_rejects_future_schema_version(tmp_path: Path) -> None:
    root = workspace(tmp_path)
    (root / ".antness" / "local.json").write_text(
        '{"schema_version":2}', encoding="utf-8"
    )

    with pytest.raises(ConfigurationLoadError, match="validation failed"):
        load_configuration_layers(root)


@pytest.mark.parametrize("version", [2, True, "1"])
def test_loader_normalizes_project_migration_errors(
    tmp_path: Path, version: object
) -> None:
    document = project_document()
    document["schema_version"] = version
    root = workspace(tmp_path, project=document)

    with pytest.raises(ConfigurationLoadError, match="project.json migration failed"):
        load_configuration_layers(root)


def test_loader_normalizes_explicit_local_migration_errors(tmp_path: Path) -> None:
    root = workspace(tmp_path)
    (root / ".antness" / "local.json").write_text(
        '{"schema_version":2}', encoding="utf-8"
    )

    with pytest.raises(ConfigurationLoadError, match="local.json migration failed"):
        load_configuration_layers(root, migrate_legacy=True)


def test_loader_rejects_oversized_file_before_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = workspace(tmp_path)
    (root / ".antness" / "local.json").write_text('{"x":"12345"}', encoding="utf-8")
    monkeypatch.setattr("antness.config.loader.MAX_CONFIGURATION_FILE_BYTES", 8)

    with pytest.raises(ConfigurationLoadError, match="exceeds 8 bytes"):
        load_configuration_layers(root)


@pytest.mark.parametrize(
    "contents",
    [
        "{" + '"nested":[' * 1100 + "0" + "]" * 1100 + "}",
        '{"large_integer":' + "1" * 5000 + "}",
    ],
    ids=["excessive-nesting", "integer-conversion-limit"],
)
def test_loader_normalizes_parser_recursion_and_value_errors(
    tmp_path: Path, contents: str
) -> None:
    root = workspace(tmp_path)
    (root / ".antness" / "local.json").write_text(contents, encoding="utf-8")

    with pytest.raises(ConfigurationLoadError, match="cannot parse configuration file local.json"):
        load_configuration_layers(root)


def test_loader_rejects_config_directory_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "project.json").write_text(json.dumps(project_document()), encoding="utf-8")
    try:
        (root / ".antness").symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"symlinks unavailable: {error}")

    with pytest.raises(ConfigurationLoadError, match="escapes the workspace"):
        load_configuration_layers(root)


def test_loader_rejects_file_symlink_escape(tmp_path: Path) -> None:
    root = workspace(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"tools":{}}', encoding="utf-8")
    try:
        (root / ".antness" / "local.json").symlink_to(outside)
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"symlinks unavailable: {error}")

    with pytest.raises(ConfigurationLoadError, match="escapes .antness"):
        load_configuration_layers(root)


def test_configuration_layers_can_be_constructed_for_resolver_fixtures() -> None:
    layers = ConfigurationLayers.model_validate({"project": project_document()})
    assert layers.project.project.name == "loader-test"
