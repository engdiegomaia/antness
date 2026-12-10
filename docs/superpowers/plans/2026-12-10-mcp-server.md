# MCP Server Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an optional, maintained MCP stdio server that exposes only safe, implemented Antness inspection and planning tools.

**Architecture:** A dedicated MCP adapter builds an SDK `MCPServer` bound to one project directory and delegates to existing application services. The CLI lazily imports and starts this adapter only for `mcp serve`, leaving core imports independent of the optional SDK.

**Tech Stack:** Python 3.12+, official MCP Python SDK `mcp==2.3.0`, existing Pydantic-backed Antness services, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-mcp-server-design.md`

## Global Constraints

- Pin the official MCP Python SDK to `mcp==2.3.0` as an optional project extra.
- Keep optional protocol dependencies out of the core import path.
- MCP stdio stdout is reserved for protocol frames.
- The server is read-only and bound to the project selected at process launch.
- Do not expose build/test/workflow execution, device, reservation, deployment, or hardware operations.

## Review Focus

- Caller attempts to redirect project scope or choose a target: tools expose neither project-path nor target-identity inputs and remain bound to the CLI-selected root.
- Unconfigured or malformed project: tool results remain structured, preserve parse errors, and do not start other operations.
- Unknown workflow name: planning returns a clear structured error without executing workflow steps.
- Project build commands and environment settings contain credentials: agent-facing inspection and diagnostics return no configuration values.
- Server startup with a missing SDK, internal import failure, or redirected stdio: normal imports remain optional, startup errors are classified accurately, and stdout carries protocol frames only.

## File Map

- Create `src/antness/mcp/__init__.py` and `src/antness/mcp/server.py` for the adapter and allowlisted tools.
- Modify `src/antness/cli/app.py` for early lazy MCP dispatch.
- Modify `pyproject.toml` and `uv.lock` for the pinned optional SDK.
- Create `tests/test_mcp_server.py` for SDK contract and service behavior.
- Modify `tests/test_cli_parser.py` or add `tests/test_mcp_cli.py` for CLI integration and clean stdout.

### Task 1: Add the MCP server and optional dependency

**Files:** as listed in the file map.

**Interfaces:**
- Consumes `inspect_project(Path)`, `validate_config(config)`, `diagnose_project(Path)`, and project workflow data from `inspect_project`.
- Produces `create_server(project_root: Path) -> MCPServer` and `serve(project_root: Path) -> None` in `antness.mcp.server`; `workflow_plan` accepts only `name: str`.

- [x] Write an in-memory SDK contract test that creates a server for a temporary project and negotiates with `mcp.Client(server)`.
- [x] Assert the exact tool allowlist: `project_inspect`, `project_validate`, `project_diagnose`, `workflow_list`, `workflow_plan`; assert plan calls do not execute steps, cannot select a target, and caller inputs cannot change the bound project root.
- [x] Run the new tests and verify they fail because the server module is absent.
- [x] Add the exact pinned optional extra `mcp = ["mcp==2.3.0"]`, update `uv.lock`, and implement the SDK adapter with no core-path imports.
- [x] Run the server unit/contract tests and changed-file lint/type checks.
- [x] Commit `feat(mcp): add safe local inspection server`.

### Task 2: Wire `antness mcp serve` to stdio

**Files:** `src/antness/cli/app.py`, new or existing MCP CLI tests.

**Interfaces:** consumes `serve(Path)` from Task 1; the command accepts only `--transport stdio` and uses `--project` from the CLI process.

- [x] Add CLI tests that verify MCP dispatch occurs before project inspection, invalid/nonexistent project paths fail without starting a server, and banner/human output is absent from stdout.
- [x] Run the new CLI tests and verify they fail before implementation.
- [x] Add lazy MCP dispatch and a clear stderr error when the optional extra is not installed; call the SDK stdio runner for valid paths.
- [x] Run focused MCP tests, the full repository pytest suite, Ruff on changed Python files, and strict mypy on changed SDK modules.
- [x] Inspect the full diff and commit `feat(cli): serve MCP tools over stdio`.

### Task 3: Preserve safe summaries and malformed-configuration errors

**Files:** `src/antness/mcp/server.py`, `src/antness/application/projects.py`, `src/antness/cli/app.py`, `tests/test_mcp_server.py`, and `tests/test_mcp_cli.py`.

**Interfaces:** MCP inspection returns project markers, configuration status, configured track names, workflow names, and validation errors only. MCP diagnostics returns safe project facts, local tool availability, and status. The shared project service preserves parse and validation errors in `configuration_errors`.

- [x] Add failing MCP tests for synthetic command/environment secrets, malformed `project.json` in a detected Zephyr project, and internal adapter import errors.
- [x] Reproduce failures through an SDK client and trace them to raw service result export, missing-error normalization, and broad import exception handling.
- [x] Return safe summaries from MCP inspection and diagnostics, preserve malformed configuration errors in `inspect_project`, and re-raise internal import failures.
- [x] Run the complete test suite, static checks, package check, and repository validator.
- [x] Commit `fix(mcp): prevent config leaks and report invalid projects`.

