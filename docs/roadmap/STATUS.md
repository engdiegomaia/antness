# ANTNESS SDK — Implementation Status

Current phase: 03 — MCU and Embedded Linux Engines
Target release: v0.4.0 (implementation in progress; release gates remain open)
Branch: `feat/antness-branding`
Latest implementation commit: `5812298` (EMB-01 platform backend interface).

## Tasks completed

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- CORE-01 through CORE-12, including shared contracts, runtime, policy, approvals, evidence storage, development management, plugin interfaces, and cross-module contract regression coverage.
- EMB-01 vendor-neutral `PlatformBackend` protocol, immutable capability descriptors, request-bound dispatch, fail-closed unsupported operations, and result identity validation.

## Tasks pending

- EMB-02 — migrate existing MCU build, probe, serial, and flow tools behind the new interface.
- Remaining MCU/Linux backends, agent integrations, context, workflows, simulation, HIL, and production readiness.
- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, native Windows ACL validation, and physical hardware validation.

## Implemented capabilities

- Installable `src/antness` package, console entry point, legacy CLI adapter, branding assets, and safe Linux installer.
- Project inspection/validation/initialization, diagnostics, configured build/test, report, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged schemas.
- Deterministic risk policy; approval lifecycle defaults to deny and binds operation, requester, parameters digest, target, backend, artifact hash, policy, timeout, expiry, and nonce.
- Confined artifact registration and sealed verified snapshots for artifact-bound approval consumption.
- Local SQLite evidence schema for operations, events, artifacts, approvals, reservations, workflows, sessions, and validation records.
- Platform backend interface for MCU/Linux tracks; standard operation names and explicit capabilities; request-bound dispatch validates backend selection and returned result identity.

## Tests executed

- Pytest: 365 passed, 61 subtests passed.
- Unittest discovery: 108 passed.
- Offline evaluations: 17 passed.
- Ruff for `src` and `tests`; mypy for all 36 SDK source files; development manager validation; `git diff --check`.
- Independent Python review approved EMB-01 after request, backend-selection, and result identity checks were added.

## Validation environment

Host Linux, CPython 3.12.3. No simulator, physical hardware, vendor toolchain, GitHub-hosted workflow, native Windows ACL, native Windows/WSL installer, or live agent provider was exercised for EMB-01.

## Known limitations

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- The platform protocol defines a boundary only; no concrete SDK MCU/Linux backend uses it yet.
- EvidenceStore is not yet wired to runtime operations or approval lifecycle.
- Windows ACL and network-filesystem behavior are unverified.
- No protected hardware backend or live human identity provider is connected.
- Configured build/test commands run project-controlled code; the process executor is not an OS sandbox.

## Next eligible implementation batch

EMB-02 — migrate existing MCU tools through the backend interface without changing their current safety controls.
