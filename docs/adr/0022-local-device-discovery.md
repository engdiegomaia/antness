# ADR-0022: Read-only local device discovery

- Status: Accepted
- Date: 2026-12-04
- Task: EMB-05

## Context

Antness needs to list configured targets and locally visible transports without treating
an operating-system device node as permanent hardware identity. The repository already
has a serial CLI that enumerates stable `/dev/serial/by-id` references when available and
reports unstable device nodes otherwise.

## Decision

Project `targets` contain stable, team-shared `TargetIdentity` records. Machine-specific
transport locators live in `local.json` under `device_mappings`; discovery observations
are never written back automatically. `antness device list` invokes the existing serial
list operation through `ProcessExecutor` with a fixed timeout and output bound.

An exact local mapping can associate a configured target with one observed serial
resource. Missing resources remain `not_observed`; absent mappings remain
`configured_unmapped`; duplicate locators or stable IDs remain `ambiguous`. An unstable
TTY path is listed as an unstable serial resource and is never promoted to a board
identity. The command performs no network scanning, serial connection, probe command,
reset, or write.

## Consequences

- The project model validates configured target IDs and rejects duplicate IDs.
- Local mappings must name exactly one serial port, stable ID, or probe serial per target.
- Serial discovery uses the established legacy tool and its stable-identity behavior.
- Debug-probe enumeration and authorized network target discovery remain separate future
  providers; the current result does not claim that a serial adapter is a specific board.
- The SDK CLI can report host-local device observations as JSON without an AI provider.

## Validation

Host tests use fixture providers and a fake process executor. No physical device was
queried, opened, reset, or written during validation.
