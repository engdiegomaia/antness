# Phase 09 Qualification Plan

Phase 09 adds 27 operator-run checks to verify behavior beyond implementation status and
host tests. Progress begins at **0/27 passed**. Tests are run by the operator; maintainers
record only submitted evidence.

| Stage | Checks | Qualification area |
|---|---:|---|
| QAL-01 | 4 | Independent roadmap, implementation, acceptance, architecture/security review |
| QAL-02 | 5 | Linux, Windows, WSL2, macOS, Python compatibility |
| QAL-03 | 5 | Live Codex, Claude Code, MCP, ACP, and multi-agent workflows |
| QAL-04 | 5 | Verdin i.MX95 + Dahlia, ESP32 + ESP-IDF, QEMU, Renode, SoftPLC HIL |
| QAL-05 | 4 | License review, artifact scans, adversarial policy, agent isolation |
| QAL-06 | 4 | Clean install, remote CI, protected/signing checks, authorized release |

The [full task list and acceptance gates](https://github.com/engdiegomaia/antness/blob/main/docs/qualification/QUALIFICATION_PLAN.md)
include stable IDs `QAL-01-01` through `QAL-06-04` and machine-readable dependencies.

The first ready check is `QAL-01-01`, an audit against the original 89-activity roadmap.
The rest are dependency-sequenced. Native Windows/WSL installer work also tracks FND-06.

## Result states

Use `passed`, `partial`, `failed`, or `blocked`. Only a reviewed pass satisfies a gate.
Mocks do not count as live integrations; host tests do not count as simulator or hardware
evidence. Failed and blocked tasks remain open and prevent dependent qualification from
advancing.

Version targets remain proposals: 0.2.0 Qualified Alpha, 0.3.0 Hardware-Validated Alpha,
0.5.0 Public Beta, 0.9.0 Release Candidate, and 1.0.0 Stable Release. Do not bump package
metadata or publish automatically when a milestone is reported.

