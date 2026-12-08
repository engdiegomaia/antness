"""Pure deterministic planning for bounded declarative workflow DAGs."""

from __future__ import annotations

from dataclasses import dataclass

from antness.workflows.contracts import WorkflowDefinition, WorkflowResourceClaim, WorkflowStep

DEFAULT_MAX_PARALLEL = 4
MAX_PARALLEL = 64
MAX_SCHEDULED_STEPS = 256


class WorkflowScheduleError(ValueError):
    """A workflow graph cannot be converted into a valid execution plan."""


@dataclass(frozen=True, slots=True)
class WorkflowSchedule:
    """Immutable ordered batches of step IDs; it contains no execution state."""

    batches: tuple[tuple[str, ...], ...]
    max_parallel: int

    def __post_init__(self) -> None:
        if type(self.max_parallel) is not int or not 1 <= self.max_parallel <= MAX_PARALLEL:
            raise ValueError(f"max_parallel must be an integer between 1 and {MAX_PARALLEL}")
        if not isinstance(self.batches, tuple) or len(self.batches) > MAX_SCHEDULED_STEPS:
            raise ValueError("schedule batches must be a bounded tuple")
        if any(not isinstance(batch, tuple) for batch in self.batches):
            raise ValueError("schedule batches must be immutable tuples")
        batches = self.batches
        if any(not batch or len(batch) > self.max_parallel for batch in batches):
            raise ValueError("schedule batches must be non-empty and respect max_parallel")
        flattened = tuple(step_id for batch in batches for step_id in batch)
        if len(flattened) > MAX_SCHEDULED_STEPS:
            raise ValueError("schedule exceeds the supported step limit")
        if any(not isinstance(step_id, str) or not step_id for step_id in flattened):
            raise ValueError("schedule step IDs must be non-empty strings")
        if len(set(flattened)) != len(flattened):
            raise ValueError("a step may appear only once in a schedule")

    @property
    def ordered_steps(self) -> tuple[str, ...]:
        """Return step IDs in deterministic batch and declaration order."""
        return tuple(step_id for batch in self.batches for step_id in batch)


@dataclass(frozen=True, slots=True)
class WorkflowScheduler:
    """Create deterministic topological batches without invoking any step."""

    max_parallel: int = DEFAULT_MAX_PARALLEL

    def __post_init__(self) -> None:
        if type(self.max_parallel) is not int or not 1 <= self.max_parallel <= MAX_PARALLEL:
            raise ValueError(f"max_parallel must be an integer between 1 and {MAX_PARALLEL}")

    def plan(self, workflow: WorkflowDefinition) -> WorkflowSchedule:
        """Return a resource-aware schedule for a validated workflow definition."""
        if not isinstance(workflow, WorkflowDefinition):
            raise TypeError("workflow must be a validated WorkflowDefinition")
        steps = tuple(workflow.steps)
        if not steps or len(steps) > MAX_SCHEDULED_STEPS:
            raise WorkflowScheduleError("workflow has no steps or exceeds the supported step limit")

        by_id: dict[str, WorkflowStep] = {}
        declaration_order: list[str] = []
        for step in steps:
            if not isinstance(step, WorkflowStep):
                raise WorkflowScheduleError("workflow contains an invalid step")
            if step.step_id in by_id:
                raise WorkflowScheduleError(f"duplicate workflow step ID: {step.step_id!r}")
            by_id[step.step_id] = step
            declaration_order.append(step.step_id)

        dependencies: dict[str, frozenset[str]] = {}
        for step in steps:
            refs = tuple(step.depends_on)
            if len(refs) != len(set(refs)):
                raise WorkflowScheduleError(f"step {step.step_id!r} has duplicate dependencies")
            if step.step_id in refs:
                raise WorkflowScheduleError(f"step {step.step_id!r} cannot depend on itself")
            missing = set(refs) - by_id.keys()
            if missing:
                raise WorkflowScheduleError(
                    f"step {step.step_id!r} references unknown step {min(missing)!r}"
                )
            dependencies[step.step_id] = frozenset(refs)

        batches: list[tuple[str, ...]] = []
        completed: set[str] = set()
        remaining = set(declaration_order)
        while remaining:
            ready = [
                step_id
                for step_id in declaration_order
                if step_id in remaining and dependencies[step_id].issubset(completed)
            ]
            if not ready:
                raise WorkflowScheduleError("workflow dependency cycle detected")

            batch: list[str] = []
            for step_id in ready:
                if len(batch) >= self.max_parallel:
                    break
                candidate = by_id[step_id]
                if any(_steps_conflict(candidate, by_id[selected]) for selected in batch):
                    continue
                batch.append(step_id)

            if not batch:
                raise WorkflowScheduleError("no ready workflow step can be scheduled")
            batches.append(tuple(batch))
            completed.update(batch)
            remaining.difference_update(batch)

        return WorkflowSchedule(tuple(batches), self.max_parallel)


def _steps_conflict(first: WorkflowStep, second: WorkflowStep) -> bool:
    return any(
        _claims_conflict(first_claim, second_claim)
        for first_claim in first.resources
        for second_claim in second.resources
    )


def _claims_conflict(first: WorkflowResourceClaim, second: WorkflowResourceClaim) -> bool:
    if first.name != second.name:
        return False
    if (
        first.target_id is not None
        and second.target_id is not None
        and first.target_id != second.target_id
    ):
        return False
    return first.mode == "exclusive" or second.mode == "exclusive"
