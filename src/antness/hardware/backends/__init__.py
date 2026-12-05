"""Optional hardware adapter capability metadata."""

from antness.hardware.backends.debug import (
    DEBUG_ADAPTERS,
    OPENOCD_SERIAL_DRIVERS,
    DebugAdapterCapability,
    DebugAdapterError,
    UnknownDebugAdapterError,
    UnsupportedDebugActionError,
    require_debug_action,
)

__all__ = [
    "DEBUG_ADAPTERS",
    "OPENOCD_SERIAL_DRIVERS",
    "DebugAdapterCapability",
    "DebugAdapterError",
    "UnknownDebugAdapterError",
    "UnsupportedDebugActionError",
    "require_debug_action",
]
