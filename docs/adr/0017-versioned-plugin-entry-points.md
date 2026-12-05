# ADR 0017: Versioned, explicit plugin entry points

- Status: Accepted
- Date: 2026-12-04

## Context

The SDK needs an extension mechanism for optional engineering backends without
introducing vendor dependencies into core or executing arbitrary code during plugin
discovery. Python entry points provide distribution-managed registration, but their
`load()` method imports executable plugin code.

## Decision

Use the versioned group `antness.plugins.v1` and a strict Pydantic manifest stored as a
distribution sidecar under `antness_plugins/<plugin-id>.json`. Discovery reads the
entry-point and distribution metadata without calling `load()`. It validates IDs before
forming manifest paths, requires the sidecar in the distribution's file list, and
rejects unavailable ownership metadata. It validates API range, capabilities,
dependencies, and platform declarations.

Loading is a separate operation requiring an explicit registry authorization pin for
the normalized distribution name, exact version, entry-point target, and manifest
SHA-256. Before importing code, the registry checks that pin, API compatibility,
platform support, and dependency presence; after import it checks the factory result
and runtime manifest. A plugin still runs with the host process's authority, so the
pin is an authorization decision and not a sandbox.

## Consequences

- Core remains local-first and has no plugin-specific dependency.
- Discovery supports safe inventory and compatibility inspection without imports.
- Plugin API changes can use a new entry-point group and schema version.
- Required distribution names are checked for presence; version constraints remain the
  plugin package manager's responsibility.
- Authorized plugin code is not isolated from the host process.
