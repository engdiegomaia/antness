# ADR 0019: Migrate MCU tools through a guarded compatibility backend

- Status: accepted
- Date: 2026-12-04
- Task: EMB-02

## Context

Antness already ships MCU build, probe, serial, and flow command-line tools with their
own configuration and hardware safeguards. Reimplementing those behaviors while adding
the SDK runtime would risk divergence. The new platform interface needs a migration path
that preserves those tools and runs them with structured, bounded process execution.

The legacy tools predate the SDK approval engine. Their confirmation tokens are bound to
action and target, but do not bind an artifact hash. Some serial operations may also be
state-changing even when the legacy risk table treats them as routine. The adapter must
therefore enforce its own deterministic risk boundary.

## Decision

`LegacyMCUBackend` delegates allowlisted operations to the existing CLIs through
`ProcessExecutor`, using argument vectors, explicit workspace, bounded output, timeout,
cancellation, and JSON result validation. It maps legacy status and exit-code pairs into
the versioned SDK result model and hashes build artifacts through `ArtifactRegistry`.
Callers cannot provide executable paths; backend binaries are selected by the legacy
tool's trusted local resolver. App and build directories from CLI parameters and project
configuration are resolved and confined to the selected workspace. A pre-cancelled
request is rejected before authorization and before process launch.

Actions at R2 or above require an injected trusted application authorizer. Missing,
throwing, or negative authorization fails closed. A `confirm` parameter is not accepted
from callers. After the trusted authorizer allows a request, the adapter may generate
the compatibility token required by a legacy CLI; that token is not an SDK approval.

Flash, deployment, and combined build/flash operations remain explicitly unavailable.
The current legacy CLIs consume a filesystem path and cannot consume the sealed artifact
snapshot returned by artifact-bound approval. The adapter will not substitute a mutable
path for approved bytes. These operations can be enabled after a backend consumes the
verified snapshot directly and binds approval to its hash and target. They are omitted
from the backend's advertised supported-operation set until then.

Probe operations require explicit backend, device model, and stable probe serial. Serial
operations require a stable `/dev/serial/by-id/` mapping bound to the configured target.
Probe information/register/memory/RTT access, serial capture/wait, and flow observation
are R2 because opening or using debug and serial transports may halt, reset, or otherwise
disturb a target. Serial transmission is R3. Unsupported operations continue to return
structured unavailability rather than a success-shaped placeholder.

`OperationResult` gains a `details` object in schema version 1.1. Clients with a strict
1.0 payload can use `migrate_operation_result_v1_0`; the 1.0 schema itself is not
silently redefined.

## Consequences

- Existing build and diagnostic tools remain the source of backend-specific behavior.
- SDK callers share a bounded execution and structured result path.
- Protected calls are unavailable unless the application supplies a trusted authorizer.
- Physical hardware access has not been validated by this migration; host tests use mocks
  plus a safe project-detection command.
- Flash and combined deployment remain unavailable until the exact approved bytes can
  be passed to the backend without reopening a mutable path.
