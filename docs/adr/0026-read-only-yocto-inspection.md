# ADR-0026: Read-only Yocto workspace inspection

- Status: Accepted
- Date: 2026-12-05
- Task: EMB-09

## Context

The SDK needs useful Yocto/OpenEmbedded project discovery without pretending that
static text parsing produces BitBake's expanded metadata. BitBake configuration may
include overrides, appends, Python expressions, environment initialization, and
workspace-specific values. Running build tools is outside this inspection capability
and would execute project-controlled metadata and tasks.

## Decision

Implement a local `YoctoBackend` with only `project.detect`, `project.inspect`,
`project.validate`, `diagnostics`, and `artifact.list` capabilities. Identify a build
directory only from both `conf/local.conf` and `conf/bblayers.conf`; require explicit
selection when multiple candidates exist. Constrain inspection to a selected workspace,
reject symlink traversal, and bound metadata scans and output.

Report literal static configuration as hints with `effective_value: null`. Do not source
`oe-init-build-env`, evaluate BitBake syntax, parse recipe code, run BitBake or kas, guess
the deploy directory, or hash image artifacts. The diagnostics operation uses
`shutil.which` only to report whether `bitbake` and `bitbake-layers` appear on `PATH`.
Build, clean, deploy, and target operations remain unsupported.

## Consequences

- The backend is offline and host-only and does not require a Yocto installation.
- Results are useful for workspace orientation but are not authoritative about effective
  BitBake variables, layer priority after parsing, or build validity.
- A real build engine needs a separately reviewed execution model, controlled
  environment initialization, process isolation, risk classification, and artifact
  provenance before it can be advertised.
- Tests use temporary synthetic workspaces and do not run external build tools.

## Validation

The implementation is validated with host tests for paired marker discovery, explicit
selection, static and unresolved values, layer metadata, symlink/path boundaries,
artifact constraints, unsupported build operations, and backend dispatch identity.
No Yocto workspace, BitBake executable, remote target, or hardware is required.
