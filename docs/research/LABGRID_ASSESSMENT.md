# Labgrid assessment

Assessment date: 2026-12-09. The reviewed release is labgrid 26.0.1, released on
2026-10-14. This is a source-based integration assessment; Antness has no labgrid
adapter, and no coordinator, exporter, device, or hardware was contacted.

Confidence: medium. The architecture and CLI conclusions are grounded in the versioned
official documentation and package metadata. No live coordinator behavior or deployment-
specific access-control configuration was tested.

## Executive summary

Labgrid adds useful cross-host place reservation and resource mutual exclusion that
Antness's current project-local SQLite lease does not provide. Its coordinator lock is
not Antness authorization, and labgrid also exposes device-control operations. If adopted,
start with an optional reservation-only bridge, bind it to an exact configured target and
place, and keep every hardware action behind Antness target, risk, approval, and backend
checks. Distributed acquisition must use explicit compensation because the local store and
remote coordinator cannot commit atomically.

## Findings

| Area | Labgrid 26.0.1 behavior | Antness implication |
|---|---|---|
| Architecture | A coordinator manages exporters, resources, places, and mutual exclusion. Clients and exporters use gRPC; clients access resources directly from exporters after discovery rather than sending device traffic through the coordinator. | The coordinator is not a universal policy proxy. Network controls must cover the coordinator and exporter paths. |
| Reservation | A client may reserve a place by tags, optionally wait for allocation, then acquire its lock. A reservation token can identify the allocated place. Place locks serialize access, but tag selection may choose any matching place. | Map an Antness target to an exact configured place or verify the allocated place against a unique mapping before use. Preserve the reservation ID and actual allocation as separate facts. |
| Identity | Place access and sharing use a `hostname/username` identity. `LG_HOSTNAME` and `LG_USERNAME` can override the values labgrid uses. | These strings are not an Antness principal or trusted approval. Derive Antness identity independently and do not let caller-controlled environment values bind authorization. |
| Transport | TLS gRPC and CA verification are supported for coordinator connections. Remote resource access can use SSH and exporter-specific transports; some client-to-exporter access is direct. | Require an explicitly configured coordinator and CA policy. Validate exporter endpoints and their transport trust separately. TLS to the coordinator does not secure every resource path automatically. |
| Controls | The client exposes operations including console, power, I/O, bootstrap, and resource-specific controls. Labgrid itself supports development and automation tasks that can write or boot devices. | A reservation or lock does not make a later operation read-only or approved. Avoid unrestricted CLI or driver passthrough from Antness. |
| Packaging | PyPI lists Python >=3.10 and LGPL-2.1-or-later for labgrid 26.0.1. The package is suitable for an optional integration dependency, not a core dependency. | If implementation proceeds, pin and license-review the optional extra and validate the exact client/coordinator/exporter compatibility set. |

The official [overview](https://labgrid.readthedocs.io/en/v26.0.1/overview.html)
describes the client/exporter/coordinator topology and direct resource paths. The
[reservation workflow](https://labgrid.readthedocs.io/en/v26.0.1/usage.html#place-scheduling)
documents tag matching, allocation, reservation tokens, and place locks. The
[client reference](https://labgrid.readthedocs.io/en/latest/man/client.html) documents
commands and TLS client options; the versioned [26.0.1 getting-started guide](https://labgrid.readthedocs.io/en/v26.0.1/getting_started.html)
documents coordinator TLS and CA verification. The versioned
[26.0.1 change log](https://labgrid.readthedocs.io/en/v26.0.1/changes.html) records the
`LG_HOSTNAME`/`LG_USERNAME` overrides. The
[coordinator reference](https://labgrid.readthedocs.io/en/v26.0.1/man/coordinator.html)
documents TLS server configuration. Release and packaging facts are listed by
[PyPI](https://pypi.org/project/labgrid/26.0.1/).

## Comparison with Antness

Antness currently creates expiring target leases in the project-local SQLite
`EvidenceStore`. Acquisition is transactional, only one unexpired lease may exist for a
configured target, and release is owner-bound. The CLI defaults to 15 minutes and caps
leases at 24 hours. This coordinates Antness processes sharing that local project store;
it is not a distributed lease across separate hosts or independent Antness stores.

Antness also separates capability declaration, trusted risk classification, target
identity, reservation, human approval, and backend execution. Effective risk R2 or higher
requires a validated target. Approval requests bind the exact operation and parameters,
target, backend, policy revision, timeout, and other provenance. Current reservation
commands are not automatically consulted by every target backend, and the approval engine
is not yet wired to the reservation store; a labgrid bridge must not claim that these
checks are already enforced end to end.

Labgrid solves a related but different problem: coordinating shared lab resources across
clients and exporters. Its place lock is useful for cross-host mutual exclusion, but it
does not classify an Antness operation, prove a physical target identity, or authorize a
flash, reset, power change, or console command under Antness policy. The configurable
hostname and username identity fields must not be treated as a cryptographic human
identity because the documented environment variables can override them.

## Integration recommendation

Proceed only as an optional, explicitly configured adapter. The first integration should
expose reservation lifecycle operations, not device-control passthrough:

1. Map a configured Antness `target_id` to one explicit Labgrid coordinator and exact
   place identity. If tag-based allocation is intentionally used, verify the final
   allocation against the configured target mapping before returning a lease.
2. Acquire the local Antness lease and Labgrid reservation/lock as a compensated sequence.
   They cannot share one atomic transaction. If either side fails, release the other;
   if compensation or state observation is uncertain, persist an indeterminate state and
   refuse target operations until reconciled.
3. Bind both lease identifiers, owner, expiry, target, coordinator identity, and allocated
   place to the Antness operation context. Renew each lease independently and fail closed
   if either renewal is lost. On release, record both outcomes; do not silently assume
   remote release succeeded.
4. Keep all hardware actions behind Antness backend dispatch. Reclassify every requested
   action with the trusted `RiskEngine`, check the exact configured target and active
   reservation, and require the existing trusted approval flow where policy requires it.
   A Labgrid lock is never approval. Flash, erase, boot-chain, and other irreversible
   operations retain their separate per-command confirmation boundary.
5. Configure coordinator TLS and CA trust explicitly and separately verify exporter
   access. Do not inherit ambient `LG_*` identity, coordinator, environment-file, or
   proxy settings as authority. Do not accept arbitrary coordinator URLs, remote place
   configs, resource matches, client subcommands, or shell commands from a project file.
6. Store reservation IDs, stable target/place mapping, versions, lease times, and a
   digest of any secret token in Antness evidence. Do not store the raw reservation token,
   credentials, console output, or arbitrary device logs in general operation evidence.

The adapter should use a versioned optional dependency or a narrow supported protocol,
with coordinator/client/exporter compatibility tested together. A future device-control
backend would need a separate capability and authorization assessment for every operation;
it should not be implied by reservation support.

## Validation boundary

This assessment used the published labgrid 26.0.1 package metadata and versioned official
documentation, plus Antness source and architecture records. `labgrid-client` and
`labgrid-coordinator` are not installed in this environment. No package was installed,
network endpoint contacted, reservation requested, target selected, or hardware operation
performed. The conclusions are architecture guidance, not compatibility or lab-operation
evidence.

## Method

Reviewed the labgrid 26.0.1 package metadata; its versioned overview, reservation usage,
getting-started and coordinator references, 26.0.1 release notes, and current client CLI
reference; and Antness's reservation
service, `EvidenceStore`, risk engine, approval engine, hardware-abstraction documentation,
and hardware-safety rules. The recommendation separates documented labgrid behavior from
proposed Antness controls. No labgrid package or service was installed or executed.
