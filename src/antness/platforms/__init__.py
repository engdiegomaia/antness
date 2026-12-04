"""Vendor-neutral interfaces for MCU and embedded Linux backends."""

from antness.platforms.base import (
    BackendContractError,
    BackendDescriptor,
    BackendSelectionError,
    CancellablePlatformBackend,
    PlatformBackend,
    PlatformOperation,
    PlatformTrack,
    UnknownPlatformOperationError,
    UnsupportedPlatformOperationError,
    dispatch_backend,
    require_supported_operation,
)
from antness.platforms.mcu import LegacyMCUBackend

__all__ = [
    "BackendContractError",
    "BackendDescriptor",
    "BackendSelectionError",
    "CancellablePlatformBackend",
    "LegacyMCUBackend",
    "PlatformBackend",
    "PlatformOperation",
    "PlatformTrack",
    "UnknownPlatformOperationError",
    "UnsupportedPlatformOperationError",
    "dispatch_backend",
    "require_supported_operation",
]
