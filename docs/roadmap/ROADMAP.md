# Antness SDK roadmap

The original implementation plan contains 89 activities across eight release
workstreams. Its former private task catalog also tracked one follow-up and ten release
tasks. Phase 09 adds 27 system qualification and field validation checks. This tracked
document and the qualification plan are the public status and acceptance criteria; private
development manifests are not included in the SDK repository.
Runtime project state remains under `.antness/`.

| Phase | Workstream | Target | Tasks | Gate |
|---|---|---|---:|---|
| 01 | Foundation and Developer Experience | v0.2.0 | 10 | Installable package, compatible CLI, safe install, preserved behavior |
| 02 | Core Runtime and Policy Engine | v0.3.0 | 12 | One policy-enforced execution path for implemented operations |
| 03 | MCU and Embedded Linux Engines | v0.4.0 | 13 | Local inspection, diagnostics, builds, tests, device/evidence flows |
| 04 | Agent Integration | v0.5.0 | 12 | Agent tools share the CLI runtime and policy boundary |
| 05 | Hardware Knowledge and Context Engine | v0.6.0 | 10 | Local source-grounded retrieval with provenance |
| 06 | Agentic Workflow Engine | v0.7.0 | 12 | Restart-safe workflow execution with safe recovery |
| 07 | Simulation and Hardware-in-the-Loop | v0.8.0 | 10 | Reproducible simulation and clearly identified hardware evidence |
| 08 | Production Readiness | v0.9.0–v1.0.0 | 10 | Stable contracts, packaging, security review, and release evidence |
| 09 | System Qualification and Field Validation | v0.2.0–v1.0.0 | 27 | Operator-reported evidence for platform, agents, hardware, security, and release gates |

Phases 01–08 describe implementation work; implementation status alone does not qualify
the product. Phase 09 is operator-run: maintainers record results only after the operator
reports evidence for each task ID. QAL tests have not been run or passed at plan creation.
`FND-06` native Windows/WSL installer validation remains separately pending. Planned
integrations are not advertised as available until their acceptance criteria and validation
evidence are complete. No physical hardware or remote release action is implied by this
roadmap.

## Daily Engineering Experience workstream

The Daily Engineering Experience (DEX) workstream is tracked separately from phases
01–09. It contains 50 tasks across five batches aimed at daily usability of the installed
SDK. Completing a DEX task does not complete a Phase 09 `QAL-*` check.

- [DEX roadmap](DEX_ROADMAP.md) and [DEX implementation plan](DEX_IMPLEMENTATION_PLAN.md).
- [DEX status](DEX_STATUS.md), [DEX validation matrix](DEX_VALIDATION_MATRIX.md), and
  [DEX blockers](DEX_BLOCKERS.md).
- [Field feedback](FIELD_FEEDBACK.md) is the intake path for reports from real
  engineering use.
