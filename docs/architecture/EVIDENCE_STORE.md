# Local evidence store

`EvidenceStore` uses Python's standard-library SQLite implementation and an explicit
database path. It does not require a service, network connection, or additional package.
The schema records projects, targets, operations and results, ordered operation events,
artifacts, approval requests and decisions, device reservation history and active leases,
workflow runs and steps, agent sessions, and validation evidence.

## Integrity and transactions

The database schema is versioned with SQLite `user_version`. Each migration runs in an
exclusive transaction and advances the version only after all DDL succeeds. A newer
schema, failed integrity check, or corrupt database raises a typed error. The store never
deletes or recreates a database to recover from an error; operators should preserve the
original and validate a backup before restoring it.

Every connection enables foreign keys and a bounded busy timeout. Mutations use short
`BEGIN IMMEDIATE` transactions. Connections are opened per operation and closed after
use. SQLite uniqueness and composite foreign keys enforce project/target ownership,
event sequence uniqueness, operation and artifact relationships, validation-to-artifact
links, workflow parentage, one approval decision per request, and at most one active
lease per target. Schema v2 adds active leases while retaining reservation history; v1
databases migrate transactionally. First-time migration rechecks `user_version` after
acquiring the exclusive lock. Lock errors are surfaced; the store does not retry
engineering or hardware operations.

## Data safety

Validated SDK contracts are serialized as deterministic JSON. Arbitrary auxiliary
records are bounded to 1 MiB; exports are bounded by record count and 10 MiB. Known
credential fields, bearer/basic authorization, cookie values, labeled assignments, URL
passwords, private-key blocks, and target serial numbers in exports are redacted. POSIX
database files are created and restricted to mode `0600`; existing regular files are
restricted before use. On Windows, the file uses inherited filesystem ACLs and the
implementation does not claim owner-only access. The store does not accept a separate
credentials API; projects should persist references to credentials, not credential
material. Operations retain the canonical parameter SHA-256 digest needed to verify
approval bindings after sensitive parameter fields are redacted. A digest is not the raw
credential, but low-entropy values may be guessable; credentials must not be passed as
operation parameters.

Redaction is defense in depth, not a proof that arbitrary untrusted prose contains no
secret. Callers should avoid placing raw logs, credentials, private keys, or tokens in
evidence payloads. Exports stream rows and measure total size before accepting them.
Persistence failures are reported to the caller and are never silently ignored. Directory
permissions are inherited from the configured parent path; the store does not claim
tamper-proof audit storage.

## Reservations

Device leases are bounded to 1–86,400 seconds and bind a target to a principal and
operation ID. Expiry, renewal, and release update reservation history in the same
transaction. This coordinates processes that share the same local database; it is not a
distributed lock or authorization decision. The application-level reserved dispatch
wrapper retains the lease after an uncertain result or exception so a possible side
effect cannot immediately overlap another operation.

## Current limits

The store is a persistence service, not an automatic observer. Runtime services and the
approval engine are not yet wired to it, and existing process-local state remains in
memory until explicit integration tasks use this API. Later schema changes require
numbered, tested migrations. Unknown migration
paths fail closed. Native Windows and network-filesystem behavior have not been validated.
`prune_oldest()` applies explicit count-based retention only to terminal event, validation,
approval, workflow, and agent-session history in child-first transactions. It retains
pending validation, unexpired approvals, active workflows/sessions, and events for active
operations. Projects, targets, operations, artifacts, and reservations remain because
they may anchor configuration, authorization, or an active lease; operators remain
responsible for longer-term storage management.
