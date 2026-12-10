# MCP policy and approval boundary

## Intent

Route every existing MCP tool invocation through Antness' trusted operation policy
and evidence services so agent calls have the same auditable operation identity as
other SDK operations.

## Goals

- Derive operation names, principals, targets, and backends in trusted server code;
  never accept these authority fields from MCP arguments.
- Classify every tool request with the immutable default capability registry before
  invoking an application service.
- Execute only the existing local, read-only R0 MCP capabilities.
- Persist bounded request/result evidence in the selected project's local Antness
  evidence database.
- Preserve a fail-closed boundary for approval-required or target-bound operations.

## Non-goals

- Add mutating, process-running, remote, device, or hardware MCP tools.
- Add an approval UI or allow an agent to approve its own request.
- Accept a target identity or approval decision from an MCP client.

## Constraints

- Keep the MCP SDK optional and the current fixed tool allowlist unchanged.
- Use the existing RiskEngine, ApprovalEngine, EvidenceStore, and reservation
  application helper; do not create a parallel policy model.
- Current tools remain targetless and R0. Therefore no device lease or human approval
  is created for these calls; any future higher-risk or targeted call must be refused
  until it can use the shared approval and reservation path.
- Evidence persistence failure fails the tool call; it is never silently discarded.
- No hardware, simulator, remote target, or external service is accessed.

## Approaches

1. Add a generic MCP operation and approval API now. Rejected because the current MCP
   contract has no protected operations or trusted approval identity, so it would
   create a self-approval or authority-injection risk.
2. Add a narrow application gateway for the current read-only tools. Selected because
   it classifies fixed server-owned requests, records evidence, and rejects any risk
   or target expansion until trusted approval/reservation wiring is available.
3. Leave tools as direct service calls and document future policy work. Rejected
   because it leaves AGT-03's stated acceptance unmet.

## Architecture

Each MCP handler delegates through an application gateway. The gateway constructs a
validated `OperationRequest` from trusted constants plus bounded tool arguments,
classifies it, checks the current R0/targetless allowlist, runs the service callback,
and stores an `OperationResult`. The shared approval and reservation primitives remain
the only permitted path for future protected calls; the current MCP surface cannot
create those calls or supply their authority data.

## Acceptance

- Every registered MCP handler enters the gateway and is classified by the shared
  `DEFAULT_RISK_ENGINE` before its service callback runs.
- Successful and failed callback results are persisted under an explicit local
  `EvidenceStore` path; evidence contains no raw project configuration or credentials.
- Unknown, elevated-risk, target-bound, or malformed tool requests fail before the
  application callback, with no caller-controlled identity or approval fields.
- Existing five-tool MCP contract, stdio negotiation, and secret-free summaries remain
  unchanged.
- Host unit and MCP contract tests pass. No target or hardware validation is claimed.

## Threat surface delta

An authorized local MCP client gains no new project, target, backend, approval, or
hardware authority. Tool calls now create bounded local operation evidence, which is a
new write under the selected project's `.antness` directory. A person with physical
access to a device gains no new capability because this adapter remains host-only and
does not expose target operations. Higher-risk approval and target reservation flows
remain unavailable through MCP.
