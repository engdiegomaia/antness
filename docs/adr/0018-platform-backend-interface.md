# ADR 0018: Vendor-neutral platform backend interface

- Status: Accepted
- Date: 2026-12-04

## Context

Antness needs one stable boundary for MCU and embedded Linux integrations while keeping
vendor libraries and build tools out of core application contracts. Backends must expose
partial capabilities honestly; for example, a project inspection adapter should not
appear to support deployment merely because another backend does.

## Decision

Define `PlatformBackend` as a structural protocol with an immutable `BackendDescriptor`
and one operation execution method that consumes `OperationRequest` and returns
`OperationResult`. Descriptors identify backend name, version, track, and a set of
standard operation identifiers. The shared dispatcher checks the operation from the
exact request, checks any request backend selection against the descriptor, and rejects
result identity mismatches before it reports success.

Capability checking is not authorization. Application services remain responsible for
deterministic risk classification, policy, target binding, resource reservations, and
human approval before calling a backend. Concrete adapters are introduced in later,
independently testable tasks.

## Consequences

- Backend integrations share public operation and result contracts.
- Unsupported operations can be reported explicitly without backend-specific guessing.
- Optional toolchains and hardware packages remain outside the core imports.
- The interface does not sandbox adapters or establish that a declared capability works;
  adapter-specific integration tests and evidence are still required.
