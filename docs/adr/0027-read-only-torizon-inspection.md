# ADR-0027: Read-only Torizon project inspection

- Status: Accepted
- Date: 2026-12-05
- Task: EMB-10

## Context

Torizon projects commonly combine Compose application declarations with a
TorizonCore Builder YAML file describing a base image, Device Tree customizations,
container bundle, and output. These declarations can describe image generation,
target deployment, container launch, or OTA actions. Parsing a configuration must not
be mistaken for authorization to perform those actions.

## Decision

Implement `TorizonBackend` for marker-based detection, local inspection, validation,
PATH-only diagnostics, and explicit bounded artifact inventory. Use PyYAML only through
the optional `torizon` extra and in the development dependency group. Use a safe loader,
reject duplicate keys and alias/cycle expansion, bound input size and parsed structure,
and do not load external Compose includes or interpolation files.

Expose only selected service, image, privilege, device, volume, resource, healthcheck,
Device Tree, overlay, and input/output path declarations. Use descriptor-relative
no-follow access for configuration and artifact paths, redact URI paths, and do not read
referenced image, overlay, or Dockerfile contents. Require literal local paths to remain
inside the workspace and reject symlink traversal. Report declarations and hints without
claiming target observations or kernel/overlay compatibility. The Compose view identifies
fields it omits and flags selected broad-access declarations; it is not a container
security audit. The `validate` operation is bounded static YAML and path checking, not
full Compose or TorizonCore Builder schema validation. No project-wide secret audit is
performed.

Do not execute Docker, Compose, TorizonCore Builder, SSH, registry, container, or OTA
operations. Build, clean, deploy, and device capabilities remain unsupported. A future
deployment backend needs deterministic R3 classification, a target-bound approval,
resource reservation, exact artifact identity, and a separately reviewed executor.

## Consequences

- Core SDK users do not need PyYAML unless they inspect Torizon YAML projects.
- Static inspection remains offline and host-only.
- Compose interpolation, external includes, anchors/aliases, and unsupported YAML tags
  are not expanded; unresolved declarations remain explicit.
- No container compatibility, image build success, overlay compatibility, device state,
  or deployment success is inferred from configuration.
- Torizon device-tree build and update behavior remains unavailable in this milestone.

## Validation

Host-only synthetic tests cover Compose and `tcbuild.yaml` inspection, interpolation,
duplicate keys, aliases, missing optional dependencies, secret omission, explicit
selection, path and symlink boundaries, diagnostics, artifact listing, and unsupported
deployment dispatch. No Docker, TorizonCore Builder, remote target, or hardware command
is executed.
