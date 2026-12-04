# ANTNESS SDK — Implementation Status

Current phase: 02 — Core Runtime and Policy Engine
Target release: v0.3.0 (acceptance gate incomplete)
Branch: `feat/antness-branding`
Current commit: `964418f` (CORE-07); CORE-08 is validated/reviewed and ready for its local milestone commit.

## Tasks completed

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- CORE-01 through CORE-08, including strict contracts, shared process execution, bounded events, layered configuration, deterministic risk classification, one-use approval lifecycle, confined artifact identity, and sealed snapshots for artifact-bound approval consumption.

## Tasks pending

- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- CORE-09 through CORE-12.
- Embedded backend, agent, context, workflow, simulation, HIL, and production-readiness tasks.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, and physical hardware validation.

## Implemented capabilities

- Installable `src/antness` package, console entry point, legacy CLI adapter, branding assets, and safe Linux installer.
- Project inspection/validation/initialization, diagnostics, configured build/test, report, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged schemas.
- Deterministic risk policy; approval lifecycle defaults to deny and binds operation, requester, parameters, target, backend, artifact hash, policy, timeout, expiry, and nonce.
- Artifact registration records path, type, size, SHA-256, producing operation, target, timestamp, toolchain, and build-configuration hash. Reads are bounded, descriptor-relative, no-follow, and reverified.
- Artifact-bound approval consumption returns a sealed snapshot of verified bytes; downstream backends must use that handle and fail closed if snapshot support is unavailable. No hardware backend currently consumes the API.

## Tests executed

- Pytest: 285 passed, 48 subtests passed.
- Unittest discovery: 108 passed.
- Offline evaluations: 17 passed.
- Ruff, mypy (30 source files), and `git diff --check` passed.
- Independent security re-review approved the sealed artifact snapshot TOCTOU fix.

## Validation environment

Host Linux, CPython 3.12.3. No simulator, physical hardware, GitHub-hosted workflow, native Windows/WSL environment, or live agent provider was exercised.

## Known limitations

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- Artifact and approval state remain process-local until CORE-09 persistence.
- No protected hardware backend or live human identity provider is connected to the approval engine.
- Configured build/test commands run project-controlled code; the process executor is not an OS sandbox.
- Whole-repository Ruff has pre-existing legacy/embedded findings outside the SDK lint scope.

## Remaining acceptance criteria

- Implement CORE-09 through CORE-12 and satisfy protected-operation negative tests before claiming Phase 02 complete.
- Complete the FND-06 native Windows/WSL installer matrix before claiming Phase 01 or v0.2.0 ready.

## Next eligible implementation batch

CORE-09 — SQLite evidence store, migrations, transaction handling, sanitized export, and recovery behavior.
