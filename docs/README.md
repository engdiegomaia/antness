# Antness documentation

Use this index to find the current SDK guidance and the embedded development environment
reference. The root [README](https://github.com/engdiegomaia/antness/blob/main/README.md) is the fastest path to installation and a
capability overview.

## Install and get started

- [SDK installation and quick start](https://github.com/engdiegomaia/antness/blob/main/README.md#five-minute-start) — install the Python
  package with `uv`, or use the legacy-compatible `python3 antness.py` entry point.
- [Environment setup](getting-started.md) — initialize an embedded project from the
  Antness template, select a track, and configure agent harnesses.
- [Reference projects and SDK contract examples](https://github.com/engdiegomaia/antness/blob/main/examples/README.md) — pinned MCU/Linux
  project shapes plus offline agent, workflow, simulation, and HIL plans.
- [Migration guide](MIGRATION.md) — move an existing project or configuration while
  preserving project-owned hardware context and local settings.

## Architecture and contracts

- [Architecture overview](architecture/ARCHITECTURE.md) and [module map](architecture/MODULES.md).
- [Dependency rules](architecture/DEPENDENCY_RULES.md), [data model](architecture/DATA_MODEL.md),
  and [configuration layers](architecture/CONFIGURATION.md).
- [Public API and compatibility](reference/PUBLIC_API.md) and
  [platform support evidence](reference/PLATFORM_SUPPORT.md).

## Workflows

- [Workflow engine](architecture/WORKFLOW_ENGINE.md),
  [troubleshooting plans](architecture/TROUBLESHOOTING_WORKFLOWS.md), and the
  [AI-assisted implementation workflow](ai-assisted-workflow.md).
- [MCU workflows](architecture/MCU_WORKFLOWS.md) and
  [Embedded Linux workflows](architecture/LINUX_WORKFLOWS.md).
- [Validation matrix](roadmap/VALIDATION_MATRIX.md) and
  [current roadmap status](roadmap/STATUS.md).
- [Phase 09 qualification plan](qualification/QUALIFICATION_PLAN.md),
  [operator reporting guide](qualification/REPORTING_GUIDE.md), and
  [copyable test report](qualification/USER_TEST_REPORT_TEMPLATE.md).

## Tracks and integrations

- [MCU track instructions](https://github.com/engdiegomaia/antness/blob/main/.ai/tracks/mcu/AGENTS.md) cover Zephyr, FreeRTOS/MCUXpresso,
  ESP-IDF, STM32 HAL, and NuttX.
- [Embedded Linux track instructions](https://github.com/engdiegomaia/antness/blob/main/.ai/tracks/linux-embedded/AGENTS.md) cover
  Yocto/OpenEmbedded, Torizon OS, Buildroot, kernel/device-tree, and AOSP.
- [Agent integration](architecture/AGENT_INTEGRATION.md),
  [plugins](architecture/PLUGINS.md), [MCP](https://github.com/engdiegomaia/antness/blob/main/README.md#what-works-today), and
  [multi-harness support](multi-harness.md).
- [Skills index](skill-index.md) and [integration assessments](research/TECHNOLOGY_ASSESSMENT.md).

## Safety and operations

- [Supply-chain inventory and scan](security/SUPPLY_CHAIN.md) — SPDX inventory,
  reproducible scans, current database freshness, and unresolved license attribution.
- [Safety model](architecture/SAFETY_MODEL.md),
  [approval boundaries](architecture/APPROVALS.md),
  [risk policy](architecture/RISK_POLICY.md), and
  [threat model](architecture/THREAT_MODEL.md).
- [Hardware safety rules](https://github.com/engdiegomaia/antness/blob/main/.ai/rules/shared/10-hardware-safety.md) define the required
  per-command confirmation for irreversible operations.
- [Troubleshooting](architecture/TROUBLESHOOTING_WORKFLOWS.md) and
  [known blockers](roadmap/BLOCKERS.md) describe recovery and unvalidated areas.

## Planning and decisions

- [Roadmap](roadmap/ROADMAP.md), [implementation plan](roadmap/IMPLEMENTATION_PLAN.md),
  and [migration plan](roadmap/MIGRATION_PLAN.md).
- [Architecture decision records](adr/0016-sdk-development-task-manager.md) record accepted
  design constraints and the task lifecycle used for this SDK.

## Wiki and GitHub Pages

- [Documentation site landing page](index.md) and [wiki-style user manual](wiki/Home.md).
- [GitHub Pages and Wiki publishing setup](PUBLISHING.md) explains the Actions workflow,
  repository settings, and direct Git import into the separate Wiki repository.
