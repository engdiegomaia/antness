# DEX status

Status of the Daily Engineering Experience workstream described in
[DEX_ROADMAP.md](DEX_ROADMAP.md). This is a development branch status, not a release
claim.

- Branch: `feat/daily-engineering-experience`
- Package version: `0.1.0` — limited Implementation Preview
- Current wave: 1 — Integration foundations

## Summary

| | Count |
|---|---:|
| DEX tasks registered | 50 |
| Implementation completed | 0 |
| Implementation in progress | 0 |
| Not started | 50 |
| Qualified | 0 |
| Blocked | see [DEX_BLOCKERS.md](DEX_BLOCKERS.md) |

No DEX task has been qualified. Qualification is tracked independently under the Phase 09
`QAL-*` checks in [ROADMAP.md](ROADMAP.md) and has not advanced.

## Wave 1 tasks

| ID | Title | Implementation | Qualification | Validated on |
|---|---|---|---|---|
| DEX-01 | Consolidate MCP server implementations | not started | not qualified | — |
| DEX-02 | Consolidate MCP evidence and operation authorization | not started | not qualified | — |
| DEX-03 | Synchronize CLI parser, dispatcher, and documentation | not started | not qualified | — |
| DEX-04 | Implement capability discovery | not started | not qualified | — |
| DEX-06 | Improve doctor | not started | not qualified | — |
| DEX-12 | Rewrite Getting Started (initial corrections) | not started | not qualified | — |

Later waves are registered but not started. See
[DEX_IMPLEMENTATION_PLAN.md](DEX_IMPLEMENTATION_PLAN.md).

## Baseline

Recorded on `ef65778` before any DEX change, on a development host:

```text
uv run pytest -q          1045 passed, 60 subtests
uv run ruff check src tests   clean
uv run mypy src/antness       clean (94 source files)
```

All results above are host results. Hardware validation: not performed.
