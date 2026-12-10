# ANTNESS SDK — Implementation Status

Current phase: 04 — Agent Integration

Target release: v0.5.0 (implementation in progress; release gates remain open)

Branch: `feat/agt-01-mcp-server`

Latest implementation commit: `4c9dff5` (MCP policy and evidence gateway).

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
- EMB-11 fixed, target-bound R2 SSH diagnostics for OS/kernel, USB/IIO/I2C/SPI sysfs devices, network interface addresses, and video/sound sysfs devices. Commands remain bounded by existing timeout and output controls; target image availability and physical-device correlation are not validated.
- EMB-12 schema-v2 target-exclusive expiring leases with auditable reservation history, owner-bound renew/release, transactional expiry, and application dispatch serialization. Coordination applies to processes sharing the same SQLite database; uncertain dispatch outcomes retain the lease until expiry.
- AGT-01 optional MCP server over SDK-managed stdio with a fixed, read-only five-tool allowlist and safe project summaries.
- AGT-02 negotiated protocol contract using the pinned official MCP SDK; its acceptance was already delivered by AGT-01.
- AGT-03 routes every existing MCP tool call through trusted R0 classification and persists operation evidence in the selected project's `.antness/evidence.sqlite3`. Higher-risk and target-bound calls remain unavailable; this adapter has no trusted approval or reservation flow.

## Pending work

- AGT-04 Agent Skills validation is next. AGT-05 through AGT-12, context, workflows, simulation, HIL, and production readiness remain pending.
- EMB-06 OpenOCD target actions remain unavailable pending safe trusted configuration or sandboxing. Zephyr/ESP-IDF and Yocto real build validation remain pending because `west`, `idf.py`, and a Yocto workspace/BitBake were unavailable.
- FND-06 native Windows and WSL installer validation; Phase 01 release gate remains pending.
- GitHub-hosted CI, native Python 3.9 runtime validation of standalone legacy tools, native Windows ACL validation, and physical hardware validation.

## Implemented capabilities

- Installable `src/antness` package, `antness` console entry point, legacy CLI adapter, approved branding assets, and safe Linux installer.
- Project inspection, validation, initialization, diagnostics, configured build/test, reports, sequential workflow operations, and shared process execution.
- Strict versioned contracts and packaged JSON Schemas. `OperationResult` details use schema 1.1 with an explicit strict migration from 1.0.
- Deterministic risk policy; approvals bind operation, requester, parameters digest, target, backend, artifact hash, policy, timeout, expiry, and nonce.
- Confined artifact registration and sealed verified snapshots for artifact-bound approval consumption.
- Local SQLite evidence schema for operations, events, artifacts, approvals, reservations, workflows, sessions, and validation records.
- Optional MCP stdio tools use the shared risk registry and persist bounded request/result records; no agent-supplied identity, target, backend, approval, or risk values are trusted.
- Schema-v2 expiring device leases guard concurrent targeted backend dispatch when callers use `dispatch_reserved_backend`; leases do not authorize operations and do not coordinate separate databases.
- MCU backend delegates only through `ProcessExecutor`; caller-provided executable paths and legacy confirmation tokens are rejected. Pre-cancelled work is not launched. Unavailable deployment operations are not advertised.
- Yocto backend reports static configuration as hints, rejects ambiguous build selection and workspace escapes, bounds metadata scans, and does not run BitBake or kas.
- Torizon backend reports bounded configuration declarations only, redacts credential-bearing URI data, and does not invoke Docker, TorizonCore Builder, SSH, deployment, or hardware actions.

## Validation evidence

- EMB-03 host validation: pytest 400 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff clean for `src`/`tests`; mypy clean across 38 SDK source files; development manifest validation and `git diff --check` passed.
- EMB-04 host validation: pytest 409 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff clean for `src`/`tests`; mypy clean across 38 SDK source files; development manifest validation and `git diff --check` passed; independent Python review approved after mixed-workspace alias handling was corrected.
- EMB-05 host validation: pytest 435 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff clean; mypy clean across 40 SDK source files; development manifest validation and `git diff --check` passed; source distribution and wheel built with the discovery module and serial CLI resource included; independent Python review approved. No physical hardware was queried.
- EMB-06 host validation: pytest 476 passed and 61 subtests passed; unittest 108 passed; offline evaluations 17 passed; Ruff, mypy, manifest validation, and diff checks passed; offline wheel build and external-target installation verified the updated probe CLI resource; independent Python and security reviews approved. No debug utilities or physical probes were accessed.
- EMB-08 host validation: pytest 533 passed and 61 subtests passed; unittest 108; offline evals 17; Ruff/mypy clean across 44 SDK files; `scripts/validate.sh` passed with pre-existing stale Gemini/Copilot pointer warnings; offline sdist/wheel build and external wheel import passed; OpenSSH 9.6 `ssh -G` parsed the strict options without network access. Independent Python and security reviewers approved. No remote host or physical hardware was accessed.
- EMB-09 host validation: pytest 543 passed and 61 subtests; unittest 108; offline evals 17; Ruff clean for `src`/`tests`; mypy clean across 45 SDK files; `scripts/validate.sh`, development manifest validation, and `git diff --check` passed. Ten Yocto backend tests use synthetic workspaces. No BitBake/kas command, Yocto build, remote target, simulator, or hardware was accessed.
- EMB-10 host validation: pytest 565 passed and 61 subtests; unittest 108; offline evals 17; Ruff clean for `src`/`tests`; changed-file Ruff format check passed; mypy clean across 46 SDK files; `scripts/validate.sh`, locked dependency check, offline source/wheel build, and `git diff --check` passed. Twenty-two Torizon backend tests use synthetic fixtures only. No Docker, TorizonCore Builder, remote target, simulator, or hardware was accessed.
- EMB-11 host validation: pytest 579 passed and 61 subtests under locked CPython 3.14.10; unittest 108; offline evaluations 17; Ruff and mypy clean; `scripts/validate.sh`, task-manifest validation, and `git diff --check` passed. Focused SSH/policy tests also passed under CPython 3.12.12. All SSH calls used a fake executor; no remote host, simulator, or hardware was accessed. Full pytest under the uv-selected CPython 3.12.12 build hit one unrelated artifact-approval environment failure because that interpreter lacks `os.memfd_create`; the full suite passed under system CPython 3.14.10.
- EMB-12 host validation: pytest 590 passed and 61 subtests, unittest 108 passed, changed-file Ruff and strict mypy passed, `scripts/validate.sh`, development-manifest validation, and `git diff --check` passed. SQLite concurrency and backend dispatch tests used synthetic targets/backends only. Independent architecture review approved after removing caller-controlled lease timestamps. No simulator or physical hardware was accessed.
- AGT-03 host validation: pytest 613 passed and 61 subtests, unittest 108 passed, offline evaluations 17 passed, changed-file Ruff and strict mypy across 50 source files passed, locked dependency and offline wheel checks passed, and `scripts/validate.sh` plus manifest validation passed. No target, simulator, physical hardware, or remote service was used.
- No `west` or `idf.py` executable was installed. No Zephyr/ESP-IDF firmware build, simulator run, or physical hardware validation was performed.
- Independent Python review approved EMB-02 after executable path, pre-cancellation, workspace confinement, and capability advertisement findings were fixed.
- Host Linux, CPython 3.12.3 only. No simulator, physical hardware, vendor toolchain, remote CI, native Windows/WSL validation, or live agent provider was exercised.

## Known limitations

- SSH requires a provisioned `known_hosts` entry and owner-only private key; unknown or changed host keys fail closed. Only fixed read-only diagnostics are implemented. The new `ip` and optional sysfs directory availability is unverified across target images. Native Windows SSH is unavailable until a safe no-follow profile-file opener is validated; POSIX/WSL are supported. No live SSH server or remote device was validated.
- Yocto configuration values are static hints only; BitBake-expanded values and real build validity are unknown. The backend inventories artifacts only from an explicitly selected in-workspace directory and does not hash them. Build, clean, and deploy are unsupported.
- Torizon configuration validation is a bounded static check, not full Compose/TorizonCore Builder schema validation or a security/secret audit. No Torizon image build, overlay application, deployment, container execution, or target observation is implemented or validated.

- Phase 01 is not release-ready until FND-06 receives native Windows and WSL validation.
- The MCU backend does not have a trusted human approval channel configured by default; target-interacting operations fail closed.
- SDK OpenOCD target actions are unavailable because project-controlled Tcl may access the target before safe identity binding; see ADR-0023.
- Flash, deploy, build-flash, and verify are unavailable until the backend consumes the exact sealed artifact bytes bound to approval.
- General runtime operation persistence and approval lifecycle remain incomplete. MCP's current targetless R0 calls are recorded in the project EvidenceStore; MCP does not expose approval, target, or backend inputs. Any future targeted SDK backend call must use `dispatch_reserved_backend` to receive lease protection; direct low-level dispatch does not acquire a lease.
- Windows ACL and network-filesystem behavior are unverified. Configured project builds execute project-controlled code; ProcessExecutor is not an OS sandbox.

## Next eligible implementation batch

AGT-04 — Agent Skills validation. AGT-03 implementation is committed locally as `4c9dff5`; host validation passed under locked CPython 3.14.10. No target, simulator, physical hardware, or remote service was accessed. Higher-risk and target-bound MCP calls remain unavailable pending a trusted approval and reservation flow.
