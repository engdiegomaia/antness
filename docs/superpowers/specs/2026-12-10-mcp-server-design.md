# MCP server design

## Intent

Expose existing Antness engineering services to local agent hosts through a real MCP server. This completes AGT-01 while keeping protocol handling maintained and separate from core application code.

## Goals

- Serve MCP over the supported local stdio transport.
- Publish a small allowlist of implemented, read-only project and workflow inspection tools.
- Bind the server to the project selected when the process starts; tool callers cannot redirect it to another path.
- Keep the optional MCP dependency out of Antness' core import path and reserve stdout for protocol messages.

## Non-goals

- Build, test, workflow execution, initialization, device discovery, reservation, serial/SSH, deployment, or hardware operations.
- HTTP/SSE, resources, prompts, or a new policy/approval layer. Later AGT tasks own expanded contracts and policy integration.

## Constraints

- Use the official Python MCP SDK, pinned to `mcp==2.3.0`, with SDK-managed protocol negotiation.
- Reuse application services; do not call hardware backends or subprocesses.
- Stdio is the only accepted transport in AGT-01; no protocol frames or banner text may be mixed with other stdout output.
- Existing project selection is fixed by `antness --project PATH mcp serve`.

## Approaches

1. Hand-write JSON-RPC/MCP. This avoids a runtime dependency but duplicates a changing protocol and is disallowed by the repository's technology assessment.
2. Use the official Python SDK with a pinned optional extra and its `MCPServer` stdio runner. This provides protocol negotiation and stdio framing while keeping core installs offline-capable; selected.
3. Add HTTP alongside stdio. This increases network exposure and scope without an accepted local HTTP use case; deferred.

## Architecture

`antness.mcp.server` owns SDK registration and adapts requests to existing project application services. The CLI imports it only for `mcp serve`, validates that the selected project directory exists, and starts the SDK's stdio transport. The tool set contains project inspection, project validation, project diagnostics, workflow listing, and workflow planning. Workflow planning accepts only a workflow name; plans have no selected target. All project reads remain bound to the process-selected root.

Agent-facing project results are safe summaries only: they do not expose raw project configuration, build commands, environment variable names, or values. Inspection and diagnostics distinguish malformed configuration from a missing configuration file.

## Acceptance

- An in-memory SDK client negotiates with the server and sees exactly the supported tool allowlist.
- Each tool delegates to its established application service and returns structured JSON-compatible data.
- Project scope and target identity cannot be changed by tool input; configuration commands and credentials are not disclosed; no mutating, process-running, device, or hardware tool is registered.
- CLI stdio startup emits no Antness banner or human-readable stdout text, and MCP remains unavailable with a clear stderr message when the extra is absent.
- Unit and contract validation run on host only; no target or hardware access.
