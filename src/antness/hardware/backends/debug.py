"""Capability declarations for the existing MCU debug-tool adapters.

This registry describes only the command actions supported by Antness's guarded
probe CLI. It does not execute tools or claim a particular executable is installed.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

OPENOCD_SERIAL_DRIVERS = frozenset(
    {
        "arm-jtag-ew",
        "cmsis_dap",
        "esp_usb_jtag",
        "ft232r",
        "ftdi",
        "hla",
        "jlink",
        "kitprog",
        "opendus",
        "openjtag",
        "osbdm",
        "presto",
        "rlink",
        "st-link",
        "usb_blaster",
        "usbprog",
        "vsllink",
        "xds110",
    }
)


@dataclass(frozen=True, slots=True)
class DebugAdapterCapability:
    """One external debug tool and the operations its current adapter supports."""

    name: str
    executables: tuple[str, ...]
    actions: frozenset[str]

    def __post_init__(self) -> None:
        if not self.name or self.name.strip() != self.name:
            raise ValueError("debug adapter name must be non-empty and trimmed")
        if not self.executables or any(not item or "\x00" in item for item in self.executables):
            raise ValueError("debug adapter must declare NUL-free executable names")
        if any(not item or "\x00" in item for item in self.actions):
            raise ValueError("debug adapter actions must be non-empty NUL-free strings")
        object.__setattr__(self, "executables", tuple(self.executables))
        object.__setattr__(self, "actions", frozenset(self.actions))


class DebugAdapterError(ValueError):
    """Base class for deterministic adapter selection failures."""


class UnknownDebugAdapterError(DebugAdapterError):
    """The explicitly selected adapter is not registered."""


class UnsupportedDebugActionError(DebugAdapterError):
    """The selected adapter does not implement the requested operation."""


DEBUG_ADAPTERS: Mapping[str, DebugAdapterCapability] = MappingProxyType(
    {
        "jlink": DebugAdapterCapability(
            "jlink",
            ("JLinkExe", "JLink.exe"),
            frozenset({"info", "flash", "erase", "reset", "halt", "go", "regs", "read-mem", "write-mem"}),
        ),
        "openocd": DebugAdapterCapability(
            "openocd",
            ("openocd",),
            frozenset(),
        ),
        "probe-rs": DebugAdapterCapability(
            "probe-rs",
            ("probe-rs",),
            frozenset({"info", "flash", "erase", "reset", "rtt"}),
        ),
        "pyocd": DebugAdapterCapability(
            "pyocd",
            ("pyocd",),
            frozenset({"info", "flash", "erase", "reset", "regs", "read-mem"}),
        ),
    }
)


def require_debug_action(backend: object, action: str) -> DebugAdapterCapability:
    """Validate an explicit backend/action pair before any subprocess starts."""
    if not isinstance(backend, str) or not backend:
        raise UnknownDebugAdapterError("debug operations require an explicit registered backend")
    capability = DEBUG_ADAPTERS.get(backend)
    if capability is None:
        raise UnknownDebugAdapterError(f"unknown debug adapter {backend!r}")
    if action not in capability.actions:
        raise UnsupportedDebugActionError(
            f"debug adapter {backend!r} does not support action {action!r}"
        )
    return capability
