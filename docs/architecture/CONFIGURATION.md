# Layered configuration

Antness keeps three files under `.antness/`:

| File | Owner | Version state | Contents |
|---|---|---|---|
| `project.json` | Project/team | Required integer `schema_version: 1` | Project facts, shared hardware/build definitions, workflows, evidence directory |
| `local.json` | Developer machine | Current version `1`; an absent version is accepted as a legacy document pending explicit migration | Tool paths, local device mappings, and local execution settings |
| `state.json` | SDK runtime | Current version `1`; an absent version is accepted as a legacy document pending explicit migration | Last successful observations and reusable runtime state |

The configuration models preserve unknown compatible fields as extras so existing
project-specific facts are not lost. Known project build/test/workflow fields are typed
and validated. Unknown or malformed future schema versions fail closed. `ProjectConfig`
uses integer version 1 for compatibility with existing files; operation and evidence
contracts retain their separate string versions such as `1.0`.

Field ownership is validated across layers. Machine-only keys (probe serial, port,
operation mode, adapter, executable path) cannot be put in the shared project file.
Project facts such as board, SoC, device, stack, interface, or speed cannot be moved into
local or state files. Wrong-layer values produce deterministic validation errors.
Absolute paths are rejected for path-valued project fields; configured build/test command
strings remain project-owned command definitions and are not treated as filesystem paths.

`load_configuration_layers(workspace)` reads and validates the project file and any
present local/state files. Missing local/state files are treated as empty. The loader
rejects duplicate JSON keys, malformed or oversized files, and symlinks that escape the
workspace configuration directory. It never writes files. Pass `migrate_legacy=True` to
apply supported unversioned local/state migrations in memory; the returned migration
records describe the change, while writing remains an explicit caller responsibility.

The resolver records provenance with each value. Use `resolve_project` for hardware and
project facts, `resolve_tool` for machine-local tool settings, or pass `owner` explicitly
to `resolve`. Dotted sections can be supplied separately, such as
`resolve_tool("west_path", section="tools")`. Default precedence is
`CLI > project > local > state > PATH > default`, restricted by field owner:

- Project-owned facts can come from CLI, project, state fallback, or default; local
  configuration cannot redefine them.
- Machine-local values can come from CLI, local, state fallback, PATH, or default; the
  shared project file cannot specify local executable paths.
- Unclassified values use the full documented order.

Legacy `shared/runtime/antness_runtime/config.py` remains in place for Python 3.9 MCU
tools. The SDK resolver is introduced alongside it and does not silently rewrite project
files during loading or inspection. Reads only migrate when the caller explicitly requests
an in-memory migration; this still does not write the source files. SDK project inspection,
validation, build/test dispatch, and workflow execution load the three configuration layers
through this shared validator before any configured subprocess is launched.
Applying `init --apply` also requires descriptor-relative no-follow file creation. On a
platform without those filesystem primitives, Antness returns a conflict and leaves the
configuration unwritten until a safe platform-specific writer is available.

`init --apply` also creates the project-specific `AGENTS.md`, selected track guidance under
`.ai/`, and Gemini/Copilot pointers from templates bundled in the installed SDK. It does
not load those templates from the Antness source checkout. See
[self-contained project initialization](PROJECT_INITIALIZATION.md) for the generated file
list and conflict behavior.
