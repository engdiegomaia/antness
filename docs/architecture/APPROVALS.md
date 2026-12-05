# Approval lifecycle

The approval engine separates request creation, human authorization, and operation
consumption. An approval request does not authorize execution.

## Request binding

`ApprovalEngine.request_approval()` reclassifies an `OperationRequest` through the
immutable trusted `RiskEngine`. It accepts only R2 and R3 classifications; R0/R1 do not
need this protected-operation path, and R4 is denied by default. R2+ classification
requires a validated target.

`ApprovalRequest` schema version 1.1 binds:

- Operation ID and exact operation name.
- Requesting principal.
- Canonical parameter SHA-256.
- Full target identity.
- Backend and artifact SHA-256, when applicable. Artifact-bound requests require a
  configured registry that confirms the registered hash and target against current bytes.
- Trusted policy revision.
- Execution timeout.
- Creation and expiration times.
- A unique nonce.

The default lifetime is five minutes and the maximum configurable lifetime is fifteen
minutes. The public UTC `created_at` and `expires_at` fields are for display and
interchange; the in-process engine enforces expiry with a monotonic deadline so wall-clock
adjustments cannot extend validity. The model validates expiration ordering and bounds the
timeout. Approval records are bounded to 10,000 entries per process; consumed and
expired records are pruned before rejecting new requests.

Version 1.1 adds `timeout_seconds`, so strict 1.0 consumers that reject unknown fields
must migrate before consuming 1.1 requests. The explicit
`migrate_approval_request_v1_0()` helper accepts the known 1.0 shape and supplies the
historical 1800-second default. New output always uses schema version 1.1; no implicit
version coercion occurs.

## Human decision and one-time consumption

`record_decision()` accepts only an explicit `human:` principal different from the
requester and requires an injected `ApprovalAuthority` to independently verify the
decision. The default `DenyApprovalAuthority` rejects every decision. A string label that
looks like a human identity is not proof of identity; the configured authority must bind
it to a trusted human approval channel.

`consume()` reclassifies the operation using the same trusted registry, compares all
bound fields, re-verifies artifact bytes when a hash is bound, rejects denied, missing,
expired, or mismatched decisions, and marks a successful approval consumed while holding
a lock. Only one concurrent consumer can win. Consumed requests cannot be replayed.

## Persistence and limits

The current registry is process-local memory. Process restart discards pending requests
and decisions, which fail closed; persistence and recovery belong to CORE-09. No built-in
human UI, remote identity provider, or protected hardware backend currently uses this
engine. Custom authorities are trusted integrations and must verify identity out of band.

An approved operation may still fail or have uncertain physical side effects after
consumption. The engine does not retry it. Target reconciliation and hardware recovery
remain operation-specific. This lifecycle is not an OS sandbox and does not authorize
flash, boot, key, or other physical writes by itself.
