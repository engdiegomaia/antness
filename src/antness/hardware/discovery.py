"""Read-only local device discovery with explicit, stable target identity."""
from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from antness.core.models import TargetIdentity
from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessStatus

MAX_DISCOVERY_OUTPUT_BYTES = 200_000
MAX_DISCOVERY_TIMEOUT_SECONDS = 20


class DeviceDiscoveryError(RuntimeError):
    """A discovery provider returned invalid data or could not be queried."""


class DiscoveredDevice(BaseModel):
    """One configured target or locally observed transport resource."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    transport: Literal["serial", "debug_probe", "network"]
    stable_id: str | None = Field(default=None, max_length=1024)
    locator: str | None = Field(default=None, max_length=2048)
    description: str = Field(default="", max_length=512)
    vendor: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    serial_number: str | None = Field(default=None, max_length=128, repr=False)
    target: TargetIdentity | None = None
    state: Literal[
        "available",
        "unstable_identity",
        "configured_unmapped",
        "not_observed",
        "ambiguous",
    ]
    source: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_identity_state(self) -> DiscoveredDevice:
        if self.state == "available" and not self.stable_id:
            raise ValueError("available devices require a stable identity")
        if self.state == "unstable_identity" and self.stable_id:
            raise ValueError("unstable devices cannot claim a stable identity")
        if self.state in {"configured_unmapped", "not_observed"} and self.target is None:
            raise ValueError(f"{self.state} devices require a configured target")
        return self


class DeviceDiscoverySnapshot(BaseModel):
    """Bounded discovery result suitable for text or machine-readable output."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["1.0"] = "1.0"
    devices: tuple[DiscoveredDevice, ...] = Field(default=(), max_length=512)
    warnings: tuple[str, ...] = Field(default=(), max_length=64)
    validated_on: Literal["host"] = "host"


class DeviceDiscoveryProvider(Protocol):
    """Read-only local adapter for one transport type."""

    name: str

    def discover(self) -> Sequence[DiscoveredDevice]:
        """Return bounded local observations without connecting to a target."""


class SerialPortDiscoveryProvider:
    """Adapt the existing serial list command through the bounded process runner."""

    name = "serial"

    def __init__(
        self,
        workspace: str | Path,
        *,
        executor: ProcessExecutor | None = None,
        timeout_seconds: int = MAX_DISCOVERY_TIMEOUT_SECONDS,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("discovery workspace must be a directory")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_DISCOVERY_TIMEOUT_SECONDS:
            raise ValueError(f"timeout_seconds must be between 1 and {MAX_DISCOVERY_TIMEOUT_SECONDS}")
        self.executor = executor or ProcessExecutor()
        self.timeout_seconds = timeout_seconds

    def discover(self) -> Sequence[DiscoveredDevice]:
        script = _serial_cli_script()
        result = self.executor.execute(
            ProcessRequest(
                argv=(
                    sys.executable,
                    str(script),
                    "list",
                    "--workspace",
                    str(self.workspace),
                    "--json",
                ),
                cwd=self.workspace,
                timeout_seconds=self.timeout_seconds,
                max_output_bytes=MAX_DISCOVERY_OUTPUT_BYTES,
            )
        )
        if result.status is not ProcessStatus.SUCCESS:
            raise DeviceDiscoveryError(result.error_message or "serial enumeration did not complete")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise DeviceDiscoveryError("serial enumeration returned invalid JSON") from error
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise DeviceDiscoveryError("serial enumeration returned an unsuccessful result")
        details = payload.get("details")
        ports = details.get("ports") if isinstance(details, dict) else None
        if not isinstance(ports, list) or len(ports) > 256:
            raise DeviceDiscoveryError("serial enumeration returned an invalid or oversized device list")
        devices: list[DiscoveredDevice] = []
        for port in ports:
            devices.append(_serial_device(port))
        return tuple(sorted(devices, key=_device_sort_key))


def discover_devices(
    configured_targets: Sequence[TargetIdentity] = (),
    device_mappings: Mapping[str, Mapping[str, str]] | None = None,
    providers: Sequence[DeviceDiscoveryProvider] = (),
) -> DeviceDiscoverySnapshot:
    """Merge validated project targets with local observations without guessing.

    Local mappings are exact string matches against an observed stable ID or locator.
    A mapping shared by multiple configured targets, or an observed locator shared by
    multiple devices, remains ambiguous and never selects a target automatically.
    """
    targets_by_id: dict[str, TargetIdentity] = {}
    for target in configured_targets:
        if not isinstance(target, TargetIdentity):
            raise TypeError("configured targets must be TargetIdentity instances")
        if target.target_id in targets_by_id:
            raise ValueError(f"duplicate configured target ID: {target.target_id}")
        targets_by_id[target.target_id] = target

    mappings = dict(device_mappings or {})
    if len(configured_targets) > 256 or len(mappings) > 256 or len(providers) > 16:
        raise ValueError("device discovery is limited to 256 targets and mappings and 16 providers")
    unknown_targets = sorted(set(mappings) - set(targets_by_id))
    if unknown_targets:
        raise ValueError("local device mappings reference unknown target IDs: " + ", ".join(unknown_targets))

    devices: list[DiscoveredDevice] = []
    warnings: list[str] = []
    for provider in providers:
        try:
            observed = provider.discover()
            if len(observed) > 256:
                raise DeviceDiscoveryError("provider exceeded the 256-device result limit")
            for item in observed:
                if not isinstance(item, DiscoveredDevice):
                    raise DeviceDiscoveryError(f"provider {provider.name!r} returned an invalid device model")
                devices.append(item)
            if len(devices) > 256:
                raise DeviceDiscoveryError("discovery exceeded the 256-device result limit")
        except (DeviceDiscoveryError, OSError, ValidationError, ValueError) as error:
            warnings.append(f"{provider.name}: {error}")

    locator_owners: dict[tuple[str, str], list[str]] = {}
    target_locators: dict[str, tuple[str, str]] = {}
    for target_id, mapping in mappings.items():
        mapping_key = _mapping_key(mapping)
        if mapping_key is not None:
            target_locators[target_id] = mapping_key
            locator_owners.setdefault(mapping_key, []).append(target_id)

    mapped_devices: list[DiscoveredDevice] = []
    used_targets: set[str] = set()
    matching_device_counts = Counter(
        target_id
        for device in devices
        for target_id, mapping_key in target_locators.items()
        if _mapping_matches(mapping_key, device)
    )
    ambiguous_targets = {target_id for target_id, count in matching_device_counts.items() if count > 1}
    stable_id_counts = Counter(device.stable_id for device in devices if device.stable_id)
    for device in devices:
        matching_targets = [
            target_id
            for target_id, mapping_key in target_locators.items()
            if _mapping_matches(mapping_key, device)
        ]
        if (device.stable_id and stable_id_counts[device.stable_id] > 1) or len(matching_targets) > 1 or any(
            len(locator_owners.get(target_locators[target_id], [])) > 1
            or target_id in ambiguous_targets
            for target_id in matching_targets
        ):
            mapped_devices.append(device.model_copy(update={"target": None, "state": "ambiguous"}))
        elif len(matching_targets) == 1 and matching_targets[0] not in ambiguous_targets:
            target_id = matching_targets[0]
            used_targets.add(target_id)
            mapped_devices.append(device.model_copy(update={"target": targets_by_id[target_id]}))
        else:
            mapped_devices.append(device)

    for target_id, target in targets_by_id.items():
        if target_id in used_targets:
            continue
        mapping_key = target_locators.get(target_id)
        mapping_kind, locator = mapping_key if mapping_key is not None else (None, None)
        duplicate_locator = (
            mapping_key is not None
            and (
                len(locator_owners.get(mapping_key, [])) > 1
                or target_id in ambiguous_targets
            )
        )
        mapped_devices.append(
            DiscoveredDevice(
                transport="debug_probe" if "probe_serial" in mappings.get(target_id, {}) else "serial",
                stable_id=(
                    locator if mapping_kind in {"stable_id", "probe_serial"} else None
                ),
                locator=locator,
                description="configured project target",
                target=target,
                state="ambiguous" if duplicate_locator else "not_observed" if locator else "configured_unmapped",
                source="configuration",
            )
        )

    return DeviceDiscoverySnapshot(
        devices=tuple(sorted(mapped_devices, key=_device_sort_key)),
        warnings=tuple(sorted(set(warnings))),
    )


def _serial_device(value: Any) -> DiscoveredDevice:
    if not isinstance(value, dict):
        raise DeviceDiscoveryError("serial enumeration returned a non-object device")
    locator = value.get("device")
    stable_id = value.get("stable_id") or None
    if not isinstance(locator, str) or not locator or len(locator) > 2048:
        raise DeviceDiscoveryError("serial enumeration returned an invalid device locator")
    if stable_id is not None and (not isinstance(stable_id, str) or len(stable_id) > 1024):
        raise DeviceDiscoveryError("serial enumeration returned an invalid stable ID")
    def optional_text(key: str, limit: int) -> str | None:
        item = value.get(key)
        if item in (None, ""):
            return None
        if not isinstance(item, str) or len(item) > limit:
            raise DeviceDiscoveryError(f"serial enumeration returned an invalid {key}")
        return item

    description = optional_text("description", 512) or ""
    return DiscoveredDevice(
        transport="serial",
        stable_id=stable_id,
        locator=locator,
        description=description,
        vendor=optional_text("manufacturer", 128),
        model=description[:128] or None,
        serial_number=optional_text("serial_number", 128),
        state="available" if stable_id else "unstable_identity",
        source=optional_text("source", 64) or "serial",
    )


def _mapping_key(mapping: Mapping[str, str]) -> tuple[str, str] | None:
    values = [mapping[key] for key in ("stable_id", "port", "probe_serial") if mapping.get(key)]
    if len(values) > 1:
        raise ValueError("each local target mapping must select exactly one stable ID, port, or probe serial")
    if not values:
        return None
    key = next(key for key in ("stable_id", "port", "probe_serial") if mapping.get(key))
    locator = mapping[key]
    if not isinstance(locator, str) or not locator or len(locator) > 1024 or "\x00" in locator:
        raise ValueError(
            "local device mapping locators must be non-empty NUL-free strings of at most 1024 characters"
        )
    return key, locator


def _mapping_matches(mapping_key: tuple[str, str], device: DiscoveredDevice) -> bool:
    kind, locator = mapping_key
    if kind == "probe_serial":
        return device.transport == "debug_probe" and device.stable_id == locator
    if kind == "stable_id":
        return device.stable_id == locator
    # An OS port node is reusable. Once an observation has a stable identity, a
    # port-only mapping cannot safely bind that observation to a configured board.
    return device.stable_id is None and device.locator == locator


def _serial_cli_script() -> Path:
    package_root = Path(__file__).resolve().parents[1]
    checkout_root = Path(__file__).resolve().parents[3]
    candidates = (
        package_root / "resources/mcu/tools/serial/scripts/serial_cli.py",
        checkout_root / "mcu/tools/serial/scripts/serial_cli.py",
    )
    script = next((candidate for candidate in candidates if candidate.is_file()), None)
    if script is None:
        raise DeviceDiscoveryError("packaged MCU serial enumeration tool is unavailable")
    return script


def _device_sort_key(device: DiscoveredDevice) -> tuple[str, str, str]:
    target_id = device.target.target_id if device.target is not None else ""
    return target_id, device.stable_id or "", device.locator or ""
