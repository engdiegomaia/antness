"""Host-only tests for reservation-guarded backend dispatch."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest

from antness.application.reservations import dispatch_reserved_backend
from antness.core.models import (
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
)
from antness.evidence.store import DeviceLeaseConflictError, EvidenceStore
from antness.platforms.base import BackendDescriptor, PlatformOperation, PlatformTrack

NOW = datetime(2026, 12, 10, tzinfo=UTC)
TARGET = TargetIdentity(target_id="reserved-board", kind="board")


class FakeBackend:
    descriptor = BackendDescriptor(
        name="fake-linux", version="1", track=PlatformTrack.LINUX,
        operations=frozenset({PlatformOperation.BUILD}),
    )

    def __init__(self, *, result_details: dict[str, object] | None = None, entered: Event | None = None, proceed: Event | None = None) -> None:
        self.calls = 0
        self.result_details = result_details or {}
        self.entered = entered
        self.proceed = proceed

    def execute(self, request: OperationRequest) -> OperationResult:
        self.calls += 1
        if self.entered is not None:
            self.entered.set()
        if self.proceed is not None and not self.proceed.wait(3):
            raise TimeoutError("test backend was not released")
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=OperationStatus.SUCCESS,
            risk=RiskLevel.R0,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=1,
            details=self.result_details,
        )


class RaisingBackend(FakeBackend):
    def execute(self, request: OperationRequest) -> OperationResult:
        self.calls += 1
        raise RuntimeError("backend completion is unknown")


def prepared_store(path: Path) -> EvidenceStore:
    store = EvidenceStore(path)
    store.put_project("project-reserved", {})
    store.put_target(TARGET, project_id="project-reserved")
    return store


def request(operation_id: str, target: TargetIdentity | None = TARGET) -> OperationRequest:
    return OperationRequest(
        operation_id=operation_id,
        operation=PlatformOperation.BUILD.value,
        target=target,
        backend="fake-linux",
        requesting_principal="agent:one",
        correlation_id=f"corr-{operation_id}",
        created_at=NOW,
        timeout_seconds=60,
    )


def test_conflicting_dispatch_is_rejected_before_second_backend_call_and_success_releases(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "dispatch.sqlite3")
    entered, proceed = Event(), Event()
    backend = FakeBackend(entered=entered, proceed=proceed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(dispatch_reserved_backend, store, "project-reserved", backend, request("op-first"))
        assert entered.wait(3)
        with pytest.raises(DeviceLeaseConflictError):
            dispatch_reserved_backend(store, "project-reserved", backend, request("op-second"))
        assert backend.calls == 1
        proceed.set()
        pending.result(timeout=3)
    assert store.get_active_device_lease(TARGET.target_id) is None


def test_uncertain_result_keeps_lease_until_expiry(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "uncertain.sqlite3")
    backend = FakeBackend(result_details={"side_effect_state": "uncertain"})

    dispatch_reserved_backend(store, "project-reserved", backend, request("op-uncertain"))

    lease = store.get_active_device_lease(TARGET.target_id)
    assert lease is not None
    assert lease.operation_id == "op-uncertain"


def test_backend_exception_keeps_lease_until_expiry(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "exception.sqlite3")
    backend = RaisingBackend()

    with pytest.raises(RuntimeError, match="completion is unknown"):
        dispatch_reserved_backend(store, "project-reserved", backend, request("op-exception"))

    lease = store.get_active_device_lease(TARGET.target_id)
    assert lease is not None
    assert lease.operation_id == "op-exception"


def test_targetless_dispatch_skips_lease(tmp_path: Path) -> None:
    store = prepared_store(tmp_path / "targetless.sqlite3")
    backend = FakeBackend()

    dispatch_reserved_backend(store, "project-reserved", backend, request("op-host", target=None))

    assert backend.calls == 1
