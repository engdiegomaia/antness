# ADR 0012: Classify operations from a trusted deterministic registry

- Status: Accepted
- Date: 2026-12-04

## Context

The SDK needs one deterministic source for operation risk. Requests can originate from
humans, agents, workflows, or protocol adapters, and none of those callers may be
authoritative for their own risk. The repository also needs to preserve the existing
standalone MCU tools while policy enforcement is migrated progressively.

## Decision

Keep an immutable, in-process `CapabilityRegistry` in trusted SDK code. Register exact
operation names and strict parameter contracts. Compute a stable policy revision from
canonicalized capability rules. Risk conditions can only raise base risk. Effective risk
R2 or higher always requires a validated target identity. Application services classify
requests before project initialization writes or configured build/test side effects.

The registry does not authorize operations. Approval, hardware reservations, and
protected backend execution are separate decisions and must be implemented before
advertising hardware write capabilities. The legacy MCU adapter retains its existing
confirmation boundary until a reviewed migration is complete.

## Consequences

- Agent and project-supplied risk values cannot downgrade registered risk.
- Unknown operations and malformed request parameters fail before dispatch.
- Local build/test and initialization results include risk and policy revision.
- New operations require a code-reviewed capability declaration and negative tests.
- The classifier alone is not a sandbox, approval mechanism, or hardware safety control.

## Validation

Focused host tests cover registry immutability, policy revision stability, unknown and
duplicate operations, parameter constraints, risk monotonicity, target binding, and
classification before side effects. These tests do not validate physical hardware.
