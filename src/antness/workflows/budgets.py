"""Thread-safe, provider-neutral workflow budget contracts and guard."""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Self
from uuid import uuid4

from pydantic import Field, model_validator

from antness.core.models import ContractModel

_IDENTIFIER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_METRIC_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
_MAX_USAGE_UNITS = 2**63 - 1
_MAX_SNAPSHOT_UNITS = _MAX_USAGE_UNITS * 65_536


class WorkflowBudgetExceeded(RuntimeError):
    """Raised when a workflow cannot safely issue or account for an invocation."""


class WorkflowUsageLimit(ContractModel):
    """A measurable, provider-neutral usage limit expressed in explicit units."""

    metric: str = Field(pattern=_METRIC_PATTERN)
    unit: str = Field(pattern=_METRIC_PATTERN)
    max_units: int = Field(ge=0, le=_MAX_USAGE_UNITS)


class WorkflowBudgetPolicy(ContractModel):
    """Strict resource ceilings for one workflow run."""

    max_elapsed_seconds: int = Field(ge=1, le=86_400)
    max_parallel_invocations: int = Field(ge=1, le=64)
    max_invocations: int = Field(ge=1, le=65_536)
    usage_limits: tuple[WorkflowUsageLimit, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def unique_usage_metrics(self) -> Self:
        metrics = [limit.metric for limit in self.usage_limits]
        if len(metrics) != len(set(metrics)):
            raise ValueError("usage metrics must be unique")
        return self


class WorkflowBudgetPermit(ContractModel):
    """Immutable, bounded authorization metadata for one already-counted attempt."""

    permit_id: str = Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
    )
    workflow_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    step_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    invocation_number: int = Field(ge=1, le=65_536)
    timeout_seconds: float = Field(gt=0, le=86_400)


class WorkflowBudgetSnapshot(ContractModel):
    """Immutable usage and activity snapshot for a workflow guard."""

    workflow_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    elapsed_seconds: float = Field(ge=0, le=2**31 - 1)
    invocations: int = Field(ge=0, le=65_536)
    active_invocations: int = Field(ge=0, le=64)
    usage: dict[str, int]
    reserved_usage: dict[str, int]

    @model_validator(mode="after")
    def bounded_usage_maps(self) -> Self:
        if len(self.usage) > 32 or len(self.reserved_usage) > 32:
            raise ValueError("snapshot usage metric count exceeds the configured bound")
        if set(self.usage) != set(self.reserved_usage):
            raise ValueError("usage and reserved_usage must declare the same metrics")
        for metrics in (self.usage, self.reserved_usage):
            for metric, units in metrics.items():
                if re.fullmatch(_METRIC_PATTERN[1:-1], metric) is None:
                    raise ValueError("snapshot metric names must be lowercase identifiers")
                if type(units) is not int or not 0 <= units <= _MAX_SNAPSHOT_UNITS:
                    raise ValueError("snapshot usage units exceed the configured bound")
        return self


class _ActiveInvocation:
    def __init__(self, permit: WorkflowBudgetPermit, reserved: dict[str, int]) -> None:
        self.permit = permit
        self.reserved = reserved
        self.measured = {metric: 0 for metric in reserved}
        self.reported_metrics: set[str] = set()


class WorkflowBudgetGuard:
    """Issue bounded permits and account usage; never dispatch or retry operations.

    Usage reported to :meth:`record_usage` is a cumulative measurement for the
    invocation, so subsequent reports may increase but never reduce a metric.
    Every successful permit issuance consumes one invocation, including retries.
    """

    def __init__(
        self,
        workflow_id: str,
        policy: WorkflowBudgetPolicy,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if re.fullmatch(_IDENTIFIER_PATTERN[1:-1], workflow_id) is None:
            raise ValueError("workflow_id must be a bounded identifier")
        if not isinstance(policy, WorkflowBudgetPolicy):
            raise TypeError("policy must be a validated WorkflowBudgetPolicy")
        self._workflow_id = workflow_id
        self._policy = policy
        self._clock = clock
        self._lock = threading.RLock()
        self._started_at = self._read_initial_clock()
        self._last_clock = self._started_at
        self._invocations = 0
        self._active: dict[str, _ActiveInvocation] = {}
        self._usage = {limit.metric: 0 for limit in policy.usage_limits}
        self._usage_overrun = False

    @property
    def workflow_id(self) -> str:
        """Workflow identity bound to this guard."""
        return self._workflow_id

    @property
    def policy(self) -> WorkflowBudgetPolicy:
        """Immutable policy bound to this guard."""
        return self._policy

    def begin_invocation(
        self,
        step_id: str,
        *,
        reserved_usage: Mapping[str, int] | None = None,
    ) -> WorkflowBudgetPermit:
        """Reserve usage and return a timeout-limited permit without running work."""
        if re.fullmatch(_IDENTIFIER_PATTERN[1:-1], step_id) is None:
            raise ValueError("step_id must be a bounded identifier")
        reservations = self._validate_usage(reserved_usage or {})
        if set(reservations) - set(self._usage):
            raise ValueError("unknown usage metric")
        if set(reservations) != set(self._usage):
            raise ValueError("reserved_usage must include every configured usage metric")

        with self._lock:
            now = self._read_clock()
            remaining = self.policy.max_elapsed_seconds - (now - self._started_at)
            if remaining <= 0:
                raise WorkflowBudgetExceeded("elapsed-time budget is exhausted")
            if self._usage_overrun:
                raise WorkflowBudgetExceeded("usage budget was exceeded by measured usage")
            if self._invocations >= self.policy.max_invocations:
                raise WorkflowBudgetExceeded("invocation budget is exhausted")
            if len(self._active) >= self.policy.max_parallel_invocations:
                raise WorkflowBudgetExceeded("parallel invocation budget is exhausted")

            active_commitments = self._active_usage_commitments()
            for metric, requested in reservations.items():
                limit = self._usage_limit(metric)
                if self._usage[metric] >= limit:
                    raise WorkflowBudgetExceeded(f"usage budget for {metric} is exhausted")
                if self._usage[metric] + active_commitments[metric] + requested > limit:
                    raise WorkflowBudgetExceeded(f"usage budget for {metric} would be exceeded")

            invocation_number = self._invocations + 1
            permit = WorkflowBudgetPermit(
                permit_id=str(uuid4()),
                workflow_id=self.workflow_id,
                step_id=step_id,
                invocation_number=invocation_number,
                timeout_seconds=remaining,
            )
            self._invocations = invocation_number
            self._active[permit.permit_id] = _ActiveInvocation(permit, reservations)
            return permit

    def record_usage(self, permit: WorkflowBudgetPermit, usage: Mapping[str, int]) -> None:
        """Record cumulative measured units; an overrun is retained and fails closed."""
        measurements = self._validate_usage(usage)
        if set(measurements) - set(self._usage):
            raise ValueError("unknown usage metric")

        with self._lock:
            active = self._get_active(permit)
            for metric, measured in measurements.items():
                if measured < active.measured[metric]:
                    raise ValueError("measured usage cannot decrease")
            active.measured.update(measurements)
            active.reported_metrics.update(measurements)
            commitments = self._active_usage_commitments()
            overrun = False
            for metric, commitment in commitments.items():
                if self._usage[metric] + commitment > self._usage_limit(metric):
                    overrun = True
            if overrun:
                self._usage_overrun = True
                raise WorkflowBudgetExceeded("measured usage exceeded its configured usage budget")

    def finish_invocation(self, permit: WorkflowBudgetPermit) -> None:
        """Release concurrency and commit the invocation's final measured usage."""
        with self._lock:
            active = self._get_active(permit)
            if active.reported_metrics != set(self._usage):
                raise WorkflowBudgetExceeded(
                    "a final measurement must be reported for every configured usage metric"
                )
            for metric, measured in active.measured.items():
                self._usage[metric] += measured
            del self._active[permit.permit_id]

    def snapshot(self) -> WorkflowBudgetSnapshot:
        """Return an immutable snapshot of committed and currently measured usage."""
        with self._lock:
            now = self._read_clock()
            usage = dict(self._usage)
            for active in self._active.values():
                for metric, measured in active.measured.items():
                    usage[metric] += measured
            return WorkflowBudgetSnapshot(
                workflow_id=self.workflow_id,
                elapsed_seconds=now - self._started_at,
                invocations=self._invocations,
                active_invocations=len(self._active),
                usage=usage,
                reserved_usage=self._reserved_totals(),
            )

    def _read_initial_clock(self) -> float:
        value = self._clock()
        if not math.isfinite(value):
            raise RuntimeError("workflow budget clock returned a non-finite value")
        return value

    def _read_clock(self) -> float:
        value = self._clock()
        if not math.isfinite(value):
            raise RuntimeError("workflow budget clock returned a non-finite value")
        if value < self._last_clock:
            raise RuntimeError("workflow budget clock moved backwards")
        self._last_clock = value
        return value

    def _validate_usage(self, usage: Mapping[str, int]) -> dict[str, int]:
        if not isinstance(usage, Mapping):
            raise TypeError("usage must be a mapping of metric names to integer units")
        if len(usage) > 32:
            raise ValueError("usage metric count exceeds the configured bound")
        result: dict[str, int] = {}
        for metric, units in usage.items():
            if not isinstance(metric, str) or re.fullmatch(_METRIC_PATTERN[1:-1], metric) is None:
                raise ValueError("usage metric names must be lowercase identifiers")
            if type(units) is not int or not 0 <= units <= _MAX_USAGE_UNITS:
                raise ValueError("usage units must be bounded non-negative integers")
            result[metric] = units
        if len(result) > 32:
            raise ValueError("usage metric count exceeds the configured bound")
        return result

    def _get_active(self, permit: WorkflowBudgetPermit) -> _ActiveInvocation:
        if not isinstance(permit, WorkflowBudgetPermit) or permit.workflow_id != self.workflow_id:
            raise ValueError("permit does not belong to this workflow guard")
        active = self._active.get(permit.permit_id)
        if active is None or active.permit != permit:
            raise ValueError("permit is unknown or already finished")
        return active

    def _reserved_totals(self) -> dict[str, int]:
        totals = {metric: 0 for metric in self._usage}
        for active in self._active.values():
            for metric, reserved in active.reserved.items():
                totals[metric] += reserved
        return totals

    def _active_usage_commitments(self) -> dict[str, int]:
        totals = {metric: 0 for metric in self._usage}
        for active in self._active.values():
            for metric, reserved in active.reserved.items():
                totals[metric] += max(reserved, active.measured[metric])
        return totals

    def _usage_limit(self, metric: str) -> int:
        for limit in self.policy.usage_limits:
            if limit.metric == metric:
                return limit.max_units
        raise RuntimeError("usage metric is missing from the policy")
