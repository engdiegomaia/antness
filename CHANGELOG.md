# Changelog

All notable changes to the Antness SDK. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Before 1.0, a minor release may contain
breaking changes; each one is listed under **Changed** or **Removed** with its migration.

"Validated" in this file means host-tested on Linux with CPython 3.12 unless a different
environment is named. Nothing below is physically qualified. See the
[feature matrix](docs/reference/FEATURE_MATRIX.md).

## [Unreleased]

### Added

- **Mixed-system workflow (DEX-39):** a `system` section in `.antness/project.json`
  declares components with their own repositories (Linux, MCU, simulator, HMI), their
  targets, the links between them, and an optional HIL bench. `antness workflow run system`
  inspects the repositories, builds and tests each component with its own evidence,
  validates artifacts, runs declared link checks, and writes one report. Targets, links
  without a check, and HIL stay pending. A declared bench needs abort and recovery
  procedures and always waits for a human approval; a bench run is reported as awaiting
  review, never as validated. Example: `examples/mixed-system`.
- **Embedded benchmark framework (DEX-40):** `evals/benchmark` compares a coding agent
  without and with Antness under controlled variables. Four scenarios have behavioral
  oracles; six more are registered with their prerequisites. Offline oracle checks are
  kept apart from real comparisons, and `compare` refuses mismatched variables or too few
  trials. No comparative run has been performed, so there are no results.

## [0.2.0a1] — 2026-12-11 (pre-release; not tagged or published)

First pre-release of **0.2.0 — Engineering Alpha**. The package version is `0.2.0a1`; no
tag, GitHub release or PyPI publication exists. The final `0.2.0` waits for the release
gate in [RELEASE_READINESS](docs/roadmap/RELEASE_READINESS.md), which still has open
hardware and independent-review items.

### Added

- **Adoption and setup:** `antness adopt` (ownership-aware adoption of an existing project),
  `antness setup` (non-destructive environment planning), and composable engineering
  profiles (`antness profile`), including a Verdin profile with declared target facts.
- **Diagnostics:** a sectioned `antness doctor` that also checks the tools of the selected or declared engineering profiles (`--profile`), and `antness capabilities` with one
  authoritative CLI availability model.
- **Agent integration:** `antness harness configure|validate` for project-scoped MCP
  entries in Claude Code (`.mcp.json`) and Codex (`.codex/config.toml`). Registration was
  tested by handshake; no live-agent qualification was performed.
- **Skills:** a bundled skill catalog, with `antness skill list|search|inspect|install|update`.
- **Knowledge base:** `antness context` with incremental indexing, provenance and
  target-aware bundles, exposed read-only over MCP (`context_search`,
  `context_document_inspect`, `context_target_summary`).
- **Embedded Linux:**
  - controlled SSH diagnostics with pinned host keys and a read-only allowlist
    (`antness diagnose linux`);
  - camera and multimedia reports;
  - static Compose inspection and a read-only Docker runtime report (`antness container`);
  - offline Device Tree `inspect|validate|compare` (`antness dt`);
  - kas inspection, host preflight and gated kas builds (`antness yocto`).
- **Cases, reports and evidence:** engineering cases with evidence-based reports
  (`antness case`), and unified evidence query, provenance separation and export to JSON,
  Markdown, JUnit or a bundle (`antness evidence`). Retention reports but never deletes.
- **Workflows:** an executor with persistent runs (`antness workflow run|status|cancel|resume|reconcile`),
  and reusable diagnostic workflows (`antness diagnose workflow`).
- **MCU:** `antness monitor` and `antness debug probes|info|registers` through the guarded
  backend. R2 operations need a single-use approval token bound to the target and the
  parameters. Flash, erase and reset are not offered.
- **Artifacts:** `antness artifact list|inspect|validate` for ELF, HEX, MAP, DTB and image
  headers. Artifacts are never executed.
- **Simulation:** `antness simulate list|run` with managed QEMU x86 and native_sim
  scenarios. Results are recorded as `validated_on: simulator`.
- **Generated references, checked for drift in CI:**
  [CLI](docs/reference/CLI.md), [MCP tools](docs/reference/MCP_TOOLS.md),
  [configuration](docs/reference/CONFIGURATION_REFERENCE.md) with JSON Schemas in
  `schemas/config/`, and the [feature matrix](docs/reference/FEATURE_MATRIX.md).
- **Documentation quality gate:** `scripts/check_docs.py` checks links, anchors, snippets
  and CLI syntax.

### Changed

- The MCP server, its tool registry and the execution boundary were consolidated into
  `antness.mcp`. Every MCP tool dispatches only operations listed in
  `antness.mcp.registry.MCP_TOOLS`.
- `antness workflow resume` and `antness workflow cancel` now act on a persisted run and
  require a `RUN_ID`. `workflow run engineering`, or `workflow run NAME --definition FILE`,
  uses the new executor. Configured workflows in `project.json` still run as before.
- `antness doctor` output is grouped into sections. Scripts that parse its text output
  should switch to `--format json`.
- Configured `build`/`test` evidence records the requested validation environment
  separately from the observed execution environment (`host`).
- The getting-started guide is centered on the installed SDK. The template and
  `install.sh` workflow is documented separately.

### Deprecated

- `antness.mcp_server`: import `antness.mcp.server` instead. The alias emits a
  `DeprecationWarning` and will be removed in a future release.

### Fixed

- Stale bytecode in wheel builds (installation acceptance suite).
- SDK CI checks no longer depend on checkout-only assets.
- Generated harness pointer files are aligned with the SDK.

### Security

- Protected MCU operations use approvals that are single-use, short-lived (300 s), and
  bound to the operation, the target identity and a parameter digest. R3 and above cannot
  be approved from the CLI.
- SSH diagnostics refuse unknown host keys and run only allowlisted read-only commands.
  There is no generic remote shell, over MCP or the CLI.
- Evidence bundles exclude `local.json`, `known_hosts`, keys and `.env` files.

### Known limitations

- Only Linux with CPython 3.12 is validated. Windows, WSL and macOS are not.
- No physical hardware validation has been recorded. The Verdin SSH pilot is pending an
  operator ([procedure](docs/qualification/VERDIN_PHYSICAL_PILOT.md)), and SoftPLC work
  is blocked on hardware.
- Renode scenarios return instructions only. native_sim was exercised with a host
  executable, not with a Zephyr build.
- No live Claude Code or Codex session has been qualified against the MCP tools.

### Upgrade notes

- No configuration migration is required: `project.json` schema version 1 is unchanged.
  New optional fields (`target_facts`, `tracks.*.yocto`, `ssh_targets`,
  `yocto_build_trusted`) are additive.
- Reinstall from the checkout (`uv tool install --force '.[mcp,skills]'`) to get the new
  commands, then run `antness doctor`.

## [0.1.0]

First SDK snapshot: core contracts, the risk policy engine, the configuration layers
(project, local and state), the CLI skeleton, the MCU and Embedded Linux engines, the
evidence store, plugins, and the first MCP server. Validated on the Linux host only.
