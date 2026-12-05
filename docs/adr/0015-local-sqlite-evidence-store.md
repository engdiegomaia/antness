# ADR 0015: Local SQLite evidence store

- Status: Accepted
- Date: 2026-12-04
- Deciders: Antness SDK maintainers

## Context

The SDK needs durable local records for operations, events, artifacts, approvals,
reservations, workflows, sessions, and validation evidence. It must remain useful offline,
avoid mandatory services, preserve relationships, and fail visibly if evidence cannot be
stored.

## Decision

Use Python's standard-library SQLite with an explicit local path, versioned migrations,
foreign keys, short `BEGIN IMMEDIATE` mutations, per-operation connections, bounded busy
timeouts, and deterministic JSON payloads from validated contracts. Apply bounded
credential redaction before persistence and provide a streaming, bounded sanitized JSON
export. Provide explicit count-based retention for independent histories, while keeping
project/target configuration, operations, artifacts, and reservations. POSIX database
files are restricted to mode `0600`; Windows ACLs are inherited from the parent directory.
Corrupt or newer databases fail closed and are never silently deleted or recreated.

## Consequences

- Local operation requires no network service or extra database dependency.
- SQLite provides transactions and relationship constraints for one local SDK instance;
  it does not provide distributed coordination or tamper-proof audit records.
- Database lock and write errors are visible to callers. No engineering operation is
  automatically retried due to a persistence error.
- Retention is explicit, bounded, and limited to terminal history; pending validation,
  unexpired approvals, active workflows/sessions, active-operation events, and operation,
  artifact, project, target, or reservation records are preserved.
- The store is an explicit service and is not yet wired into runtime operations or
  approval lifecycle state.
- Redaction covers known credential fields and common bearer/basic, cookie, assignment,
  URL-password, and private-key patterns; arbitrary prose can still contain sensitive
  material and callers must not supply credentials or raw logs.
- Operation parameter digests are retained for approval binding; callers must pass
  credential references instead of credential values.
- Windows ACL and network-filesystem behavior require separate validation.

## Rejected alternatives

- A mandatory remote database would violate local-first and offline operation.
- A new ORM dependency is unnecessary for the current small schema and would add package
  and migration overhead.
- JSON files alone cannot provide the required transactional relationships and concurrent
  writer handling.
