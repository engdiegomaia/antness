# ANTNESS SDK — Implementation Status

Current phase: 02 — Core Runtime and Policy Engine
Target release: v0.3.0 (acceptance gate incomplete)
Branch: `feat/antness-branding`
Current commit: `f852453` (CORE-08); CORE-09 is validated/reviewed and ready for its local milestone commit.

## Tasks completed

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- CORE-01 through CORE-09, including contracts, process execution, event fan-out, layered configuration, deterministic risk, operation-bound approvals, confined artifact identity, and local SQLite evidence persistence.

## Tasks pending

- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- CORE-10 through CORE-12.
- Embedded backend, agent, context, workflow, simulation, HIL, and production-readiness tasks.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, native Windows ACL validation, and physical hardware validation.

## Implemented capabilities

- Installable `src/antness` package, console entry point, legacy CLI adapter, branding assets, and safe Linux installer.
- Project inspection/validation/initialization, diagnostics, configured build/test, report, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged schemas.
- Deterministic risk policy; approval lifecycle defaults to deny and binds operation, requester, parameters digest, target, backend, artifact hash, policy, timeout, expiry, and nonce.
- Confined artifact registration and sealed verified snapshots for artifact-bound approval consumption.
- `EvidenceStore` schema v1 for projects, targets, operations, events, artifacts, approvals, reservations, workflows, sessions, and validation evidence; bounded secret-safe records, sanitized export, foreign-key integrity, and terminal-history retention.

## Tests executed

- Pytest: 301 passed, 48 subtests passed.
- Unittest discovery: 108 passed.
- Offline evaluations: 17 passed.
- Ruff, mypy (31 SDK source files), and `git diff --check` passed.
- Independent database review approved CORE-09 after security and retention fixes.

## Validation environment

Host Linux, CPython 3.12.3. POSIX file mode was tested. No simulator, physical hardware, GitHub-hosted workflow, native Windows ACL, native Windows/WSL installer, or live agent provider was exercised.

## Known limitations

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- EvidenceStore is not yet wired to runtime operations or the approval lifecycle; those remain explicit integration work.
- Windows ACL and network-filesystem behavior are unverified.
- No protected hardware backend or live human identity provider is connected.
- Configured build/test commands run project-controlled code; the process executor is not an OS sandbox.
- Whole-repository Ruff has pre-existing legacy/embedded findings outside the SDK lint scope.

## Remaining acceptance criteria

- Complete CORE-10 through CORE-12 and protected-operation negative tests before claiming Phase 02 complete.
- Complete native Windows/WSL installer validation before claiming Phase 01 or v0.2.0 ready.

## Next eligible implementation batch

CORE-10 — integrate implementation gates with persistent SDK development management without conflating runtime project state.
