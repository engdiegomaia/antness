# Data model

The runtime project layers remain `.antness/project.json`, `local.json`, and
`state.json`, with existing precedence `CLI > project > local > state > PATH > default`.
Project facts, machine-local settings, and runtime observations have separate ownership.

The SDK target contracts are versioned operation requests/results/events, target identity,
capability, artifact, approval request/decision, workflow state, and validation evidence.
Persistent operational records are planned for SQLite. Development roadmap state is
separate under `.antness-development/` and currently uses versioned JSON manifests.
Credentials and raw secret tokens must not be persisted in either evidence store.
