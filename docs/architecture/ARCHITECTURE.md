# Architecture

Antness is a local-first modular monolith for embedded engineering operations. Existing
Python and shell tools remain usable while they are migrated behind stable application
services. Optional protocols, providers, parsers, and hardware integrations are adapters;
the core has no required cloud, database server, or AI provider.

```text
CLI / Python API / MCP / ACP
            ↓
Application services
            ↓
Operation and workflow contracts
            ↓
Policy / approvals / runtime / evidence
            ↓
MCU, Linux, simulation, and instrument adapters
```

This is the target dependency direction. The current repository has not yet completed
this migration; `antness.py` and `shared/runtime/antness_runtime` are the current
implementation baseline.

Simulator adapters use the contracts in [Simulation interface](SIMULATION.md). The current
SDK defines the boundary only; it does not include a simulator launcher or adapter.
