# Dependency rules

- Domain models do not run subprocesses, access hardware, or perform network I/O.
- Core public contracts use Pydantic for strict input validation and JSON Schema
  generation; this dependency is limited to contract/config validation layers.
- CLI, MCP, and future Python APIs call application services rather than backends
  directly.
- Application services evaluate registered capabilities and policy before execution.
- Platform adapters implement `PlatformBackend`; application policy must accept a request
  before `dispatch_backend` validates and invokes that exact request.
- SDK application services launch host commands only through `antness.runtime.process`;
  the legacy standalone MCU runtime remains a compatibility path until its adapter
  migration task is complete.
- Process execution is not a security sandbox. Project build scripts require OS-level
  isolation when the selected security mode requires containment.
- Infrastructure implements interfaces owned by the application or domain layer.
- Optional agent, protocol, parser, and vendor hardware dependencies stay out of the
  core import path.
- Plugin discovery reads distribution metadata and JSON sidecars without importing
  plugin code; plugin loading is explicit and requires a trusted allowlist.
- Legacy adapters preserve observed result and exit-code behavior until an explicit
  migration is accepted.
- Avoid global mutable service singletons; pass dependencies explicitly.

These are target rules; current deviations are tracked in the migration plan.
