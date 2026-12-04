# Hardware abstraction

Hardware identity, target profiles, debug probes, serial ports, network endpoints,
reservations, and instruments belong behind explicit adapter interfaces. A discovered
path such as `/dev/ttyUSB0` is not a stable device identity. Discovery begins with
configured targets and safe local enumeration; arbitrary network scanning is excluded.

Each adapter declares supported capabilities and side effects. Reset, halt, resume,
transmit, deployment, flash, and power control are classified according to their actual
effects. Unsupported operations return structured unavailable errors. Simulator and
hardware evidence remain distinct.

The initial SDK interface lives in `src/antness/platforms/base.py`. A backend publishes
an immutable descriptor with its name, version, track, and individually supported
operations. The application dispatches through `dispatch_backend`, which checks the
operation on the exact `OperationRequest` before invoking the adapter and rejects result
identity mismatches. A request naming a backend must match the selected descriptor.
Unknown operation names and operations absent from the descriptor fail closed.
Capability checking does not authorize execution: application policy, target identity,
reservations, and approval requirements remain separate prerequisites.

The protocol accepts the shared `OperationRequest` and returns `OperationResult` so
backends preserve operation identity, status, risk, and validation environment. Declaring
an operation does not prove that the backend has run it or that it succeeded. This
milestone defines the interface only; MCU and Linux backend adapters are separate tasks.
