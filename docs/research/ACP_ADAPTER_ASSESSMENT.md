# Agent Client Protocol adapter subset

Assessment date: 2026-12-08

## Version and transport

The [ACP protocol overview](https://agentclientprotocol.com/protocol/overview) lists v1
as the latest protocol and v2 as a preview. Antness implements protocol major version 1
only and rejects a peer that negotiates a different version. The [stdio transport](https://agentclientprotocol.com/protocol/v1/transports) uses newline-delimited UTF-8
JSON-RPC messages. ACP v1 is bidirectional: while a prompt request is pending, the agent
may send session updates and permission requests.

## Implemented subset

`src/antness/agents/acp.py` implements a bounded client over already-open reader/writer
streams. It does not spawn an agent. The client supports:

- `initialize` with protocol version 1 and an explicit empty optional-capabilities object.
- `session/new` for one session with no MCP servers.
- Text-only `session/prompt`, the documented v1 `session/update` variants listed in the
  implementation, `session/cancel`, and `session/request_permission`.
- Strict JSON-RPC message shape and ID checks, duplicate-key rejection, a 1 MiB line cap,
  request correlation, transport failure propagation, and rejection of unsupported peer
  requests or notifications.
- One-shot permission options only. With no callback, it chooses `reject_once` when
  offered, otherwise returns the protocol `cancelled` outcome. Callback errors, unknown
  option IDs, and remembered `allow_always` / `reject_always` choices cannot result in an
  allow decision. Cancellation wins over a pending callback and returns `cancelled`.

The adapter does not implement session resume, file or terminal APIs, elicitation, MCP
server configuration, process launch, or OS sandboxing. ACP's [security model](https://agentclientprotocol.com/protocol/v1/security) states that the agent runs with the
permissions of its process and that permission requests are advisory. The adapter is
therefore not a substitute for Antness's trusted operation policy, reservations, artifact
binding, or hardware approval flow. No Codex, Claude, ACP agent, target, simulator, or
physical hardware was accessed during implementation or validation.

## Official references

- [ACP v1 overview](https://agentclientprotocol.com/protocol/v1/overview)
- [Initialization and version negotiation](https://agentclientprotocol.com/protocol/v1/initialization)
- [Session setup](https://agentclientprotocol.com/protocol/v1/session-setup)
- [Prompt turns and cancellation](https://agentclientprotocol.com/protocol/v1/prompt-turn)
- [Tool calls and permission responses](https://agentclientprotocol.com/protocol/v1/tool-calls)
- [Stdio transport](https://agentclientprotocol.com/protocol/v1/transports)
- [Security considerations](https://agentclientprotocol.com/protocol/v1/security)
