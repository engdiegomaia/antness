# Daily Engineering Experience (DEX) roadmap

The Daily Engineering Experience workstream is a separate development track from the
implementation phases 01–08 documented in [ROADMAP.md](ROADMAP.md). Its objective is to make the installed SDK usable for daily
embedded engineering work: install it, discover what it can do, adopt an existing
project, connect a coding agent, and get an honest answer about what is and is not
available.

DEX contains 50 tasks (`DEX-01` … `DEX-50`) in five batches.

| Batch | Theme | Tasks | Priority | Exit gate |
|---|---|---:|---|---|
| 01 | Usability and agent integration | DEX-01 … DEX-12 | P0 | Isolated install to project adoption and local MCP tool discovery, reproducibly |
| 02 | Operational knowledge engine | DEX-13 … DEX-20 | P0 | Project documents indexed, searchable, and cited with provenance from the CLI |
| 03 | Embedded Linux engineering | DEX-21 … DEX-30 | P0 | Read-only target diagnostics with explicit authorization for anything state-changing |
| 04 | Engineering automation | DEX-31 … DEX-40 | P1 | Workflows that actually execute, with one unified evidence model |
| 05 | Documentation and distribution | DEX-41 … DEX-50 | P1 | Generated references that cannot drift from the implementation |

## Two independent axes

DEX tracks **implementation status** and **qualification status** separately, and so does
the capability model the CLI exposes.

- Completing a DEX task does not qualify it: qualification needs a reviewed record of a
  real run, shown in the [feature matrix](../reference/FEATURE_MATRIX.md).
- A passing host unit test is not live-agent, simulator, HIL, or physical-hardware
  qualification.
- A contract is not an implementation; a mock is not a live integration; a plan is not
  execution.

Implementation evidence never counts as a qualification record.

## Design constraints

These hold for every DEX task.

- **Hardware safety is unchanged.** Risk classification stays deterministic and
  registry-driven. No profile, project document, skill, or configuration value can
  downgrade the risk of an operation.
- **One execution boundary.** CLI, MCP, and the Python API route through the same
  application services. Business logic is not duplicated per interface.
- **Local-first.** No network access is required for any DEX Batch 01 capability.
- **No new mandatory dependencies.** Optional extras stay optional, and their absence is
  reported as `dependency_missing`, not as an error.
- **Honest availability.** An internal contract is never advertised as an executable
  product capability.

## Current state

See [DEX_STATUS.md](DEX_STATUS.md) for what has actually landed, with the exact
validation commands and where each result was obtained. See
[DEX_IMPLEMENTATION_PLAN.md](DEX_IMPLEMENTATION_PLAN.md) for the dependency graph and
wave ordering, [DEX_VALIDATION_MATRIX.md](DEX_VALIDATION_MATRIX.md) for validation
coverage, [DEX_BLOCKERS.md](DEX_BLOCKERS.md) for what is blocked, and
[FIELD_FEEDBACK.md](FIELD_FEEDBACK.md) for how field reports enter this roadmap.
