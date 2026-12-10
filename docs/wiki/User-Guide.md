# User Guide

## 1. Install or run from a checkout

For the compatibility CLI from a source checkout:

```bash
python3 antness.py --help
python3 antness.py project inspect
python3 antness.py doctor
```

To prepare the SDK development environment, install `uv`, then run:

```bash
uv sync
uv run antness --help
```

The current SDK package requires Python 3.12 or newer. The claimed compatibility matrix
is being qualified separately; see the [platform support evidence](../reference/PLATFORM_SUPPORT.md).

## 2. Initialize or scaffold a project

Use the legacy CLI preview before writing project configuration:

```bash
python3 antness.py init
```

Review the plan, selected track, hardware context, and recovery details before using
`--apply`. For a new project, follow the [project setup guide](../getting-started.md).
Initialization must not invent a board revision, pin assignment, register value, or
recovery path.

## 3. Inspect the project

From the SDK CLI:

```bash
uv run antness --project . doctor
uv run antness --project . project inspect
```

The project descriptor is `.antness/project.json`. Machine-specific tool paths and probe
details belong in the ignored local configuration. See the
[configuration reference](../architecture/CONFIGURATION.md).

## 4. Configure host build and test commands

Add explicit commands to `.antness/project.json` under the correct track. Start with a
dry run, then run only commands whose source and effects you trust. Antness does not
provide a general Yocto image build or target deployment path. Build/test scripts execute
project-controlled code; a host result is not a simulator or hardware result.

See the repository [README configuration example](https://github.com/engdiegomaia/antness/blob/main/README.md#configure-build-and-test)
and [AI-assisted workflow](../ai-assisted-workflow.md).

## 5. Agent and protocol integrations

The SDK provides MCP server support and protocol/provider contracts. A configured
provider contract or mock test is not evidence that a live Codex, Claude Code, MCP, or ACP
session works. Use the integration references and the corresponding QAL-03 task to record
real peer versions, permissions, events, cancellation, and evidence behavior.

- [Agent integration](../architecture/AGENT_INTEGRATION.md)
- [MCP quick-start in the repository README](https://github.com/engdiegomaia/antness/blob/main/README.md#what-works-today)
- [Multi-harness guide](../multi-harness.md)

## 6. MCU and Embedded Linux

Select the track from the project markers and read its local `AGENTS.md` before work.
Antness's existing MCU tools have guarded build/probe/serial/flow behavior. Embedded Linux
support currently includes bounded read-only inspection for some project families and
authorized read-only SSH diagnostics; this is not a general image build or deployment
system.

- [MCU instructions](https://github.com/engdiegomaia/antness/blob/main/.ai/tracks/mcu/AGENTS.md)
- [Embedded Linux instructions](https://github.com/engdiegomaia/antness/blob/main/.ai/tracks/linux-embedded/AGENTS.md)
- [Safety model](../architecture/SAFETY_MODEL.md)

## 7. Workflows, simulation, and evidence

Workflow plans do not imply that physical operations ran. QEMU/Renode checks must record
the exact model/profile and scenario; HIL checks must identify the bench and test setup.
Reports must distinguish `host`, `simulator`, `HIL`, and `hardware` results.

- [Workflow engine](../architecture/WORKFLOW_ENGINE.md)
- [Simulation contracts](../architecture/SIMULATION.md)
- [Evidence store](../architecture/EVIDENCE_STORE.md)
- [Validation matrix](../roadmap/VALIDATION_MATRIX.md)

## 8. Qualifying the product

Run the next user-owned check in the [Phase 09 plan](../qualification/QUALIFICATION_PLAN.md)
and send its ID with the [required report fields](../qualification/REPORTING_GUIDE.md).
The maintainer records evidence after the report; tests are not automatically run by
updating the task status.
