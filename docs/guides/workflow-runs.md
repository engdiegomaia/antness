# Workflow runs: execute, cancel, resume

`antness workflow run engineering` runs a real, deterministic engineering workflow:

```text
project inspection -> configuration validation -> toolchain preflight
  -> configured build -> configured test -> artifact inspection -> evidence report
```

The build and test steps run the commands from `.antness/project.json`. The workflow
never carries its own commands. Each step writes its usual evidence in
`.antness/results/`. The run record is `.antness/runs/<run_id>/run.json`, which holds
the workflow definition, its SHA-256 digest, a sequence number that increases with every
state change, the state of each step and the evidence references.

```bash
antness --track mcu workflow run engineering
antness workflow plan engineering                # batches, nothing executed
antness workflow run my-flow --definition flow.json --parallel 2
antness workflow status                          # list runs
antness workflow status RUN_ID
```

## Custom definitions

A JSON definition follows the `WorkflowDefinition` contract: steps, `depends_on`,
inputs, resource claims and outputs. Each step must name a **registered** operation with
its exact capability:

| Operation | Capability |
|---|---|
| `project.inspect` | `antness.project.inspect` 1.0 |
| `project.validate` | `antness.project.validate` 1.0 |
| `doctor` | `antness.doctor` 1.0 |
| `build` / `test` | `antness.host.build` / `antness.host.test` 1.0 |
| `artifact.list` | `antness.artifact.list` 1.0 |
| `report` | `antness.report` 1.0 |

A definition that names an unknown operation or a different capability is refused
before anything runs. There is no generic command step. Steps in the same batch run
concurrently only when `--parallel` allows it and their resource claims are compatible:
`shared` with `shared` is compatible, while `exclusive` serializes.

## States

A run is `pending`, `running`, `completed`, `failed`, `cancelled`, `interrupted`,
`awaiting_approval` or `reconciliation_required`. A failed step marks its dependents
`skipped`.

- **Cancel.** `antness workflow cancel RUN_ID` only *requests* cancellation. The executor
  stops the child process. The run becomes `cancelled` only after that process has been
  reaped. Until `status` shows `cancelled`, do not assume anything stopped.
- **Approval.** A step that declares `"approval": {"mode": "always", "reason": ...}`
  stops the run in `awaiting_approval`. A person continues it with
  `antness workflow resume RUN_ID --approve STEP --reviewer NAME`, which records the
  approval in the run. Running the workflow does not approve anything.
- **Interrupted.** If the executor process disappears, for example after a crash or a
  closed terminal, the next `status` marks the run `interrupted`. A read-only step that
  was running goes back to `pending`. A step that can change state becomes
  `reconciliation_required`.
- **Reconcile.** Check what actually happened, then record it:
  `antness workflow reconcile RUN_ID STEP --outcome completed|not_applied --reviewer NAME`.
  `resume` refuses while any step needs reconciliation. Antness never repeats an
  operation whose effects are unknown.
- **Resume.** `antness workflow resume RUN_ID` verifies the stored definition digest and
  asks the recovery planner which steps may run. Completed steps keep their results and
  are not run again. A failed or cancelled host build or test, whose process was observed
  to finish, may be retried. The earlier attempt stays in `previous_attempts`.

All of this is host-side. A workflow that reports `validated_on: host` has not touched
hardware.
