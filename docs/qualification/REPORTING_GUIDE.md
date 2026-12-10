# Reporting qualification results

The operator runs each QAL check and sends its task ID with the result. The project
maintainer records the supplied evidence in `.antness-development/tasks.json`, updates the
status/checkpoint, and advances the task only after reviewing the report. No tests are
assumed to have run until a report arrives.

## Required report

Copy this template for each task or tightly related set of checks:

```text
Task ID:
Result: passed | partial | failed | blocked
Product/SDK version and commit:
Host OS/version/architecture:
Target, simulator, agent, or bench identity/version:
Test project or configuration:
Exact commands or reproducible steps:
Observed result:
Evidence path or URL (logs, screenshots, trace, report, digests):
Expected vs. actual behavior:
Mocks/fakes used (if any):
Safety approvals and recovery path (when hardware is involved):
Known limitations or follow-up issue:
Can the next dependent check start? yes/no, with reason:
```

Do not include credentials, private keys, tokens, unredacted secret-scan reports, or
customer/production data. Provide sanitized evidence and a private location for sensitive
artifacts.

## Result definitions

- **Passed:** all stated acceptance conditions succeeded in the declared environment and
  the evidence is reproducible or inspectable.
- **Partial:** some conditions worked, but one or more required conditions were not tested
  or failed. State the exact boundary.
- **Failed:** an observed result violates an acceptance condition. Preserve logs and the
  failure state; do not retry a physical write unless explicitly authorized.
- **Blocked:** the check could not be performed because a dependency, environment,
  credential, device, policy, or approval was unavailable. Name the missing item.

Mocks, stubs, static checks, and protocol fixtures are useful evidence, but never stand in
for a real provider, simulator, HIL bench, or physical target. Label each one.

## Recording the report

Send the report in the Antness development conversation with its QAL task ID. The
maintainer will:

1. Check that the report contains the required identity, environment, procedure, result,
   and evidence fields.
2. Mark omissions as pending rather than inventing values.
3. Record the exact command/procedure and a concise result in the task's validation
   evidence.
4. Keep failed, partial, and blocked outcomes visible and open follow-up tasks where
   needed.
5. Advance the dependency chain only after a reviewed pass. A task result does not
   auto-approve the next test or any hardware action. Failed and blocked tasks remain held
   and do not unlock dependent tasks.
6. Update the current roadmap status and Wiki/Pages qualification summary after review so
   the public progress count matches the task manifest.

The lifecycle for passing qualification evidence is
`BACKLOG → READY → IN_PROGRESS → IMPLEMENTED → VALIDATED → REVIEWED → COMPLETED`. For
qualification tasks, `IMPLEMENTED` means the evidence packet has been assembled; it does
not mean new SDK code was written. Only a reviewed pass reaches `COMPLETED`. Partial
results remain open until the missing acceptance evidence is supplied; failed or blocked
results remain held and keep dependent tasks unavailable.

## Hardware evidence

For QAL-04, include the exact target identity and revision, host/toolchain versions,
artifact digest, test procedure, recovery method, and validation level (`host`,
`simulator`, `HIL`, or `hardware`). Follow the project's hardware safety rules. Flash,
erase, fuse, bootloader, secure-boot, or deployment commands require explicit
per-command approval for that target and recovery path. Do not put a standing approval in
the report template.

## Current queue

- Ready: `QAL-01-01` — audit implementation against the original 89-activity roadmap.
- Planned: 26 dependent checks across compatibility, agents, hardware/simulation,
  security/licenses, and release qualification.
- Recorded QAL passes: 0/27.
