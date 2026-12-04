"""Vendor-neutral interfaces for MCU and embedded Linux backends."""

from antness.platforms.base import (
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

__all__ = [
    "BackendContractError",
    "BackendDescriptor",
    "BackendSelectionError",
    "PlatformBackend",
    "PlatformOperation",
    "PlatformTrack",
    "UnknownPlatformOperationError",
    "UnsupportedPlatformOperationError",
    "dispatch_backend",
    "require_supported_operation",
]
