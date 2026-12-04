# Artifact registry

`ArtifactRegistry` records typed artifacts beneath one project root. Each artifact
includes its relative path, type, size, SHA-256, producing operation ID, optional target,
creation time, toolchain, and build-configuration hash.

## Safe registration and verification

Registration accepts only portable relative paths. It rejects absolute paths, traversal,
symlink components, non-regular files, oversized content, and ambiguous reassignment of
an existing path. File access uses descriptor-relative no-follow opens. Platforms without
the required safe open primitives fail closed. The default limit is 1 GiB per artifact
and 10,000 entries per registry.

Registration hashes content in bounded chunks and checks descriptor metadata before and
after reading. `get()` and `verify_sha256()` reopen and rehash the current file; missing,
modified, ambiguous, unregistered, or wrong-target artifacts fail closed. A hash plus
target must identify exactly one registered path.

The producing operation ID and other provenance fields are supplied by the caller. Only a
trusted application/backend service should register the output of an operation it has
actually observed; the registry does not independently prove that the operation ran.

## Approval integration and limits

When an approval request includes an artifact hash, the approval engine requires a
configured registry and verifies that hash against the request target both when creating
the request and when consuming it. Consumption returns an open, sealed snapshot of the
exact bytes that were checked. Any future backend must use that returned handle and must
not reopen the registered path; hosts without sealed snapshot support fail closed for
artifact-bound consumption. A changed file invalidates the approval.

The registry is process-local and in-memory until CORE-09 persistence. No hardware
backend currently consumes artifacts through this registry, and the approval engine is
not yet connected to protected execution. The sealed snapshot establishes the byte
identity boundary only when downstream code reads the returned handle; it does not
authorize or execute a hardware operation by itself.
