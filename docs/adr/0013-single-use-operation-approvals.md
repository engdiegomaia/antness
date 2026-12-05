# ADR 0013: Require separately authorized, single-use operation approvals

- Status: Accepted
- Date: 2026-12-04

## Context

Risk classification is not human authorization. A request can be proposed by an agent,
and an agent must not authorize its own protected operation by returning an affirmative
tool result. Approval must remain bound to the exact operation and target and resist
expiry, replay, and concurrent consumption.

## Decision

Implement a local approval lifecycle around the versioned approval contracts. The engine
reclassifies requests through the trusted risk engine, accepts R2/R3 only, and denies R4
by default. Requests bind operation ID/name, requester, canonical parameters, target,
backend, artifact hash, policy revision, timeout, expiry, and nonce. A separately injected
`ApprovalAuthority` must verify a distinct human principal. The default authority denies
all decisions. Consumption is atomic and single-use. Enforce elapsed expiry with a
monotonic deadline while exposing UTC creation/expiry timestamps for display and exchange.

Adding `timeout_seconds` changes the strict approval request contract, so advance that
contract from 1.0 to 1.1. Provide an explicit migration that supplies the former 1800-second
default; do not silently coerce old or unknown versions.

Keep approval state in bounded process-local memory until the CORE-09 evidence store is
implemented. A process restart loses the state and therefore invalidates outstanding
approvals. No hardware execution path is advertised as protected until it is connected
to this engine and validated against the repository's explicit confirmation rules.

## Consequences

- Callers cannot supply or downgrade risk during approval request creation or consumption.
- R4 and unconfigured human approval channels fail closed.
- Policy or operation changes invalidate an outstanding approval.
- Concurrent consumption has one winner; approval retry after consumption is denied.
- Approval state is not durable until SQLite persistence is delivered.
- A configured authority is a trusted security integration and must verify a real human
  through a separate channel, not trust the `human:` string alone.
- Strict consumers of approval request 1.0 must explicitly migrate to 1.1 before receiving
  new requests.

## Validation

Host tests cover binding, self-approval rejection, default denial, R4 denial, expiry,
monotonic expiry under wall-clock rollback, substitution, bounded-store pruning, duplicate
decisions, replay, and concurrent consumption. No hardware execution or live human
identity provider was exercised.
