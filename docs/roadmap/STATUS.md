# ANTNESS SDK — Implementation Status

Current phase: 03 — MCU and Embedded Linux Engines
Target release: v0.4.0 (implementation in progress; release gates remain open)
Branch: `feat/antness-branding`
Latest implementation commit: `21cdc233` (CORE-12 contract testing).

## Tasks completed

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- CORE-01 through CORE-09, including contracts, process execution, event fan-out, layered configuration, deterministic risk, operation-bound approvals, artifact identity, and local SQLite evidence persistence.
- CORE-10 development task manager and evidence-backed implementation gates, committed as `c9ae87f` with completion bookkeeping in `7ddcf44`.
- CORE-11 versioned plugin contracts and pinned discovery/loading, committed as `348e1cf` with completion bookkeeping in `e3cb587`.
- CORE-12 cross-module contract regression tests, committed as `21cdc233`; task completion state and recovery checkpoint are recorded in a follow-up bookkeeping commit.

## Tasks pending

- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- EMB-01 — PlatformBackend interface is the next eligible task.
- Remaining MCU/Linux backends, agent integrations, context, workflows, simulation, HIL, and production readiness.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, native Windows ACL validation, and physical hardware validation.

## Implemented capabilities

- Installable `src/antness` package, console entry point, legacy CLI adapter, branding assets, and safe Linux installer.
- Project inspection/validation/initialization, diagnostics, configured build/test, report, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged schemas.
- Deterministic risk policy; approval lifecycle defaults to deny and binds operation, requester, parameters digest, target, backend, artifact hash, policy, timeout, expiry, and nonce.
- Confined artifact registration and sealed verified snapshots for artifact-bound approval consumption.
- `EvidenceStore` schema v1 for projects, targets, operations, events, artifacts, approvals, reservations, workflows, sessions, and validation evidence; bounded secret-safe records, sanitized export, foreign-key integrity, and terminal-history retention.
- Development task manager validates the 90-task roadmap/dependency DAG, serializes atomic task updates, enforces evidence-backed lifecycle transitions, and isolates SDK gates from project runtime gates.
- Cross-module contract test verifies trusted R3 classification, a distinct human approval and one-time consumption, event ordering, and strict model revalidation after SQLite reopen. The synthetic operation remains pending; no hardware action is represented as successful.

## Tests executed

- Pytest: 358 passed, 61 subtests passed.
- Unittest discovery: 108 passed.
- Offline evaluations: 17 passed.
- Ruff for `src` and `tests`; mypy for all 34 SDK source files; development manager validation; `git diff --check`.
- Independent Python review approved CORE-12 after the validation-evidence wording was narrowed.

## Validation environment

Host Linux, CPython 3.12.3. No simulator, physical hardware, GitHub-hosted workflow, native Windows ACL, native Windows/WSL installer, or live agent provider was exercised for CORE-12.

## Known limitations

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- EvidenceStore is not yet wired to runtime operations or the approval lifecycle; those remain integration work.
- Windows ACL and network-filesystem behavior are unverified.
- No protected hardware backend or live human identity provider is connected.
- Configured build/test commands run project-controlled code; the process executor is not an OS sandbox.
- Whole-repository Ruff has pre-existing legacy/embedded findings outside the SDK lint scope.

## Next eligible implementation batch

EMB-01 — define the `PlatformBackend` interface and capability declarations.
