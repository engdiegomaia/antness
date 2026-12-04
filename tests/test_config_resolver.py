"""Configuration resolution precedence and provenance tests."""

from __future__ import annotations

import pytest

from antness.config.models import ConfigurationLayers
from antness.config.resolver import (
    ConfigOwner,
    ConfigResolver,
    ConfigSource,
    ConfigurationResolutionError,
    infer_owner,
)


@pytest.fixture
def resolver() -> ConfigResolver:
    return ConfigResolver(
        ConfigurationLayers.model_validate(
            {
                "project": {
                    "schema_version": 1,
                    "project": {"name": "resolver-test", "board": "project-board"},
                    "tracks": {"mcu": {}},
                    "workflows": {},
                    "build_mode": "project",
                },
                "local": {"tools": {"west_path": "/local/west"}, "build_mode": "local"},
                "state": {"last_target": "observed-target", "build_mode": "state"},
            }
        ),
        path_values={"west_path": "/path/west", "build_mode": "path"},
    )


def test_general_precedence_returns_actual_source(resolver: ConfigResolver) -> None:
    assert resolver.resolve("build_mode", cli="cli", default="default").source is ConfigSource.CLI
    assert resolver.resolve("build_mode", default="default").value == "project"
    assert resolver.resolve("missing", default="default").source is ConfigSource.DEFAULT


def test_project_owned_value_cannot_be_overridden_by_local_configuration(
    resolver: ConfigResolver,
) -> None:
    value = resolver.resolve_project("board", cli="cli-board")
    assert (value.value, value.source, value.owner) == (
        "cli-board",
        ConfigSource.CLI,
        ConfigOwner.PROJECT,
    )

    value = resolver.resolve_project("missing", default="fallback")
    assert (value.value, value.source) == ("fallback", ConfigSource.DEFAULT)


def test_project_owner_uses_project_then_state_fallback_but_not_local_or_path(
    resolver: ConfigResolver,
) -> None:
    value = resolver.resolve("build_mode", owner=ConfigOwner.PROJECT)
    assert (value.value, value.source) == ("project", ConfigSource.PROJECT)
    value = resolver.resolve("last_target", owner=ConfigOwner.PROJECT)
    assert (value.value, value.source) == ("observed-target", ConfigSource.STATE)


def test_local_owner_uses_local_then_state_then_path(resolver: ConfigResolver) -> None:
    value = resolver.resolve_tool("west_path", section="tools")
    assert (value.value, value.source) == ("/local/west", ConfigSource.LOCAL)
    value = resolver.resolve_tool("missing_path", section="tools")
    assert value.source is ConfigSource.UNSET
    value = resolver.resolve(
        "west_path", section="tools", owner=ConfigOwner.LOCAL, default="default"
    )
    assert (value.value, value.source) == ("/local/west", ConfigSource.LOCAL)

    path_only = ConfigResolver(
        ConfigurationLayers.model_validate(
            {
                "project": {
                    "schema_version": 1,
                    "project": {"name": "path-test"},
                    "tracks": {},
                    "workflows": {},
                }
            }
        ),
        path_values={"tool_exe": "/usr/bin/tool"},
    )
    value = path_only.resolve("tool_exe", owner=ConfigOwner.LOCAL)
    assert (value.value, value.source) == ("/usr/bin/tool", ConfigSource.PATH)


def test_state_owner_does_not_read_project_local_or_path(resolver: ConfigResolver) -> None:
    value = resolver.resolve("build_mode", owner=ConfigOwner.STATE)
    assert (value.value, value.source) == ("state", ConfigSource.STATE)
    missing = resolver.resolve("west_path", owner=ConfigOwner.STATE, default="default")
    assert (missing.value, missing.source) == ("default", ConfigSource.DEFAULT)


def test_sectioned_lookup_and_top_level_fallback(resolver: ConfigResolver) -> None:
    assert resolver.resolve("name", section="project").value == "resolver-test"
    assert resolver.resolve("west_path", section="tools", owner=ConfigOwner.LOCAL).value == "/local/west"


@pytest.mark.parametrize("value", [None, "", []])
def test_empty_values_fall_through_to_default(resolver: ConfigResolver, value: object) -> None:
    empty = ConfigResolver(
        ConfigurationLayers.model_validate(
            {
                "project": {
                    "schema_version": 1,
                    "project": {"name": "empty-test"},
                    "tracks": {},
                    "workflows": {},
                    "empty_value": value,
                }
            }
        )
    )
    resolved = empty.resolve("empty_value", default="fallback")
    assert (resolved.value, resolved.source) == ("fallback", ConfigSource.DEFAULT)


def test_required_value_and_invalid_key_errors_are_deterministic(resolver: ConfigResolver) -> None:
    with pytest.raises(ConfigurationResolutionError, match="required configuration value"):
        resolver.resolve("absent", required=True)
    for key in ("", ".bad", "bad."):
        with pytest.raises(ValueError, match="non-empty dotted path"):
            resolver.resolve(key)


@pytest.mark.parametrize(
    ("key", "section", "owner"),
    [
        ("board_name", None, ConfigOwner.PROJECT),
        ("soc_model", None, ConfigOwner.PROJECT),
        ("probe_serial", None, ConfigOwner.LOCAL),
        ("west_exe", None, ConfigOwner.LOCAL),
        ("serial", "devices", ConfigOwner.LOCAL),
        ("mode", "build", ConfigOwner.GENERAL),
    ],
)
def test_owner_inference_is_stable(key: str, section: str | None, owner: ConfigOwner) -> None:
    assert infer_owner(key, section) is owner
