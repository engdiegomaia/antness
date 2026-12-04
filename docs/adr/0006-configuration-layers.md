# ADR 0006: Preserve configuration ownership layers

- Status: Accepted
- Date: 2026-12-04

Keep `.antness/project.json`, `.antness/local.json`, and `.antness/state.json` separate.
Preserve CLI > project > local > state > PATH > default precedence where applicable.
Project hardware facts cannot be silently redefined by machine-local settings. Every
resolved value should carry provenance as the SDK contracts are introduced.
