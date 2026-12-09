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

These contracts do not launch or sandbox a process, verify simulator authenticity, prove that
evidence was actually collected, or model real hardware behavior. No simulator adapter is
registered in this change. QEMU/Renode invocation, model limitations, and simulator output
validation belong to adapter-specific work; target and HIL operations remain separate and
must follow the repository hardware safety rules.
