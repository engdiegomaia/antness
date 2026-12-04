"""Optional Antness plugin contracts and registry."""

from antness.plugins.contracts import (
    PLUGIN_API_VERSION,
    PLUGIN_ENTRY_POINT_GROUP,
    PluginManifest,
    is_api_compatible,
    is_valid_plugin_id,
)
from antness.plugins.registry import (
    AntnessPlugin,
    DiscoveredPlugin,
    PluginAuthorization,
    PluginError,
    PluginRegistry,
)

__all__ = [
    "PLUGIN_API_VERSION",
    "PLUGIN_ENTRY_POINT_GROUP",
    "AntnessPlugin",
    "DiscoveredPlugin",
    "PluginAuthorization",
    "PluginError",
    "PluginManifest",
    "PluginRegistry",
    "is_api_compatible",
    "is_valid_plugin_id",
]
