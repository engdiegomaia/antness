"""Stable contracts shared by platform adapters and application services."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

from antness.core.models import OperationRequest, OperationResult

_BACKEND_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


class PlatformTrack(StrEnum):
    """Top-level embedded platform families supported by Antness."""

    MCU = "mcu"
    LINUX = "linux"


class PlatformOperation(StrEnum):
    """Standard operations a backend may advertise independently."""

    DETECT = "project.detect"
    INSPECT = "project.inspect"
    VALIDATE = "project.validate"
    BUILD = "build"
    CLEAN = "clean"
    TEST = "test"
    ARTIFACTS = "artifact.list"
    DEPLOY = "deploy"
    DIAGNOSTICS = "diagnostics"


@dataclass(frozen=True, slots=True)
class BackendDescriptor:
    """Immutable identity and supported-operation declaration for an adapter."""

    name: str
    version: str
    track: PlatformTrack
    operations: frozenset[PlatformOperation]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not _BACKEND_NAME.fullmatch(self.name):
            raise ValueError("backend name must be a lowercase stable identifier")
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("backend version must be non-empty")
        if not isinstance(self.track, PlatformTrack):
            raise TypeError("backend track must be a PlatformTrack")
        try:
            operations = frozenset(self.operations)
        except TypeError as error:
            raise TypeError("backend operations must be an iterable of PlatformOperation values") from error
        if any(not isinstance(operation, PlatformOperation) for operation in operations):
            raise TypeError("backend operations must contain only PlatformOperation values")
        object.__setattr__(self, "operations", operations)


class UnsupportedPlatformOperationError(RuntimeError):
    """Raised when a selected backend does not declare an operation."""

    def __init__(self, backend: str, operation: PlatformOperation | str) -> None:
        self.backend = backend
        self.operation = operation.value if isinstance(operation, PlatformOperation) else operation
        super().__init__(f"backend {backend!r} does not support operation {self.operation!r}")


class UnknownPlatformOperationError(UnsupportedPlatformOperationError):
    """Raised when the requested operation has no standard SDK contract."""

    def __init__(self, backend: str, operation: str) -> None:
        self.backend = backend
        self.operation = operation
        RuntimeError.__init__(self, f"unknown platform operation {operation!r} for backend {backend!r}")


class BackendContractError(RuntimeError):
    """Raised when a backend returns a result for a different request."""


class BackendSelectionError(RuntimeError):
    """Raised when a request is sent to a backend other than its selected backend."""


@runtime_checkable
class PlatformBackend(Protocol):
    """Adapter contract; implementations are called only through application policy."""

    @property
    def descriptor(self) -> BackendDescriptor:
        """Return the backend identity and its explicit operation set."""

    def execute(self, request: OperationRequest) -> OperationResult:
        """Execute one supported request after application policy has authorized it."""


def require_supported_operation(
    backend: PlatformBackend,
    operation: PlatformOperation | str,
) -> PlatformOperation:
    """Validate operation support before dispatch; unknown operations fail closed."""
    descriptor = backend.descriptor
    if not isinstance(descriptor, BackendDescriptor):
        raise TypeError("platform backend must provide a validated BackendDescriptor")
    return _require_descriptor_operation(descriptor, operation)


def _require_descriptor_operation(
    descriptor: BackendDescriptor,
    operation: PlatformOperation | str,
) -> PlatformOperation:
    if isinstance(operation, PlatformOperation):
        normalized = operation
    elif isinstance(operation, str):
        try:
            normalized = PlatformOperation(operation)
        except ValueError as error:
            raise UnknownPlatformOperationError(descriptor.name, operation) from error
    else:
        raise TypeError("operation must be a PlatformOperation or string")
    if normalized not in descriptor.operations:
        raise UnsupportedPlatformOperationError(descriptor.name, normalized)
    return normalized


def dispatch_backend(backend: PlatformBackend, request: OperationRequest) -> OperationResult:
    """Check the exact request operation before invoking its selected backend."""
    if not isinstance(request, OperationRequest):
        raise TypeError("backend dispatch requires a validated OperationRequest")
    descriptor = backend.descriptor
    if not isinstance(descriptor, BackendDescriptor):
        raise TypeError("platform backend must provide a validated BackendDescriptor")
    if request.backend is not None and request.backend != descriptor.name:
        raise BackendSelectionError(
            f"request selects backend {request.backend!r}, not {descriptor.name!r}"
        )
    _require_descriptor_operation(descriptor, request.operation)
    result = backend.execute(request)
    if not isinstance(result, OperationResult):
        raise BackendContractError("platform backend returned a non-contract result")
    if (
        result.operation_id != request.operation_id
        or result.operation != request.operation
        or result.backend != descriptor.name
    ):
        raise BackendContractError("platform backend result identity differs from its request")
    if request.target is None and result.target is not None:
        raise BackendContractError("platform backend result target differs from its request")
    if request.target is not None and result.target not in (request.target, request.target.target_id):
        raise BackendContractError("platform backend result target differs from its request")
    return result
