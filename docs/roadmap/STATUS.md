# ANTNESS SDK — Implementation Status

Current phase: 03 — MCU and Embedded Linux Engines

Target release: v0.4.0 (implementation in progress; release gates remain open)

Branch: `feat/antness-branding`

Latest implementation commit: `d445574` (EMB-02 guarded MCU tools adapter).

## Completed tasks

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- CORE-01 through CORE-12, including contracts, runtime, policy, approvals, evidence storage, development management, plugins, and contract regression coverage.
- EMB-01 platform backend interface, capability checks, request-bound dispatch, and result identity validation.
- EMB-02 MCU compatibility backend for existing build, probe, serial, and flow CLIs. It uses bounded process execution, confines build paths to the selected workspace, requires a trusted authorizer for R2+ target interactions, and blocks deployment until approved sealed artifact bytes can be consumed.

## Pending work

- EMB-03 MCU build-system adapters, starting with Zephyr and ESP-IDF.
- Remaining MCU and Linux backends, agent integrations, context, workflows, simulation, HIL, and production readiness.
- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, native Windows ACL validation, and physical hardware validation.

## Implemented capabilities

- Installable `src/antness` package, `antness` console entry point, legacy CLI adapter, approved branding assets, and safe Linux installer.
- Project inspection, validation, initialization, diagnostics, configured build/test, reports, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged JSON Schemas. `OperationResult` details use schema 1.1 with an explicit strict migration from 1.0.
- Deterministic risk policy; approvals bind operation, requester, parameters digest, target, backend, artifact hash, policy, timeout, expiry, and nonce.
- Confined artifact registration and sealed verified snapshots for artifact-bound approval consumption.
- Local SQLite evidence schema for operations, events, artifacts, approvals, reservations, workflows, sessions, and validation records.
- MCU backend delegates only through `ProcessExecutor`; caller-provided executable paths and legacy confirmation tokens are rejected. Pre-cancelled work is not launched. Unavailable deployment operations are not advertised.

## Validation evidence

- Pytest: 384 passed and 61 subtests passed.
- Unittest discovery: 108 passed; offline evaluations: 17 passed.
- Ruff passed for `src` and `tests`; mypy passed for all 37 SDK source files; development manifest validation and `git diff --check` passed.
- Independent Python review approved EMB-02 after executable path, pre-cancellation, workspace confinement, and capability advertisement findings were fixed.
- Host Linux, CPython 3.12.3 only. No simulator, physical hardware, vendor toolchain, remote CI, native Windows/WSL validation, or live agent provider was exercised.

## Known limitations

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- The MCU backend does not have a trusted human approval channel configured by default; target-interacting operations fail closed.
- Flash, deploy, build-flash, and verify are unavailable until the backend consumes the exact sealed artifact bytes bound to approval.
- EvidenceStore is not yet wired to runtime operations or approval lifecycle.
- Windows ACL and network-filesystem behavior are unverified. Configured project builds execute project-controlled code; ProcessExecutor is not an OS sandbox.

## Next eligible implementation batch

EMB-03 — MCU build-system adapters, beginning with Zephyr and ESP-IDF. EMB-03 is READY. No physical hardware was accessed; hardware writes still require per-command user confirmation.
