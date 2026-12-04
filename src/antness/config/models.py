"""Typed models for the shared and machine-local Antness configuration layers."""
from __future__ import annotations

import ntpath
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

LOCAL_ONLY_KEYS = frozenset({"serial_no", "port", "operation_mode", "probe_serial", "adapter"})
LOCAL_ONLY_SUFFIXES = ("_exe",)
PROJECT_ONLY_HINTS = ("board", "soc", "device", "stack", "interface", "speed", "chip")
PROJECT_PATH_KEYS = frozenset({"datasheet", "schematic", "reference_manual", "documentation"})
LOCAL_DEVICE_ROOTS = frozenset({"devices", "device_mappings"})
STATE_OBSERVATION_ROOTS = frozenset({"devices", "discovery"})


def _is_absolute_path(value: str) -> bool:
    drive, _tail = ntpath.splitdrive(value)
    return Path(value).is_absolute() or ntpath.isabs(value) or bool(drive)


def _contains_project_fact_token(key: str) -> bool:
    tokens = set(re.split(r"[^a-z0-9]+", key.lower()))
    return bool(tokens.intersection(PROJECT_ONLY_HINTS))


class ConfigurationModel(BaseModel):
    """Compatibility-friendly config object; unknown fields remain available as extras."""

    model_config = ConfigDict(extra="allow", strict=True, frozen=True, str_strip_whitespace=True)


class ProjectFacts(ConfigurationModel):
    name: str = Field(min_length=1, max_length=256)


class EvidenceSettings(ConfigurationModel):
    directory: str = Field(default=".antness/results", min_length=1, max_length=1024)

    @model_validator(mode="after")
    def relative_directory(self) -> EvidenceSettings:
        if "\x00" in self.directory or _is_absolute_path(self.directory):
            raise ValueError("evidence.directory must be a non-empty relative path")
        return self


class BuildTestSettings(ConfigurationModel):
    command: str = Field(min_length=1, max_length=16_384)
    working_directory: str = Field(default=".", min_length=1, max_length=1024)
    timeout: int = Field(default=1800, ge=1, le=86_400)
    validated_on: Literal["host", "simulator", "target_build", "hardware"] = "host"
    environment: dict[str, str] = Field(default_factory=dict)
    inherit_environment: bool = True
    max_output_bytes: int = Field(default=200_000, ge=0, le=20_000_000)

    @model_validator(mode="after")
    def relative_working_directory(self) -> BuildTestSettings:
        if "\x00" in self.working_directory or _is_absolute_path(self.working_directory):
            raise ValueError("working_directory must be a relative path")
        for key, value in self.environment.items():
            if not key or "=" in key or "\x00" in key or "\x00" in value:
                raise ValueError("environment keys and values must be NUL-free; keys cannot contain '='")
        return self


class TrackSettings(ConfigurationModel):
    build: BuildTestSettings | None = None
    test: BuildTestSettings | None = None


class WorkflowStep(ConfigurationModel):
    track: Literal["mcu", "linux"]
    operation: Literal["build", "test"]


class ProjectConfiguration(ConfigurationModel):
    """Current `.antness/project.json` schema (integer schema version 1)."""

    schema_version: Literal[1]
    project: ProjectFacts
    tracks: dict[str, TrackSettings]
    workflows: dict[str, list[WorkflowStep]] = Field(default_factory=dict)
    evidence: EvidenceSettings = Field(default_factory=EvidenceSettings)

    @model_validator(mode="before")
    @classmethod
    def require_integer_schema_version(cls, value: Any) -> Any:
        if not isinstance(value, Mapping) or type(value.get("schema_version")) is not int:
            raise ValueError("schema_version must be integer 1")
        return value

    @model_validator(mode="after")
    def validate_track_and_workflow_references(self) -> ProjectConfiguration:
        unsupported = sorted(set(self.tracks) - {"mcu", "linux"})
        if unsupported:
            raise ValueError(f"unsupported track(s): {', '.join(unsupported)}")
        for name, steps in self.workflows.items():
            if not steps:
                raise ValueError(f"workflow {name!r} must contain at least one step")
            for step in steps:
                track = self.tracks.get(step.track)
                if track is None or getattr(track, step.operation) is None:
                    raise ValueError(
                        f"workflow {name!r} references unconfigured {step.track}.{step.operation}"
                    )
        return self


class LocalConfiguration(ConfigurationModel):
    """Machine-local settings; absent version identifies an accepted legacy document."""

    schema_version: Literal[1] | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_optional_version(cls, value: Any) -> Any:
        if (
            isinstance(value, Mapping)
            and "schema_version" in value
            and (type(value["schema_version"]) is not int or value["schema_version"] != 1)
        ):
            raise ValueError("local.json schema_version must be integer 1 when present")
        return value


class StateConfiguration(ConfigurationModel):
    """Runtime observations; absent version identifies an accepted legacy document."""

    schema_version: Literal[1] | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_optional_version(cls, value: Any) -> Any:
        if (
            isinstance(value, Mapping)
            and "schema_version" in value
            and (type(value["schema_version"]) is not int or value["schema_version"] != 1)
        ):
            raise ValueError("state.json schema_version must be integer 1 when present")
        return value


class ConfigurationLayers(ConfigurationModel):
    """Validated snapshot of all three ownership-separated configuration files."""

    project: ProjectConfiguration
    local: LocalConfiguration = Field(default_factory=LocalConfiguration)
    state: StateConfiguration = Field(default_factory=StateConfiguration)

    @model_validator(mode="after")
    def validate_ownership(self) -> ConfigurationLayers:
        errors = layer_ownership_errors(
            self.project.model_dump(mode="python"),
            self.local.model_dump(mode="python", exclude_none=True),
            self.state.model_dump(mode="python", exclude_none=True),
        )
        if errors:
            raise ValueError("; ".join(errors))
        return self


def _leaf_values(value: Any, prefix: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from _leaf_values(nested, path)
    elif isinstance(value, (list, tuple)):
        for index, nested in enumerate(value):
            yield from _leaf_values(nested, f"{prefix}[{index}]")
    else:
        yield prefix, value


def layer_ownership_errors(
    project: Mapping[str, Any], local: Mapping[str, Any], state: Mapping[str, Any]
) -> list[str]:
    """Return deterministic errors for values stored in an incompatible layer."""
    errors: list[str] = []
    for path, value in _leaf_values(project):
        leaf = path.rsplit(".", 1)[-1].lower()
        if leaf in LOCAL_ONLY_KEYS or any(leaf.endswith(suffix) for suffix in LOCAL_ONLY_SUFFIXES):
            errors.append(f"project.json:{path}: machine-local value belongs in local.json")
        elif (
            isinstance(value, str)
            and _is_absolute_path(value)
            and (
                leaf in PROJECT_PATH_KEYS
                or leaf in {"path", "file", "directory", "dir", "executable"}
                or leaf.endswith(("_path", "_file", "_directory", "_dir", "_executable"))
            )
        ):
            errors.append(f"project.json:{path}: absolute path belongs in local.json")

    for layer_name, document in (("local.json", local), ("state.json", state)):
        for path, _value in _leaf_values(document):
            leaf = path.rsplit(".", 1)[-1].lower()
            root = path.split(".", 1)[0].split("[", 1)[0].lower()
            if layer_name == "local.json" and root in LOCAL_DEVICE_ROOTS:
                continue
            if layer_name == "state.json" and root in STATE_OBSERVATION_ROOTS:
                continue
            if _contains_project_fact_token(leaf):
                errors.append(f"{layer_name}:{path}: project fact belongs in project.json")
    return sorted(errors)
