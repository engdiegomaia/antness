# Claude Agent SDK adapter assessment

Assessment date: 2026-12-08

## Decision

The official Claude Agent SDK for Python is a documented match for a future
Antness provider: Antness is Python-based, and the SDK provides a local agent
process, streaming, permissions, session resume, and interruption. Keep the
provider unavailable in this milestone. AGT-10 must first define the provider
contract and the connection to Antness operation policy; AGT-11 can then provide
offline fixtures before a live integration is considered.

An adapter must explicitly isolate configuration with `setting_sources=[]`,
restrict built-in tools with an explicit `tools` list, and use the SDK's
`PreToolUse` hooks to inspect every invocation. The `can_use_tool` callback alone
is insufficient because the SDK may auto-approve or deny a call earlier in its
permission flow. Any allowed operation must be classified and approved by
Antness before the callback or hook returns allow. Do not enable
`bypassPermissions`, `acceptEdits`, automatic approval, or unsandboxed commands
as a substitute for Antness authorization.

## Verified interfaces

| Area | Documented support | Antness boundary |
|---|---|---|
| Python integration | The package is `claude-agent-sdk`; Python 3.10+ is supported. The SDK runs Claude Code's agent loop and tools in a process managed by the application. Published SDK wheels bundle a native Claude Code binary on supported platforms; source distributions and some platform installs can require a separate CLI. | Python version is compatible with Antness's 3.12+ SDK. Keep the integration optional, exact-pinned, and isolated from core dependencies. The local Python environment does not have `claude_agent_sdk` installed. |
| Authentication | Quickstart uses an Anthropic Console API key in the SDK process environment and states that third parties must not offer Claude.ai login/rate limits unless separately approved. | Do not read credentials from user configuration. Accept only an explicitly configured provider credential source; no live key or provider request was used here. |
| Settings and tools | `ClaudeAgentOptions` supports `setting_sources`, tool restrictions, permission modes, callbacks, and hooks. Omitting `setting_sources` loads user, project, and local settings; `setting_sources=[]` opts out. | Always set settings sources explicitly. Project instructions should be supplied through Antness's known context path. Never inherit arbitrary user/project permission rules implicitly. |
| Permissions | `can_use_tool` receives tools that reach the approval stage, including tool name, parameters, and context. Earlier deny/ask/mode/allow rules may resolve calls without it. `PreToolUse` hooks can inspect calls that do not reach the callback. | Route both hooks and approval callbacks through trusted Antness policy. Treat command text and file paths as untrusted input. A model result is not authorization or validation evidence. |
| Events and streaming | `query()` yields typed messages as the agent works. `ClaudeSDKClient` supports connected multi-turn streaming with `receive_messages()` and `receive_response()`. The Python reference defines assistant, user, system, result, and stream-event types. | Map only documented message/event types into the provider contract; tolerate unknown future event variants and never interpret agent narration as proof that an operation succeeded. |
| Cancellation | Streaming `ClaudeSDKClient` exposes `interrupt()`. Official examples consume the active response stream while interruption is processed. | Cancellation must be relayed to Antness's operation lifecycle, and running child tools must not be assumed cancelled until their completion is observed. Cancellation behavior was not exercised locally. |
| Resume | Session IDs are returned in result messages and can be passed as `resume` to continue a specific disk-backed session; `continue_conversation=True` continues the latest session for the current directory. Session history and tool results are persisted locally. | Persist session IDs as provider metadata, scope them to the project/user identity, and treat transcript paths/content as sensitive. Session resume was not exercised locally. |

## Supported future subset

1. Add `claude-agent-sdk` only as an optional provider extra after AGT-10 defines
   the interface and a release is selected and locked.
2. Start with bounded local sessions, explicit project root, explicit
   `setting_sources`, a narrow built-in `tools` allowlist, and the default
   permission mode. Do not implicitly load `.claude/` or `~/.claude/` settings.
3. Install a `PreToolUse` policy hook for every tool invocation and a
   `can_use_tool` handler for calls awaiting approval. Both must deny by default
   and accept only trusted Antness authorization bound to the canonical
   operation request.
4. Persist only the provider session identifier and bounded metadata in Antness
   evidence. Do not copy raw transcript contents into the evidence store.
5. Support typed message streaming, explicit cancellation, and resume only after
   mock contract tests cover ordering, unknown event variants, callback bypass
   cases, cancellation, and session identity.

## Validation limits

- Local environment: Linux, CPython 3.12.3; `claude` is present on PATH, but the
  Python Agent SDK is not installed.
- Official documentation and current first-party SDK source were reviewed. No
  dependency was added or pinned.
- No provider request, authentication attempt, project/user Claude settings read,
  target, simulator, or physical hardware was used.
- The `claude-agent-sdk` GitHub repository currently labels package development
  as Alpha in project metadata. Recheck PyPI release metadata, license, supported
  platform wheels, CLI bundling, API changes, and release status before selecting
  a concrete pin; documentation support is not a live compatibility test.

## Official sources

- [Claude Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- [Python SDK reference](https://code.claude.com/docs/en/agent-sdk/python)
- [Permission configuration](https://code.claude.com/docs/en/agent-sdk/permissions)
- [Approval and user-input handling](https://code.claude.com/docs/en/agent-sdk/user-input)
- [Streaming output](https://code.claude.com/docs/en/agent-sdk/streaming-output)
- [Session management](https://code.claude.com/docs/en/agent-sdk/sessions)
- [Official Python SDK source and package metadata](https://github.com/anthropics/claude-agent-sdk-python)
- [Official Claude API SDK overview](https://platform.claude.com/docs/en/cli-sdks-libraries/overview)

