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
prove that evidence was actually collected, or model real hardware behavior. The QEMU and
Renode subsections below document two narrow adapters. Other simulator scenarios, model
limitations, and simulator output validation remain adapter-specific work; target and HIL
operations remain separate and must follow the repository hardware safety rules.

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

## Renode STM32F4 core profile

`antness.simulators.RenodeBackend` supports only the bundled
`stm32f4-discovery-core-v1` profile and requires Renode 1.17.1. The versioned profile
loads a local Cortex-M4/NVIC model with flash and SRAM regions and advances 1 ms of
virtual time while the CPU is halted. It loads no firmware, scripts from the workspace,
or remote artifacts. The profile and platform description are included in the installed
package and their combined digest is bound to the scenario evidence.

This is a core-model smoke scenario, not a complete STM32F4 Discovery board model. It
does not exercise board peripherals, firmware, physical wiring, timing fidelity, or a
target. The memory map, Cortex-M4 type, NVIC association, priority mask, and SysTick
frequency follow the corresponding files in the [Renode v1.17.1 source tree](https://github.com/renode/renode/tree/v1.17.1/platforms/cpus).

## Zephyr Twister report adapter

`TwisterReportAdapter` parses a bounded Zephyr `twister.json` report without launching
Twister, compiling a project, or contacting a device. It retains each scenario/platform/
toolchain row, suite status, and testcase identifier and status. Native statuses remain
available alongside normalized passed/failed/skipped/pending outcomes, so filtered,
not-run, and pending rows are not rewritten as ordinary passes. Parsing rejects duplicate
JSON keys, unknown statuses, duplicate matrix rows, and reports larger than 16 MiB.

The adapter consumes the report structure documented by [Zephyr Twister](https://docs.zephyrproject.org/latest/develop/twister/index.html#test-output-and-reports):
the top-level `twister.json` includes `environment.zephyr_version` and `testsuites`, while
`testplan.json` is a separate resolved plan and is not parsed here. Twister execution,
hardware-map handling, build scheduling, and device testing remain outside this adapter.

## Versioned golden logs

`GoldenLogReference` binds exact UTF-8 reference output to an explicit ID, version, and
SHA-256 digest. `compare_golden_log()` compares bounded bytes exactly, preserving line
endings, whitespace, and meaningful error text. Results contain only digests and bounded
mismatch line numbers; reference and actual log contents are not copied into comparison
evidence. The comparator does not normalize timestamps, addresses, error messages, or other
fields. Update the reference and its version/digest together when expected output changes.
It compares text only and does not run a simulator, inspect hardware, or authorize an
operation.

## Designated fault-injection plans

`FaultInjectionRegistry` is the trusted bounded allowlist of configured `TargetIdentity`
records, simulator/lab environment, scenario IDs, software fault kinds, and per-target
duration/probability limits. Simulator designations must bind to a configured host.
Physical boards are eligible only when trusted application configuration explicitly
designates them as lab targets; their plans are R3. Debug probes and unregistered targets
cannot be designated as fault targets. User requests cannot create or extend the registry
or declare their own environment, and they cannot add arbitrary commands. The fixed
fault set covers packet drop, response delay, payload corruption, and resource timeout;
power loss, flash/erase, reset, and physical memory faults are not supported. Validation
returns plan metadata only and does not inject a fault. Simulator plans classify R1 and
designated lab plans R3; any future executor must still use the trusted operation, target,
reservation, and approval path.

## Validation reports

`ValidationReport` joins explicit host, simulator, target-build, and hardware evidence to
report-local artifact IDs and the SDK's digest-bearing `Artifact` records. Evidence keeps
its original environment and status. Completed hardware evidence requires a report target;
artifact target identities must match it. A pending check has no completion time and must
carry a reason. Missing artifact references, duplicate IDs, excessive nested references,
or inconsistent completion metadata are rejected. Aggregate status reports failure before
pending, and pending before pass, so an unavailable physical target remains pending rather
than being counted as a pass. The report is a data contract: it does not run checks,
discover artifacts, or contact targets.
