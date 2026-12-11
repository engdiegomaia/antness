# Migrating an existing Antness project

This guide applies to projects created from the Antness embedded environment and to
projects adopting the Antness SDK. Migration is a reviewable, manual process. The SDK does
not automatically rewrite legacy configuration or replace project instructions.

## 1. Preserve the project and hardware context

Start from a clean branch or commit and keep a recoverable copy of the project. Review the
project's `AGENTS.md`, `.ai/`, `.antness/`, generated harness files, toolchain pins, board
identity, and documented recovery path before updating anything. Keep project facts in
`.antness/project.json`; keep machine-specific executable paths, probe identifiers, and
local device mappings in `.antness/local.json`.

Never copy configuration from another board without checking its identity and recovery
details. Do not run flash, boot-chain, fuse, deployment, or other hardware-changing
commands as part of documentation or software migration. See the
[hardware safety model](architecture/SAFETY_MODEL.md).

## 2. Choose the entry point you intend to migrate

- Existing template users can continue to run `python3 antness.py`. Its legacy-compatible
  commands and MCU tools remain available while SDK adoption is incremental.
- SDK users can install the Python 3.12+ package from a checkout with `uv sync` and invoke
  it with `uv run antness --help`; an installed tool can use `uv tool install .`.
- The template environment installer (`scripts/install_environment.py`) and the upstream
  refresh script (`scripts/update-from-upstream.sh`) manage environment files. They are
  separate from installing or upgrading the SDK package.

Read the installer's preview before applying it. `install_environment.py --dry-run`
prints planned actions. The upstream refresh script also supports `--dry-run`, refuses a
dirty working tree, and deliberately does not overwrite `AGENTS.md`. Review proposed
changes and backups before applying them; preserve user-owned harness configuration and
project-specific instructions.

## 3. Handle configuration versions explicitly

The SDK recognizes three configuration layers:

| File | Intended owner | Migration behavior |
| --- | --- | --- |
| `.antness/project.json` | Shared project facts and build/workflow definitions | Must already contain integer `schema_version: 1`; other versions fail validation. |
| `.antness/local.json` | Machine-local tools and device mappings | An unversioned legacy document can receive `schema_version: 1` through the explicit in-memory migration. |
| `.antness/state.json` | Runtime observations and reusable state | An unversioned legacy document can receive `schema_version: 1` through the explicit in-memory migration. |

The supported migration is opt-in: a caller must request
`load_configuration_layers(workspace, migrate_legacy=True)`. The loader returns migrated
documents and migration records in memory and does not write to disk. Inspect the returned
documents, back up the originals, and have the owning application or project maintainer
choose whether and how to persist any change. There is no automatic on-disk migration
command in the SDK. Unsupported versions, malformed documents, or values in the wrong
ownership layer should be resolved deliberately rather than forced into a new schema.

For each project, compare the current files with
[configuration layer rules](architecture/CONFIGURATION.md), retain local-only paths and
device identifiers locally, and validate the project before enabling configured commands.
Do not move secrets or machine paths into the shared project file.

## 4. Update agent instructions and harness pointers

Keep the canonical rules in `.ai/` and merge upstream instruction changes into the
project's `AGENTS.md` manually so board facts and recovery instructions remain intact.
Generated Gemini or Copilot pointers should be refreshed through the documented harness
management flow, in preview mode first. Do not replace modified or unmanaged files merely
to make generated pointers match a template.

For a new template checkout, use the [template-based workflow guide](guides/template-workflow.md).
It documents installer ownership, dry-run behavior, backups, and hooks in more detail. For
the installed SDK, use [Getting Started](getting-started.md).

## 5. Validate and retain a rollback point

Review the resulting diff and configuration ownership, then run the validation relevant to
the changed software. At minimum, use `./scripts/validate.sh` for the repository and the
documented unit/contract checks for SDK code. Record whether checks ran on a host,
simulator, or real hardware. A successful host check does not establish target behavior.

If the review or validation fails, restore the changed files from the saved branch or
backup and reapply only the reviewed changes. Keep the pre-migration configuration until
the project has been validated. Hardware validation is a separate, explicitly authorized
activity under the project's safety rules.

See the [migration plan](roadmap/MIGRATION_PLAN.md) for the long-term compatibility policy
and the [public API reference](reference/PUBLIC_API.md) for SDK compatibility surfaces.

## 6. Upgrading from 0.1.0 to the 0.2.0 candidate

The 0.2.0 Engineering Alpha candidate is not released
([readiness report](roadmap/RELEASE_READINESS.md)). The changes are listed in the
[changelog](../CHANGELOG.md).

- **Configuration:** no migration. `project.json` keeps schema version 1. The new fields
  (`target_facts`, `tracks.<track>.yocto`, and in `local.json` `ssh_targets` and
  `yocto_build_trusted`) are optional. See the
  [configuration reference](reference/CONFIGURATION_REFERENCE.md).
- **Python imports:** replace `antness.mcp_server` with `antness.mcp.server`. The old
  module still works and emits a `DeprecationWarning`.
- **CLI:** `workflow resume` and `workflow cancel` take a `RUN_ID` from `workflow status`.
  Parse `doctor` with `--format json`, not its text output.
- **Agents:** rerun `antness harness configure claude|codex` (preview first, then `--apply`)
  to register the MCP server for the project.
