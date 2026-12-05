# ADR 0003: uv for reproducible Python development

- Status: Accepted
- Date: 2026-12-04

Use `uv` for project lock/sync and build workflows, with `uv.lock` committed after
dependency resolution. uv is a development/package tool, not a required runtime service.
Keep production dependencies optional where they are only used by an integration.
Document that exact `uv sync` can remove packages not declared by the project.
