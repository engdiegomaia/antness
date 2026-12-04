# ANTNESS SDK — Implementation Status

Current phase: 02 — Core Runtime and Policy Engine
Target release: v0.3.0 (acceptance gate incomplete)
Branch: `feat/antness-branding`
Current commit: `efe54ea72be598d09da237faa065ddf9af614377`

## Tasks completed

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- FND-08-FOLLOWUP-01: repository tests/evaluations use the locked offline SDK environment when available; template fallback remains.
- CORE-01: eleven strict versioned contracts, generated draft 2020-12 schemas, packaged resources, and schema/model tests.
- CORE-02: bounded shared host process executor with redaction, cancellation, controlled environment, structured outcomes, and SDK operation routing.
- CORE-03: bounded POSIX process-group SIGTERM/SIGKILL cleanup with separate direct/group confirmation and uncertainty reporting.
- CORE-04: bounded local `OperationEvent` fan-out, sequence/correlation checks, queue overflow reporting, and loop-owned close behavior.
- CORE-05: typed project/local/state contracts, ownership checks, explicit in-memory migrations, bounded strict JSON loader, provenance resolver, and shared CLI integration.

## Tasks pending

- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- CORE-06 through CORE-12 remain.
- All embedded backend, agent, context, workflow, simulation, HIL, and production-readiness tasks remain pending.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, and physical hardware validation remain pending.

## Implemented capabilities

- Installable `src/antness` package, console entry point, legacy CLI adapter, branding assets, and safe Linux installer.
- Project inspection/validation/initialization, diagnostics, configured build/test, report, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged schemas.
- Layered configuration is validated before configured project operations. Reads never rewrite local/state files; migrations are explicit and in-memory.
- Configuration resolution records its selected source and restricts source precedence by field owner.
- `init --apply` uses descriptor-relative no-follow creation on supported systems and returns a conflict when safe creation is unavailable.
- Bounded process execution with explicit argv/cwd, output capture/redaction, timeout/cancellation, no retry, and uncertain side-effect reporting on abnormal exit.
- Local event bus with a 64 MB default worst-case queue reservation (80 MB configured cap), 128 KB event bound, per-operation sequencing/correlation, drop counts, and no persistence/replay.

## Tests executed

- Pytest: 244 passed, 61 subtests passed; 90.26% total branch coverage.
- Unittest discovery: 105 passed.
- Offline evaluations: 17 passed.
- SDK-scoped Ruff and strict mypy passed; schema generation consistency passed.
- `scripts/validate.sh` passed with the locked offline SDK environment. Stale Gemini/Copilot pointer warnings remain.
- sdist/wheel build and isolated installed-wheel EventBus/schema/CLI smoke passed.
- Independent review approved CORE-02, CORE-03, CORE-04, and the validation-wrapper follow-up after findings were corrected.

## Validation environment

Host Linux, CPython 3.12.3. No simulator, physical hardware, GitHub-hosted workflow, native Windows/WSL environment, or live agent provider was exercised.

## Known limitations

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- Windows process cleanup only attempts direct-process termination; native Windows behavior is not verified.
- Native Windows `init --apply` fails closed until a safe platform-specific descriptor-relative writer is available.
- EventBus is ephemeral, same-loop only, and has a bounded lifetime operation-stream count; it does not provide durable audit history.
- Full Phase 02 policy, approval, persistence, plugins, and platform services remain incomplete.
- Whole-repository Ruff has pre-existing legacy/embedded findings outside the SDK lint scope.

## Remaining acceptance criteria

- Complete CORE-06 through CORE-12 and their policy/security acceptance gates.
- Complete the FND-06 native Windows/WSL installer matrix before claiming Phase 01 or v0.2.0 ready.
- Complete all Phase 02 mandatory protected-operation negative tests before claiming v0.3.0.

## Next eligible implementation batch

CORE-06 — deterministic risk classification and fail-closed handling of unknown operations. Full state and recovery instructions are recorded in `.antness-development/`.
