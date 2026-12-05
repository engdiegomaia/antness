"""Contracts for individually advertised optional debug adapters."""
from __future__ import annotations

import pytest

from antness.hardware.backends.debug import (
    DEBUG_ADAPTERS,
    DebugAdapterCapability,
    UnknownDebugAdapterError,
    UnsupportedDebugActionError,
    require_debug_action,
)


@pytest.mark.parametrize(
    ("name", "action", "supported"),
    [
        ("jlink", "write-mem", True),
        ("jlink", "rtt", False),
        ("openocd", "info", False),
        ("openocd", "read-mem", False),
        ("openocd", "rtt", False),
        ("probe-rs", "rtt", True),
        ("probe-rs", "regs", False),
        ("pyocd", "regs", True),
        ("pyocd", "write-mem", False),
    ],
)
def test_capability_registry_reports_backend_action_support(
    name: str, action: str, supported: bool
) -> None:
    if supported:
        assert require_debug_action(name, action) == DEBUG_ADAPTERS[name]
    else:
        with pytest.raises(UnsupportedDebugActionError):
            require_debug_action(name, action)


@pytest.mark.parametrize("backend", ["unknown", "", None, 4])
def test_capability_registry_rejects_unknown_or_missing_backend(backend: object) -> None:
    with pytest.raises(UnknownDebugAdapterError):
        require_debug_action(backend, "info")


def test_capability_records_are_frozen_and_require_actions() -> None:
    capability = DebugAdapterCapability("fixture", ("fixture-tool",), frozenset({"info"}))

    with pytest.raises((AttributeError, TypeError)):
        capability.name = "changed"  # type: ignore[misc]
    assert DebugAdapterCapability("disabled", ("fixture-tool",), frozenset()).actions == frozenset()
    with pytest.raises(TypeError):
        DEBUG_ADAPTERS["fixture"] = capability  # type: ignore[index]
