# ADR 0014: Verify confined artifact identity before approval use

- Status: Accepted
- Date: 2026-12-04

## Context

Approval decisions may depend on a firmware or system artifact. A path alone is not an
identity: files can be replaced, redirected through symlinks, or changed after review.
The SDK needs content hashes and provenance that can be checked again at approval use.

## Decision

Implement a process-local `ArtifactRegistry` rooted in the project directory. Register
only regular files under portable relative paths using descriptor-relative no-follow
opens and bounded reads. Record typed artifact metadata and SHA-256. Rehash on lookup and
verification. Reject path reassignment and ambiguous hash/target matches. Artifact-bound
approval creation and consumption require the configured registry and revalidate exact
bytes and target identity.

Keep registry state in memory until CORE-09 persistence. Fail closed on hosts without the
required safe descriptor-relative open primitives. Document that caller-provided producer
metadata is not independent proof and that a future hardware backend must prevent
time-of-check/time-of-use substitution.

## Consequences

- Approval hashes identify current registered bytes and target at request and consumption.
- Unregistered and modified artifacts cannot satisfy an artifact-bound approval.
- Same hash and target resolving to multiple paths is rejected as ambiguous.
- The registry does not itself prove successful operation provenance or freeze content
  after a verification check.
- Artifact metadata is not durable until SQLite evidence persistence is implemented.

## Validation

Host tests cover path traversal, symlink escapes, non-regular and oversized files, hash
recalculation, modified bytes, duplicate path identity, ambiguous hash/target lookup, and
approval substitution. No hardware backend integration was exercised.
