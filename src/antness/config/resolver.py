"""Ownership-aware configuration resolution with explicit provenance."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from antness.config.models import (
    LOCAL_DEVICE_ROOTS,
    LOCAL_ONLY_KEYS,
    PROJECT_ONLY_HINTS,
    ConfigurationLayers,
)

_UNSET = object()
_PROJECT_TOKENS = frozenset((*PROJECT_ONLY_HINTS, "target"))
_LOCAL_PATH_KEYS = frozenset({"tool_path", "west_path", "idf_path", "openocd_path", "jlink_path"})


class ConfigOwner(StrEnum):
    PROJECT = "project"
    LOCAL = "local"
    STATE = "state"
    GENERAL = "general"


class ConfigSource(StrEnum):
    CLI = "cli"
    PROJECT = "project"
    LOCAL = "local"
    STATE = "state"
    PATH = "PATH"
    DEFAULT = "default"
    UNSET = "unset"


class ConfigurationResolutionError(ValueError):
    """A required configuration value is absent from permitted sources."""


@dataclass(frozen=True, slots=True)
class ResolvedConfigValue:
    key: str
    value: Any
    source: ConfigSource
    owner: ConfigOwner


def infer_owner(key: str, section: str | None = None) -> ConfigOwner:
    """Classify common hardware facts and machine-local tool values deterministically."""
    leaf = key.rsplit(".", 1)[-1].lower()
    root = (section or "").split(".", 1)[0].lower()
    if root in LOCAL_DEVICE_ROOTS or leaf in LOCAL_DEVICE_ROOTS:
        return ConfigOwner.LOCAL
    tokens = set(re.split(r"[^a-z0-9]+", leaf))
    if tokens.intersection(_PROJECT_TOKENS):
        return ConfigOwner.PROJECT
    if leaf in LOCAL_ONLY_KEYS or leaf in _LOCAL_PATH_KEYS or leaf.endswith("_exe"):
        return ConfigOwner.LOCAL
    return ConfigOwner.GENERAL


class ConfigResolver:
    """Resolve values without mutating configuration, returning the selected source."""

    def __init__(
        self,
        layers: ConfigurationLayers,
        *,
        path_values: Mapping[str, Any] | None = None,
    ) -> None:
        self._project = layers.project.model_dump(mode="python", exclude_none=True)
        self._local = layers.local.model_dump(mode="python", exclude_none=True)
        self._state = layers.state.model_dump(mode="python", exclude_none=True)
        self._path = dict(path_values or {})

    @staticmethod
    def _lookup(document: Mapping[str, Any], key: str, section: str | None) -> Any:
        path = f"{section}.{key}" if section else key
        current: Any = document
        for part in path.split("."):
            if not isinstance(current, Mapping) or part not in current:
                current = _UNSET
                break
            current = current[part]
        if current is not _UNSET:
            return current
        if section and key in document:
            return document[key]
        return _UNSET

    @staticmethod
    def _present(value: Any) -> bool:
        return value is not _UNSET and value is not None and value != "" and value != []

    def resolve(
        self,
        key: str,
        *,
        cli: Any = _UNSET,
        default: Any = _UNSET,
        section: str | None = None,
        owner: ConfigOwner | str | None = None,
        required: bool = False,
    ) -> ResolvedConfigValue:
        if not key or key.startswith(".") or key.endswith("."):
            raise ValueError("configuration key must be a non-empty dotted path")
        selected_owner = ConfigOwner(owner) if owner is not None else infer_owner(key, section)
        order = {
            ConfigOwner.PROJECT: (ConfigSource.CLI, ConfigSource.PROJECT, ConfigSource.STATE, ConfigSource.DEFAULT),
            ConfigOwner.LOCAL: (ConfigSource.CLI, ConfigSource.LOCAL, ConfigSource.STATE, ConfigSource.PATH, ConfigSource.DEFAULT),
            ConfigOwner.STATE: (ConfigSource.CLI, ConfigSource.STATE, ConfigSource.DEFAULT),
            ConfigOwner.GENERAL: (
                ConfigSource.CLI,
                ConfigSource.PROJECT,
                ConfigSource.LOCAL,
                ConfigSource.STATE,
                ConfigSource.PATH,
                ConfigSource.DEFAULT,
            ),
        }[selected_owner]
        sources: dict[ConfigSource, Any] = {
            ConfigSource.CLI: cli,
            ConfigSource.PROJECT: self._lookup(self._project, key, section),
            ConfigSource.LOCAL: self._lookup(self._local, key, section),
            ConfigSource.STATE: self._lookup(self._state, key, section),
            ConfigSource.PATH: self._lookup(self._path, key, section),
            ConfigSource.DEFAULT: default,
        }
        for source in order:
            value = sources[source]
            if self._present(value):
                return ResolvedConfigValue(key, value, source, selected_owner)
        if required:
            raise ConfigurationResolutionError(f"required configuration value {key!r} is not set")
        return ResolvedConfigValue(key, None, ConfigSource.UNSET, selected_owner)

    def resolve_project(self, key: str, **kwargs: Any) -> ResolvedConfigValue:
        return self.resolve(key, owner=ConfigOwner.PROJECT, **kwargs)

    def resolve_tool(self, key: str, **kwargs: Any) -> ResolvedConfigValue:
        return self.resolve(key, owner=ConfigOwner.LOCAL, **kwargs)
