# ANTNESS SDK — Implementation Status

Current phase: 05 — Hardware Knowledge and Context Engine

Target release: v0.6.0 (implementation in progress; release gates remain open)

Branch: `feat/antness-branding`

Latest implementation commit: `ed412c2` (CTX-02 bounded document parser adapters).

## Completed tasks

- Foundation FND-01 through FND-05 and FND-07 through FND-10.
- CORE-01 through CORE-12, including contracts, runtime, policy, approvals, evidence storage, development management, plugins, and contract regression coverage.
- EMB-01 platform backend interface, capability checks, request-bound dispatch, and result identity validation.
- EMB-02 MCU compatibility backend for existing build, probe, serial, and flow CLIs. It uses bounded process execution, confines build paths to the selected workspace, requires a trusted authorizer for R2+ target interactions, and blocks deployment until approved sealed artifact bytes can be consumed.
- EMB-03 evidence-based MCU build-system detection for Zephyr and ESP-IDF, explicit mixed-workspace selection, guarded legacy CLI delegation, confined app/build paths, artifact hashing, and detection evidence in results.
- EMB-04 bounded STM32Cube/FreeRTOS family evidence and aliases to a unique CMake/Make backend; NuttX remains a separate backend. Ambiguous selections fail before process execution.
- EMB-05 read-only local serial discovery, configured targets, machine-local mappings, exact stable identity matching, reused-port and cross-transport protections, and structured `antness device list` output.
- EMB-06 per-adapter debug capability preflight, OpenOCD SDK target fail-closed behavior, safe numeric debug operands, bounded memory reads, and exact probe-serial matching.
- EMB-07 bounded stable-identity serial capture, wait, and send; canonical R2/R3 authorization; one-time parameter-bound send approvals; and structured partial-write/close/timeout outcomes.
- EMB-08 OpenSSH transport for a fixed set of authorized Embedded Linux diagnostics, strict `known_hosts` verification, private snapshots bound to authorization, bounded timeout/output/cancellation, and R2 risk registration. Arbitrary shell and write/deployment operations are unavailable.
- EMB-09 bounded, read-only Yocto/OpenEmbedded discovery and inspection: paired build markers, explicit ambiguity resolution, static configuration hints, layer/recipe/machine/KAS metadata, explicit artifact inventory, PATH-only BitBake discovery, and host contract tests. Build, clean, deploy, BitBake execution, and environment sourcing remain unavailable.
- EMB-10 bounded, read-only Torizon Compose and TorizonCore Builder inspection: selected service/resource/device/volume/health declarations, bounded YAML parsing before object construction, descriptor-relative no-follow workspace reads, URI credential redaction, cancellation, path checks, PATH-only diagnostics, and explicit artifact inventory. Compose validation is partial and not a schema, security, runtime, or secret audit. Build and deployment remain unavailable.
- EMB-11 fixed read-only Linux SSH diagnostics for kernel, OS, uptime, memory, filesystem, peripheral interrupts, network interfaces, and block media. Host SSH and risk-policy contract tests passed (45).
- EMB-12 expiring exclusive reservations for configured devices, backed by transactional SQLite acquisition and owner-bound release. Host store and CLI tests passed (50 tests, 41 subtests).
- EMB-13 four reference projects: Zephyr native_sim, Python Linux host app, Yocto layer, and digest-pinned Torizon Compose. Host fixture and Linux sample tests passed (2); YAML/JSON parsing and Ruff checks passed. Zephyr/Yocto builds and Torizon runtime were not run.
- AGT-01 optional MCP 2.2.0 server over stdio, exposing only project inspection, configuration validation, and host diagnostics. MCP 2026-07-28 protocol negotiation and structured results were verified against a temporary project fixture.
- AGT-02 strict MCP output contracts: all three fixed tools negotiate the pinned protocol, accept no caller-supplied inputs, and return closed structured result schemas.
- AGT-03 MCP calls pass through the shared risk registry and persist operation/event metadata plus a bounded result digest in the local evidence store. No result contents or secrets are stored; current R0 calls require no target reservation, and target-bound/higher-risk calls remain unavailable without trusted approval.
- AGT-04 bounded Agent Skills validation for standard metadata, Antness scope/dependency extensions, linked resources, compatibility, and bundled script inventory. The optional YAML extra isolates parsing; scripts are never executed.
- AGT-05 read-only discovery of Claude Code, OpenAI Codex, Cursor, Gemini CLI, GitHub Copilot, and Continue from known executables and project/user markers. Configuration contents are not read or changed.
- AGT-06 managed generated Gemini/Copilot pointer preview, diff, manifest, update, and ownership-safe uninstall. User-modified and unmanaged files are preserved.
- AGT-07 sourced assessment of the official Codex Python SDK, app-server, and `codex exec` surfaces. The assessment selects the SDK as the future optional provider path but keeps Codex runtime execution unavailable until Antness approval mediation can cover provider operations.
- AGT-08 sourced assessment of the official Claude Agent SDK's Python interface, settings, permission hooks/callbacks, streaming events, interruption, and session resume. Runtime execution remains unavailable until the shared provider contract and approval policy bridge are implemented.
- AGT-09 bounded ACP v1 stdio client over injected streams, with explicit empty client capabilities, one-session lifecycle, text prompts, updates, cancellation, strict bounded JSON-RPC framing, and one-shot permission handling that defaults to rejection. It does not launch or sandbox agents and is not Antness operation-policy or hardware approval mediation.
- AGT-10 strict normalized provider descriptors, streaming session/event protocols, explicit optional capability declarations, provider/session event identity checks, and bounded untrusted provider payloads. Session resume and runtime provider integration are not normalized or advertised.
- AGT-11 reusable in-memory mock provider fixtures with deterministic session IDs, exact-prompt scripted replies, strict event validation, success/partial-failure/missing-reply paths, and capability-gated cancellation. They never launch a process or create operation evidence.
- AGT-12 strict provider-validation records persist mock and configured live-provider checks under distinct evidence categories. Live records require an opaque configuration UUID; records contain no credentials or provider output and remain operator-reported classifications, not proof of provider execution.
- CTX-01 bounded in-memory index for caller-selected local documents with deterministic content hashes and caller-supplied revision, provenance, and license metadata. Descriptor-relative reads reject path escapes, symlinks, non-regular files, oversized documents, and files that change while hashing.
- CTX-02 bounded strict UTF-8 source and XML/SVD extraction plus opt-in exact-version Poppler PDF text extraction. Parsers consume hash-verified indexed bytes, enforce input/output/XML/process limits, reject DTD/entities and malformed or non-UTF-8 XML, and return stable document IDs with extracted-text hashes. PDF stdout is captured verbatim for content while diagnostics remain redacted. No source is executed and no external document source is fetched.

## Pending work

- CTX-03 SQLite FTS5 local search with stable references and target filters is next. No live provider was configured or contacted during AGT-12; a configured live-provider check remains to be recorded only after an authorized real check. AGT-07/08 assessments and AGT-09/10 protocol/contracts intentionally do not expose provider runtime execution before complete Antness operation/approval mediation exists. EMB-06 OpenOCD target actions remain unavailable pending safe trusted configuration or sandboxing. Zephyr/ESP-IDF and Yocto real build validation remain pending because `west`, `idf.py`, and a Yocto workspace/BitBake were unavailable.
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
- Yocto backend reports static configuration as hints, rejects ambiguous build selection and workspace escapes, bounds metadata scans, and does not run BitBake or kas.
- Torizon backend reports bounded configuration declarations only, redacts credential-bearing URI data, and does not invoke Docker, TorizonCore Builder, SSH, deployment, or hardware actions.
- Optional MCP 2.2.0 server exposes only project inspection, configuration validation, and host diagnostics over the SDK's stdio transport. Build/test execution, arbitrary commands, target access, deployment, and hardware writes are not registered.
- Codex integration interfaces are assessed, but no Codex provider is available at runtime until provider operations can be mediated by Antness trusted approvals.
- ACP v1 protocol session support is available as an injected-stream client; no provider process launcher, OS sandbox, file/terminal API, or hardware execution path is provided.
- Provider adapters implement structural contracts in `antness.agents.contracts`; normalized capabilities are declarations checked against events and do not grant policy authority. The interface does not claim session resume or live provider availability.
- `antness.agents.testing` supplies deterministic offline fixtures and makes no claim of live-provider validation.

## Validation evidence

- EMB-03 host validation: pytest 400 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff clean for `src`/`tests`; mypy clean across 38 SDK source files; development manifest validation and `git diff --check` passed.
- EMB-04 host validation: pytest 409 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff clean for `src`/`tests`; mypy clean across 38 SDK source files; development manifest validation and `git diff --check` passed; independent Python review approved after mixed-workspace alias handling was corrected.
- EMB-05 host validation: pytest 435 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff clean; mypy clean across 40 SDK source files; development manifest validation and `git diff --check` passed; source distribution and wheel built with the discovery module and serial CLI resource included; independent Python review approved. No physical hardware was queried.
- EMB-06 host validation: pytest 476 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff, mypy, manifest validation, and diff checks passed; offline wheel build and external-target installation verified the updated probe CLI resource; independent Python and security reviews approved. No debug utilities or physical probes were accessed.
- EMB-08 host validation: pytest 533 passed and 61 subtests passed; unittest 108; offline evals 17; Ruff/mypy clean across 44 SDK files; `scripts/validate.sh` passed with pre-existing stale Gemini/Copilot pointer warnings; offline sdist/wheel build and external wheel import passed; OpenSSH 9.6 `ssh -G` parsed the strict options without network access. Independent Python and security reviewers approved. No remote host or physical hardware was accessed.
- EMB-09 host validation: pytest 543 passed and 61 subtests; unittest 108; offline evals 17; Ruff clean for `src`/`tests`; mypy clean across 45 SDK files; `scripts/validate.sh`, development manifest validation, and `git diff --check` passed. Ten Yocto backend tests use synthetic workspaces. No BitBake/kas command, Yocto build, remote target, simulator, or hardware was accessed.
- EMB-10 host validation: pytest 565 passed and 61 subtests; unittest 108; offline evals 17; Ruff clean for `src`/`tests`; changed-file Ruff format check passed; mypy clean across 46 SDK files; `scripts/validate.sh`, locked dependency check, offline source/wheel build, and `git diff --check` passed. Twenty-two Torizon backend tests use synthetic fixtures only. No Docker, TorizonCore Builder, remote target, simulator, or hardware was accessed.
- AGT-01 host validation: full pytest 574 passed and 61 subtests; focused MCP/CLI tests 10 passed and 41 subtests; Ruff and mypy passed for changed files; locked dependency and diff checks passed. Outside the restricted subprocess sandbox, an MCP 2026-07-28 client negotiated stdio, listed only the three tools, and received structured validation and inspection results from a temporary valid fixture. No target or hardware was accessed.
- AGT-02 host validation: full pytest 574 passed and 61 subtests; focused MCP/CLI tests 10 passed and 41 subtests; Ruff and mypy passed; locked dependency and diff checks passed. In-process contract checks asserted protocol 2026-07-28 and exact strict schemas; a stdio client validated all three structured outputs. No target or hardware was accessed.
- AGT-03 host validation: full pytest 578 passed and 61 subtests; Ruff clean for `src`/`tests`; mypy clean across 49 SDK source files; `uv lock --check` and `git diff --check` passed. Focused tests verify all three handlers persist success evidence, returned configuration content is absent from SQLite, policy classification failure prevents dispatch, and state-directory symlinks are rejected. No target, simulator, or physical hardware was accessed.
- AGT-04 host validation: full pytest 586 passed and 61 subtests; Ruff clean for `src`/`tests`; changed validator/tests formatted; mypy clean across 50 SDK source files; offline locked dependency check and `git diff --check` passed. The real catalog reports 32 valid skills with no warnings and does not execute bundled scripts. No target, simulator, or physical hardware was accessed.
- AGT-05 host validation: full pytest 592 passed and 61 subtests; Ruff clean for `src`/`tests`; changed detector/tests formatted; mypy clean across 51 SDK source files; CLI JSON smoke, development manifest validation, offline locked dependency check, and `git diff --check` passed. The host reported five of six supported harnesses from its local executables/markers; no configuration contents were read or files written. No target, simulator, or physical hardware was accessed.
- AGT-06 host validation: full pytest 604 passed and 61 subtests; Ruff and mypy clean; Bash syntax, development manifest, offline lock, diff check, and `scripts/validate.sh` passed. Generated-pointer ownership and conflict behavior used host fixtures only. No target or hardware was accessed.
- AGT-07 host validation: full pytest 604 passed and 61 subtests; `scripts/validate.sh`, development manifest validation, and `git diff --check` passed. Current official Codex SDK, app-server, and non-interactive documentation were reviewed; local `codex-cli 0.174.0` version/help was inspected without starting a provider task. No target, simulator, or hardware was accessed.
- AGT-08 host validation: full pytest 604 passed and 61 subtests; `scripts/validate.sh`, development manifest validation, and `git diff --check` passed. Current official Anthropic Agent SDK docs and first-party source metadata were reviewed. The SDK was not installed; no live provider or credential was used. No target, simulator, or hardware was accessed.
- AGT-09 host validation: full pytest 615 passed and 61 subtests; Ruff passed across `src`/`tests`; mypy passed across 53 SDK source files; `scripts/validate.sh`, development manifest validation, and `git diff --check` passed. The current ACP v1 overview, initialization, session, prompt, permissions, transport, and security docs were reviewed. Tests use in-memory streams only; no agent process, provider, target, simulator, or physical hardware was accessed.
- AGT-10 host validation: full pytest 621 passed and 61 subtests; Ruff and mypy passed; `scripts/validate.sh` and development manifest validation passed. An offline wheel included both ACP and provider-contract modules. No live provider, target, simulator, or physical hardware was accessed.
- AGT-11 host validation: full pytest 628 passed and 61 subtests; Ruff and mypy passed; `scripts/validate.sh`, development manifest validation, and offline wheel checks passed. The wheel includes the mock provider module. No live provider, target, simulator, or physical hardware was accessed.
- AGT-12 host validation: full pytest 634 passed and 61 subtests; Ruff passed for changed files; mypy passed across 57 source/test files; `scripts/validate.sh` and development manifest validation passed; offline wheel build includes the validation contract and evidence store. Repository-wide Ruff still reports 318 pre-existing findings in unrelated files. No live provider was configured or contacted; no target, simulator, or physical hardware was accessed.
- CTX-01 host validation: full pytest 646 passed and 61 subtests; changed-package Ruff and mypy passed across 59 files; `scripts/validate.sh` and development manifest validation passed; offline wheel includes `antness.context`. Only host fixtures were indexed. No external source, target, simulator, or physical hardware was accessed.
- CTX-02 host validation: full pytest 664 passed and 61 subtests; Ruff passed for changed runtime/context/tests; mypy passed across 61 SDK source files plus parser/index tests; `scripts/validate.sh`, development manifest validation, offline wheel build, and `git diff --check` passed. Independent Python review found no remaining findings. Poppler 24.02.0 extracted a generated local PDF fixture. No external document source, target, simulator, or physical hardware was accessed.
- No `west` or `idf.py` executable was installed. No Zephyr/ESP-IDF firmware build, simulator run, or physical hardware validation was performed.
- Independent Python review approved EMB-02 after executable path, pre-cancellation, workspace confinement, and capability advertisement findings were fixed.
- Host Linux, CPython 3.12.3 only. No simulator, physical hardware, vendor toolchain, remote CI, native Windows/WSL validation, or live agent provider was exercised.

## Known limitations

- SSH requires a provisioned `known_hosts` entry and owner-only private key; unknown or changed host keys fail closed. Only fixed read-only diagnostics are implemented. Native Windows SSH is unavailable until a safe no-follow profile-file opener is validated; POSIX/WSL are supported. No live SSH server or remote device was validated.
- Yocto configuration values are static hints only; BitBake-expanded values and real build validity are unknown. The backend inventories artifacts only from an explicitly selected in-workspace directory and does not hash them. Build, clean, and deploy are unsupported.
- Torizon configuration validation is a bounded static check, not full Compose/TorizonCore Builder schema validation or a security/secret audit. No Torizon image build, overlay application, deployment, container execution, or target observation is implemented or validated.

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- The MCU backend does not have a trusted human approval channel configured by default; target-interacting operations fail closed.
- SDK OpenOCD target actions are unavailable because project-controlled Tcl may access the target before safe identity binding; see ADR-0023.
- Flash, deploy, build-flash, and verify are unavailable until the backend consumes the exact sealed artifact bytes bound to approval.
- EvidenceStore is wired to the fixed MCP inspection calls only; other operation and approval lifecycles are not yet connected. MCP has no trusted human approval channel, so target-bound and higher-risk operations remain unavailable.
- Windows ACL and network-filesystem behavior are unverified. Configured project builds execute project-controlled code; ProcessExecutor is not an OS sandbox.

## Next eligible implementation batch

CTX-03 — Local search, dependent on completed CTX-02. CTX-02 is committed locally as `ed412c2`; CTX-01 and CTX-02 provide bounded indexing and parsing for local documents. No external source, target, simulator, or hardware was accessed. Nothing was pushed.
