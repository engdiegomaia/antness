"""Immutable registration of trusted, versioned operation capabilities."""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from hashlib import sha256
from types import MappingProxyType

from antness.core.models import Capability, RiskLevel


@dataclass(frozen=True, slots=True)
class RiskCondition:
    """Elevate a capability's base risk when a validated parameter matches."""

    parameter: str
    expected_value: str | int | bool
    risk: RiskLevel

    def __post_init__(self) -> None:
        if not self.parameter or self.parameter.strip() != self.parameter:
            raise ValueError("risk condition parameter must be a non-empty exact name")
        if type(self.expected_value) not in (str, int, bool):
            raise TypeError("risk condition value must be a string, integer, or boolean")
        if not isinstance(self.risk, RiskLevel):
            raise TypeError("risk condition must use a validated RiskLevel")


@dataclass(frozen=True, slots=True)
class OperationDefinition:
    """Trusted parameter and target constraints for a registered capability."""

    capability: Capability
    required_parameters: frozenset[str] = frozenset()
    allowed_parameters: frozenset[str] = frozenset()
    parameter_types: Mapping[str, type] = field(default_factory=dict)
    parameter_values: Mapping[str, frozenset[str | int | bool]] = field(default_factory=dict)
    risk_conditions: tuple[RiskCondition, ...] = ()
    target_required: bool | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.capability, Capability):
            raise TypeError("operation definition requires a validated Capability")
        required = frozenset(self.required_parameters)
        allowed = frozenset(self.allowed_parameters)
        if not required.issubset(allowed):
            raise ValueError("required parameters must be allowed parameters")
        types = dict(self.parameter_types)
        values = {name: frozenset(items) for name, items in self.parameter_values.items()}
        conditions = tuple(self.risk_conditions)
        if not set(types).issubset(allowed) or not set(values).issubset(allowed):
            raise ValueError("parameter constraints must reference allowed parameters")
        if any(not isinstance(item, RiskCondition) for item in conditions):
            raise TypeError("risk_conditions must contain RiskCondition values")
        if any(condition.parameter not in allowed for condition in conditions):
            raise ValueError("risk conditions must reference allowed parameters")
        if any(not isinstance(name, str) or not name for name in allowed):
            raise ValueError("allowed parameter names must be non-empty strings")
        if any(not isinstance(value_type, type) for value_type in types.values()):
            raise TypeError("parameter type constraints must use concrete Python types")
        if any(
            type(value) not in (str, int, bool)
            for allowed_values in values.values()
            for value in allowed_values
        ):
            raise TypeError("parameter value constraints must use strings, integers, or booleans")
        if self.target_required is not None and type(self.target_required) is not bool:
            raise TypeError("target_required must be a boolean when specified")
        object.__setattr__(self, "required_parameters", required)
        object.__setattr__(self, "allowed_parameters", allowed)
        object.__setattr__(self, "parameter_types", MappingProxyType(types))
        object.__setattr__(self, "parameter_values", MappingProxyType(values))
        object.__setattr__(self, "risk_conditions", conditions)


class CapabilityRegistryError(ValueError):
    """The trusted capability set is ambiguous or invalid."""


class UnknownCapabilityError(CapabilityRegistryError):
    """No trusted capability is registered for an operation name."""


class CapabilityRegistry:
    """Read-only operation index over definitions supplied by trusted SDK code."""

    __slots__ = ("_definitions", "policy_revision")
    _definitions: Mapping[str, OperationDefinition]
    policy_revision: str

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("CapabilityRegistry is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("CapabilityRegistry is immutable")

    def __init__(self, definitions: tuple[OperationDefinition, ...] | list[OperationDefinition]):
        by_operation: dict[str, OperationDefinition] = {}
        for definition in definitions:
            if not isinstance(definition, OperationDefinition):
                raise TypeError("registry entries must be OperationDefinition values")
            for operation in definition.capability.operations:
                if operation in by_operation:
                    raise CapabilityRegistryError(f"duplicate operation registration: {operation}")
                by_operation[operation] = definition
        definitions_by_operation = MappingProxyType(by_operation)
        revision_data = [
            {
                "operation": operation,
                "capability": {
                    **definition.capability.model_dump(mode="json"),
                    "operations": sorted(definition.capability.operations),
                },
                "required_parameters": sorted(definition.required_parameters),
                "allowed_parameters": sorted(definition.allowed_parameters),
                "parameter_types": {
                    name: value_type.__name__
                    for name, value_type in sorted(definition.parameter_types.items())
                },
                "parameter_values": {
                    name: sorted(
                        values,
                        key=lambda value: (type(value).__name__, repr(value)),
                    )
                    for name, values in sorted(definition.parameter_values.items())
                },
                "risk_conditions": [
                    {
                        "parameter": condition.parameter,
                        "expected_value": condition.expected_value,
                        "risk": condition.risk.value,
                    }
                    for condition in sorted(
                        definition.risk_conditions,
                        key=lambda item: (item.parameter, type(item.expected_value).__name__, repr(item.expected_value), item.risk.value),
                    )
                ],
                "target_required": definition.target_required,
            }
            for operation, definition in sorted(definitions_by_operation.items())
        ]
        canonical = json.dumps(revision_data, sort_keys=True, separators=(",", ":"))
        object.__setattr__(self, "_definitions", definitions_by_operation)
        object.__setattr__(self, "policy_revision", f"sha256:{sha256(canonical.encode('utf-8')).hexdigest()}")

    @property
    def operations(self) -> tuple[str, ...]:
        return tuple(sorted(self._definitions))

    def definition_for(self, operation: str) -> OperationDefinition:
        try:
            return self._definitions[operation]
        except KeyError as error:
            raise UnknownCapabilityError(f"unregistered operation: {operation!r}") from error
