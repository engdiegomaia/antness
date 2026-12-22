# Public API and Compatibility Contracts

This page records the supported Antness SDK entrypoints. It reflects the current
implementation and is checked by `tests/test_public_api_contract.py` where practical.
Implementation modules that are not listed or re-exported below remain internal details.

## Python imports

- `antness.__version__` is the package version.
- `antness.core`, `antness.plugins`, `antness.workflows`, `antness.config`, and
  `antness.simulators` define supported import surfaces through their `__all__` exports.
- `antness.cli.parser.build_parser` constructs the CLI parser. `antness.cli.app.main` is the
  installed command entrypoint (`antness`).
- `antness.mcp.server.create_server` is the canonical MCP server factory, available with
  the optional `mcp` extra. `antness.mcp.registry.MCP_TOOLS` is the canonical list of
  exposed MCP tools.
- `antness.mcp_server` is a deprecated compatibility alias for `antness.mcp.server`. It
  still re-exports `create_server` and `run_server`, emits a `DeprecationWarning` on
  import, and will be removed in a future release.

Use these re-export modules instead of importing private names from implementation files.
The package root currently exports only `__version__`.

## Command-line interface

The installed `antness` command exposes these top-level commands:

`adopt`, `agent`, `artifact`, `build`, `capabilities`, `case`, `clean`, `container`, `context`, `debug`, `device`, `diagnose`, `doctor`, `dt`,
`evidence`, `flash`, `harness`, `init`, `mcp`, `monitor`, `profile`, `project`, `report`,
`setup`,
`simulate`, `skill`, `test`, `update`, `workflow`, and `yocto`.

Which of these actually execute is defined by one authoritative model,
`antness.cli.availability.COMMANDS`. The parser marks the rest `(unavailable)` in help,
and the dispatcher refuses them with a structured `unavailable` result, from that same
model. The generated table in `README.md` and `antness capabilities` read from it too, so
the three cannot disagree. Presence in help is not a promise that a command executes. Common options are `--project`, `--track`, `--target`, `--format`, `--verbose`,
`--no-color`, and `--no-banner`; `--version` prints the package version.
The command tree and JSON/text output are compatibility surfaces; exit codes are defined
in `antness.cli.exit_codes`.

## JSON contracts

The versioned contract schemas are stored under `schemas/contracts/` and byte-identical
packaged copies live in `src/antness/schemas/`:

`approval_decision`, `approval_request`, `artifact`, `capability`, `execution_context`,
`operation_error`, `operation_event`, `operation_request`, `operation_result`,
`plugin_manifest`, `target_identity`, and `validation_evidence`.

Core wire models use strict, extra-forbidden, immutable contracts. Schema changes require
an explicit compatible version or migration path; configuration documents have their own
integer schema version and migration rules.

## Plugins and workflows

The plugin API version is `1.0.0`; Python entrypoints use the
`antness.plugins.v1` group. A plugin manifest declares a half-open supported API range.
Discovery reads bounded metadata. Loading requires an explicit authorization pin for the
distribution, version, entrypoint, and manifest digest.

`antness.workflows` exports immutable declarative workflow definitions, schedules,
checkpoints, and recovery plans. A definition does not execute an operation or grant an
approval. Execution remains subject to the configured runtime, capability, policy, and
approval boundaries. The older project configuration workflow format remains distinct
from the typed workflow contract.

## MCP

MCP support is optional (`antness-sdk[mcp]`) and uses stdio. `create_server()` scopes the
server to one selected project and exposes `project_inspect`, `project_validate`, and
`project_diagnose`. It adds `context_search` only when the caller supplies the selected
project's validated local context index. These tools do not execute project commands or
hardware operations; they store bounded operation metadata and result digests.

## Configuration

Configuration is split into `.antness/project.json` (versioned project facts and track
settings), `.antness/local.json` (machine-local paths and device mappings), and
`.antness/state.json` (runtime observations). Source precedence depends on the value owner:

- General values: `CLI > project > local > state > PATH > default`.
- Project-owned values: `CLI > project > state > default`.
- Local-owned values: `CLI > local > state > PATH > default`.
- State-owned values: `CLI > state > default`.

Project facts and local tool/device settings must remain in their respective layers.
`antness.config` exports the typed models, resolver, loader, and explicit in-memory
migrations.

## Compatibility policy

Treat documented re-exports, CLI command/option names, JSON schemas, plugin API version,
workflow contracts, MCP tool names, and configuration layer ownership as public
compatibility surfaces. Preserve existing behavior for additive changes. For a breaking
change, add an explicit version or migration and update the contract tests and this page in
the same change. Unavailable commands and optional integrations must remain identified as
such; documentation does not make them executable.
