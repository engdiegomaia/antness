# User Guide

## Install and inspect

From a source checkout, use the legacy-compatible CLI:

```bash
python3 antness.py --help
python3 antness.py project inspect
python3 antness.py doctor
```

The SDK package uses Python 3.12 or newer in the current declared configuration. With
`uv` installed:

```bash
uv sync
uv run antness --help
uv run antness --project . doctor
```

The full installation guide is in the repository's
[Getting Started](https://github.com/engdiegomaia/antness/blob/main/docs/getting-started.md).

## Initialize a project

Start with a preview:

```bash
python3 antness.py init
```

Review the selected MCU/Linux track, hardware context, planned files, and recovery path
before applying changes with `--apply`. Never invent board revisions, pins, register
values, or recovery instructions.

## Configure and run host commands

Project-owned build and test commands must be explicit in `.antness/project.json` and
bound to a track. Preview workflows before execution. Project build scripts execute
project-controlled code; a host result does not establish simulator or hardware behavior.
See the [configuration example](https://github.com/engdiegomaia/antness/blob/main/README.md#configure-build-and-test).

## Agents and MCP

The package has MCP and agent protocol contracts. A mock provider test is not evidence of
a live Codex, Claude Code, MCP, or ACP integration. Record real peer versions, permissions,
events, cancellation, and evidence behavior as a qualification record before claiming one.

See the [agent integration reference](https://github.com/engdiegomaia/antness/blob/main/docs/architecture/AGENT_INTEGRATION.md)
and [multi-harness guide](https://github.com/engdiegomaia/antness/blob/main/docs/multi-harness.md).

## MCU and Embedded Linux

Read the target project's `AGENTS.md` and track-specific instructions before work. MCU
build/probe/serial/flow tools have operation-specific risk checks. Current Embedded Linux
support includes bounded read-only workspace inspection and authorized read-only SSH
diagnostics; it is not a general image-build or deployment system.

## Evidence

Label every result as `host`, `simulator`, `HIL`, or `hardware`. Simulator reports name the
model/profile and scenario. HIL reports identify the bench and setup. Hardware reports
include exact target identity/revision, artifact digest, procedure, and recovery path.

