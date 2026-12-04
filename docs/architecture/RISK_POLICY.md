# Deterministic risk policy

Antness classifies operations from a registry owned by the SDK. An `OperationRequest`
contains operation identity and input, but has no caller-controlled risk field. The
`CapabilityRegistry` maps exact operation names to validated capability definitions and
produces a stable SHA-256 policy revision from their canonical rules.

## Classification rules

- Unregistered operations fail closed.
- Each operation validates required and allowed parameter names, exact Python value
  types, and any enumerated values before execution.
- Parameter input is restricted to bounded, canonical JSON-compatible values. Its hash
  is included in the classification result.
- A risk condition may elevate the registered base risk. It cannot lower it.
- R2, R3, and R4 always require a validated target identity. A capability setting cannot
  disable that requirement.
- Classification returns the capability name/version, risk, policy revision, target ID,
  and canonical parameter hash.

Risk levels follow the project model: R0 read-only inspection, R1 authorized host
execution, R2 controlled diagnostics/laboratory interaction, R3 state-changing hardware
operations, and R4 irreversible or exceptionally sensitive operations.

## Current registrations

The SDK currently registers project initialization (R0 preview, R1 apply), project
inspection/validation, doctor, workflow list/plan, and configured host build/test (R1).
Configured build/test requests are classified in the shared application service used by
the CLI and workflows. Initialization is classified before any project directory or file
is created. Results include `risk` and `policy_revision`.

The standalone MCU build adapter remains on its legacy execution path and existing safety
controls. It is not covered by the new registry. No SDK R2+ hardware operation is
currently registered.

## Authorization and limits

Classification identifies risk; it does not grant permission. The SDK has an in-memory
approval lifecycle for R2/R3 requests, but no protected hardware operation is wired to it.
R4 remains denied. No classifier result is evidence that hardware was accessed or that a
human approved an operation. Artifact-bound requests require registry verification at
request and consumption time. See [Approval lifecycle](APPROVALS.md) and
[Artifact registry](ARTIFACTS.md).

Configured builds and tests execute project-controlled commands. The shared process
executor provides bounded execution, cancellation, and output capture, but is not an OS
sandbox. Security isolation for untrusted build scripts remains an explicit platform
requirement.
