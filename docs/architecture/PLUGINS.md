# Plugin interfaces

Antness plugins register factories in the versioned Python entry-point group
`antness.plugins.v1`. Each plugin distribution supplies a JSON sidecar at
`antness_plugins/<plugin-id>.json`; this manifest declares its ID, plugin version,
supported Antness API range, capabilities, required distribution names, and supported
platforms.

`PluginRegistry.discover()` reads entry-point and distribution metadata only. It does
not call `EntryPoint.load()` or import plugin modules. The manifest ID must match the
entry-point name and is validated before it is used to form a sidecar path. The sidecar
must be a bounded regular file listed in the owning distribution's file inventory;
discovery fails closed when that inventory is unavailable. Discovery returns validated
metadata for inspection.

Loading requires a registry configured with an explicit allowlist. Before importing
plugin code, the registry checks the manifest's API range, host platform, and presence
of required distributions. It then loads the entry-point factory and checks that the
instance implements `AntnessPlugin` and returns the same manifest that discovery read.
Only distribution names are checked for dependencies; package version constraints are
owned by the plugin distribution's install metadata.

## Example plugin distribution

```toml
[project.entry-points."antness.plugins.v1"]
sample-diagnostics = "sample_diagnostics.plugin:create_plugin"

[tool.setuptools.package-data]
antness_plugins = ["*.json"]
```

The installed distribution must expose `antness_plugins/sample-diagnostics.json` as a
distribution file. Example manifest:

```json
{
  "schema_version": "1.0",
  "plugin_id": "sample-diagnostics",
  "display_name": "Sample Diagnostics",
  "version": "1.0.0",
  "api_min_version": "1.0.0",
  "api_max_version_exclusive": "2.0.0",
  "capabilities": ["project.inspect"],
  "required_dependencies": [],
  "supported_platforms": ["any"]
}
```

Authorization is pinned to the normalized distribution name, exact distribution
version, entry-point target, and SHA-256 of the sidecar manifest. The application must
obtain these pins from a trusted operator-controlled source; discovering a plugin does
not create authorization. `PluginRegistry(authorized_plugins={plugin_id: pin})` is an
explicit load boundary, not an OS sandbox. Loading imports third-party Python code with
the process's permissions. Do not authorize untrusted distributions; use OS-level
isolation where a plugin must be constrained. Discovery does not grant permission to
load or invoke plugin capabilities.
