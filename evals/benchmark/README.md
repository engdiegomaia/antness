# Antness Embedded Benchmark

Framework for comparing a coding agent without and with Antness (DEX-40). See
[docs/roadmap/BENCHMARK.md](../../docs/roadmap/BENCHMARK.md) for the rules, scenarios and
measurements.

This folder is separate from the structured-report evals in `evals/`: those score an
agent's self-reported routing decisions. This benchmark grades only what an agent
actually did to a workspace.

- `bench.py`: list, validate, prepare, grade, compare.
- `protocol.json`: controlled variables, arm setup, measurement definitions.
- `oracles.py`: helpers shared by the scenario oracles.
- `scenarios/<id>/`:
  - `workspace/`: what the agent starts from;
  - `reference/`: a solution used only by `validate`;
  - `oracle.py`: the grader.

No results are committed. There are none yet.
