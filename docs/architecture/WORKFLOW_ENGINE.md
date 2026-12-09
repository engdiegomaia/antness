# Workflow engine

Workflows are validated declarative DAGs of registered operations and agent tasks. The
engine validates operation names, dependencies, cycles, capabilities, resources, timeout,
approval, and acceptance criteria before execution. Concurrency is bounded and respects
device reservations and source isolation.

Checkpoints distinguish completed, unstarted, failed, interrupted, and uncertain-side-
effect steps. Recovery must reconcile target state before retrying uncertain hardware
operations. The current implementation is a sequential configured build/test workflow
in `antness.py`; the DAG engine is planned.

## Workflow definition contracts

`antness.workflows.WorkflowDefinition` provides the versioned declarative contract used
to define a future DAG. It validates bounded typed inputs and outputs, unique step IDs,
dependency references and cycles, logical resource claims, approval requirements, and
workflow output bindings. `WorkflowSchemaValidator` resolves each operation against a
trusted `CapabilityRegistry` and requires the exact registered capability name and
version.

The contract validates and copies JSON-compatible runtime inputs and outputs within
per-value and aggregate size limits. `WorkflowScheduler` creates deterministic topological
batches with a strict concurrency bound and keeps conflicting exclusive claims out of the
same batch. This is a plan only: it does not acquire devices, grant approvals, or execute
operations. The existing `config.WorkflowStep` format remains the compatibility contract
for current configured build/test workflows.

`EvidenceStore.save_workflow_checkpoint()` and `load_workflow_checkpoint()` persist and
load bounded versioned run snapshots atomically through the existing workflow tables.
Snapshots bind project/run/workflow identity and digest, sequence, step state, evidence
references, timestamps, and side-effect certainty. Exact sequence replays are idempotent;
stale or conflicting snapshots are rejected. An uncertain side effect remains explicit in
the stored state and is never retried or reconciled by persistence code.

`WorkflowRecoveryPlanner` binds a checkpoint to the exact workflow ID, canonical digest,
and step set. It preserves completed steps, identifies pending or never-started failed
steps that are eligible for later scheduling, and reports interrupted or uncertain writes
for reconciliation. If reconciliation is required, it marks all other unfinished steps
blocked. The planner never dispatches operations or inspects a target; recovery code must
reconcile target state before any uncertain physical write can be retried.

The MCU build/test plan templates are described in [MCU workflow plans](MCU_WORKFLOWS.md).
They use registered host operations and remain plans only; they do not execute commands,
grant approval, persist evidence, or access a target.

The corresponding Embedded Linux/BSP plans are documented in
[Embedded Linux BSP workflow plans](LINUX_WORKFLOWS.md). They keep Yocto inspection
read-only and restrict build/test planning to policy-controlled host operations.

`plan_troubleshooting()` records bounded hypotheses and caller-reported evidence references,
then selects from the registered local `doctor`, `project.inspect`, and `project.validate`
operations. Selection is deterministic and can defer excess evidence requests explicitly.
The result is still a plan: it neither gathers evidence nor changes a hypothesis based on
unverified facts. See [troubleshooting workflow plans](TROUBLESHOOTING_WORKFLOWS.md).

## Git worktree isolation

`antness.runtime.worktrees.GitWorktreeManager` creates a detached worktree from an
explicit full commit ID at a caller-selected destination outside the source repository.
Creation does not require a clean source checkout and leaves its tracked, staged, and
untracked changes in place. The destination parent must already exist.

Integration is limited to a committed descendant of the original base and a fast-forward
merge. The source worktree must still be clean and at the recorded base; modified, staged,
untracked, ignored, or advanced source state is refused. Source edits must be serialized
while integration runs. Git's fast-forward checkout also refuses conflicting tracked or
untracked paths. Worktree handles are bound to the manager instance that created them.
Removal refuses modified, staged, untracked, or ignored files and clean worktrees whose
commits are not integrated. Source and worktree edits must be serialized while removal
runs. Removal never uses force, reset, stash, or push. Git calls use bounded argument
vectors through `ProcessExecutor` and exclude inherited `GIT_*` environment overrides.
This controls repository changes; it is not an OS sandbox for configured Git filters or
other project-controlled checkout behavior.

## Workflow budgets

`WorkflowBudgetPolicy` declares bounded elapsed time, parallel invocations, total
invocations, and optional measurable usage limits. Each usage limit names an explicit
metric, unit, and maximum; the SDK does not infer provider prices or translate units.
`WorkflowBudgetGuard.begin_invocation()` reserves every configured usage metric before
issuing a permit and returns the remaining elapsed-time budget as the permit timeout.
Each issued permit consumes an invocation, including a retry. The guard does not dispatch,
cancel, or retry work: callers must pass the permit timeout to the operation and honor it.

Callers report cumulative measured units with `record_usage()` and release the active
invocation with `finish_invocation()`. Every configured metric must have an explicit final
measurement before finish, including zero; otherwise its reservation remains active.
Measured usage cannot be reduced. If actual usage
exceeds the declared budget, the measurement remains recorded and the guard refuses later
invocations. Finishing an over-budget operation still releases its concurrency slot.
Callers must finish permits on every completion path and serialize any external operation
that needs stronger cancellation or side-effect guarantees. These contracts are process-
local accounting; they are not persisted in workflow checkpoints and do not prove that a
provider or hardware operation occurred.
