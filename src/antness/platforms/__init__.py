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
from antness.platforms.mcu_build import (
    MCUBuildDetection,
    detect_mcu_build_systems,
    select_mcu_build_backend,
)
from antness.platforms.torizon import TorizonBackend
from antness.platforms.yocto import YoctoBackend

__all__ = [
    "BackendContractError",
    "BackendDescriptor",
    "BackendSelectionError",
    "CancellablePlatformBackend",
    "LegacyMCUBackend",
    "MCUBuildDetection",
    "PlatformBackend",
    "PlatformOperation",
    "PlatformTrack",
    "TorizonBackend",
    "UnknownPlatformOperationError",
    "UnsupportedPlatformOperationError",
    "YoctoBackend",
    "detect_mcu_build_systems",
    "dispatch_backend",
    "require_supported_operation",
    "select_mcu_build_backend",
]
