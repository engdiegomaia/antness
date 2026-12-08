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
