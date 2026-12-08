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
