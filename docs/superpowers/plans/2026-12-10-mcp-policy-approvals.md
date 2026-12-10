# MCP Policy and Approvals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route the existing read-only MCP allowlist through shared risk classification and persisted operation evidence.

**Architecture:** Add a small application gateway that constructs trusted operation requests, classifies before callback execution, rejects any MCP request outside the current targetless R0 surface, and records bounded operation results in `EvidenceStore`. MCP handlers call that gateway; the server remains the sole authority for operation identity, principal, and project root.

**Tech Stack:** Python 3.12+, Pydantic operation contracts, existing `RiskEngine`, `EvidenceStore`, MCP Python SDK `mcp==2.3.0`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-mcp-policy-approvals-design.md`

## Global Constraints

- Preserve the fixed read-only MCP allowlist and project binding.
- Do not expose mutating, process-running, device, remote, or hardware MCP tools.
- Classify with the trusted SDK registry before calling application services.
- Do not accept target, backend, principal, approval, or risk values from MCP arguments.
- Current capabilities are targetless R0 reads, so they do not request approval or a device lease; deny any risk/target expansion until trusted approval and reservation handling is integrated.
- Persist evidence failures visibly; do not claim target or hardware validation.

## Review Focus

- A client supplies an oversized workflow name: reject before persisting or invoking the service.
- The default registry omits or elevates a mapped operation: refuse before invoking its callback.
- A project contains a symlink or unsafe evidence database path: rely on `EvidenceStore` fail-closed behavior and do not fall back to another path.
- A service callback raises: preserve a failed operation record and return a structured tool failure.
- A result contains project configuration values: persist and return only the existing safe MCP projection.

## File Map

- Create `src/antness/application/agent_tools.py` for the trusted MCP operation gateway.
- Modify `src/antness/policy/defaults.py` to constrain `workflow.plan`'s `name` parameter.
- Modify `src/antness/mcp/server.py` to route all five handlers through the gateway and safe result projections.
- Create `tests/test_agent_tool_gateway.py` and extend `tests/test_mcp_server.py` for policy ordering, evidence, and contract preservation.
- Update `README.md` and `docs/roadmap/STATUS.md` to describe local operation evidence and current approval/reservation limits.

### Task 1: Gate MCP tool callbacks and record operation evidence

**Interfaces:** `invoke_agent_tool(project_root, operation, parameters, callback) -> dict[str, Any]`; operation is a server-owned string, parameters are bounded JSON data, callback returns the existing safe MCP projection. The gateway derives principal and IDs internally and uses `DEFAULT_RISK_ENGINE` plus an explicit `EvidenceStore` database path under the selected project's `.antness` directory.

- [ ] Write tests proving policy classification precedes callback execution, evidence is persisted, and unsupported/elevated requests do not invoke the callback.
- [ ] Run the focused tests and observe the expected missing-gateway failures.
- [ ] Implement the gateway and register the bounded workflow-plan parameter in the trusted capability definition.
- [ ] Route all five MCP handlers through the gateway without changing their advertised names or safe output fields.
- [ ] Run focused MCP/gateway tests, then the full locked host suite, Ruff on changed Python files, strict mypy, package validation, and `scripts/validate.sh`.
- [ ] Review the diff for authority injection, evidence disclosure, and fail-closed paths; record the result in the implementation gate.
