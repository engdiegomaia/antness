# ADR 0005: Isolate optional dependencies

- Status: Accepted
- Date: 2026-12-04

Pydantic is a required dependency of the public contract layer. Typer/Rich, MCP, agent
SDKs, serial libraries, parsers, simulators, and observability exporters remain optional
until an implemented adapter owns them. Pydantic validation and schema generation run
locally without provider credentials or network access. A dependency is added only with a
concrete module owner, supported-version check, license check, and offline/missing-extra
behavior.
