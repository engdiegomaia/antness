# DEX validation matrix

Validation coverage for the Daily Engineering Experience workstream. This matrix records
**where** a result was obtained, not only whether a test passed. A host result never
stands in for a simulator, HIL, live-agent, or hardware result.

## Validation layers

| Layer | Meaning | Can satisfy |
|---|---|---|
| `host` | Ran on a development host with `uv run pytest` | Unit and contract criteria |
| `host subprocess` | Launched the real installed CLI as a child process | Integration criteria that need a real process and real STDIO |
| `clean host` | Installed from published instructions into a fresh environment | DEX-11, DEX-50 |
| `simulator` | QEMU, Renode, or Zephyr native | DEX-38 |
| `hardware` | A real, authorized target | DEX-23, DEX-25, DEX-26, DEX-30, DEX-35, DEX-39, DEX-40 |
| `live agent` | A real Claude Code or Codex session | DEX-10 qualification |

## Required validation by batch

| Batch | Unit | Contract | Integration | Beyond host |
|---|---|---|---|---|
| 01 — Usability and agent integration | required | required | required (real CLI and real MCP STDIO process) | DEX-11 clean host; DEX-10 live agent |
| 02 — Operational knowledge engine | required | required | required (index and search against a temporary project) | none |
| 03 — Embedded Linux engineering | required | required | required (adapter behavior) | DEX-23/25/26/30 hardware |
| 04 — Engineering automation | required | required | required (workflow execution) | DEX-38 simulator; DEX-39/40 hardware |
| 05 — Documentation and distribution | — | required (generated references must not drift) | — | DEX-50 clean host |

## Commands

| Category | Command |
|---|---|
| Unit, integration, contract | `uv run pytest -q` |
| Documentation contract | `uv run pytest -q tests/test_documentation_contract.py` |
| Lint | `uv run ruff check src tests` |
| Types | `uv run mypy src/antness` |

## Recorded results

Only results actually obtained are listed. See [DEX_STATUS.md](DEX_STATUS.md) for the
per-task view.

| Date | Layer | Command | Result |
|---|---|---|---|
| 2026-12-11 | host | `uv run pytest -q` | baseline before DEX work: 1045 passed, 60 subtests |
| 2026-12-11 | host | `uv run ruff check src tests` | clean |
| 2026-12-11 | host | `uv run mypy src/antness` | clean, 94 source files |
| 2026-12-11 | host | `uv run pytest -q` | after Wave 1: 1076 passed, 60 subtests |
| 2026-12-11 | host | `uv run ruff check src tests` | clean |
| 2026-12-11 | host | `uv run mypy src/antness` | clean, 97 source files |
| 2026-12-11 | host subprocess | `uv run pytest -q tests/test_mcp_stdio_integration.py` | 2 passed; real `antness mcp serve --transport stdio` process, MCP initialize and list_tools |

No simulator, HIL, live-agent, clean-host, or physical-hardware validation has been
performed for any DEX task.
