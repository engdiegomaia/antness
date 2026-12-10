# Antness SDK Wiki

Antness is a local-first embedded engineering environment and SDK for human developers
and AI coding agents. This wiki is the user-facing index; the repository documentation
and task manifests remain the canonical technical sources.

## Start using Antness

- [User Guide](User-Guide.md) — install, initialize a project, inspect capabilities, and
  configure explicit host build/test commands.
- [Project setup](../getting-started.md) — scaffold MCU, Embedded Linux, or combined
  projects.
- [CLI and examples](https://github.com/engdiegomaia/antness/blob/main/README.md#five-minute-start) — supported commands and limits.
- [Configuration](../architecture/CONFIGURATION.md) — project, local, and runtime state.
- [Platform support](../reference/PLATFORM_SUPPORT.md) — evidence-backed support matrix.

## Engineering workflows

- [MCU workflows](../architecture/MCU_WORKFLOWS.md) — build, test, debug, serial, and
  device-operation boundaries.
- [Embedded Linux workflows](../architecture/LINUX_WORKFLOWS.md) — current read-only and
  configured host operation scope.
- [Agent integration](../architecture/AGENT_INTEGRATION.md) and
  [multi-harness setup](../multi-harness.md).
- [Workflow engine](../architecture/WORKFLOW_ENGINE.md) and
  [simulation/HIL contracts](../architecture/SIMULATION.md).

## Qualification and release

- [Phase 09 qualification plan](../qualification/QUALIFICATION_PLAN.md) — the 27
  operator-run qualification checks.
- [Report test results](../qualification/REPORTING_GUIDE.md) — how to submit evidence so
  progress can be recorded accurately.
- [Copyable report template](../qualification/USER_TEST_REPORT_TEMPLATE.md).
- [Version progression and release gates](../qualification/QUALIFICATION_PLAN.md#proposed-version-progression).
- [Supply-chain and security status](../security/SUPPLY_CHAIN.md) and
  [release readiness](../release-readiness.md).

## Safety and trust boundaries

- [Safety model](../architecture/SAFETY_MODEL.md),
  [risk policy](../architecture/RISK_POLICY.md), and
  [threat model](../architecture/THREAT_MODEL.md).
- [Hardware safety rule](https://github.com/engdiegomaia/antness/blob/main/.ai/rules/shared/10-hardware-safety.md): irreversible
  hardware operations require explicit per-command approval for the identified target.
- [Evidence store](../architecture/EVIDENCE_STORE.md): records support claims, but do not
  prove physical operations unless the trusted source and validation level are explicit.

## Product status

The current package is `0.1.0` and is a limited implementation preview. The first
qualification task is `QAL-01-01`. No QAL check is reported as passed yet. See the
[current roadmap status](../roadmap/STATUS.md).
