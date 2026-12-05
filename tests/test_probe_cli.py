"""Host-only contracts for the legacy probe CLI's OpenOCD selection arguments."""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from antness.hardware.backends.debug import OPENOCD_SERIAL_DRIVERS as SDK_OPENOCD_SERIAL_DRIVERS


def _load_probe_cli() -> ModuleType:
    script = Path(__file__).resolve().parents[1] / "mcu/tools/probe/scripts/probe_cli.py"
    name = "antness_test_probe_cli"
    spec = importlib.util.spec_from_file_location(name, script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class FakeResolver:
    def __init__(self, *, serial: str = "probe-42", driver: str = "cmsis_dap") -> None:
        self.serial = serial
        self.driver = driver

    def resolve_tool(self, key: str, cli: str | None, _candidates=None) -> str | None:
        if key == "openocd_exe":
            return cli or "/fixture/openocd"
        if key == "pyocd_exe":
            return cli or "/fixture/pyocd"
        if key == "serial_no":
            return cli or self.serial
        return None

    def resolve_project(self, key: str, cli=None, default=None, **_kwargs):
        values = {
            "openocd_interface": "interface/cmsis-dap.cfg",
            "openocd_target": "target/stm32h7x.cfg",
            "openocd_adapter_driver": self.driver,
        }
        return cli or values.get(key, default)


def test_openocd_argv_selects_configured_driver_and_exact_probe_serial() -> None:
    module = _load_probe_cli()
    assert module.OPENOCD_SERIAL_DRIVERS == SDK_OPENOCD_SERIAL_DRIVERS

    argv = module.openocd_argv(
        FakeResolver(),
        argparse.Namespace(tool=None, adapter_driver=None, serial=None),
        ["init", "reset halt"],
    )

    selectors = [
        "-c",
        "adapter driver cmsis_dap",
        "-c",
        "adapter serial probe-42",
    ]
    assert argv[0:5] == ["/fixture/openocd", *selectors]
    config_start = argv.index("-f")
    assert argv[config_start : config_start + 4] == [
        "-f",
        "interface/cmsis-dap.cfg",
        "-f",
        "target/stm32h7x.cfg",
    ]
    second_selectors = argv.index("-c", config_start + 4)
    assert argv[second_selectors : second_selectors + 4] == selectors
    action_start = second_selectors + 4
    assert argv[action_start : action_start + 2] == [
        "-c",
        "init",
    ]


def test_target_inspection_and_control_actions_are_not_classified_read_only() -> None:
    module = _load_probe_cli()

    for action in ("info", "regs", "read-mem", "rtt", "halt", "go"):
        assert module.ACTION_RISK[action] == "medium"
    assert module.effective_action_risk("info", "openocd") == "high"
    assert module.effective_action_risk("info", "probe-rs") == "medium"


@pytest.mark.parametrize("serial", ["probe 42", "probe}42", "probe; reset run", "x\nreset run"])
def test_openocd_rejects_unsafe_serial_command_values(serial: str) -> None:
    module = _load_probe_cli()

    with pytest.raises(module.ConfigError, match="safe, explicit"):
        module.openocd_argv(
            FakeResolver(serial=serial),
            argparse.Namespace(tool=None, adapter_driver=None, serial=None),
            ["init", "halt"],
        )


def test_openocd_rejects_driver_that_cannot_select_a_serial() -> None:
    module = _load_probe_cli()
    resolver = FakeResolver(driver="unsupported_driver")

    with pytest.raises(module.ConfigError, match="does not support stable serial selection"):
        module.openocd_argv(
            resolver,
            argparse.Namespace(tool=None, adapter_driver=None, serial=None),
            ["init", "halt"],
        )


def test_openocd_rejects_malformed_driver_configuration_as_config_error() -> None:
    module = _load_probe_cli()
    resolver = FakeResolver(driver=[])

    with pytest.raises(module.ConfigError, match="does not support stable serial selection"):
        module.openocd_argv(
            resolver,
            argparse.Namespace(tool=None, adapter_driver=None, serial=None),
            ["init", "halt"],
        )


@pytest.mark.parametrize(
    "address",
    ["0x2000\nreset", "0x2000;erase", "0x2000} reset", "9" * 5000],
)
def test_jlink_memory_commands_reject_interpreter_syntax(address: str) -> None:
    module = _load_probe_cli()

    with pytest.raises(module.ConfigError, match="address"):
        module.jlink_commands(
            "read-mem",
            argparse.Namespace(address=address, length=16),
        )


@pytest.mark.parametrize(
    "address",
    ["0x2000\nreset", "0x2000;erase", "0x2000} reset", "9" * 5000],
)
def test_pyocd_memory_command_rejects_interpreter_syntax(address: str) -> None:
    module = _load_probe_cli()

    with pytest.raises(module.ConfigError, match="address"):
        module.pyocd_argv(
            FakeResolver(),
            argparse.Namespace(tool=None, device="stm32h743", serial=None, address=address, length=16),
            "read-mem",
        )
