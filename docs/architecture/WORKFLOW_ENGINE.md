# Workflow engine

Workflows are validated declarative DAGs of registered operations and agent tasks. The
engine validates operation names, dependencies, cycles, capabilities, resources, timeout,
approval, and acceptance criteria before execution. Concurrency is bounded and respects
device reservations and source isolation.

Checkpoints distinguish completed, unstarted, failed, interrupted, and uncertain-side-
effect steps. Recovery must reconcile target state before retrying uncertain hardware
operations. The current implementation is a sequential configured build/test workflow
in `antness.py`; the DAG engine is planned.
