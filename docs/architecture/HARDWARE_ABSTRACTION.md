# Hardware abstraction

Hardware identity, target profiles, debug probes, serial ports, network endpoints,
reservations, and instruments belong behind explicit adapter interfaces. A discovered
path such as `/dev/ttyUSB0` is not a stable device identity. Discovery begins with
configured targets and safe local enumeration; arbitrary network scanning is excluded.

The initial Embedded Linux SSH adapter takes an explicit `SSHHostProfile` and does not
discover or scan remote systems. It accepts only a fixed set of read-only OS, kernel,
peripheral, network-interface, and media diagnostics, requires a trusted authorizer, and
verifies the configured server key from the selected `known_hosts` file with strict
OpenSSH checking. Sysfs listings and interface addresses are target-reported evidence;
they do not prove physical wiring, device health, or network reachability. It does not
expose arbitrary shell, forwarding, file transfer, or deployment. Native Windows fails
closed pending a safe reparse-point-aware file opener; POSIX and WSL are supported.

Each adapter declares supported capabilities and side effects. Reset, halt, resume,
transmit, deployment, flash, and power control are classified according to their actual
effects. Unsupported operations return structured unavailable errors. Simulator and
hardware evidence remain distinct.

Instrument adapters use the bounded contracts in `src/antness/hardware/instruments.py`.
Discovery queries only one explicitly selected adapter and rejects oversized or duplicate
inventory entries. The declared operation set is descriptive, not authorization:
measurement and configuration classify as R2, while stimulus classifies as R3 regardless
of adapter claims. Callers must still pass through the trusted operation policy, target,
reservation, approval, and backend checks. Discovery does not scan arbitrary networks,
and the SDK does not provide a generic instrument command passthrough.

Declarative test scenarios in `src/antness/scenarios.py` bind instrument inputs to target
and instrument preconditions, express exact/absolute/relative tolerances, and list only
fixed cleanup and evidence categories. A stimulus scenario requires deassert cleanup and
measurement evidence from the stimulated instrument, with deassert ordered before
instrument close. Instrument inputs and physical cleanup require matching target,
instrument, and active-reservation preconditions. Scenario validation is plan-only: it does
not check live preconditions, drive an instrument, or execute cleanup. Its computed risk is
R0 with no inputs or cleanup, R2 for configuration or non-stimulus cleanup, and R3 when
stimulus or stimulus deassertion is present.

The initial SDK interface lives in `src/antness/platforms/base.py`. A backend publishes
an immutable descriptor with its name, version, track, and individually supported
operations. The application dispatches through `dispatch_backend`, which checks the
operation on the exact `OperationRequest` before invoking the adapter and rejects result
identity mismatches. A request naming a backend must match the selected descriptor.
Unknown operation names and operations absent from the descriptor fail closed.
Capability checking does not authorize execution: application policy, target identity,
reservations, and approval requirements remain separate prerequisites. Targeted
application dispatch can use `dispatch_reserved_backend`, which holds a bounded local
SQLite lease across the backend call. This prevents concurrent calls through the wrapper
from using one target, but does not coordinate separate databases or protect direct
low-level calls to `dispatch_backend`.

The protocol accepts the shared `OperationRequest` and returns `OperationResult` so
backends preserve operation identity, status, risk, and validation environment. Declaring
an operation does not prove that the backend has run it or that it succeeded. This
interface remains the shared contract; the initial Linux SSH diagnostics adapter is in
`src/antness/hardware/transports/ssh.py`, while other platform backends remain separate.

`src/antness/platforms/yocto.py` provides read-only host inspection for Yocto/OpenEmbedded
workspaces. It identifies build directories only from paired `conf/local.conf` and
`conf/bblayers.conf` markers, rejects ambiguous selection without an explicit directory,
and bounds layer, recipe, machine, KAS, and artifact metadata scans. Static `MACHINE`,
`DISTRO`, and `BBLAYERS` text is reported as a hint; effective values remain unknown
because BitBake overrides and parsing are not evaluated. Diagnostics only locate
`bitbake` and `bitbake-layers` on `PATH`; they never source an environment script or run
either tool. Build, clean, and deploy are not advertised. Paths are confined to the
workspace and symlink traversal is rejected.

`src/antness/platforms/torizon.py` inspects local Compose and TorizonCore Builder
configuration with the optional `torizon` extra. YAML is loaded with a safe loader,
duplicate keys, aliases/cycles, oversized documents, and unsupported tags fail closed.
Only selected service and image-customization fields are returned; path output is
workspace-relative and remote URI values are redacted. Local image, overlay, include,
Dockerfile, and output references are checked against the workspace. Compose inspection
lists uninspected fields and flags selected broad-access declarations. This is not a
Compose schema, runtime, container-security, or project-wide secret audit. `validate`
means bounded static YAML and path checks only, and reports `validation_complete: false`.
Docker, Compose, and `torizoncore-builder` availability is checked through `PATH` only.
Image building, overlay application, SSH deployment, container launch, registry push,
and OTA updates remain unavailable; declared deployment intent is not permission to act.
