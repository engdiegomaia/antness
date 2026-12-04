# Hardware abstraction

Hardware identity, target profiles, debug probes, serial ports, network endpoints,
reservations, and instruments belong behind explicit adapter interfaces. A discovered
path such as `/dev/ttyUSB0` is not a stable device identity. Discovery begins with
configured targets and safe local enumeration; arbitrary network scanning is excluded.

Each adapter declares supported capabilities and side effects. Reset, halt, resume,
transmit, deployment, flash, and power control are classified according to their actual
effects. Unsupported operations return structured unavailable errors. Simulator and
hardware evidence remain distinct.
