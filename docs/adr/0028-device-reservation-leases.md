# ADR 0028: Target-exclusive device reservation leases

## Status

Accepted for EMB-12.

## Context

Several Antness processes may dispatch operations against the same configured target.
The existing `device_reservations` table records history, but did not provide an
atomic active lease or stop a second process from starting a conflicting operation.

## Decision

`EvidenceStore` schema v2 adds `device_leases`, with a unique target constraint and a
foreign key to the reservation history row. Lease acquisition, renewal, expiry and
release run in short `BEGIN IMMEDIATE` transactions. Schema v1 migrates in place and
keeps existing reservation rows unchanged. Lease TTLs are limited to 1 through 86,400
seconds.

Application callers use `dispatch_reserved_backend` after authorization and approval.
For targeted operations it leases the target to the requesting principal and operation
ID for the operation timeout plus a 30-second completion margin. Requests whose margin
would exceed the maximum lease are rejected before dispatch. Targetless requests bypass
the lease service. Known results release their lease; an uncertain result or exception
keeps it until expiry.

The lease coordinates processes that share the same local SQLite database. It is not a
distributed lock and does not authorize an operation or replace hardware confirmation.

## Consequences

- A process crash cannot strand a target indefinitely; the lease expires automatically.
- A backend that may still be performing a side effect after returning or raising can
  keep the target unavailable until expiry. This favors preventing overlap over early
  availability.
- Applications must use the reserved dispatch wrapper consistently. Direct calls to
  `dispatch_backend` remain low-level and are not protected by this lease.
- No target, simulator, or physical hardware access is performed by lease management.
