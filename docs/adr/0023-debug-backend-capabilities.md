# ADR-0023: Per-backend debug capability declarations

- Status: Accepted
- Date: 2026-12-05
- Task: EMB-06

## Context

The existing guarded probe CLI supports J-Link, OpenOCD, probe-rs, and pyOCD, but
their operation sets differ. The SDK's compatibility backend currently advertises an
aggregate set, so an operation that a selected tool cannot perform may reach the
subprocess before failing.

## Decision

Keep the existing CLI and `ProcessExecutor` as the execution path. Add immutable,
vendor-neutral capability declarations for each adapter and validate an explicitly
selected backend/action pair before any process starts. Unknown adapters are invalid
requests; known adapters with unsupported operations return an unavailable result.
The capability registry is metadata, not proof that a tool is installed or that a
physical probe is connected.

The SDK capability matrix deliberately omits OpenOCD target operations:

| Adapter | Declared actions |
|---|---|
| J-Link | info, flash, erase, reset, halt, go, regs, read-mem, write-mem |
| OpenOCD | none |
| probe-rs | info, flash, erase, reset, RTT |
| pyOCD | info, flash, erase, reset, regs, read-mem |

The aggregate probe-list operation remains a host enumeration operation. Target
operations keep the existing target identity, trusted-authorizer, and risk boundaries.
This task adds no new hardware operation and does not install, bundle, or link vendor
tools. Target debug actions require an explicitly selected backend; SDK runtime does not
auto-detect a backend for a target operation. OpenOCD target operations are unavailable
through the SDK because its interface and target configuration files are executable Tcl
and may change probe selection or access a target before Antness can establish identity.
Passing a validated serial selector before and after those files cannot prove that the
configuration did not perform an earlier side effect. The SDK therefore fails closed
until a trusted, constrained configuration mechanism or an effective sandbox is
implemented. This does not disable the separately guarded legacy CLI; direct use there
retains its risk confirmation and serial validation. Target inspection, memory access,
RTT attachment, halt, and resume are at least medium risk because backends can change
processor execution state.

## Consequences

- Unsupported explicit backend/action combinations fail before `ProcessExecutor`.
- Missing backend selection fails before `ProcessExecutor`; the legacy CLI's PATH-based
  fallback is not used for SDK target operations.
- OpenOCD's SDK adapter advertises no target actions; configuration trust is an explicit
  integration blocker, not an assumed safety property.
- Backend actions that halt, reset, or resume a target retain at least medium risk even
  when their command names look like inspection.
- Numeric address/value operands embedded in J-Link, OpenOCD, and pyOCD command
  interpreters accept only bounded decimal or hexadecimal integers; memory reads also
  have a bounded positive length.
- When a target declares a probe serial number, SDK debug selection must match it
  exactly; a logical target ID is used as a stable-ID fallback only when no serial is
  declared.
- CLI behavior remains in the existing probe tool and is protected by its regression
  suite; the SDK registry prevents accidental unsupported dispatch.
- Tool versions and native compatibility remain external and are not claimed by host
  contract tests.
- OpenOCD config files and J-Link command files can contain tool-specific executable
  instructions. They remain project-controlled inputs and are not trusted merely
  because Antness launches the external executable.

## Validation

Host tests use static capability contracts and fake `ProcessExecutor` instances. The
host environment did not have OpenOCD, J-Link, probe-rs, or pyOCD installed. No probe
was enumerated and no target was accessed.
