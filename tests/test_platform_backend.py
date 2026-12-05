"""Host-only contract tests for the platform backend interface."""
from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from antness.core.models import (
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    ValidationEnvironment,
)
from antness.platforms import (
    BackendContractError,
    BackendDescriptor,
    BackendSelectionError,
    PlatformBackend,
    PlatformOperation,
    PlatformTrack,
    UnknownPlatformOperationError,
    UnsupportedPlatformOperationError,
    dispatch_backend,
    require_supported_operation,
)


class ExampleBackend:
    descriptor = BackendDescriptor(
        name="example.cmake",
        version="1.0",
        track=PlatformTrack.LINUX,
        operations=frozenset({PlatformOperation.BUILD, PlatformOperation.TEST}),
    )

    def __init__(self) -> None:
        self.calls = 0
        self.wrong_identity = False

    def execute(self, request: OperationRequest) -> OperationResult:
        self.calls += 1
        return OperationResult(
            operation_id="wrong-operation" if self.wrong_identity else request.operation_id,
            operation=request.operation,
            status=OperationStatus.UNAVAILABLE,
            risk=RiskLevel.R1,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=0,
        )


def make_request(operation: str = "build") -> OperationRequest:
    return OperationRequest(
        operation_id="op-backend-contract",
        operation=operation,
        requesting_principal="test:contract",
        correlation_id="corr-backend-contract",
        created_at=datetime(2026, 12, 4, tzinfo=UTC),
    )


def test_backend_protocol_and_declared_capabilities_are_explicit() -> None:
    backend = ExampleBackend()

    assert isinstance(backend, PlatformBackend)
    assert require_supported_operation(backend, "build") is PlatformOperation.BUILD
    assert require_supported_operation(backend, PlatformOperation.TEST) is PlatformOperation.TEST
    assert backend.descriptor.track is PlatformTrack.LINUX
    assert backend.calls == 0


def test_unsupported_and_unknown_operations_fail_before_backend_execution() -> None:
    backend = ExampleBackend()

    with pytest.raises(UnsupportedPlatformOperationError, match="does not support"):
        dispatch_backend(backend, make_request("deploy"))
    with pytest.raises(UnknownPlatformOperationError, match="unknown platform operation"):
        dispatch_backend(backend, make_request("flash"))

    assert backend.calls == 0


def test_dispatch_binds_capability_check_to_the_executed_request() -> None:
    backend = ExampleBackend()

    result = dispatch_backend(backend, make_request())

    assert result.operation_id == "op-backend-contract"
    assert result.operation == "build"
    assert backend.calls == 1


def test_dispatch_rejects_a_backend_other_than_the_request_selection() -> None:
    backend = ExampleBackend()

    with pytest.raises(BackendSelectionError, match="request selects backend"):
        dispatch_backend(backend, make_request().model_copy(update={"backend": "other.backend"}))

    assert backend.calls == 0


def test_backend_result_identity_must_match_the_dispatched_request() -> None:
    backend = ExampleBackend()
    backend.wrong_identity = True

    with pytest.raises(BackendContractError, match="identity differs"):
        dispatch_backend(backend, make_request())

    assert backend.calls == 1


def test_backend_descriptor_is_immutable_and_validates_its_contract() -> None:
    descriptor = ExampleBackend.descriptor

    with pytest.raises(FrozenInstanceError):
        descriptor.name = "other"  # type: ignore[misc]
    with pytest.raises(TypeError, match="PlatformOperation"):
        BackendDescriptor(
            name="example.invalid",
            version="1.0",
            track=PlatformTrack.MCU,
            operations={"flash"},  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="stable identifier"):
        BackendDescriptor(
            name="Bad Name",
            version="1.0",
            track=PlatformTrack.MCU,
            operations=frozenset(),
        )


def test_platform_operation_contract_lists_required_backend_categories() -> None:
    assert {
        "project.detect",
        "project.inspect",
        "project.validate",
        "build",
        "clean",
        "test",
        "artifact.list",
        "deploy",
        "diagnostics",
    }.issubset({operation.value for operation in PlatformOperation})
