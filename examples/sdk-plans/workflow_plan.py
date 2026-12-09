"""Build a deterministic workflow schedule without executing its operations."""

from antness.workflows import (
    WorkflowCapabilityReference,
    WorkflowDefinition,
    WorkflowScheduler,
    WorkflowStep,
)


def main() -> None:
    workflow = WorkflowDefinition(
        workflow_id="example.project-checks",
        steps=(
            WorkflowStep(
                step_id="inspect",
                operation="project.inspect",
                capability=WorkflowCapabilityReference(
                    name="antness.project.inspect", version="1.0"
                ),
            ),
            WorkflowStep(
                step_id="validate",
                operation="project.validate",
                capability=WorkflowCapabilityReference(
                    name="antness.project.validate", version="1.0"
                ),
                depends_on=("inspect",),
            ),
        ),
    )
    schedule = WorkflowScheduler(max_parallel=2).plan(workflow)
    print("planned batches: " + " -> ".join(", ".join(batch) for batch in schedule.batches))
    print("No workflow operation was executed.")


if __name__ == "__main__":
    main()
