# Linux Diagnostics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete EMB-11 with fixed, authorized, bounded OS, kernel, peripheral, network, and media diagnostics.

**Architecture:** Extend the existing `linux.ssh` diagnostics enum/immutable argv registry and the default R2 risk registry. Preserve existing SSH execution and authorization flow; no separate executor or command input is introduced.

**Tech Stack:** Python 3.11+, pytest, Pydantic operation contracts, shared `ProcessExecutor`, OpenSSH client.

**Spec:** `docs/superpowers/specs/2026-12-09-linux-diagnostics-design.md`; task contract in `.antness-development/tasks.json` (`EMB-11`).

## Global Constraints

- `EMB-11`: Implement registered, bounded OS, kernel, peripheral, network, and media diagnostics.
- SSH diagnostics require an explicit exact target and trusted R2 authorization before process launch.
- Do not expose generic shell, build, deployment, update, or fleet operations.
- Keep host, simulator, and hardware evidence distinct; host fixtures must not contact hardware.

## Review Focus

- Unknown diagnostic names and command-shaped values must be rejected before authorization and execution.
- Newly registered names must be included in the shared risk policy or fail before the trusted authorizer.
- All commands remain fixed argv and output/time bounded by the existing profile.
- Peripheral/media observations must not be described as proof of physical wiring or health.
- No diagnostic request may change target, trust, key, or timeout data without changing the authorization request.

### Task 1: Extend the fixed Linux SSH diagnostics registry

**Files:**
- Modify: `src/antness/hardware/transports/ssh.py`
- Modify: `src/antness/policy/defaults.py`
- Modify: `tests/test_ssh_transport.py`
- Modify: `docs/adr/0025-controlled-ssh-transport.md`
- Modify: `docs/architecture/HARDWARE_ABSTRACTION.md`

**Interfaces:**
- Consumes: `SSHRemoteDiagnostic`, `_REMOTE_COMMANDS`, `SSHTransportBackend`, `OperationRequest`, and `ProcessExecutor` as currently implemented.
- Produces: additional enum names and immutable argv tuples accepted by the existing `diagnostics` operation and the shared risk registry.

- [x] Write a parametrized contract test for each added diagnostic asserting its exact remote argv, canonical authorized name, and bounded process request.
- [x] Run the focused test and confirm it fails because the new names are not registered (14 expected failures).
- [x] Add fixed diagnostic enum values and argv tuples for peripheral, network, and media views; add the same names to default policy parameter values.
- [x] Update ADR/architecture wording to document the expanded read-only registry and its evidence limits.
- [x] Run focused SSH/policy tests, complete host suite, lint/type checks, and repository validator.
- [x] Review the diff against EMB-11 and confirm no live target or hardware command ran; independent review found no Critical, Important, or Minor findings.
