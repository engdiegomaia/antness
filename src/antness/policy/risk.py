"""Deterministic risk classification from trusted capabilities and validated input."""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from antness.core.models import OperationRequest, RiskLevel
from antness.core.registry import CapabilityRegistry, OperationDefinition

MAX_PARAMETER_DEPTH = 32
MAX_PARAMETER_NODES = 10_000
MAX_PARAMETER_BYTES = 1_000_000
_RISK_ORDER = {level: index for index, level in enumerate(RiskLevel)}


class RiskClassificationError(ValueError):
    """An operation cannot be classified safely."""


class InvalidOperationParametersError(RiskClassificationError):
    """Parameters do not meet the registered operation contract."""


class TargetRequiredError(RiskClassificationError):
    """The classified operation requires a validated target identity."""


@dataclass(frozen=True, slots=True)
class RiskClassification:
    operation: str
    capability_name: str
    capability_version: str
    risk: RiskLevel
    policy_revision: str
    target_id: str | None
    parameters_sha256: str


def _parameter_size(value: Any, *, path: str, depth: int, active: set[int], budget: list[int]) -> None:
    if depth > MAX_PARAMETER_DEPTH:
        raise InvalidOperationParametersError("operation parameters exceed maximum nesting depth")
    budget[0] += 1
    if budget[0] > MAX_PARAMETER_NODES:
        raise InvalidOperationParametersError("operation parameters exceed maximum item count")
    if value is None or type(value) is bool:
        budget[1] += 4
    elif type(value) is int:
        try:
            budget[1] += len(str(value))
        except ValueError as error:
            raise InvalidOperationParametersError("operation integer parameter is too large") from error
    elif type(value) is float:
        if not math.isfinite(value):
            raise InvalidOperationParametersError(f"operation parameter {path!r} is not finite")
        budget[1] += 24
    elif isinstance(value, str):
        try:
            budget[1] += len(value.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise InvalidOperationParametersError(f"operation parameter {path!r} is not valid UTF-8") from error
    elif isinstance(value, Mapping):
        identity = id(value)
        if identity in active:
            raise InvalidOperationParametersError("operation parameters cannot contain cycles")
        active.add(identity)
        try:
            for key, child in value.items():
                if not isinstance(key, str):
                    raise InvalidOperationParametersError("operation parameter object keys must be strings")
                try:
                    budget[1] += len(key.encode("utf-8")) + 3
                except UnicodeEncodeError as error:
                    raise InvalidOperationParametersError("operation parameter key is not valid UTF-8") from error
                _parameter_size(child, path=f"{path}.{key}", depth=depth + 1, active=active, budget=budget)
        finally:
            active.remove(identity)
    elif isinstance(value, (list, tuple)):
        identity = id(value)
        if identity in active:
            raise InvalidOperationParametersError("operation parameters cannot contain cycles")
        active.add(identity)
        try:
            for index, child in enumerate(value):
                _parameter_size(child, path=f"{path}[{index}]", depth=depth + 1, active=active, budget=budget)
        finally:
            active.remove(identity)
    else:
        raise InvalidOperationParametersError(
            f"operation parameter {path!r} has unsupported type {type(value).__name__}"
        )
    if budget[1] > MAX_PARAMETER_BYTES:
        raise InvalidOperationParametersError("operation parameters exceed maximum encoded size")


def classify_parameters(parameters: Mapping[str, Any]) -> str:
    """Validate bounded JSON-compatible parameters and return canonical SHA-256."""
    if not isinstance(parameters, Mapping):
        raise InvalidOperationParametersError("operation parameters must be an object")
    _parameter_size(parameters, path="$", depth=0, active=set(), budget=[0, 0])
    try:
        canonical = json.dumps(
            parameters,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        encoded = canonical.encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError) as error:
        raise InvalidOperationParametersError("operation parameters cannot be canonicalized") from error
    if len(encoded) > MAX_PARAMETER_BYTES:
        raise InvalidOperationParametersError("operation parameters exceed maximum encoded size")
    return sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class RiskEngine:
    """Classify operations from an immutable, trusted registry; never authorize them."""

    registry: CapabilityRegistry

    def __post_init__(self) -> None:
        if not isinstance(self.registry, CapabilityRegistry):
            raise TypeError("RiskEngine requires an immutable CapabilityRegistry")

    @staticmethod
    def _validate_registered_parameters(
        definition: OperationDefinition, parameters: Mapping[str, Any]
    ) -> None:
        keys = set(parameters)
        missing = definition.required_parameters - keys
        extra = keys - definition.allowed_parameters
        if missing:
            raise InvalidOperationParametersError(
                f"missing required operation parameter(s): {', '.join(sorted(missing))}"
            )
        if extra:
            raise InvalidOperationParametersError(
                f"unrecognized operation parameter(s): {', '.join(sorted(extra))}"
            )
        for name, expected_type in definition.parameter_types.items():
            if name in parameters and type(parameters[name]) is not expected_type:
                raise InvalidOperationParametersError(
                    f"operation parameter {name!r} must be {expected_type.__name__}"
                )
        for name, allowed in definition.parameter_values.items():
            if name in parameters and not any(
                type(parameters[name]) is type(value) and parameters[name] == value
                for value in allowed
            ):
                raise InvalidOperationParametersError(
                    f"operation parameter {name!r} has an unsupported value"
                )

    def classify(self, request: OperationRequest) -> RiskClassification:
        """Return registered risk and canonical parameter provenance for a request."""
        if not isinstance(request, OperationRequest):
            raise TypeError("risk classification requires a validated OperationRequest")
        definition = self.registry.definition_for(request.operation)
        parameters = request.parameters
        self._validate_registered_parameters(definition, parameters)
        parameters_hash = classify_parameters(parameters)
        risk = definition.capability.risk
        for condition in definition.risk_conditions:
            value = parameters.get(condition.parameter)
            if (
                type(value) is type(condition.expected_value)
                and value == condition.expected_value
                and _RISK_ORDER[condition.risk] > _RISK_ORDER[risk]
            ):
                risk = condition.risk
        requires_target = _RISK_ORDER[risk] >= _RISK_ORDER[RiskLevel.R2]
        if definition.target_required is True:
            requires_target = True
        if requires_target and request.target is None:
            raise TargetRequiredError(f"operation {request.operation!r} requires a validated target")
        return RiskClassification(
            operation=request.operation,
            capability_name=definition.capability.name,
            capability_version=definition.capability.version,
            risk=risk,
            policy_revision=self.registry.policy_revision,
            target_id=request.target.target_id if request.target is not None else None,
            parameters_sha256=parameters_hash,
        )
