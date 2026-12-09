# Simulation interface contracts

`SimulatorCapabilities` declares one simulator identity/version, supported machine model
names and observation channels, and maximum runtime/output limits. A `SimulationRequest`
binds a caller-selected run ID and scenario content digest to that exact simulator identity,
machine model, timeout, output limit, and requested observations. `validate_simulation_request`
fails closed when the request exceeds the declared capability set.

The `SimulatorBackend` protocol defines the adapter boundary. Its `run()` method accepts one
validated request and returns a `SimulationExecution` containing a terminal result and a
provenance-linked evidence record. `validate_simulation_execution` binds both records back to
the request, checks evidence identity, duration, requested channels, observation ordering, and
bounded output. Observations and artifact IDs are explicit and size-limited.

The generic contracts do not launch or sandbox a process, verify simulator authenticity,
prove that evidence was actually collected, or model real hardware behavior. The QEMU
subsection below documents one narrow adapter. Other QEMU scenarios, Renode integration,
model limitations, and simulator output validation remain adapter-specific work; target and
HIL operations remain separate and must follow the repository hardware safety rules.

## QEMU x86 machine-init adapter

`antness.simulators.QEMUBackend.discover()` accepts an explicit absolute
`qemu-system-x86_64` path, records the reported version, hashes the executable, and exposes
only the `q35` and `microvm` profiles when the binary lists them. `run()` accepts only the
`qemu.machine-init.v1` scenario and a digest from `qemu_machine_scenario_sha256()`.
It uses TCG, a single vCPU, bounded memory/time/output, `-nodefaults`, no disks/network,
and `-S` so guest execution does not start. QMP must report `prelaunch`; the adapter then
quits QEMU and binds that observation to the exact binary version, machine model, and
scenario digest.

This checks QEMU machine construction only. It does not load or boot an OS or firmware,
exercise peripherals, measure timing fidelity, or validate a project-specific guest. The
supported profiles are x86 machine models, not MCU/SoC models. A passing result is simulator
evidence for this fixed initialization scenario only.
