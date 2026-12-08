"""Host tests for deterministic workflow DAG scheduling."""

from __future__ import annotations

import pytest

from antness.workflows.contracts import WorkflowDefinition
from antness.workflows.scheduler import (
    WorkflowSchedule,
    WorkflowScheduleError,
    WorkflowScheduler,
)


def step(
    step_id: str,
    *,
    depends_on: list[str] | None = None,
    resources: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "step_id": step_id,
        "operation": "build",
        "capability": {"name": "antness.build", "version": "1.0"},
        "depends_on": depends_on or [],
        "resources": resources or [],
    }


def workflow(steps: list[dict[str, object]]) -> WorkflowDefinition:
    return WorkflowDefinition.model_validate({"workflow_id": "schedule-test", "steps": steps})


def test_scheduler_batches_independent_steps_deterministically() -> None:
    definition = workflow(
        [step("compile-a"), step("link-a", depends_on=["compile-a"]), step("compile-b")]
    )

    schedule = WorkflowScheduler(max_parallel=2).plan(definition)

    assert schedule.batches == (("compile-a", "compile-b"), ("link-a",))
    assert schedule.ordered_steps == ("compile-a", "compile-b", "link-a")
    assert WorkflowScheduler(max_parallel=2).plan(definition) == schedule


def test_scheduler_never_exceeds_configured_parallel_limit() -> None:
    definition = workflow([step("a"), step("b"), step("c"), step("d"), step("e")])

    schedule = WorkflowScheduler(max_parallel=2).plan(definition)

    assert schedule.batches == (("a", "b"), ("c", "d"), ("e",))
    assert all(0 < len(batch) <= 2 for batch in schedule.batches)


def test_scheduler_serializes_conflicting_exclusive_resources() -> None:
    definition = workflow(
        [
            step(
                "probe-a",
                resources=[{"name": "debug-probe", "mode": "exclusive", "target_id": "board-a"}],
            ),
            step(
                "probe-b",
                resources=[{"name": "debug-probe", "mode": "exclusive", "target_id": "board-a"}],
            ),
            step(
                "probe-c",
                resources=[{"name": "debug-probe", "mode": "exclusive", "target_id": "board-b"}],
            ),
        ]
    )

    schedule = WorkflowScheduler(max_parallel=2).plan(definition)

    assert schedule.batches == (("probe-a", "probe-c"), ("probe-b",))


def test_scheduler_serializes_shared_and_exclusive_claims_for_same_resource() -> None:
    definition = workflow(
        [
            step("reader", resources=[{"name": "source-tree", "mode": "shared"}]),
            step("writer", resources=[{"name": "source-tree", "mode": "exclusive"}]),
        ]
    )

    assert WorkflowScheduler(max_parallel=2).plan(definition).batches == (("reader",), ("writer",))


@pytest.mark.parametrize("max_parallel", [0, -1, 65, True, 1.5])
def test_scheduler_rejects_invalid_parallel_limits(max_parallel: object) -> None:
    with pytest.raises(ValueError, match="max_parallel"):
        WorkflowScheduler(max_parallel=max_parallel)  # type: ignore[arg-type]


def test_scheduler_configuration_is_immutable() -> None:
    scheduler = WorkflowScheduler(max_parallel=2)

    with pytest.raises(AttributeError):
        scheduler.max_parallel = 1  # type: ignore[misc]


def test_scheduler_defensively_rejects_a_cycle_in_a_forged_contract() -> None:
    definition = workflow([step("a"), step("b", depends_on=["a"])])
    object.__setattr__(definition.steps[0], "depends_on", ("b",))

    with pytest.raises(WorkflowScheduleError, match="dependency cycle"):
        WorkflowScheduler().plan(definition)


def test_scheduler_defensively_rejects_a_missing_dependency() -> None:
    definition = workflow([step("a")])
    object.__setattr__(definition.steps[0], "depends_on", ("missing",))

    with pytest.raises(WorkflowScheduleError, match="unknown step"):
        WorkflowScheduler().plan(definition)


def test_schedule_is_immutable() -> None:
    schedule = WorkflowScheduler().plan(workflow([step("a")]))

    with pytest.raises((AttributeError, TypeError)):
        schedule.batches[0][0] = "changed"  # type: ignore[index]

    with pytest.raises(ValueError, match="immutable tuples"):
        WorkflowSchedule(batches=(["a"],), max_parallel=1)  # type: ignore[arg-type]
