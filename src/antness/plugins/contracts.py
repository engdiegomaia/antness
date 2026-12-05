"""Versioned contracts for locally installed Antness plugins."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, model_validator

from antness.core.models import ContractModel

PLUGIN_API_VERSION = "1.0.0"
PLUGIN_ENTRY_POINT_GROUP = "antness.plugins.v1"
PLUGIN_MANIFEST_DIRECTORY = "antness_plugins"

_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
_PLUGIN_ID = r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$"
_PACKAGE_NAME = r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,127})$"
_CAPABILITY = r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$"


class PluginManifest(ContractModel):
    """Static plugin metadata that can be read without importing plugin code."""

    plugin_id: str = Field(min_length=1, max_length=64, pattern=_PLUGIN_ID)
    display_name: str = Field(min_length=1, max_length=128)
    version: str = Field(pattern=_VERSION)
    api_min_version: str = Field(pattern=_VERSION)
    api_max_version_exclusive: str = Field(pattern=_VERSION)
    capabilities: list[str] = Field(min_length=1, max_length=64)
    required_dependencies: list[str] = Field(default_factory=list, max_length=64)
    supported_platforms: list[Literal["any", "linux", "win32", "darwin"]] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_manifest(self) -> PluginManifest:
        versions = (self.version, self.api_min_version, self.api_max_version_exclusive)
        if any(not _VERSION.fullmatch(version) for version in versions):
            raise ValueError("plugin and API versions must use stable MAJOR.MINOR.PATCH form")
        if _version_tuple(self.api_min_version) >= _version_tuple(self.api_max_version_exclusive):
            raise ValueError("api_min_version must be less than api_max_version_exclusive")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("capabilities must be unique")
        if any(not re.fullmatch(_CAPABILITY, capability) for capability in self.capabilities):
            raise ValueError("capabilities must be lowercase stable identifiers")
        if len(set(self.required_dependencies)) != len(self.required_dependencies):
            raise ValueError("required_dependencies must be unique")
        if any(not re.fullmatch(_PACKAGE_NAME, dependency) for dependency in self.required_dependencies):
            raise ValueError("required_dependencies must contain distribution names only")
        if len(set(self.supported_platforms)) != len(self.supported_platforms):
            raise ValueError("supported_platforms must be unique")
        return self


def _version_tuple(value: str) -> tuple[int, int, int]:
    major, minor, patch = value.split(".")
    return int(major), int(minor), int(patch)


def is_api_compatible(manifest: PluginManifest, current: str = PLUGIN_API_VERSION) -> bool:
    """Return whether current API is in the plugin's half-open supported range."""
    if not _VERSION.fullmatch(current):
        return False
    return _version_tuple(manifest.api_min_version) <= _version_tuple(current) < _version_tuple(
        manifest.api_max_version_exclusive
    )


def is_valid_plugin_id(value: str) -> bool:
    """Check an entry-point identifier before using it to form a metadata path."""
    return len(value) <= 64 and bool(re.fullmatch(_PLUGIN_ID, value))
