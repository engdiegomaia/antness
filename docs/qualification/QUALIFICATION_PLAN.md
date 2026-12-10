# Phase 09 — System Qualification and Field Validation

**Purpose:** move Antness from roadmap implementation to product qualification. The initial
eight development phases are at the end of their implementation roadmap, with FND-06
installer validation still pending. Existing implementation reports do not prove that
every feature works with real agents, supported host platforms, devices, simulators,
benches, or release infrastructure.

**Starting point:** SDK version `0.1.0`, limited implementation preview. Qualification
progress starts at **0/27**. No QAL check is marked passed. `QAL-01-01` is ready for the
operator; remaining checks are dependency-sequenced and will become ready as evidence is
reported and reviewed.

The detailed machine-readable state is in
[`.antness-development/tasks.json`](https://github.com/engdiegomaia/antness/blob/main/.antness-development/tasks.json),
[`dependencies.json`](https://github.com/engdiegomaia/antness/blob/main/.antness-development/dependencies.json), and
[`roadmap.json`](https://github.com/engdiegomaia/antness/blob/main/.antness-development/roadmap.json). The task IDs below are the
stable identifiers to include in every report.

## Initial roadmap status reported

| Phase | Workstream | Implementation report | Product qualification still required |
|---|---|---|---|
| 01 | Foundation and Developer Experience | Implemented; Linux installer evidence exists | Native Windows/WSL installer acceptance (FND-06, QAL-02) |
| 02 | Core Runtime and Policy Engine | Implementation complete | Independent architecture/security review and adversarial policy checks |
| 03 | MCU and Embedded Linux Engines | Implementation complete | Real target and recovery evidence for the declared support scope |
| 04 | Agent Integration | Contracts/adapters implemented | Real Codex, Claude Code, MCP, ACP, and multi-agent runs |
| 05 | Hardware Knowledge and Context | Implementation complete | Requirement traceability and source-grounded behavior review |
| 06 | Agentic Workflows | Implementation complete | Real multi-agent workflow, permission, cancellation, and recovery evidence |
| 07 | Simulation and HIL | Contracts/adapters implemented | Practical QEMU, Renode, Verdin/ESP32, and SoftPLC HIL runs |
| 08 | Production Readiness | Implementation complete; package remains 0.1.0 | Licenses, platforms, artifacts, remote CI, signing, and authorized publication |

This matrix summarizes the current reports and proposed qualifications; it is not a new
source-code audit. QAL-01 performs that independent audit and can revise these dispositions
with code references and evidence.

## Qualification rules

- The operator runs the checks and reports the results. Antness maintainers record only
  evidence the operator supplies; no pass is inferred from implementation, mocks, or
  previous host tests.
- Record product and SDK versions, host/target identity, exact steps or commands,
  outcome, evidence location, and limitations. Keep mock, live-provider, simulator, HIL,
  and physical-hardware evidence distinct.
- A check may be `passed`, `partial`, `failed`, or `blocked`. Only a reviewed pass reaches
  `COMPLETED`. Partial, failed, and blocked results remain open and do not unlock dependent
  checks or satisfy release gates.
- For hardware, follow the target project's `AGENTS.md`, read its hardware safety rule,
  identify the target and recovery path, and obtain explicit per-command approval before
  irreversible writes. These documents do not authorize flashing or deployment.
- A QAL group closes only after each listed item has evidence, review, and an explicit
  result. Findings become tracked follow-up tasks; they are not silently waived.
- The existing FND-06 native Windows/WSL installer validation remains a separate task.
  `QAL-02-02` depends on FND-06 and cannot advance ahead of it.

## QAL-01 — Independent technical review (4 checks, P0)

| ID | Check | Required output |
|---|---|---|
| QAL-01-01 | Audit implementation against the original 89-activity roadmap | Activity-to-code disposition: operational, partial, mocked, placeholder, unavailable, or not found; cite files and evidence. |
| QAL-01-02 | Inventory operational features, partial paths, mocks, placeholders, and unavailable integrations | Capability inventory with real-vs-mock execution boundaries and conditions. |
| QAL-01-03 | Trace original acceptance criteria to implementation, tests, and evidence | Traceability matrix; identify requirements with no behavioral test or evidence. |
| QAL-01-04 | Independently review architecture and security boundaries | Findings by severity, affected boundary, exploit/failure scenario, evidence, and remediation owner. |

**Exit gate:** all original activities have a disposition; acceptance criteria are traced;
critical/high findings have an owner and resolution plan. The audit itself does not mark
features as validated.

## QAL-02 — Cross-platform compatibility (5 checks, P0)

| ID | Check | Required output |
|---|---|---|
| QAL-02-01 | Qualify native Linux install and SDK use | Clean-environment install, CLI, package resources, and documented commands. |
| QAL-02-02 | Qualify native Windows install and SDK use | Installer copy mode, paths/ACLs, CLI and package behavior; also close FND-06 with evidence. |
| QAL-02-03 | Qualify WSL2 install and SDK use | WSL distribution/version, filesystem mode, installer behavior, CLI and package checks. |
| QAL-02-04 | Qualify macOS install and SDK use | macOS version/architecture, clean install, CLI and package checks. |
| QAL-02-05 | Verify Python compatibility, including legacy Python 3.9 where supported | Test each declared version and optional extra; record unsupported versions without changing metadata implicitly. |

**Exit gate:** published platform and Python claims match the observed matrix. No host is
called supported based only on static parsing or CI configuration.

## QAL-03 — Real agent integration (5 checks, P0)

| ID | Check | Required output |
|---|---|---|
| QAL-03-01 | Run a real Codex end-to-end integration | Client/server versions, configured project, allowed tools, permission behavior, logs, and limitations. |
| QAL-03-02 | Run a real Claude Code end-to-end integration | Same evidence fields as Codex; note capability differences. |
| QAL-03-03 | Run MCP end-to-end with the actual Antness SDK server and client flow | Negotiation, tool discovery, successful and rejected requests, cancellation/timeout, evidence behavior. |
| QAL-03-04 | Run ACP end-to-end with a real compatible peer | Negotiation, session lifecycle, events, permission requests, cancellation, and disconnect recovery. |
| QAL-03-05 | Use Antness for a multi-agent workflow in the SoftPLC project | Agent identities, handoffs, permissions, cancellation, failure recovery, and evidence provenance. |

**Exit gate:** each integration is labeled live or mocked; only live runs count toward this
gate. Provider output is not hardware-operation evidence.

## QAL-04 — Hardware, simulators, and HIL (5 checks, P1)

| ID | Check | Required output |
|---|---|---|
| QAL-04-01 | Qualify the Verdin i.MX95 with Dahlia carrier-board workflow | Exact module/carrier/revision, toolchain and image versions, observed build/boot/diagnostic behavior, recovery path. |
| QAL-04-02 | Qualify ESP32 with ESP-IDF | Exact board/chip and ESP-IDF version, build/test/serial observations, recovery path. |
| QAL-04-03 | Execute supported QEMU scenarios | QEMU version, machine/profile, guest artifact digest, scenario, observations, and limits. |
| QAL-04-04 | Execute supported Renode scenarios | Renode version, platform/model, artifact digest, scenario, observations, and limits. |
| QAL-04-05 | Run HIL with SoftPLC | Bench/SoftPLC identity and versions, wiring/configuration reference, scenario, observations, abort and recovery outcome. |

**Exit gate:** simulator evidence is not described as physical-device evidence; HIL reports
identify the bench and test setup. No unsupported peripheral, timing, or board claims.

## QAL-05 — Security and licenses (4 checks, P1)

| ID | Check | Required output |
|---|---|---|
| QAL-05-01 | Verify upstream dependency licenses and approve policy | Package/version/source/license expression and evidence; unresolved metadata stays unresolved. |
| QAL-05-02 | Scan source and release artifacts | Scanner/version/database freshness, source/wheel/sdist digests, sanitized findings, exclusions. |
| QAL-05-03 | Run adversarial policy-engine tests | Threat cases, authorization boundary, expected/observed decisions, regressions. |
| QAL-05-04 | Verify agent isolation | Adversarial filesystem/process/network cases, isolation controls, escape attempts, residual risks. |

**Exit gate:** no `NOASSERTION` is treated as a license grant; secret-bearing raw reports
are kept private; critical/high security findings are resolved or explicitly accepted by
the authorized owner.

## QAL-06 — Release qualification (4 checks, P1)

| ID | Check | Required output |
|---|---|---|
| QAL-06-01 | Install and exercise the candidate in a clean environment | Reproducible install from documented distribution; CLI and package-content checks. |
| QAL-06-02 | Run and review remote CI on the release-candidate commit | Commit identity, workflow run link, job results, and resolved failures. |
| QAL-06-03 | Verify protected publishing, signing, and provenance without publishing | Environment reviewers/branch rules, trusted publisher identity, signature/provenance verification. |
| QAL-06-04 | Publish the first explicitly authorized version | Written authorization, exact version/tag/digests, successful publication and post-publication install verification. |

**Exit gate:** QAL-06-04 is not started until all prior gates pass and the release owner
explicitly authorizes publication. A passing dry run or protected workflow does not
authorize upload.

## Proposed version progression

| Version | Label | Qualification evidence expected |
|---|---|---|
| `0.1.0` | Implementation Preview | Current reported state; limited host validation, not generally qualified. |
| `0.2.0` | Qualified Alpha | QAL-01 technical review and QAL-02 compatibility gates resolved. |
| `0.3.0` | Hardware-Validated Alpha | QAL-03 real-agent and QAL-04 hardware/simulation gates resolved. |
| `0.5.0` | Public Beta | External and Micron project use with documented feedback and resolved release-blocking findings. |
| `0.9.0` | Release Candidate | Public API/contract stabilization; all security and release-candidate gates except final authorization complete. |
| `1.0.0` | Stable Release | All qualification gates passed and QAL-06-04 explicitly authorized and completed. |

These are proposed targets, not package-version changes. Do not edit `pyproject.toml`, tag,
publish, or describe a version as qualified until the matching gates and approvals are
recorded.
