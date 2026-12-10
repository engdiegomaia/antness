# Device Reservations Design

## Intent

Complete EMB-12 by preventing two application-dispatched operations from using the same
configured target concurrently, including across Antness processes sharing the local
SQLite evidence database.

## Goals and constraints

- Issue single-owner target leases with a bounded expiry; allow acquire, renew, inspect,
  and release operations.
- Serialize lease changes transactionally and enforce one active lease per target in
  SQLite, not only with a process-local mutex.
- Route target backend operations through an application wrapper that owns a lease for
  at least the request timeout plus a bounded completion margin.
- Keep history in `device_reservations`; retain active lease state separately and migrate
  schema v1 databases without losing records.
- If backend execution is uncertain, keep the lease until expiry rather than allowing a
  potentially overlapping operation.
- The reservation controls concurrency only; policy, approval, identity, and hardware
  confirmation remain separate prerequisites.

## Non-goals

- No distributed lease service or network coordination beyond processes sharing one
  local SQLite file.
- No CLI reserve/release surface or fleet reservation behavior in this task.
- No physical hardware, simulator, or target operation.

## Approaches

1. Add a schema-v2 active lease table with a unique target key and use short
   `BEGIN IMMEDIATE` transactions; this is selected because existing SQLite evidence
   persistence already provides durable, process-shared coordination.
2. Store leases only in reservation JSON payloads and scan history on each acquisition.
   This avoids migration but gives up a direct database invariant and makes expiration
   dependent on parsing generic records.
3. Use an in-process lock. This cannot prevent collisions between Antness processes and
   does not survive restart.

## Implementation choices

The evidence store owns the lease lifecycle and records each transition in its existing
reservation history. The application-level `dispatch_reserved_backend` wrapper acquires
by target, principal, and operation ID before backend dispatch. A returned result marked
`side_effect_state=uncertain`, or an exception after dispatch starts, leaves the lease to
expire naturally. Known results release the lease after dispatch returns. Leases expire
after at most 24 hours; the wrapper derives its duration from the operation timeout plus
a 30-second margin. Lifecycle timestamps come from the store's UTC clock; callers cannot
provide timestamps that would expire another process's live lease.

## Validation

Host tests cover schema-v1 migration, same-target exclusion across concurrent SQLite
connections, independent targets, expiry/reacquisition, owner-bound renewal/release,
normal release after dispatch, conflict rejection before backend invocation, and lease
retention on uncertain results. Synthetic backends only; no device access.
