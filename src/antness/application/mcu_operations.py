"""Consistent CLI access to the guarded MCU tools (DEX-36).

Every call goes through ``LegacyMCUBackend``, which binds the operation to its tool and
action, validates target identity (stable serial path, probe serial, device model) and
refuses anything above R1 without the authorizer. Here the authorizer is
``CLIApprovalAuthorizer``: an operation-, target- and parameter-bound, short-lived,
single-use token capped at R2. Flash, erase, reset and serial send are R3 and cannot
be approved through this channel, so they stay unavailable.
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application import cli_approvals
from antness.application.harness_management import _atomic_write
from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.core.models import OperationRequest, RiskLevel, TargetIdentity
from antness.platforms.base import PlatformOperation, dispatch_backend
from antness.platforms.mcu import _BINDINGS, LegacyMCUBackend, _canonicalize_serial_parameters

OFFERED = {
    "serial.list": PlatformOperation.SERIAL_LIST,
    "device.list": PlatformOperation.DEBUG_LIST,
    "serial.capture": PlatformOperation.SERIAL_CAPTURE,
    "serial.wait_for": PlatformOperation.SERIAL_WAIT,
    "debug.info": PlatformOperation.DEBUG_INFO,
    "debug.registers": PlatformOperation.DEBUG_REGISTERS,
}
_REASONS = {
    "serial.capture": "Opening a serial port can toggle DTR/RTS and reset some boards.",
    "serial.wait_for": "Opening a serial port can toggle DTR/RTS and reset some boards.",
    "debug.info": "Attaching a debug probe can halt the core on some probes and transports.",
    "debug.registers": "Reading core registers halts the processor while it is read.",
}


class MCUOperationError(ValueError):
    """The request cannot be mapped to a configured target or offered operation."""


def _target(root: Path, target_id: str, locator: str) -> TargetIdentity:
    try:
        layers = load_configuration_layers(root).layers
    except (ConfigurationLoadError, OSError, ValueError) as error:
        raise MCUOperationError(f"configuration cannot be loaded: {error}") from error
    declared = next((t for t in (layers.project.targets or []) if t.target_id == target_id), None) \
        if layers.project else None
    if declared is None:
        raise MCUOperationError(f"target {target_id!r} is not declared in .antness/project.json")
    mapping = (layers.local.device_mappings or {}).get(target_id) or {}
    stable = mapping.get(locator)
    if not stable:
        raise MCUOperationError(f"device_mappings.{target_id}.{locator} is not set in .antness/local.json")
    return TargetIdentity(target_id=target_id, kind=declared.kind, vendor=declared.vendor,
                          model=declared.model, serial_number=stable)


def _request(operation: str, target: TargetIdentity | None, parameters: dict[str, Any]) -> OperationRequest:
    stamp = uuid.uuid4().hex
    return OperationRequest(operation_id=f"op_{stamp}", operation=OFFERED[operation].value, parameters=parameters,
                            target=target, requesting_principal="human:local-cli", correlation_id=f"corr_{stamp}",
                            created_at=datetime.now(UTC), timeout_seconds=_BINDINGS[OFFERED[operation]].timeout_seconds)


def run(project: Path, operation: str, *, target_id: str | None = None, parameters: dict[str, Any] | None = None,
        confirm: str | None = None, backend: Any = None) -> dict[str, Any]:
    if operation not in OFFERED:
        raise MCUOperationError(f"{operation} is not offered through the CLI")
    root = project.expanduser().resolve(strict=True)
    params = dict(parameters or {})
    risk = _BINDINGS[OFFERED[operation]].risk
    target = None
    if operation.startswith("serial.") and operation != "serial.list":
        if not target_id:
            raise MCUOperationError("serial operations need --target")
        target = _target(root, target_id, "port")
        params["port"] = target.serial_number
        binding = _BINDINGS[OFFERED[operation]]
        # Bind the token to the exact parameters the backend will authorize (baud resolved).
        params, _ = _canonicalize_serial_parameters(root, params, binding, binding.timeout_seconds)
    elif operation.startswith("debug."):
        if not target_id:
            raise MCUOperationError("debug operations need --target")
        target = _target(root, target_id, "probe_serial")
        params.update(device=target.model, serial=target.serial_number)
    if risk != RiskLevel.R0 and risk != RiskLevel.R1 and confirm is None:
        approval = cli_approvals.issue(root, OFFERED[operation].value, risk, target_id,
                                       target.serial_number if target else None, params)
        return {"status": "confirmation_required", "operation": operation, "risk": risk.value,
                "target_id": target_id, "parameters": params, "reason": _REASONS.get(operation),
                "token": approval["token"], "expires_at": approval["expires_at"],
                "note": "single-use; bound to this operation, target and parameters", "validated_on": "host"}
    authorizer = cli_approvals.CLIApprovalAuthorizer(root, confirm)
    selected = backend or LegacyMCUBackend(root, authorizer=authorizer)
    result = dispatch_backend(selected, _request(operation, target, params))
    payload = result.model_dump(mode="json")
    if authorizer.refusal and payload.get("status") == "pending":
        payload["refusal"] = authorizer.refusal
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = root / ".antness/results/mcu" / f"{stamp}-{operation}.json"
    _atomic_write(root, out, (json.dumps({**payload, "kind": "mcu", "target_id": target_id}, indent=2,
                                         default=str) + "\n").encode())
    return {**payload, "result_file": out.relative_to(root).as_posix()}
