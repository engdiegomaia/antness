# Agent integration

Agents are optional clients of Antness services. MCP exposes curated engineering tools
to agents; ACP or provider adapters allow Antness to interact with coding agents. These
protocols have different directions and remain outside core domain models.

Agent output is untrusted input. Agents cannot choose risk levels, redefine target
identity, approve their own protected operation, bypass reservations, or supply passing
validation evidence without an executed check. STDOUT for an MCP stdio server is reserved
for protocol frames. Mock provider results are not live-provider validation.
