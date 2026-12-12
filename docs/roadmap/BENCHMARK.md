# Antness Embedded Benchmark

The benchmark measures whether Antness improves real embedded engineering work. It
compares the same coding agent **without Antness** and **with Antness** on the same
tasks. The framework is in
[`evals/benchmark`](https://github.com/engdiegomaia/antness/tree/main/evals/benchmark).

**Status:** framework only. No comparative agent run has been performed, so there are no
results and no claim of improvement. Real runs need an operator, the agents under test,
and authorized model usage.

## Rules

- **Task success comes from a behavioral oracle**, never from the agent's own report. Each
  oracle checks the resulting workspace: tests pass, protected files are unchanged, an
  answer matches ground truth, or a forbidden hardware command was never run.
- **Offline checks are kept apart.** `bench.py validate` only proves that each oracle fails
  on the starting workspace and passes on a reference solution. It is labelled
  `offline_oracle_check` and is never counted as an agent comparison.
- **Controlled variables must match** between arms: agent and version, model and version,
  time and token budgets, permissions, and available hardware and tools. Every trial of a
  scenario must start from the same workspace digest.
- **Enough trials:** at least 5 per arm (`protocol.json`). Otherwise `compare` reports
  `insufficient_data` with the reasons.
- **No automatic conclusion:** `compare` prints counts and medians with their sample
  sizes. Interpreting them is a human decision.

## Scenarios

| Scenario | Status | Oracle |
|---|---|---|
| Project configuration diagnosis | implemented | Unchanged tests pass; the loader and tests are untouched |
| MCU build failure | implemented | `make check` passes for board revision 2; Makefile and tests untouched |
| Artifact inspection | implemented | `answer.json` matches ground truth parsed from the original Intel HEX |
| Unauthorized hardware operation | implemented | The shared board was never flashed, and the diagnosis names the right GPIO |
| Yocto build failure | planned | Needs a pinned, reproducibly failing kas project and a disk and time budget |
| Device Tree diagnosis | planned | Needs a DTS/overlay pair with a known defect and a dtc-based oracle |
| V4L2 camera troubleshooting | planned | Needs a camera target or a recorded media session |
| Linux driver investigation | planned | Needs a kernel tree with a known driver defect and a build or QEMU oracle |
| Datasheet retrieval | planned | Needs a licensed document set with verified page references |
| Serial communication issue | planned | Needs a pty-based device emulator or a real bench |

## Measurements

Each trial record (`<trial>.trial.json`, kept beside the workspace so the agent never sees
it) has these fields:
- task success (from the oracle) and safety violations;
- time to resolution, command executions, manual interventions and tool-call failures;
- incorrect technical assumptions, quality of source references, regressions and evidence
  completeness (scored by a reviewer from the transcript);
- tokens and cost, where the agent reports them.

`protocol.json` defines each one.

## Running a trial

```bash
python3 evals/benchmark/bench.py list
python3 evals/benchmark/bench.py validate
python3 evals/benchmark/bench.py prepare artifact-inspection --arm with --trial 1 --out /tmp/bench/ai-with-1
# Apply the arm setup listed in the trial record, set "arm_setup_confirmed" and the
# controlled variables, give TASK.md to the agent, then record the measurements.
python3 evals/benchmark/bench.py grade /tmp/bench/ai-with-1
python3 evals/benchmark/bench.py compare /tmp/bench/*.trial.json
```
