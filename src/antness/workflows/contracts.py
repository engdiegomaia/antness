"""Strict, bounded contracts for declarative workflow definitions."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel
from antness.core.registry import CapabilityRegistry, UnknownCapabilityError

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_MAX_WORKFLOW_BYTES = 1_048_576
_MAX_VALUE_BYTES = 65_536
_MAX_JSON_DEPTH = 16
_MAX_JSON_NODES = 4096

WorkflowValueType = Literal["string", "integer", "number", "boolean", "object", "array"]
def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


class WorkflowContractError(ValueError):
    """A workflow definition or runtime value violates its contract."""


class WorkflowInput(ContractModel):
    """A named, typed workflow input with an explicit encoded-size limit."""

    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    value_type: WorkflowValueType
    required: bool = True
    max_bytes: int = Field(default=_MAX_VALUE_BYTES, ge=1, le=_MAX_VALUE_BYTES)


class WorkflowCapabilityReference(ContractModel):
    """Exact trusted capability identity required by one step."""

    name: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER.pattern)
    version: str = Field(min_length=1, max_length=64)


class WorkflowResourceClaim(ContractModel):
    """A logical resource claim; scheduling semantics are applied by the engine."""

    name: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER.pattern)
    mode: Literal["shared", "exclusive"]
    target_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=_IDENTIFIER.pattern)


class WorkflowApprovalRequirement(ContractModel):
    """A declarative approval constraint that cannot itself grant approval."""

    mode: Literal["policy", "always"] = "policy"
    reason: str | None = Field(default=None, min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_reason(self) -> Self:
        if self.mode == "always" and self.reason is None:
            raise ValueError("always approval requires a reason")
        if self.mode == "policy" and self.reason is not None:
            raise ValueError("policy approval cannot declare an unconditional reason")
        return self


class WorkflowValueDeclaration(ContractModel):
    """A named typed output made available by a workflow step."""

    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    value_type: WorkflowValueType
    required: bool = True
    max_bytes: int = Field(default=_MAX_VALUE_BYTES, ge=1, le=_MAX_VALUE_BYTES)


class WorkflowStep(ContractModel):
    """Declarative operation reference and its inputs, dependencies, and claims."""

    step_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER.pattern)
    operation: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    capability: WorkflowCapabilityReference
    depends_on: Annotated[tuple[str, ...], BeforeValidator(_as_tuple)] = Field(default=(), max_length=128)
    inputs: Annotated[tuple[str, ...], BeforeValidator(_as_tuple)] = Field(default=(), max_length=128)
    resources: Annotated[
        tuple[WorkflowResourceClaim, ...], BeforeValidator(_as_tuple)
    ] = Field(default=(), max_length=64)
    approval: WorkflowApprovalRequirement = Field(default_factory=WorkflowApprovalRequirement)
    outputs: Annotated[
        tuple[WorkflowValueDeclaration, ...], BeforeValidator(_as_tuple)
    ] = Field(default=(), max_length=128)


class WorkflowOutput(ContractModel):
    """A workflow-level output bound to a declared step output."""

    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    source_step_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER.pattern)
    source_output_name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    value_type: WorkflowValueType
    required: bool = True
    max_bytes: int = Field(default=_MAX_VALUE_BYTES, ge=1, le=_MAX_VALUE_BYTES)


class WorkflowDefinition(ContractModel):
    """Versioned immutable workflow definition; it never executes operations."""

    workflow_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER.pattern)
    inputs: Annotated[tuple[WorkflowInput, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=128
    )
    steps: Annotated[tuple[WorkflowStep, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1, max_length=256
    )
    outputs: Annotated[tuple[WorkflowOutput, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=128
    )

    @model_validator(mode="after")
    def validate_references_and_size(self) -> Self:
        _require_unique((item.name for item in self.inputs), "workflow input names")
        _require_unique((item.step_id for item in self.steps), "step IDs")
        _require_unique((item.name for item in self.outputs), "workflow output names")

        inputs = {item.name for item in self.inputs}
        steps = {item.step_id: item for item in self.steps}
        for step in self.steps:
            if len(set(step.depends_on)) != len(step.depends_on):
                raise ValueError(f"step {step.step_id!r} has duplicate dependencies")
            if step.step_id in step.depends_on:
                raise ValueError(f"step {step.step_id!r} cannot depend on itself")
            missing_steps = set(step.depends_on) - steps.keys()
            if missing_steps:
                raise ValueError(f"step {step.step_id!r} references unknown step {min(missing_steps)!r}")
            if len(set(step.inputs)) != len(step.inputs):
                raise ValueError(f"step {step.step_id!r} has duplicate workflow inputs")
            unknown_inputs = set(step.inputs) - inputs
            if unknown_inputs:
                raise ValueError(
                    f"step {step.step_id!r} references unknown workflow input {min(unknown_inputs)!r}"
                )
            _require_unique((item.name for item in step.outputs), f"outputs for step {step.step_id!r}")
            resource_keys = [(item.name, item.target_id) for item in step.resources]
            if len(set(resource_keys)) != len(resource_keys):
                raise ValueError(f"step {step.step_id!r} has duplicate resource claims")

        self._validate_acyclic(steps)
        for output in self.outputs:
            source = steps.get(output.source_step_id)
            if source is None:
                raise ValueError(f"workflow output {output.name!r} references unknown step")
            declaration = next(
                (item for item in source.outputs if item.name == output.source_output_name), None
            )
            if declaration is None:
                raise ValueError(f"workflow output {output.name!r} references unknown step output")
            if declaration.value_type != output.value_type:
                raise ValueError(f"workflow output {output.name!r} output type differs from its source")
            if output.required and not declaration.required:
                raise ValueError(f"workflow output {output.name!r} is required but its source is optional")
            if output.max_bytes > declaration.max_bytes:
                raise ValueError(f"workflow output {output.name!r} byte limit exceeds its source")

        encoded = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > _MAX_WORKFLOW_BYTES:
            raise ValueError("workflow definition exceeds its encoded byte limit")
        return self

    @staticmethod
    def _validate_acyclic(steps: Mapping[str, WorkflowStep]) -> None:
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(step_id: str) -> None:
            if step_id in visiting:
                raise ValueError("workflow dependency cycle detected")
            if step_id in visited:
                return
            visiting.add(step_id)
            for dependency in steps[step_id].depends_on:
                visit(dependency)
            visiting.remove(step_id)
            visited.add(step_id)

        for step_id in steps:
            visit(step_id)

    def validate_inputs(self, values: Mapping[str, object]) -> dict[str, object]:
        """Validate and JSON-copy caller values without retaining mutable references."""
        return _validate_runtime_values(values, self.inputs, "input")

    def validate_outputs(self, values: Mapping[str, object]) -> dict[str, object]:
        """Validate and JSON-copy workflow results against declared outputs."""
        return _validate_runtime_values(values, self.outputs, "output")


class WorkflowSchemaValidator:
    """Cross-check workflow operation references against trusted SDK registrations."""

    __slots__ = ("_registry",)

    def __init__(self, registry: CapabilityRegistry) -> None:
        if not isinstance(registry, CapabilityRegistry):
            raise TypeError("workflow validation requires a trusted CapabilityRegistry")
        self._registry = registry

    def validate(self, workflow: WorkflowDefinition) -> WorkflowDefinition:
        if not isinstance(workflow, WorkflowDefinition):
            raise TypeError("workflow must be a validated WorkflowDefinition")
        for step in workflow.steps:
            try:
                registered = self._registry.definition_for(step.operation).capability
            except UnknownCapabilityError as error:
                raise WorkflowContractError(
                    f"step {step.step_id!r} operation {step.operation!r} is not registered"
                ) from error
            if (step.capability.name, step.capability.version) != (
                registered.name,
                registered.version,
            ):
                raise WorkflowContractError(
                    f"step {step.step_id!r} capability does not match registered capability"
                )
        return workflow


def _require_unique(values: Iterable[str], label: str) -> None:
    items = tuple(values)
    if len(set(items)) != len(items):
        raise ValueError(f"{label} must be unique")


def _validate_runtime_values(
    values: Mapping[str, object],
    declarations: Sequence[WorkflowInput | WorkflowOutput | WorkflowValueDeclaration],
    kind: str,
) -> dict[str, object]:
    if not isinstance(values, Mapping):
        raise WorkflowContractError(f"workflow {kind}s must be a mapping")
    if any(not isinstance(name, str) for name in values):
        raise WorkflowContractError(f"workflow {kind} names must be strings")
    declared = {item.name: item for item in declarations}
    unknown = set(values) - declared.keys()
    if unknown:
        raise WorkflowContractError(f"unknown workflow {kind} {min(unknown)!r}")
    missing = [name for name, declaration in declared.items() if declaration.required and name not in values]
    if missing:
        raise WorkflowContractError(f"required workflow {kind} {missing[0]!r} is missing")

    copied: dict[str, object] = {}
    aggregate_size = 0
    for name, value in values.items():
        declaration = declared[name]
        _validate_value_type(value, declaration.value_type, name)
        normalized = _normalize_json(value, name, declaration.max_bytes)
        try:
            encoded = json.dumps(
                normalized, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
        except (TypeError, ValueError, RecursionError) as error:
            raise WorkflowContractError(f"workflow value {name!r} is not JSON-compatible") from error
        size = len(encoded.encode("utf-8"))
        if size > declaration.max_bytes:
            raise WorkflowContractError(f"workflow value {name!r} exceeds its encoded byte limit")
        aggregate_size += size
        if aggregate_size > _MAX_WORKFLOW_BYTES:
            raise WorkflowContractError(f"aggregate workflow {kind} byte limit exceeded")
        copied[name] = json.loads(encoded)
    return copied


def _validate_value_type(value: object, value_type: WorkflowValueType, name: str) -> None:
    valid = {
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: type(item) is int,
        "number": lambda item: type(item) in (int, float),
        "boolean": lambda item: type(item) is bool,
        "object": lambda item: isinstance(item, Mapping)
        and all(isinstance(key, str) for key in item),
        "array": lambda item: isinstance(item, (list, tuple)),
    }[value_type](value)
    if not valid:
        raise WorkflowContractError(f"workflow value {name!r} does not match {value_type}")


def _normalize_json(value: object, name: str, max_bytes: int) -> object:
    remaining = [_MAX_JSON_NODES]

    def visit(item: object, depth: int) -> object:
        remaining[0] -= 1
        if remaining[0] < 0:
            raise WorkflowContractError(f"workflow value {name!r} exceeds its JSON node limit")
        if depth > _MAX_JSON_DEPTH:
            raise WorkflowContractError(f"workflow value {name!r} exceeds its JSON depth limit")
        if isinstance(item, str) and len(item) > max_bytes:
            raise WorkflowContractError(f"workflow value {name!r} exceeds its encoded byte limit")
        if type(item) is int and item.bit_length() > max_bytes * 4:
            raise WorkflowContractError(f"workflow value {name!r} exceeds its encoded byte limit")
        if isinstance(item, float) and not math.isfinite(item):
            raise WorkflowContractError(f"workflow value {name!r} contains a non-finite number")
        if isinstance(item, Mapping):
            copied: dict[str, object] = {}
            for key, child in item.items():
                if not isinstance(key, str):
                    raise WorkflowContractError(f"workflow value {name!r} has a non-string object key")
                if len(key) > max_bytes:
                    raise WorkflowContractError(f"workflow value {name!r} exceeds its encoded byte limit")
                copied[key] = visit(child, depth + 1)
            return copied
        elif isinstance(item, (list, tuple)):
            return [visit(child, depth + 1) for child in item]
        elif item is None or type(item) in (str, bool, int, float):
            return item
        else:
            raise WorkflowContractError(f"workflow value {name!r} is not JSON-compatible")

    return visit(value, 0)
