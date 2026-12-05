# ADR 0001: Modular monolith migration

- Status: Accepted
- Date: 2026-12-04

## Decision

Evolve Antness as a local-first modular Python monolith. Preserve current tools behind
adapters while introducing versioned contracts and application services. Do not create
microservices for internal module boundaries.

## Context

The current repository already contains a CLI, shared runtime, hardware-facing MCU tools,
and harness assets. A replacement would discard working safety and compatibility behavior.

## Consequences

Modules can share local persistence and policy while remaining independently testable.
Optional integrations must remain isolated. Migration requires parity evidence before
removing old paths.
