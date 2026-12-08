from __future__ import annotations

from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from antness.workflows import (
    WorkflowBudgetExceeded,
    WorkflowBudgetGuard,
    WorkflowBudgetPermit,
    WorkflowBudgetPolicy,
    WorkflowBudgetSnapshot,
    WorkflowUsageLimit,
)


def policy(
    *,
    duration: int = 60,
    concurrency: int = 2,
    invocations: int = 10,
    usage_limits: tuple[WorkflowUsageLimit, ...] = (),
) -> WorkflowBudgetPolicy:
    return WorkflowBudgetPolicy(
        max_elapsed_seconds=duration,
        max_parallel_invocations=concurrency,
        max_invocations=invocations,
        usage_limits=usage_limits,
    )


def test_budget_contracts_are_bounded_strict_and_unique() -> None:
    tokens = WorkflowUsageLimit(metric="input_tokens", unit="tokens", max_units=100)
    with pytest.raises(ValidationError, match="usage metrics must be unique"):
        policy(usage_limits=(tokens, tokens))
    with pytest.raises(ValidationError):
        WorkflowUsageLimit(metric="Input Tokens", unit="tokens", max_units=100)
    with pytest.raises(ValidationError):
        policy(duration=0)
    with pytest.raises(ValidationError):
        policy(concurrency=65)
    with pytest.raises(ValidationError, match="lowercase identifiers"):
        WorkflowBudgetSnapshot(
            workflow_id="invalid_snapshot",
            elapsed_seconds=0,
            invocations=0,
            active_invocations=0,
            usage={"Input Tokens": 0},
            reserved_usage={"Input Tokens": 0},
        )


def test_guard_limits_parallel_invocations_and_counts_each_attempt() -> None:
    guard = WorkflowBudgetGuard("build", policy(concurrency=2, invocations=3))
    first = guard.begin_invocation("compile-a")
    second = guard.begin_invocation("compile-b")

    with pytest.raises(WorkflowBudgetExceeded, match="parallel invocation budget"):
        guard.begin_invocation("compile-c")

    guard.finish_invocation(first)
    third = guard.begin_invocation("compile-c")
    guard.finish_invocation(second)
    guard.finish_invocation(third)
    snapshot = guard.snapshot()

    assert snapshot.invocations == 3
    assert snapshot.active_invocations == 0
    with pytest.raises(WorkflowBudgetExceeded, match="invocation budget"):
        guard.begin_invocation("retry-compile-a")


def test_guard_returns_remaining_time_and_blocks_after_deadline() -> None:
    now = [100.0]
    guard = WorkflowBudgetGuard("deadline", policy(duration=10), clock=lambda: now[0])
    first = guard.begin_invocation("first")
    assert first.timeout_seconds == 10.0

    now[0] = 104.0
    second = guard.begin_invocation("second")
    assert second.timeout_seconds == 6.0

    now[0] = 110.0
    with pytest.raises(WorkflowBudgetExceeded, match="elapsed-time budget"):
        guard.begin_invocation("too-late")


def test_guard_reserves_and_records_measurable_usage_before_more_work() -> None:
    limit = WorkflowUsageLimit(metric="input_tokens", unit="tokens", max_units=10)
    guard = WorkflowBudgetGuard("usage", policy(usage_limits=(limit,)))
    first = guard.begin_invocation("prompt-a", reserved_usage={"input_tokens": 6})

    with pytest.raises(WorkflowBudgetExceeded, match="usage budget"):
        guard.begin_invocation("prompt-b", reserved_usage={"input_tokens": 5})

    guard.record_usage(first, {"input_tokens": 4})
    guard.finish_invocation(first)
    second = guard.begin_invocation("prompt-b", reserved_usage={"input_tokens": 6})
    guard.record_usage(second, {"input_tokens": 6})
    guard.finish_invocation(second)

    snapshot = guard.snapshot()
    assert snapshot.usage == {"input_tokens": 10}
    with pytest.raises(WorkflowBudgetExceeded, match="usage budget"):
        guard.begin_invocation("prompt-c", reserved_usage={"input_tokens": 1})


def test_guard_records_measured_overrun_and_blocks_later_invocations() -> None:
    limit = WorkflowUsageLimit(metric="output_tokens", unit="tokens", max_units=5)
    guard = WorkflowBudgetGuard("overrun", policy(usage_limits=(limit,)))
    permit = guard.begin_invocation("generate", reserved_usage={"output_tokens": 5})

    with pytest.raises(WorkflowBudgetExceeded, match="measured usage exceeded"):
        guard.record_usage(permit, {"output_tokens": 6})

    with pytest.raises(WorkflowBudgetExceeded, match="usage budget"):
        guard.begin_invocation("retry", reserved_usage={"output_tokens": 0})

    guard.finish_invocation(permit)
    assert guard.snapshot().usage == {"output_tokens": 6}


def test_guard_does_not_release_unmeasured_usage_reservations() -> None:
    limit = WorkflowUsageLimit(metric="input_tokens", unit="tokens", max_units=5)
    guard = WorkflowBudgetGuard("unmeasured", policy(usage_limits=(limit,)))
    permit = guard.begin_invocation("request", reserved_usage={"input_tokens": 5})

    with pytest.raises(WorkflowBudgetExceeded, match="final measurement must be reported"):
        guard.finish_invocation(permit)

    assert guard.snapshot().active_invocations == 1
    guard.record_usage(permit, {"input_tokens": 0})
    guard.finish_invocation(permit)
    assert guard.snapshot().usage == {"input_tokens": 0}


def test_guard_rejects_oversized_usage_mapping_before_iteration() -> None:
    class OversizedUsageMap(Mapping[str, int]):
        def __getitem__(self, key: str) -> int:
            raise AssertionError(f"mapping was iterated: {key}")

        def __iter__(self) -> Iterator[str]:
            raise AssertionError("mapping was iterated")

        def __len__(self) -> int:
            return 33

    guard = WorkflowBudgetGuard("oversized", policy())
    with pytest.raises(ValueError, match="metric count exceeds"):
        guard.begin_invocation("request", reserved_usage=OversizedUsageMap())


def test_guard_accounts_for_measurements_from_all_active_invocations() -> None:
    limit = WorkflowUsageLimit(metric="input_tokens", unit="tokens", max_units=10)
    guard = WorkflowBudgetGuard("concurrent_usage", policy(concurrency=3, usage_limits=(limit,)))
    first = guard.begin_invocation("first", reserved_usage={"input_tokens": 0})
    second = guard.begin_invocation("second", reserved_usage={"input_tokens": 0})
    guard.record_usage(first, {"input_tokens": 4})
    guard.record_usage(second, {"input_tokens": 5})

    with pytest.raises(WorkflowBudgetExceeded, match="usage budget"):
        guard.begin_invocation("third", reserved_usage={"input_tokens": 2})
    with pytest.raises(WorkflowBudgetExceeded, match="measured usage exceeded"):
        guard.record_usage(second, {"input_tokens": 7})

    assert guard.snapshot().usage == {"input_tokens": 11}
    with pytest.raises(WorkflowBudgetExceeded, match="usage budget"):
        guard.begin_invocation("retry", reserved_usage={"input_tokens": 0})


def test_guard_identity_and_policy_are_read_only() -> None:
    guard = WorkflowBudgetGuard("read_only", policy())
    identity_attribute = "workflow_id"
    with pytest.raises(AttributeError):
        setattr(guard, identity_attribute, "changed")
    policy_attribute = "policy"
    with pytest.raises(AttributeError):
        setattr(guard, policy_attribute, policy(duration=120))


def test_guard_rejects_unknown_metrics_and_invalid_permits() -> None:
    limit = WorkflowUsageLimit(metric="input_tokens", unit="tokens", max_units=10)
    guard = WorkflowBudgetGuard("strict", policy(usage_limits=(limit,)))

    with pytest.raises(ValueError, match="unknown usage metric"):
        guard.begin_invocation("task", reserved_usage={"usd": 1})
    with pytest.raises(ValueError, match="include every configured"):
        guard.begin_invocation("task")
    with pytest.raises(ValidationError):
        WorkflowUsageLimit(metric="input_tokens", unit="tokens", max_units=-1)
    with pytest.raises(ValueError, match="step_id"):
        guard.begin_invocation("not a step")


def test_guard_serializes_concurrent_budget_decisions() -> None:
    guard = WorkflowBudgetGuard("concurrent", policy(concurrency=3, invocations=10))

    def begin(index: int) -> WorkflowBudgetPermit | None:
        try:
            return guard.begin_invocation(f"step-{index}")
        except WorkflowBudgetExceeded:
            return None

    with ThreadPoolExecutor(max_workers=10) as executor:
        permits = tuple(permit for permit in executor.map(begin, range(10)) if permit is not None)

    assert len(permits) == 3
    assert guard.snapshot().active_invocations == 3
    for permit in permits:
        guard.finish_invocation(permit)


def test_guard_snapshot_is_immutable_and_clock_cannot_move_backwards() -> None:
    now = [10.0]
    guard = WorkflowBudgetGuard("immutable", policy(), clock=lambda: now[0])
    snapshot = guard.snapshot()
    with pytest.raises(TypeError, match="immutable"):
        snapshot.usage.update({"new_metric": 1})

    now[0] = 11.0
    guard.snapshot()
    now[0] = 10.5
    with pytest.raises(RuntimeError, match="moved backwards"):
        guard.snapshot()
