# Antness SDK Wiki

Antness is a local-first embedded engineering SDK for human developers and AI coding
agents. This wiki is the user-facing index; repository documentation is the canonical
technical source.

## Start using Antness

- [User Guide](User-Guide.md) — install, initialize a project, inspect capabilities, and
  configure explicit host build/test commands.
- [Getting Started](../getting-started.md) — install the SDK, initialize or adopt MCU,
  Embedded Linux, or combined projects, and connect an agent.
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

- [Feature and support matrix](../reference/FEATURE_MATRIX.md) — what is operational and
  what is qualified.
- [Physical Verdin pilot](../qualification/VERDIN_PHYSICAL_PILOT.md) — the operator
  procedure for the first hardware validation.
- [Release gates for the 0.2.0 candidate](../roadmap/RELEASE_READINESS.md).
- [Supply-chain and security status](../security/SUPPLY_CHAIN.md) and
  [release readiness](../release-readiness.md).

## Safety and trust boundaries

- [Safety model](../architecture/SAFETY_MODEL.md),
  [risk policy](../architecture/RISK_POLICY.md), and
  [threat model](../architecture/THREAT_MODEL.md).
- [Hardware safety model](../architecture/SAFETY_MODEL.md): irreversible hardware
  operations require explicit per-command approval for the identified target.
- [Evidence store](../architecture/EVIDENCE_STORE.md): records support claims, but do not
  prove physical operations unless the trusted source and validation level are explicit.

## Product status

The current package is `0.2.0a1`, an Engineering Alpha pre-release validated on the Linux
host only. No feature is physically qualified yet; see the
[feature matrix](../reference/FEATURE_MATRIX.md) and the
[current roadmap status](../roadmap/STATUS.md).
