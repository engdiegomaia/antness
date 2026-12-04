"""Typed configuration model and layer-ownership tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from antness.config.models import (
    ConfigurationLayers,
    LocalConfiguration,
    ProjectConfiguration,
    StateConfiguration,
    layer_ownership_errors,
)


def project_document() -> dict[str, object]:
    return {
        "schema_version": 1,
        "project": {"name": "example", "board": "demo-board"},
        "tracks": {
            "mcu": {
                "build": {
                    "command": "west build",
                    "working_directory": ".",
                    "timeout": 120,
                    "validated_on": "host",
                    "environment": {"BUILD_MODE": "release"},
                }
            }
        },
        "workflows": {"ci": [{"track": "mcu", "operation": "build"}]},
        "toolchain": {"revision": "locked-by-project"},
    }


def test_project_configuration_preserves_v1_shape_and_unknown_project_facts() -> None:
    config = ProjectConfiguration.model_validate(project_document())

    assert config.schema_version == 1
    assert config.tracks["mcu"].build is not None
    assert config.tracks["mcu"].build.timeout == 120
    assert config.model_extra == {"toolchain": {"revision": "locked-by-project"}}
    assert config.model_dump(mode="python")["toolchain"] == {"revision": "locked-by-project"}


@pytest.mark.parametrize("schema_version", [0, 2, "1", True])
def test_project_rejects_unknown_or_malformed_schema_versions(schema_version: object) -> None:
    data = project_document()
    data["schema_version"] = schema_version

    with pytest.raises(ValidationError):
        ProjectConfiguration.model_validate(data)


def test_legacy_local_and_state_documents_load_without_rewriting_or_inventing_version() -> None:
    local = LocalConfiguration.model_validate({"build": {"west_exe": "/opt/west"}})
    state = StateConfiguration.model_validate({"build": {"last_target": "board-1"}})

    assert local.schema_version is None
    assert state.schema_version is None
    assert local.model_dump(mode="python", exclude_none=True) == {"build": {"west_exe": "/opt/west"}}
    assert state.model_dump(mode="python", exclude_none=True) == {"build": {"last_target": "board-1"}}


@pytest.mark.parametrize("model", [LocalConfiguration, StateConfiguration])
@pytest.mark.parametrize("schema_version", [0, 2, "1", True, None])
def test_local_and_state_reject_unknown_or_malformed_versions(model: type, schema_version: object) -> None:
    with pytest.raises(ValidationError):
        model.model_validate({"schema_version": schema_version, "tools": {}})


@pytest.mark.parametrize("directory", ["/var/tmp/antness", "C:\\Users\\dev\\results", "\\\\server\\share\\results"])
def test_evidence_path_rejects_absolute_paths_for_any_host(directory: str) -> None:
    data = project_document()
    data["evidence"] = {"directory": directory}

    with pytest.raises(ValidationError, match="relative path"):
        ProjectConfiguration.model_validate(data)


def test_windows_drive_relative_paths_are_not_portable_project_paths() -> None:
    data = project_document()
    data["tracks"] = {
        "mcu": {"build": {"command": "west build", "working_directory": "C:tools\\west"}}
    }
    data["workflows"] = {}

    with pytest.raises(ValidationError, match="working_directory must be a relative path"):
        ProjectConfiguration.model_validate(data)


def test_machine_local_device_mappings_and_cached_discovery_are_allowed() -> None:
    layers = ConfigurationLayers.model_validate(
        {
            "project": project_document(),
            "local": {"device_mappings": {"board-probe-1": {"port": "COM3"}}},
            "state": {"discovery": {"board": "observed-board"}},
        }
    )

    assert layers.local.model_extra is not None
    assert layers.state.model_extra is not None


def test_build_test_fields_are_strict_and_path_scoped() -> None:
    data = project_document()
    data["tracks"] = {
        "mcu": {
            "build": {
                "command": "make",
                "timeout": True,
                "working_directory": "/tmp/outside",
            }
        }
    }

    with pytest.raises(ValidationError):
        ProjectConfiguration.model_validate(data)


def test_workflows_must_reference_configured_track_operations() -> None:
    data = project_document()
    data["workflows"] = {"ci": [{"track": "linux", "operation": "test"}]}

    with pytest.raises(ValidationError, match="references unconfigured linux.test"):
        ProjectConfiguration.model_validate(data)


def test_ownership_errors_are_sorted_and_configuration_layers_fail_closed() -> None:
    project = project_document()
    project["tracks"] = {"mcu": {}}
    project["workflows"] = {}
    project["probe_serial"] = "desk-probe"
    local = {"board": "local-board", "tool_path": "/opt/tool"}
    state = {"soc": "local-soc"}

    errors = layer_ownership_errors(project, local, state)
    assert errors == sorted(errors)
    assert any("project.json:probe_serial" in error for error in errors)
    assert any("local.json:board" in error for error in errors)
    assert any("state.json:soc" in error for error in errors)

    with pytest.raises(ValidationError, match="project fact belongs in project.json"):
        ConfigurationLayers.model_validate(
            {"project": project, "local": local, "state": state}
        )


@pytest.mark.parametrize(
    ("layer_name", "key"),
    [("local", "board_name"), ("local", "device_model"), ("state", "soc_model"), ("state", "interface_name")],
)
def test_project_fact_aliases_cannot_hide_in_local_or_state(
    layer_name: str, key: str
) -> None:
    local = {key: "value"} if layer_name == "local" else {}
    state = {key: "value"} if layer_name == "state" else {}

    errors = layer_ownership_errors({"schema_version": 1}, local, state)

    assert len(errors) == 1
    assert f"{layer_name}.json:{key}" in errors[0]


def test_absolute_project_tool_paths_are_rejected_but_project_paths_are_valid() -> None:
    data = project_document()
    data["tracks"] = {"mcu": {}}
    data["workflows"] = {}
    data["datasheet"] = "/opt/datasheet.pdf"

    with pytest.raises(ValidationError, match="absolute path belongs in local.json"):
        ConfigurationLayers.model_validate({"project": data})


def test_correctly_owned_configuration_layers_validate_together() -> None:
    project = project_document()
    local = {"schema_version": 1, "tools": {"west_exe": "/opt/west"}}
    state = {"schema_version": 1, "build": {"last_target": "board-1"}}

    layers = ConfigurationLayers.model_validate(
        {"project": project, "local": local, "state": state}
    )

    assert layers.project.project.name == "example"
    assert layers.local.schema_version == 1
    assert layers.state.schema_version == 1
