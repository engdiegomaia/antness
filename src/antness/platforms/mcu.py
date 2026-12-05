"""Compatibility backend that delegates to the existing guarded MCU tools."""
from __future__ import annotations

import importlib
import importlib.util
import json
import math
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any, Protocol

from antness.core.models import (
    Artifact,
    OperationError,
    OperationErrorCode,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
)
from antness.evidence.artifacts import ArtifactRegistry, ArtifactRegistryError
from antness.hardware.backends.debug import (
    UnknownDebugAdapterError,
    UnsupportedDebugActionError,
    require_debug_action,
)
from antness.platforms.base import BackendDescriptor, PlatformOperation, PlatformTrack
from antness.platforms.mcu_build import (
    MCUBuildDetection,
    detect_mcu_build_systems,
    select_mcu_build_backend,
)
from antness.runtime.process import (
    MAX_OUTPUT_BYTES,
    ProcessErrorCode,
    ProcessExecutor,
    ProcessRequest,
    ProcessResult,
    ProcessStatus,
)

_TOOL_SCRIPTS = {
    "build": "build/scripts/build_cli.py",
    "probe": "probe/scripts/probe_cli.py",
    "serial": "serial/scripts/serial_cli.py",
    "flow": "flow/scripts/flow_cli.py",
}
_LEGACY_RISK = {"low": RiskLevel.R0, "medium": RiskLevel.R2, "high": RiskLevel.R3,
                "irreversible": RiskLevel.R4}
_RISK_ORDER = {risk: order for order, risk in enumerate(RiskLevel)}


class MCUOperationAuthorizer(Protocol):
    """Trusted application-layer authorization hook for controlled MCU operations."""

    def authorize(self, request: OperationRequest) -> bool:
        """Authorize this exact, validated operation request."""


@dataclass(frozen=True, slots=True)
class _ToolBinding:
    tool: str
    action: str
    risk: RiskLevel
    parameters: frozenset[str]
    timeout_seconds: int


def _binding(tool: str, action: str, risk: RiskLevel, parameters: str, timeout: int) -> _ToolBinding:
    return _ToolBinding(tool, action, risk, frozenset(parameters.split()), timeout)


_BUILD_PARAMETERS = "backend board app preset build_dir jobs pristine timeout"
_PROBE_PARAMETERS = "backend device serial interface speed file address length value halt timeout"
_SERIAL_PARAMETERS = "port baud duration timeout pattern expect data"
_FLOW_PARAMETERS = "board serial_no port pattern pristine observe_timeout timeout"

_BINDINGS = {
    PlatformOperation.DETECT: _binding("build", "detect", RiskLevel.R0, "backend", 60),
    PlatformOperation.INSPECT: _binding("build", "detect", RiskLevel.R0, "backend", 60),
    PlatformOperation.BUILD: _binding("build", "build", RiskLevel.R1, _BUILD_PARAMETERS, 1800),
    PlatformOperation.CLEAN: _binding("build", "clean", RiskLevel.R2, _BUILD_PARAMETERS, 1800),
    PlatformOperation.ARTIFACTS: _binding("build", "artifacts", RiskLevel.R0, "backend", 60),
    PlatformOperation.BUILD_SIZE: _binding("build", "size", RiskLevel.R0, "backend", 60),
    PlatformOperation.DIAGNOSTICS: _binding("flow", "diagnose", RiskLevel.R0, "", 90),
    PlatformOperation.DEBUG_LIST: _binding("probe", "list", RiskLevel.R0, "timeout", 30),
    PlatformOperation.DEBUG_INFO: _binding("probe", "info", RiskLevel.R2, _PROBE_PARAMETERS, 120),
    PlatformOperation.DEBUG_REGISTERS: _binding("probe", "regs", RiskLevel.R2, _PROBE_PARAMETERS, 120),
    PlatformOperation.DEBUG_MEMORY: _binding("probe", "read-mem", RiskLevel.R2, _PROBE_PARAMETERS, 120),
    PlatformOperation.DEBUG_HALT: _binding("probe", "halt", RiskLevel.R2, _PROBE_PARAMETERS, 120),
    PlatformOperation.DEBUG_RESUME: _binding("probe", "go", RiskLevel.R2, _PROBE_PARAMETERS, 120),
    PlatformOperation.DEBUG_RESET: _binding("probe", "reset", RiskLevel.R3, _PROBE_PARAMETERS, 120),
    PlatformOperation.DEBUG_FLASH: _binding("probe", "flash", RiskLevel.R3, _PROBE_PARAMETERS, 300),
    PlatformOperation.DEPLOY: _binding("probe", "flash", RiskLevel.R3, _PROBE_PARAMETERS, 300),
    PlatformOperation.DEBUG_WRITE_MEMORY: _binding(
        "probe", "write-mem", RiskLevel.R3, _PROBE_PARAMETERS, 120
    ),
    PlatformOperation.DEBUG_ERASE: _binding("probe", "erase", RiskLevel.R3, _PROBE_PARAMETERS, 300),
    PlatformOperation.DEBUG_RTT: _binding("probe", "rtt", RiskLevel.R2, _PROBE_PARAMETERS, 120),
    PlatformOperation.SERIAL_LIST: _binding("serial", "list", RiskLevel.R0, "", 30),
    PlatformOperation.SERIAL_CAPTURE: _binding(
        "serial", "capture", RiskLevel.R2, _SERIAL_PARAMETERS, 60
    ),
    PlatformOperation.SERIAL_WAIT: _binding(
        "serial", "wait-for", RiskLevel.R2, _SERIAL_PARAMETERS, 60
    ),
    PlatformOperation.SERIAL_SEND: _binding("serial", "send", RiskLevel.R3, _SERIAL_PARAMETERS, 60),
    PlatformOperation.FLOW_PLAN: _binding("flow", "plan", RiskLevel.R0, _FLOW_PARAMETERS, 90),
    PlatformOperation.FLOW_DIAGNOSE: _binding(
        "flow", "diagnose", RiskLevel.R0, _FLOW_PARAMETERS, 90
    ),
    PlatformOperation.FLOW_BUILD_FLASH: _binding(
        "flow", "build-flash", RiskLevel.R3, _FLOW_PARAMETERS, 1800
    ),
    PlatformOperation.FLOW_OBSERVE: _binding(
        "flow", "observe", RiskLevel.R2, _FLOW_PARAMETERS, 90
    ),
    PlatformOperation.FLOW_VERIFY: _binding(
        "flow", "verify", RiskLevel.R3, _FLOW_PARAMETERS, 1800
    ),
}

_FLAG_BY_PARAMETER = {
    "backend": "--backend",
    "board": "--board",
    "app": "--app",
    "preset": "--preset",
    "build_dir": "--build-dir",
    "jobs": "--jobs",
    "pristine": "--pristine",
    "timeout": "--timeout",
    "device": "--device",
    "serial": "--serial",
    "serial_no": "--serial-no",
    "interface": "--interface",
    "speed": "--speed",
    "file": "--file",
    "address": "--address",
    "length": "--length",
    "value": "--value",
    "halt": "--halt",
    "port": "--port",
    "baud": "--baud",
    "duration": "--duration",
    "pattern": "--pattern",
    "expect": "--expect",
    "data": "--data",
    "observe_timeout": "--observe-timeout",
}
_BOOLEAN_PARAMETERS = frozenset({"pristine", "halt"})
_INTEGER_PARAMETERS = frozenset({"jobs", "length", "baud", "timeout"})
_FLOAT_PARAMETERS = frozenset({"duration", "observe_timeout"})
_DEBUG_NUMERIC_PARAMETERS = frozenset({"address", "value"})
_DEBUG_NUMBER = re.compile(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)\Z")
_STABLE_SERIAL_PREFIX = "/dev/serial/by-id/"
_STRING_PARAMETERS = frozenset(_FLAG_BY_PARAMETER) - _BOOLEAN_PARAMETERS - _INTEGER_PARAMETERS - _FLOAT_PARAMETERS
_PROBE_OPERATIONS = frozenset(
    operation
    for operation, binding in _BINDINGS.items()
    if binding.tool == "probe" and binding.action != "list"
)
_SERIAL_OPERATIONS = frozenset(
    operation
    for operation, binding in _BINDINGS.items()
    if binding.tool == "serial" and binding.action not in {"list"}
)
_FLOW_TARGET_OPERATIONS = frozenset(
    {PlatformOperation.FLOW_BUILD_FLASH, PlatformOperation.FLOW_VERIFY, PlatformOperation.FLOW_OBSERVE}
)
_UNAVAILABLE_OPERATIONS = frozenset(
    {
        PlatformOperation.DEBUG_FLASH,
        PlatformOperation.DEPLOY,
        PlatformOperation.FLOW_BUILD_FLASH,
        PlatformOperation.FLOW_VERIFY,
    }
)
_BUILD_SYSTEM_OPERATIONS = frozenset(
    {
        PlatformOperation.DETECT,
        PlatformOperation.INSPECT,
        PlatformOperation.BUILD,
        PlatformOperation.CLEAN,
        PlatformOperation.ARTIFACTS,
        PlatformOperation.BUILD_SIZE,
    }
)


def _tool_script(tool: str) -> Path:
    relative = Path("resources/mcu/tools") / _TOOL_SCRIPTS[tool]
    package_root = Path(__file__).resolve().parents[1]
    packaged = package_root / relative
    if packaged.is_file():
        return packaged
    checkout = Path(__file__).resolve().parents[3] / "mcu/tools" / _TOOL_SCRIPTS[tool]
    if checkout.is_file():
        return checkout
    raise FileNotFoundError(f"packaged MCU {tool} tool is unavailable")


@lru_cache(maxsize=1)
def _shared_tool_runtime() -> Any:
    """Load the standard-library-only runtime bundled beside legacy tools."""
    package_root = Path(__file__).resolve().parents[1]
    candidates = (
        package_root / "resources" / "shared" / "runtime" / "antness_runtime",
        Path(__file__).resolve().parents[3] / "shared" / "runtime" / "antness_runtime",
    )
    package_dir = next((candidate for candidate in candidates if (candidate / "__init__.py").is_file()), None)
    if package_dir is None:
        raise FileNotFoundError("bundled Antness tool runtime is unavailable")
    package_name = "_antness_shared_tool_runtime"
    spec = importlib.util.spec_from_file_location(
        package_name,
        package_dir / "__init__.py",
        submodule_search_locations=[str(package_dir)],
    )
    if spec is None or spec.loader is None:
        raise ImportError("bundled Antness tool runtime cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[package_name] = module
    try:
        spec.loader.exec_module(module)
        module.__dict__["serial_approval"] = importlib.import_module(f"{package_name}.serial_approval")
        return module
    except Exception:
        sys.modules.pop(package_name, None)
        raise


def _canonicalize_serial_parameters(
    workspace: Path,
    parameters: dict[str, Any],
    binding: _ToolBinding,
    request_timeout: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    runtime = _shared_tool_runtime()
    try:
        resolver = runtime.Resolver("serial", workspace)
        baud_value = resolver.resolve(
            "baud", parameters.get("baud"), default=115200, layers=("cli", "project", "state", "default")
        )
    except Exception as error:
        raise ValueError("serial configuration could not be resolved") from error
    if type(baud_value) is int:
        baud = baud_value
    elif isinstance(baud_value, str) and baud_value and all(char in "0123456789" for char in baud_value):
        baud = int(baud_value)
    else:
        raise ValueError("configured serial baud must be an integer")
    if not 50 <= baud <= 4_000_000:
        raise ValueError("configured serial baud must be between 50 and 4000000")
    canonical = dict(parameters)
    canonical["baud"] = baud
    if binding.action == "capture":
        canonical["duration"] = float(parameters.get("duration", min(10, request_timeout, binding.timeout_seconds)))
    else:
        default_timeout = min(30, request_timeout, binding.timeout_seconds)
        canonical["timeout"] = parameters.get("timeout", default_timeout)
    approval_parameters = dict(canonical)
    if binding.action == "send":
        try:
            payload = runtime.serial_approval.decode_serial_payload(canonical["data"])
        except Exception as error:
            raise ValueError("serial payload could not be canonicalized") from error
        approval_parameters["payload_sha256"] = sha256(payload).hexdigest()
    return canonical, approval_parameters


def _request_with_parameters(
    request: OperationRequest, parameters: dict[str, Any]
) -> OperationRequest:
    return OperationRequest(
        operation_id=request.operation_id,
        operation=request.operation,
        parameters=parameters,
        target=request.target,
        backend=request.backend,
        requesting_principal=request.requesting_principal,
        correlation_id=request.correlation_id,
        created_at=request.created_at,
        timeout_seconds=request.timeout_seconds,
    )


def _issue_sdk_serial_approval(workspace: Path, parameters: dict[str, Any]) -> str:
    runtime = _shared_tool_runtime()
    payload = runtime.serial_approval.decode_serial_payload(parameters["data"])
    operation = runtime.serial_approval.serial_operation(
        "send",
        parameters["port"],
        parameters["baud"],
        payload,
        float(parameters["timeout"]),
        parameters.get("expect"),
    )
    database_path = runtime.serial_approval.serial_approval_database_path(workspace)
    token = runtime.serial_approval.issue_serial_approval(operation, database_path=database_path)
    if not isinstance(token, str):
        raise TypeError("serial approval issuer returned an invalid token")
    return token


def _validated_arguments(parameters: dict[str, Any], binding: _ToolBinding) -> list[str]:
    unknown = sorted(set(parameters) - binding.parameters)
    if unknown:
        raise ValueError(f"unsupported parameter(s) for {binding.tool}.{binding.action}: {', '.join(unknown)}")
    arguments = [binding.action]
    for name in sorted(parameters):
        value = parameters[name]
        if binding.tool == "serial" and name == "timeout":
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("parameter 'timeout' must be a positive finite number")
            if value > binding.timeout_seconds:
                raise ValueError("serial timeout exceeds the operation limit")
            arguments.extend((_FLAG_BY_PARAMETER[name], str(value)))
            continue
        if name in _BOOLEAN_PARAMETERS:
            if type(value) is not bool:
                raise ValueError(f"parameter {name!r} must be a boolean")
            if value:
                arguments.append(_FLAG_BY_PARAMETER[name])
            continue
        if name in _INTEGER_PARAMETERS:
            if type(value) is not int or value <= 0:
                raise ValueError(f"parameter {name!r} must be a positive integer")
            if binding.tool == "serial" and name == "baud" and not 50 <= value <= 4_000_000:
                raise ValueError("parameter 'baud' must be between 50 and 4000000")
            if (
                binding.tool == "probe"
                and binding.action == "read-mem"
                and name == "length"
                and value > 1024 * 1024
            ):
                raise ValueError("parameter 'length' must not exceed 1048576 bytes")
            arguments.extend((_FLAG_BY_PARAMETER[name], str(value)))
            continue
        if name in _FLOAT_PARAMETERS:
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"parameter {name!r} must be a positive number")
            if binding.tool == "serial" and name == "duration" and value > binding.timeout_seconds:
                raise ValueError("serial capture duration exceeds the operation limit")
            arguments.extend((_FLAG_BY_PARAMETER[name], str(value)))
            continue
        if binding.tool == "serial" and name in {"pattern", "expect"}:
            _validate_serial_pattern(value, name)
        if binding.tool == "serial" and name == "data":
            _validate_serial_payload(value)
        if name in _DEBUG_NUMERIC_PARAMETERS:
            if not isinstance(value, str) or not _DEBUG_NUMBER.fullmatch(value):
                raise ValueError(f"parameter {name!r} must be a decimal or hexadecimal integer")
            base = 16 if value.lower().startswith("0x") else 10
            if len(value) > (18 if base == 16 else 20):
                raise ValueError(f"parameter {name!r} exceeds the supported 64-bit range")
            number = int(value, base)
            if number > 0xFFFFFFFFFFFFFFFF:
                raise ValueError(f"parameter {name!r} exceeds the supported 64-bit range")
            arguments.extend((_FLAG_BY_PARAMETER[name], f"0x{number:x}"))
            continue
        if name not in _STRING_PARAMETERS or not isinstance(value, str) or not value or "\x00" in value:
            raise ValueError(f"parameter {name!r} must be a non-empty string")
        arguments.extend((_FLAG_BY_PARAMETER[name], value))
    return arguments


def _validate_serial_pattern(value: Any, name: str) -> None:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f"parameter {name!r} must be a non-empty pattern of at most 256 characters")
    _serial_pattern_parts(value, name)


def _serial_pattern_parts(value: str, name: str) -> tuple[str, str, bool, bool, int | None]:
    anchored_start = value.startswith("^")
    anchored_end = value.endswith("$") and not value.endswith(r"\$")
    body = value[int(anchored_start) : len(value) - int(anchored_end) if anchored_end else None]
    prefix: list[str] = []
    suffix: list[str] = []
    current = prefix
    wildcard: int | None = None
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 1
            if index >= len(body) or body[index] not in r".^$*+\\":
                raise ValueError(f"parameter {name!r} uses an unsupported escape")
            current.append(body[index])
        elif char == "." and index + 1 < len(body) and body[index + 1] in "*+":
            if wildcard is not None:
                raise ValueError(f"parameter {name!r} supports at most one .* or .+ wildcard")
            wildcard = 0 if body[index + 1] == "*" else 1
            current = suffix
            index += 1
        elif char in "^$*+?()[]{}|.":
            raise ValueError(f"parameter {name!r} uses unsupported pattern syntax")
        else:
            current.append(char)
        index += 1
    if not prefix and not suffix and wildcard is None:
        raise ValueError(f"parameter {name!r} must contain a literal or wildcard")
    return "".join(prefix), "".join(suffix), anchored_start, anchored_end, wildcard


def _validate_serial_payload(value: Any) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError("parameter 'data' must be non-empty text")
    if len(value) > 4096:
        raise ValueError("serial payload exceeds 4096 characters")
    try:
        decoded = value.encode("utf-8").decode("unicode_escape").encode("latin-1")
    except (UnicodeError, ValueError) as error:
        raise ValueError("serial payload contains an invalid escape or unsupported character") from error
    if len(decoded) > 4096:
        raise ValueError("serial payload exceeds 4096 bytes")


def _validate_serial_operation(
    parameters: dict[str, Any], binding: _ToolBinding, request_timeout: int
) -> None:
    if binding.action != "capture" and "duration" in parameters:
        raise ValueError("duration is only valid for serial capture")
    if binding.action != "wait-for" and "pattern" in parameters:
        raise ValueError("pattern is only valid for serial wait-for")
    if binding.action != "send" and ({"data", "expect"} & set(parameters)):
        raise ValueError("data and expect are only valid for serial send")
    if binding.action == "capture" and "timeout" in parameters:
        raise ValueError("timeout is only valid for serial wait-for and send")
    if binding.action == "send" and not parameters.get("data"):
        raise ValueError("serial send requires non-empty data")
    if binding.action == "wait-for" and not parameters.get("pattern"):
        raise ValueError("serial wait-for requires a pattern")
    setting = "duration" if binding.action == "capture" else "timeout"
    limit = min(binding.timeout_seconds, request_timeout)
    default = min(10.0, limit) if setting == "duration" else min(30.0, limit)
    value = parameters.get(setting, default)
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= limit:
        raise ValueError(f"serial {setting} must be positive and within the {limit}-second operation limit")


def _is_stable_serial_path(value: Any) -> bool:
    if not isinstance(value, str) or not value.startswith(_STABLE_SERIAL_PREFIX):
        return False
    identifier = value[len(_STABLE_SERIAL_PREFIX) :]
    return bool(identifier and identifier not in {".", ".."} and not any(char in identifier for char in "/\\\x00\r\n"))


def _validation_environment(value: Any) -> ValidationEnvironment:
    try:
        return ValidationEnvironment(value)
    except (TypeError, ValueError):
        return ValidationEnvironment.HOST


def _risk_at_least(declared: RiskLevel, legacy: Any) -> RiskLevel:
    candidate = _LEGACY_RISK.get(legacy)
    if candidate is None or _RISK_ORDER[candidate] <= _RISK_ORDER[declared]:
        return declared
    return candidate


def _legacy_confirmation_token(action: str, target: str) -> str:
    """Satisfy the legacy gate only after trusted SDK authorization succeeds."""
    return sha256(f"{action}|{target}".encode()).hexdigest()[:8]


class LegacyMCUBackend:
    """Execute the existing MCU CLIs as a compatibility backend.

    Hardware-affecting actions require a trusted SDK authorizer. The legacy tools' local
    confirmation tokens are only compatibility gates and are never accepted from callers.
    """

    descriptor = BackendDescriptor(
        name="mcu.tools",
        version="1.0",
        track=PlatformTrack.MCU,
        operations=frozenset(_BINDINGS) - _UNAVAILABLE_OPERATIONS,
    )

    def __init__(
        self,
        workspace: str | Path,
        *,
        executor: ProcessExecutor | None = None,
        authorizer: MCUOperationAuthorizer | None = None,
        max_output_bytes: int = 200_000,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve()
        if not self.workspace.is_dir():
            raise ValueError("MCU backend workspace must be an existing directory")
        if type(max_output_bytes) is not int or not 1 <= max_output_bytes <= MAX_OUTPUT_BYTES:
            raise ValueError(f"max_output_bytes must be between 1 and {MAX_OUTPUT_BYTES}")
        self.executor = executor or ProcessExecutor()
        self.authorizer = authorizer
        self.max_output_bytes = max_output_bytes

    def execute(self, request: OperationRequest) -> OperationResult:
        return self.execute_with_context(request)

    def execute_with_context(
        self, request: OperationRequest, *, cancellation: Event | None = None
    ) -> OperationResult:
        try:
            operation = PlatformOperation(request.operation)
            binding = _BINDINGS[operation]
        except (ValueError, KeyError):
            return self._error_result(
                request,
                RiskLevel.R0,
                OperationErrorCode.UNSUPPORTED,
                f"MCU tools do not implement operation {request.operation!r}",
                OperationStatus.UNAVAILABLE,
            )
        if cancellation is not None and cancellation.is_set():
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.CANCELLED,
                "operation cancelled before execution; no MCU tool was started",
                OperationStatus.CANCELLED,
                details={"side_effect_state": "not_started"},
            )
        if request.backend not in (None, self.descriptor.name):
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.TARGET_MISMATCH,
                "request selects a different backend",
                OperationStatus.DENIED,
            )
        if operation in _UNAVAILABLE_OPERATIONS:
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.UNSUPPORTED,
                "deployment is unavailable until approval is bound to a sealed artifact snapshot",
                OperationStatus.UNAVAILABLE,
            )
        unexpected = sorted(set(request.parameters) - binding.parameters)
        if unexpected:
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.INVALID_REQUEST,
                f"unsupported parameter(s): {', '.join(unexpected)}",
                OperationStatus.DENIED,
            )
        if binding.tool == "probe" and operation in _PROBE_OPERATIONS:
            try:
                require_debug_action(request.parameters.get("backend"), binding.action)
            except UnknownDebugAdapterError as error:
                return self._error_result(
                    request,
                    binding.risk,
                    OperationErrorCode.INVALID_REQUEST,
                    str(error),
                    OperationStatus.DENIED,
                )
            except UnsupportedDebugActionError as error:
                return self._error_result(
                    request,
                    binding.risk,
                    OperationErrorCode.UNSUPPORTED,
                    str(error),
                    OperationStatus.UNAVAILABLE,
                )
        target_error = self._validate_target(request, operation)
        if target_error:
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.TARGET_MISMATCH,
                target_error,
                OperationStatus.DENIED,
            )
        try:
            parameters = dict(request.parameters)
            detection: MCUBuildDetection | None = None
            build_backend: str | None = None
            if operation in _BUILD_SYSTEM_OPERATIONS:
                detection = detect_mcu_build_systems(self.workspace)
                configured_backend = self._configured_build_backend(parameters)
                try:
                    build_backend = select_mcu_build_backend(detection, configured_backend)
                except ValueError as error:
                    no_candidates = not detection.candidates
                    return self._error_result(
                        request,
                        binding.risk,
                        OperationErrorCode.UNSUPPORTED if no_candidates else OperationErrorCode.INVALID_REQUEST,
                        str(error),
                        OperationStatus.UNAVAILABLE if no_candidates else OperationStatus.DENIED,
                        details={"build_detection": detection.to_details()},
                    )
                parameters["backend"] = build_backend
            if operation in {PlatformOperation.DETECT, PlatformOperation.INSPECT}:
                assert detection is not None and build_backend is not None
                details = detection.to_details()
                details["backend"] = build_backend
                return OperationResult(
                    operation_id=request.operation_id,
                    operation=request.operation,
                    status=OperationStatus.SUCCESS,
                    risk=RiskLevel.R0,
                    target=request.target,
                    backend=self.descriptor.name,
                    validated_on=ValidationEnvironment.HOST,
                    duration_ms=0,
                    details=details,
                )
            if operation in {PlatformOperation.BUILD, PlatformOperation.CLEAN}:
                parameters.update(
                    self._resolve_build_paths(
                        parameters,
                        require_app=operation is PlatformOperation.BUILD,
                    )
                )
            if binding.tool == "serial" and operation in _SERIAL_OPERATIONS:
                _validate_serial_operation(parameters, binding, request.timeout_seconds)
                parameters, authorization_parameters = _canonicalize_serial_parameters(
                    self.workspace, parameters, binding, request.timeout_seconds
                )
                request = _request_with_parameters(request, authorization_parameters)
            arguments = _validated_arguments(parameters, binding)
            timeout = request.parameters.get(
                "timeout", min(request.timeout_seconds, binding.timeout_seconds)
            )
            if binding.tool == "serial":
                if (
                    type(timeout) not in (int, float)
                    or not math.isfinite(timeout)
                    or not 0 < timeout <= request.timeout_seconds
                ):
                    raise ValueError("serial timeout must be positive, finite, and within the request timeout")
            elif type(timeout) is not int or not 1 <= timeout <= request.timeout_seconds:
                raise ValueError("parameter 'timeout' must be an integer within the request timeout")
            if timeout > binding.timeout_seconds:
                raise ValueError("parameter 'timeout' exceeds this MCU action's configured maximum")
        except (ValueError, TypeError, OSError, FileNotFoundError, ImportError, AttributeError) as error:
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.INVALID_REQUEST,
                str(error),
                OperationStatus.DENIED,
            )

        if _RISK_ORDER[binding.risk] >= _RISK_ORDER[RiskLevel.R2]:
            if self.authorizer is None:
                return self._approval_required(request, binding.risk)
            try:
                authorized = self.authorizer.authorize(request)
            except Exception:  # noqa: BLE001 - authorization failures must never reach a device
                authorized = False
            if authorized is not True:
                return self._approval_required(request, binding.risk)

        if binding.tool == "probe" and operation in _PROBE_OPERATIONS:
            token_target = f"{parameters['backend']}:{parameters['device']}:{parameters['serial']}"
            arguments.extend(("--confirm", _legacy_confirmation_token(binding.action, token_target)))
        elif binding.tool == "serial" and operation in _SERIAL_OPERATIONS:
            if operation is PlatformOperation.SERIAL_SEND:
                try:
                    approval = _issue_sdk_serial_approval(self.workspace, parameters)
                except Exception as error:  # noqa: BLE001 - approval failures must fail closed
                    return self._error_result(
                        request,
                        binding.risk,
                        OperationErrorCode.POLICY_DENIED,
                        f"serial approval could not be prepared: {error}",
                        OperationStatus.DENIED,
                        details={"side_effect_state": "not_started"},
                    )
                arguments.extend(("--confirm", approval))
            else:
                arguments.extend(
                    ("--confirm", _legacy_confirmation_token(binding.action, str(parameters["port"])))
                )
        elif operation is PlatformOperation.FLOW_OBSERVE:
            action = "wait-for" if parameters.get("pattern") else "capture"
            arguments.extend(
                ("--confirm", _legacy_confirmation_token(action, str(parameters["port"])))
            )
        try:
            if "--timeout" not in arguments and binding.tool in {"build", "probe", "flow"}:
                arguments.extend(("--timeout", str(timeout)))
            arguments.extend(("--workspace", str(self.workspace), "--json"))
            result = self._invoke(request, binding, arguments, timeout, cancellation)
            return (
                self._attach_build_detection(result, detection, build_backend)
                if detection is not None
                else result
            )
        except (ValueError, OSError, FileNotFoundError) as error:
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.INVALID_REQUEST,
                str(error),
                OperationStatus.DENIED,
            )

    def _validate_target(self, request: OperationRequest, operation: PlatformOperation) -> str | None:
        if operation in _PROBE_OPERATIONS:
            if request.target is None:
                return "probe operation requires an explicit target identity"
            device = request.parameters.get("device")
            if not isinstance(device, str) or not device:
                return "probe operation requires an explicit device model/name parameter"
            serial = request.parameters.get("serial")
            if not isinstance(serial, str) or not serial:
                return "probe operation requires an explicit probe serial parameter"
            if request.target.model != device:
                return "probe device model must match the validated target model"
            if not self._target_matches(request.target, serial):
                return "probe serial must match the validated target identity"
            backend = request.parameters.get("backend")
            if backend not in {"jlink", "openocd", "probe-rs", "pyocd"}:
                return "probe operation requires an explicit supported backend"
        if operation in _SERIAL_OPERATIONS:
            if request.target is None:
                return "serial operation requires an explicit target identity"
            port = request.parameters.get("port")
            if not isinstance(port, str) or not _is_stable_serial_path(port):
                return "serial operation requires a stable /dev/serial/by-id path"
            if not self._target_matches(request.target, port):
                return "serial stable ID must match the validated target identity"
        if operation in _FLOW_TARGET_OPERATIONS:
            if request.target is None:
                return "flow operation requires an explicit target identity"
            if (
                operation in {PlatformOperation.FLOW_BUILD_FLASH, PlatformOperation.FLOW_VERIFY}
                and (not request.parameters.get("board") or not request.parameters.get("serial_no"))
            ):
                return "flow deployment requires explicit board and probe serial parameters"
            if (
                operation in {PlatformOperation.FLOW_BUILD_FLASH, PlatformOperation.FLOW_VERIFY}
                and not self._target_matches(request.target, str(request.parameters["serial_no"]))
            ):
                return "flow probe serial must match the validated target identity"
            if operation in {PlatformOperation.FLOW_VERIFY, PlatformOperation.FLOW_OBSERVE}:
                port = request.parameters.get("port")
                if not isinstance(port, str) or not _is_stable_serial_path(port):
                    return "flow observation requires a stable /dev/serial/by-id path"
                if not self._target_matches(request.target, port):
                    return "flow serial stable ID must match the validated target identity"
        return None


    def _resolve_build_paths(
        self,
        parameters: dict[str, Any],
        *,
        require_app: bool,
    ) -> dict[str, str]:
        project_values = self._read_project_build_values(".antness/project.json")
        state_values = self._read_project_build_values(".antness/state.json")
        resolved_paths: dict[str, str] = {}
        for key, parameter, default, must_exist in (
            ("app_dir", "app", ".", require_app),
            ("build_dir", "build_dir", "build", False),
        ):
            value = parameters.get(
                parameter,
                project_values.get(key, state_values.get(key, default)),
            )
            if not isinstance(value, str) or not value or "\x00" in value:
                raise ValueError(f"configured {key} must be a non-empty path string")
            candidate = Path(value)
            resolved = (candidate if candidate.is_absolute() else self.workspace / candidate).resolve(
                strict=must_exist
            )
            try:
                resolved.relative_to(self.workspace)
            except ValueError as error:
                raise ValueError(f"configured {key} escapes the selected workspace") from error
            if must_exist and not resolved.is_dir():
                raise ValueError(f"configured {key} must identify a workspace directory")
            resolved_paths[parameter] = str(resolved)
        return resolved_paths

    def _read_project_build_values(self, relative_path: str) -> dict[str, Any]:
        config_dir = self.workspace / ".antness"
        path = self.workspace / relative_path
        if config_dir.is_symlink() or path.is_symlink():
            raise ValueError(f"configuration path {relative_path} must not traverse a symlink")
        if not path.exists():
            return {}
        if not path.is_file() or path.stat().st_size > 1_000_000:
            raise ValueError(f"configuration file {relative_path} is not a bounded regular file")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"configuration file {relative_path} is invalid") from error
        if not isinstance(data, dict):
            raise TypeError(f"configuration file {relative_path} must contain an object")
        scoped_values = data.get("build", {})
        if not isinstance(scoped_values, dict):
            raise TypeError(f"build configuration in {relative_path} must contain an object")
        return {
            key: scoped_values[key] if key in scoped_values else data[key]
            for key in ("app_dir", "build_dir", "backend")
            if key in scoped_values or key in data
        }

    def _configured_build_backend(self, parameters: dict[str, Any]) -> str | None:
        project_values = self._read_project_build_values(".antness/project.json")
        state_values = self._read_project_build_values(".antness/state.json")
        configured = parameters.get(
            "backend",
            project_values.get("backend", state_values.get("backend")),
        )
        if configured is not None and not isinstance(configured, str):
            raise TypeError("configured MCU build backend must be a string")
        return configured

    @staticmethod
    def _attach_build_detection(
        result: OperationResult,
        detection: MCUBuildDetection | None,
        selected_backend: str | None,
    ) -> OperationResult:
        payload = result.model_dump()
        details = dict(result.details)
        detection_details = detection.to_details() if detection is not None else {}
        if selected_backend is not None:
            detection_details["backend"] = selected_backend
        details["build_detection"] = detection_details
        payload["details"] = details
        return OperationResult.model_validate(payload)

    @staticmethod
    def _target_matches(target: TargetIdentity, stable_id: str) -> bool:
        if target.serial_number is not None:
            return target.serial_number == stable_id
        return target.target_id == stable_id

    def _invoke(
        self,
        request: OperationRequest,
        binding: _ToolBinding,
        arguments: list[str],
        timeout: float,
        cancellation: Event | None = None,
    ) -> OperationResult:
        script = _tool_script(binding.tool)
        argv = [sys.executable, str(script), *arguments]
        process_timeout = min(
            float(request.timeout_seconds + 5),
            self._process_timeout(request, binding, timeout),
        )
        process = self.executor.execute(
            ProcessRequest(
                argv=argv,
                cwd=self.workspace,
                timeout_seconds=process_timeout,
                max_output_bytes=self.max_output_bytes,
                cancellation=cancellation,
            )
        )

        if process.status in {ProcessStatus.NOT_FOUND, ProcessStatus.PERMISSION_DENIED, ProcessStatus.LAUNCH_ERROR}:
            error_codes = {
                ProcessErrorCode.DEPENDENCY_MISSING: OperationErrorCode.DEPENDENCY_MISSING,
                ProcessErrorCode.PERMISSION_DENIED: OperationErrorCode.POLICY_DENIED,
                ProcessErrorCode.EXECUTION_FAILED: OperationErrorCode.EXECUTION_FAILED,
            }
            error_code = error_codes.get(process.error_code, OperationErrorCode.INTERNAL) \
                if process.error_code is not None else OperationErrorCode.INTERNAL
            return self._error_result(
                request,
                binding.risk,
                error_code,
                process.error_message or "MCU tool could not be started",
                OperationStatus.UNAVAILABLE if process.status is ProcessStatus.NOT_FOUND else OperationStatus.FAILED,
                exit_code=process.exit_code,
                duration_ms=process.duration_ms,
                details={"side_effect_state": process.side_effect_state},
            )
        if process.status in {ProcessStatus.TIMED_OUT, ProcessStatus.CANCELLED}:
            code = OperationErrorCode.TIMEOUT if process.status is ProcessStatus.TIMED_OUT else OperationErrorCode.CANCELLED
            status = OperationStatus.TIMED_OUT if process.status is ProcessStatus.TIMED_OUT else OperationStatus.CANCELLED
            return self._error_result(
                request,
                binding.risk,
                code,
                process.error_message or f"MCU {binding.tool} operation {binding.action} did not finish",
                status,
                exit_code=process.exit_code,
                duration_ms=process.duration_ms,
                details={
                    "side_effect_state": process.side_effect_state,
                    "process_termination_confirmed": process.process_termination_confirmed,
                },
            )
        try:
            legacy_result = json.loads(process.stdout)
        except (json.JSONDecodeError, TypeError):
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.EXECUTION_FAILED,
                "MCU tool returned invalid JSON",
                OperationStatus.FAILED,
                exit_code=process.exit_code,
                duration_ms=process.duration_ms,
                details={"stdout": process.stdout[-8_000:], "stderr": process.stderr[-8_000:]},
            )
        if not isinstance(legacy_result, dict):
            return self._error_result(
                request,
                binding.risk,
                OperationErrorCode.EXECUTION_FAILED,
                "MCU tool result must be a JSON object",
                OperationStatus.FAILED,
                exit_code=process.exit_code,
                duration_ms=process.duration_ms,
            )
        return self._convert_result(request, binding, legacy_result, process)

    def _approval_required(self, request: OperationRequest, risk: RiskLevel) -> OperationResult:
        return self._error_result(
            request,
            risk,
            OperationErrorCode.APPROVAL_REQUIRED,
            "operation requires explicit authorization from the trusted SDK approval channel",
            OperationStatus.PENDING,
        )

    def _process_timeout(
        self,
        request: OperationRequest,
        binding: _ToolBinding,
        timeout: float,
    ) -> float:
        parameters = request.parameters
        if binding.tool == "serial":
            duration = parameters.get("duration", 10.0)
            action_timeout = parameters.get("timeout", 30.0)
            return max(float(duration), float(action_timeout)) + 5
        if binding.tool == "flow":
            observe_timeout = float(parameters.get("observe_timeout", 30.0))
            stage_timeout = int(parameters.get("timeout", timeout))
            if binding.action in {"build-flash", "verify"}:
                return min(86_400.0, stage_timeout * (3 if binding.action == "verify" else 2) + observe_timeout + 10)
            if binding.action == "observe":
                return observe_timeout + 35
        return float(timeout + 5)

    def _convert_result(
        self,
        request: OperationRequest,
        binding: _ToolBinding,
        legacy: dict[str, Any],
        process: ProcessResult,
    ) -> OperationResult:
        legacy_status = legacy.get("status")
        statuses = {
            "ok": OperationStatus.SUCCESS,
            "confirmation_required": OperationStatus.PENDING,
            "blocked": OperationStatus.DENIED,
        }
        status = statuses.get(legacy_status, OperationStatus.FAILED) \
            if isinstance(legacy_status, str) else OperationStatus.FAILED
        expected_exit = (
            {"ok": 0, "confirmation_required": 3, "blocked": 4, "error": 1}.get(legacy_status)
            if isinstance(legacy_status, str)
            else None
        )
        if (
            expected_exit is None
            or process.exit_code != expected_exit
            or (legacy_status == "ok" and process.status is not ProcessStatus.SUCCESS)
        ):
            status = OperationStatus.FAILED
        risk = _risk_at_least(binding.risk, legacy.get("risk"))
        errors: tuple[OperationError, ...] = ()
        if status is not OperationStatus.SUCCESS:
            code = {
                OperationStatus.PENDING: OperationErrorCode.APPROVAL_REQUIRED,
                OperationStatus.DENIED: OperationErrorCode.POLICY_DENIED,
            }.get(status, OperationErrorCode.EXECUTION_FAILED)
            message = legacy.get("summary")
            if not isinstance(message, str) or not message:
                message = f"MCU {binding.tool} {binding.action} failed"
            if expected_exit is None or process.exit_code != expected_exit:
                message = "MCU tool result status and process exit code disagree"
            errors = (OperationError(code=code, message=message, retryable=False),)
        details = dict(legacy)
        details["legacy_tool"] = binding.tool
        details["legacy_action"] = binding.action
        details["process_status"] = process.status.value
        details["process_termination_confirmed"] = process.process_termination_confirmed
        artifacts: tuple[Artifact, ...] = ()
        raw_warnings = legacy.get("warnings", ())
        warnings = [item for item in raw_warnings if isinstance(item, str)] \
            if isinstance(raw_warnings, (list, tuple)) else []
        if status is OperationStatus.SUCCESS and binding.tool == "build" and binding.action == "build":
            artifacts, artifact_warnings = self._artifacts(request, legacy.get("details", {}))
            warnings.extend(artifact_warnings)
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=status,
            risk=risk,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=_validation_environment(legacy.get("validated_on", "host")),
            duration_ms=process.duration_ms,
            artifacts=artifacts,
            details=details,
            warnings=tuple(warnings),
            errors=errors,
            exit_code=process.exit_code,
        )

    def _artifacts(
        self,
        request: OperationRequest,
        details: Any,
    ) -> tuple[tuple[Artifact, ...], list[str]]:
        if not isinstance(details, dict) or not isinstance(details.get("artifacts", []), list):
            return (), ["legacy build result did not provide a valid artifact list"]
        artifacts: list[Artifact] = []
        warnings: list[str] = []
        registry = ArtifactRegistry(self.workspace)
        for item in details.get("artifacts", [])[:20]:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                warnings.append("ignored malformed artifact metadata from legacy build tool")
                continue
            try:
                artifacts.append(
                    registry.register(
                        item["path"],
                        artifact_type=Path(item["path"]).suffix.lstrip(".").lower() or "unknown",
                        producing_operation_id=request.operation_id,
                        target=request.target,
                        toolchain=str(details.get("backend") or "unknown"),
                    )
                )
            except (ArtifactRegistryError, OSError, TypeError, ValueError) as error:
                warnings.append(f"ignored unsafe or unavailable artifact {item['path']!r}: {error}")
        return tuple(artifacts), warnings

    def _error_result(
        self,
        request: OperationRequest,
        risk: RiskLevel,
        code: OperationErrorCode,
        message: str,
        status: OperationStatus,
        *,
        exit_code: int | None = None,
        duration_ms: int = 0,
        details: dict[str, Any] | None = None,
    ) -> OperationResult:
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=status,
            risk=risk,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=duration_ms,
            details=details or {},
            errors=(OperationError(code=code, message=message),),
            exit_code=exit_code,
        )
