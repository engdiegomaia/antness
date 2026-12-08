# Agent integration

Agents are optional clients of Antness services. MCP exposes curated engineering tools
to agents; ACP or provider adapters allow Antness to interact with coding agents. These
protocols have different directions and remain outside core domain models.

Agent output is untrusted input. Agents cannot choose risk levels, redefine target
identity, approve their own protected operation, bypass reservations, or supply passing
validation evidence without an executed check. STDOUT for an MCP stdio server is reserved
for protocol frames. Mock provider results are not live-provider validation.

The current MCP server registers only fixed, zero-argument project inspection,
configuration validation, and host diagnostics. Each call is classified from the shared
operation registry before dispatch. MCP does not accept caller-supplied risk, target, or
approval values. Calls persist bounded operation metadata and a digest of the returned
value in `.antness/state/evidence.sqlite3`; the returned value itself is not stored. These
tools do not modify project source/configuration or interact with targets. Target-bound and
higher-risk operations remain unavailable until a trusted approval and reservation path is
provided.

`antness skill validate` statically checks `.ai/skills` using the
[Agent Skills specification](https://agentskills.io/specification) frontmatter
contract (`name`, `description`, `license`, `compatibility`, `metadata`, and
`allowed-tools`) plus documented Antness extensions for track/scope, kind, risk, and
dependencies. Markdown resources and declared skill dependencies must remain within the
catalog and resolve. Bundled scripts are size-bounded, reported as untrusted resources, and
never executed by validation. YAML parsing is isolated in the optional `skills` extra.

`antness harness detect` reports known client executables and project/user instruction
markers for Claude Code, OpenAI Codex, Cursor, Gemini CLI, GitHub Copilot, and Continue.
It only inspects marker metadata and bounded VS Code extension directory names; it never
reads configuration contents or writes project or user files. A detected marker is a
presence signal, not proof that a harness loads the complete `.ai/` source tree.
