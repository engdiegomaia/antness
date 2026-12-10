# Linux Diagnostics Design

## Intent

Complete EMB-11 by extending Antness' existing controlled SSH diagnostics so engineers
can request bounded OS, kernel, peripheral, network, and media information from an
explicit Embedded Linux target.

## Goals and constraints

- Add only named, registered diagnostics backed by fixed read-only argument vectors.
- Preserve exact target matching, trusted R2 authorization, strict host-key checking,
  process timeout/cancellation, output caps, and structured validation provenance.
- Keep host tests synthetic; do not contact a target or launch diagnostic commands.
- Keep unsupported or unregistered operations fail-closed.

## Non-goals

- No generic shell, scanning, writes, build/deploy actions, local device discovery, or
  claims that reported sysfs data proves physical wiring or device health.
- No new required dependency or live hardware validation.

## Approaches

1. Extend `SSHTransportBackend`'s immutable command registry and shared R2 parameter
   allow-list. This reuses the existing trust, target, timeout, cancellation, and output
   controls and is the selected approach.
2. Add a separate Linux diagnostics backend. This duplicates the safeguards already
   implemented in SSH and has no separate target-execution boundary to use.
3. Accept caller-provided commands. This is incompatible with the fixed registry and
   would weaken authorization and command safety.

## Implementation choices

Use explicit registry keys for peripheral and media views, querying read-only sysfs
class/bus directories, and a fixed `ip -brief address` network summary. Keep kernel,
OS release, uptime, memory, and storage entries. Make each command request separately
authorized, with the existing profile timeout and output bound included in the canonical
authorization request. Record this choice as an implementation detail of EMB-11.

## Validation

Unit/contract tests assert exact registry contents and argv, policy acceptance of each
registered key, target binding, and rejection of arbitrary diagnostics. Run the focused
SSH tests and repository host validation. No simulator or hardware validation is part
of this design.
