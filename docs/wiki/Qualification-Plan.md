# Qualification Plan

Phase 09 qualifies product behavior beyond implementation and host contract tests. It
contains 27 checks across technical review, host compatibility, live agent integrations,
hardware/simulation/HIL, security, and release.

**Progress at plan creation: 0/27 passed.** `QAL-01-01` is ready. All later tasks remain
pending until prior checks are reported and reviewed.

| Stage | Checks | Priority | Focus |
|---|---:|---|---|
| QAL-01 | 4 | P0 | Independent source/roadmap, requirement, architecture, and security review |
| QAL-02 | 5 | P0 | Linux, Windows, WSL2, macOS, and Python compatibility |
| QAL-03 | 5 | P0 | Real Codex, Claude Code, MCP, ACP, and multi-agent execution in the SoftPLC project |
| QAL-04 | 5 | P1 | Verdin i.MX95 + Dahlia, ESP32 + ESP-IDF, QEMU, Renode, SoftPLC HIL |
| QAL-05 | 4 | P1 | Licenses, artifact scans, adversarial policy, and agent isolation |
| QAL-06 | 4 | P1 | Clean install, remote CI, protected/signing checks, authorized publication |

Use the [full checklist and acceptance gates](../qualification/QUALIFICATION_PLAN.md).
Submit each result with the [report template](../qualification/USER_TEST_REPORT_TEMPLATE.md).

## Results policy

`passed`, `partial`, `failed`, and `blocked` are different outcomes. Only a reviewed
`passed` result satisfies a qualification condition. Mocks are labeled and cannot satisfy
live integrations. Failed and blocked tasks remain open and do not unlock dependent work.

The user/operator performs the tests and reports them. Do not represent task status as
evidence that a test was run.
