"""Plan-only declarative contracts for bounded hardware test scenarios."""

from __future__ import annotations

import math
from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel, RiskLevel
from antness.hardware.instruments import InstrumentOperation

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_MAX_SCENARIO_ITEMS = 64
_MAX_EVIDENCE_REQUIREMENTS = 32


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


ScenarioIdentifier = Annotated[str, Field(min_length=1, max_length=128, pattern=_IDENTIFIER)]
ScenarioInputValue = str | bool | int | float


class ScenarioPrecondition(ContractModel):
    """A declarative fact that must be checked before a scenario can run."""

    kind: Literal["target", "instrument", "simulator", "reservation"]
    resource_id: ScenarioIdentifier
    expected: str = Field(min_length=1, max_length=256)


class ScenarioInput(ContractModel):
    """One typed instrument setting or stimulus; it is never executed by this module."""

    input_id: ScenarioIdentifier
    instrument_id: ScenarioIdentifier
    operation: Literal[InstrumentOperation.CONFIGURE, InstrumentOperation.STIMULATE]
    value: ScenarioInputValue
    unit: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_scalar_value(self) -> Self:
        if isinstance(self.value, str) and len(self.value.encode("utf-8")) > 4096:
            raise ValueError("scenario input string exceeds 4096 UTF-8 bytes")
        if type(self.value) is int and abs(self.value) > 2**63 - 1:
            raise ValueError("scenario input integer exceeds signed 64-bit range")
        if type(self.value) is float and not math.isfinite(self.value):
            raise ValueError("scenario input number must be finite")
        return self


class ScenarioTolerance(ContractModel):
    """An exact, absolute, or relative acceptance tolerance for one named result."""

    subject: ScenarioIdentifier
    mode: Literal["exact", "absolute", "relative"]
    value: float = Field(ge=0, le=1_000_000_000_000)
    unit: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_mode_value(self) -> Self:
        if not math.isfinite(self.value):
            raise ValueError("scenario tolerance must be finite")
        if self.mode == "exact" and self.value != 0:
            raise ValueError("exact scenario tolerance must be zero")
        if self.mode == "relative" and self.value > 1:
            raise ValueError("relative scenario tolerance must not exceed one")
        return self


class ScenarioCleanupAction(ContractModel):
    """One fixed cleanup action; arbitrary commands and scripts are not supported."""

    action: Literal["deassert_stimulus", "release_reservation", "close_instrument"]
    resource_id: ScenarioIdentifier


class ScenarioEvidenceRequirement(ContractModel):
    """A named evidence class the future runner must collect for a scenario."""

    kind: Literal["simulation", "instrument_measurement", "console", "artifact"]
    source_id: ScenarioIdentifier | None = None
    required: bool = True


class TestScenario(ContractModel):
    """Immutable declarative scenario definition; validation never performs actions."""

    scenario_id: ScenarioIdentifier
    scenario_version: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1024)
    target_id: ScenarioIdentifier | None = None
    preconditions: Annotated[tuple[ScenarioPrecondition, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=_MAX_SCENARIO_ITEMS
    )
    inputs: Annotated[tuple[ScenarioInput, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=_MAX_SCENARIO_ITEMS
    )
    tolerances: Annotated[tuple[ScenarioTolerance, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=_MAX_SCENARIO_ITEMS
    )
    cleanup: Annotated[tuple[ScenarioCleanupAction, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=_MAX_SCENARIO_ITEMS
    )
    evidence: Annotated[tuple[ScenarioEvidenceRequirement, ...], BeforeValidator(_as_tuple)] = (
        Field(default=(), max_length=_MAX_EVIDENCE_REQUIREMENTS)
    )

    @model_validator(mode="after")
    def validate_scenario(self) -> Self:
        precondition_keys = [(item.kind, item.resource_id) for item in self.preconditions]
        if len(precondition_keys) != len(set(precondition_keys)):
            raise ValueError("scenario preconditions must be unique by kind and resource")
        input_ids = [item.input_id for item in self.inputs]
        if len(input_ids) != len(set(input_ids)):
            raise ValueError("scenario input IDs must be unique")
        tolerance_subjects = [item.subject for item in self.tolerances]
        if len(tolerance_subjects) != len(set(tolerance_subjects)):
            raise ValueError("scenario tolerance subjects must be unique")
        cleanup_keys = [(item.action, item.resource_id) for item in self.cleanup]
        if len(cleanup_keys) != len(set(cleanup_keys)):
            raise ValueError("scenario cleanup actions must be unique by action and resource")
        evidence_keys = [(item.kind, item.source_id) for item in self.evidence]
        if len(evidence_keys) != len(set(evidence_keys)):
            raise ValueError("scenario evidence requirements must be unique")

        if not self.inputs and not self.cleanup:
            return self
        if self.target_id is None:
            raise ValueError("scenarios with instrument operations require a target identity")
        preconditions = set(precondition_keys)
        required_preconditions = {("target", self.target_id)}
        instrument_ids = {item.instrument_id for item in self.inputs}
        instrument_ids.update(
            item.resource_id
            for item in self.cleanup
            if item.action in {"deassert_stimulus", "close_instrument"}
        )
        required_preconditions.update(("instrument", item) for item in instrument_ids)
        reservation_ids = {self.target_id} if self.inputs or self.cleanup else set()
        reservation_ids.update(
            item.resource_id for item in self.cleanup if item.action == "release_reservation"
        )
        required_preconditions.update(("reservation", item) for item in reservation_ids)
        if not required_preconditions.issubset(preconditions):
            raise ValueError(
                "scenario operations require matching target, instrument, and reservation preconditions"
            )
        if any(
            item.kind == "reservation"
            and item.resource_id in reservation_ids
            and item.expected.lower() != "active"
            for item in self.preconditions
        ):
            raise ValueError(
                "scenario reservation preconditions must require an active reservation"
            )

        stimulated = {
            item.instrument_id
            for item in self.inputs
            if item.operation is InstrumentOperation.STIMULATE
        }
        stimulated.update(
            item.resource_id for item in self.cleanup if item.action == "deassert_stimulus"
        )
        cleanup_actions = {(item.action, item.resource_id) for item in self.cleanup}
        for instrument_id in stimulated:
            deassert_key = ("deassert_stimulus", instrument_id)
            if deassert_key not in cleanup_actions:
                raise ValueError("stimulus inputs require deassert_stimulus cleanup")
            close_key = ("close_instrument", instrument_id)
            if close_key in cleanup_actions and [
                item.action for item in self.cleanup if item.resource_id == instrument_id
            ].index("deassert_stimulus") > [
                item.action for item in self.cleanup if item.resource_id == instrument_id
            ].index("close_instrument"):
                raise ValueError("stimulus must be deasserted before its instrument is closed")
        for instrument_id in stimulated:
            if not any(
                item.kind == "instrument_measurement"
                and item.required
                and item.source_id == instrument_id
                for item in self.evidence
            ):
                raise ValueError(
                    "stimulus inputs require measurement evidence from the stimulated instrument"
                )
        return self


def scenario_risk(scenario: TestScenario) -> RiskLevel:
    """Return the highest fixed Antness risk implied by the declarative inputs."""
    if not isinstance(scenario, TestScenario):
        raise TypeError("scenario risk classification requires a TestScenario")
    if any(item.operation is InstrumentOperation.STIMULATE for item in scenario.inputs) or any(
        item.action == "deassert_stimulus" for item in scenario.cleanup
    ):
        return RiskLevel.R3
    if scenario.inputs or scenario.cleanup:
        return RiskLevel.R2
    return RiskLevel.R0


def validate_test_scenario(scenario: TestScenario) -> TestScenario:
    """Validate and return a declarative scenario without executing any operation."""
    if not isinstance(scenario, TestScenario):
        raise TypeError("scenario validation requires a TestScenario")
    return scenario
