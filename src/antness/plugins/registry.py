"""Metadata-only plugin discovery and explicit allowlist-gated loading."""
from __future__ import annotations

import hashlib
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from antness.plugins.contracts import (
    PLUGIN_API_VERSION,
    PLUGIN_ENTRY_POINT_GROUP,
    PLUGIN_MANIFEST_DIRECTORY,
    PluginManifest,
    is_api_compatible,
    is_valid_plugin_id,
)

MAX_PLUGIN_MANIFEST_BYTES = 64 * 1024


class PluginError(Exception):
    """Plugin metadata or loading did not satisfy the declared contract."""


@dataclass(frozen=True, slots=True)
class PluginAuthorization:
    """Trusted installation pin required before an entry point may execute."""

    distribution_name: str
    distribution_version: str
    entry_point_value: str
    manifest_sha256: str

    def __post_init__(self) -> None:
        if not self.distribution_name.strip() or not self.distribution_version.strip():
            raise ValueError("plugin authorization requires a distribution name and version")
        if not self.entry_point_value.strip():
            raise ValueError("plugin authorization requires an entry-point target")
        if not re.fullmatch(r"[a-f0-9]{64}", self.manifest_sha256):
            raise ValueError("plugin authorization requires a lowercase SHA-256 digest")


@runtime_checkable
class AntnessPlugin(Protocol):
    """Structural contract required from an explicitly loaded plugin instance."""

    @property
    def manifest(self) -> PluginManifest:
        """Return the same manifest that was inspected before loading."""


@dataclass(frozen=True, slots=True)
class DiscoveredPlugin:
    """Validated, non-executable plugin metadata returned by discovery."""

    manifest: PluginManifest
    distribution_name: str
    distribution_version: str
    entry_point_value: str
    manifest_sha256: str


class PluginRegistry:
    """Discover entry-point metadata and load only explicitly allowlisted plugins."""

    def __init__(
        self,
        authorized_plugins: Mapping[str, PluginAuthorization] | None = None,
        *,
        api_version: str = PLUGIN_API_VERSION,
        platform: str | None = None,
    ) -> None:
        pins = dict(authorized_plugins or {})
        if any(not is_valid_plugin_id(plugin_id) or not isinstance(pin, PluginAuthorization)
               for plugin_id, pin in pins.items()):
            raise ValueError("authorized_plugins must map valid plugin IDs to PluginAuthorization pins")
        self._authorized_plugins = MappingProxyType(pins)
        self._api_version = api_version
        self._platform = platform or _platform_name()

    def discover(self) -> tuple[DiscoveredPlugin, ...]:
        """Read installed entry-point and sidecar metadata without exposing executable references."""
        discovered, _ = self._discover_internal()
        return discovered

    def _discover_internal(self) -> tuple[tuple[DiscoveredPlugin, ...], dict[str, Any]]:
        """Keep raw entry-point references local to the registry's guarded load path."""
        installed = metadata.entry_points()
        selected = installed.select(group=PLUGIN_ENTRY_POINT_GROUP)
        discovered: list[DiscoveredPlugin] = []
        entry_points: dict[str, Any] = {}
        discovered_ids: set[str] = set()
        for entry_point in selected:
            plugin_id = entry_point.name
            if not is_valid_plugin_id(plugin_id):
                raise PluginError(f"Invalid Antness plugin entry-point id: {plugin_id!r}")
            if plugin_id in discovered_ids:
                raise PluginError(f"Duplicate Antness plugin entry-point id: {plugin_id!r}")
            discovered_ids.add(plugin_id)
            distribution = entry_point.dist
            if distribution is None:
                raise PluginError(f"Entry point {plugin_id!r} has no owning distribution")
            manifest_path = f"{PLUGIN_MANIFEST_DIRECTORY}/{plugin_id}.json"
            try:
                raw_manifest, manifest_sha256 = _read_manifest(distribution, manifest_path)
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                raise PluginError(f"Cannot safely read plugin manifest {manifest_path}: {type(exc).__name__}") from exc
            try:
                manifest = PluginManifest.model_validate_json(raw_manifest)
            except (ValueError, TypeError) as exc:
                raise PluginError(f"Invalid plugin manifest for {plugin_id}: schema validation failed") from exc
            if manifest.plugin_id != plugin_id:
                raise PluginError(f"Plugin id {manifest.plugin_id!r} does not match entry point {plugin_id!r}")
            dist_name = distribution.metadata.get("Name") or ""
            dist_version = distribution.version
            if not dist_name or not dist_version:
                raise PluginError(f"Entry point {plugin_id!r} has incomplete distribution metadata")
            discovered.append(
                DiscoveredPlugin(manifest, dist_name, dist_version, entry_point.value, manifest_sha256)
            )
            entry_points[plugin_id] = entry_point
        return tuple(sorted(discovered, key=lambda item: item.manifest.plugin_id)), entry_points

    def load(self, plugin_id: str) -> AntnessPlugin:
        """Import and instantiate a plugin only after allowlist and compatibility checks."""
        authorization = self._authorized_plugins.get(plugin_id)
        if authorization is None:
            raise PluginError(f"Plugin {plugin_id!r} is not authorized for loading")
        discovered, entry_points = self._discover_internal()
        plugin = next((item for item in discovered if item.manifest.plugin_id == plugin_id), None)
        if plugin is None:
            raise PluginError(f"Plugin {plugin_id!r} is not installed")
        if (
            _canonical_distribution_name(plugin.distribution_name)
            != _canonical_distribution_name(authorization.distribution_name)
            or plugin.distribution_version != authorization.distribution_version
            or plugin.entry_point_value != authorization.entry_point_value
            or plugin.manifest_sha256 != authorization.manifest_sha256
        ):
            raise PluginError(f"Plugin {plugin_id!r} does not match its authorized distribution pin")
        if not is_api_compatible(plugin.manifest, self._api_version):
            raise PluginError(f"Plugin {plugin_id!r} does not support Antness plugin API {self._api_version}")
        if "any" not in plugin.manifest.supported_platforms and self._platform not in plugin.manifest.supported_platforms:
            raise PluginError(f"Plugin {plugin_id!r} does not support platform {self._platform}")
        missing = [name for name in plugin.manifest.required_dependencies if not _distribution_available(name)]
        if missing:
            raise PluginError(f"Plugin {plugin_id!r} is missing required distributions: {', '.join(missing)}")
        try:
            factory = entry_points[plugin_id].load()
            if not callable(factory):
                raise PluginError(f"Plugin entry point {plugin_id!r} must resolve to a factory")
            instance = factory()
        except PluginError:
            raise
        except Exception as exc:
            raise PluginError(f"Plugin {plugin_id!r} failed while loading: {type(exc).__name__}") from exc
        if not isinstance(instance, AntnessPlugin):
            raise PluginError(f"Plugin {plugin_id!r} does not implement the AntnessPlugin contract")
        try:
            runtime_manifest = instance.manifest
        except Exception as exc:
            raise PluginError(f"Plugin {plugin_id!r} failed to expose its runtime manifest: {type(exc).__name__}") from exc
        if runtime_manifest != plugin.manifest:
            raise PluginError(f"Plugin {plugin_id!r} runtime manifest differs from inspected metadata")
        return instance


def _distribution_available(name: str) -> bool:
    try:
        metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return False
    return True


def _read_manifest(distribution: Any, manifest_path: str) -> tuple[str, str]:
    """Read a bounded, regular, non-symlink manifest listed by the distribution."""
    located = Path(distribution.locate_file(manifest_path))
    if located.is_symlink():
        raise ValueError("symlinked manifest")
    distribution_root = Path(distribution.locate_file("")).resolve(strict=True)
    resolved = located.resolve(strict=True)
    try:
        resolved.relative_to(distribution_root)
    except ValueError as exc:
        raise ValueError("manifest outside distribution root") from exc
    files = distribution.files
    if files is None:
        raise ValueError("distribution does not provide an ownership file list")
    if manifest_path not in {str(item) for item in files}:
        raise ValueError("manifest is not registered in the distribution file list")
    if not resolved.is_file() or resolved.stat().st_size > MAX_PLUGIN_MANIFEST_BYTES:
        raise ValueError("manifest is not a bounded regular file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(located, flags)
    try:
        stat_result = os.fstat(descriptor)
        if stat_result.st_size > MAX_PLUGIN_MANIFEST_BYTES:
            raise ValueError("manifest exceeds size limit")
        if not os.path.samestat(stat_result, os.stat(located, follow_symlinks=False)):
            raise ValueError("manifest changed during open")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            raw = stream.read(MAX_PLUGIN_MANIFEST_BYTES + 1)
        if len(raw) > MAX_PLUGIN_MANIFEST_BYTES:
            raise ValueError("manifest exceeds size limit")
        return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()
    finally:
        os.close(descriptor)


def _canonical_distribution_name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def _platform_name() -> str:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "win32":
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "unsupported"
