from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from antness.core.models import RiskLevel
from antness.hardware.instruments import InstrumentOperation
from antness.scenarios import (
    ScenarioCleanupAction,
    ScenarioEvidenceRequirement,
    ScenarioInput,
    ScenarioPrecondition,
    ScenarioTolerance,
    scenario_risk,
    validate_test_scenario,
)
from antness.scenarios import TestScenario as ScenarioDefinition


def stimulus_scenario(
    *, cleanup: tuple[ScenarioCleanupAction, ...] | None = None
) -> ScenarioDefinition:
    return ScenarioDefinition(
        scenario_id="rail-check",
        scenario_version="1",
        title="Check a regulated rail",
        target_id="board-1",
        preconditions=(
            ScenarioPrecondition(kind="target", resource_id="board-1", expected="configured"),
            ScenarioPrecondition(kind="instrument", resource_id="supply-1", expected="available"),
            ScenarioPrecondition(kind="reservation", resource_id="board-1", expected="active"),
        ),
        inputs=(
            ScenarioInput(
                input_id="set-voltage",
                instrument_id="supply-1",
                operation=InstrumentOperation.STIMULATE,
                value=3.3,
                unit="V",
            ),
        ),
        tolerances=(
            ScenarioTolerance(subject="rail-voltage", mode="absolute", value=0.1, unit="V"),
        ),
        cleanup=cleanup
        or (
            ScenarioCleanupAction(action="deassert_stimulus", resource_id="supply-1"),
            ScenarioCleanupAction(action="close_instrument", resource_id="supply-1"),
        ),
        evidence=(
            ScenarioEvidenceRequirement(kind="instrument_measurement", source_id="supply-1"),
        ),
    )


def test_scenario_contract_round_trips_and_reports_highest_fixed_risk() -> None:
    scenario = stimulus_scenario()

    assert validate_test_scenario(scenario) is scenario
    assert scenario.model_dump(mode="json")["scenario_id"] == "rail-check"
    assert scenario_risk(scenario) is RiskLevel.R3
    with pytest.raises(ValidationError):
        scenario.title = "changed"


def test_scenario_without_hardware_inputs_is_r0() -> None:
    scenario = ScenarioDefinition(scenario_id="sim-only", scenario_version="1", title="Static plan")

    assert scenario_risk(scenario) is RiskLevel.R0


def test_scenario_configuration_input_is_target_and_instrument_bound_r2() -> None:
    scenario = ScenarioDefinition(
        scenario_id="configure-meter",
        scenario_version="1",
        title="Configure meter",
        target_id="board-1",
        preconditions=(
            ScenarioPrecondition(kind="target", resource_id="board-1", expected="configured"),
            ScenarioPrecondition(kind="instrument", resource_id="meter-1", expected="available"),
            ScenarioPrecondition(kind="reservation", resource_id="board-1", expected="active"),
        ),
        inputs=(
            ScenarioInput(
                input_id="range",
                instrument_id="meter-1",
                operation=InstrumentOperation.CONFIGURE,
                value="auto",
            ),
        ),
        cleanup=(ScenarioCleanupAction(action="close_instrument", resource_id="meter-1"),),
        evidence=(ScenarioEvidenceRequirement(kind="instrument_measurement", source_id="meter-1"),),
    )

    assert scenario_risk(scenario) is RiskLevel.R2


@pytest.mark.parametrize(
    "changes",
    [
        {"target_id": None},
        {
            "preconditions": (
                ScenarioPrecondition(kind="target", resource_id="board-1", expected="configured"),
                ScenarioPrecondition(
                    kind="instrument", resource_id="supply-1", expected="available"
                ),
            )
        },
        {
            "preconditions": (
                ScenarioPrecondition(kind="target", resource_id="board-1", expected="configured"),
                ScenarioPrecondition(
                    kind="instrument", resource_id="supply-1", expected="available"
                ),
                ScenarioPrecondition(
                    kind="reservation", resource_id="board-1", expected="inactive"
                ),
            )
        },
        {"cleanup": (ScenarioCleanupAction(action="close_instrument", resource_id="supply-1"),)},
        {"evidence": (ScenarioEvidenceRequirement(kind="console"),)},
        {
            "evidence": (
                ScenarioEvidenceRequirement(kind="instrument_measurement", source_id="meter-1"),
            )
        },
    ],
)
def test_stimulus_scenario_rejects_missing_safety_declarations(changes: dict[str, object]) -> None:
    data = stimulus_scenario().model_dump()
    data.update(changes)

    with pytest.raises(ValidationError):
        ScenarioDefinition.model_validate(data)


def test_stimulus_cleanup_must_deassert_before_closing_instrument() -> None:
    cleanup = (
        ScenarioCleanupAction(action="close_instrument", resource_id="supply-1"),
        ScenarioCleanupAction(action="deassert_stimulus", resource_id="supply-1"),
    )

    with pytest.raises(ValidationError, match="before its instrument is closed"):
        stimulus_scenario(cleanup=cleanup)


def test_cleanup_only_stimulus_requires_bound_preconditions_and_has_r3_risk() -> None:
    scenario = ScenarioDefinition(
        scenario_id="cleanup-only",
        scenario_version="1",
        title="Deassert output after interrupted run",
        target_id="board-1",
        preconditions=(
            ScenarioPrecondition(kind="target", resource_id="board-1", expected="configured"),
            ScenarioPrecondition(kind="instrument", resource_id="supply-1", expected="available"),
            ScenarioPrecondition(kind="reservation", resource_id="board-1", expected="active"),
        ),
        cleanup=(ScenarioCleanupAction(action="deassert_stimulus", resource_id="supply-1"),),
        evidence=(
            ScenarioEvidenceRequirement(kind="instrument_measurement", source_id="supply-1"),
        ),
    )

    assert scenario_risk(scenario) is RiskLevel.R3

    with pytest.raises(ValidationError, match="target identity"):
        ScenarioDefinition(
            scenario_id="unsafe-cleanup",
            scenario_version="1",
            title="Unbound cleanup",
            cleanup=(ScenarioCleanupAction(action="deassert_stimulus", resource_id="supply-1"),),
        )

    with pytest.raises(ValidationError, match="reservation preconditions"):
        ScenarioDefinition(
            scenario_id="unreserved-cleanup",
            scenario_version="1",
            title="Cleanup without reservation",
            target_id="board-1",
            preconditions=(
                ScenarioPrecondition(kind="target", resource_id="board-1", expected="configured"),
                ScenarioPrecondition(
                    kind="instrument", resource_id="supply-1", expected="available"
                ),
            ),
            cleanup=(ScenarioCleanupAction(action="deassert_stimulus", resource_id="supply-1"),),
            evidence=(
                ScenarioEvidenceRequirement(kind="instrument_measurement", source_id="supply-1"),
            ),
        )


def test_scenario_rejects_duplicate_inputs_preconditions_tolerances_cleanup_and_evidence() -> None:
    base = stimulus_scenario()
    with pytest.raises(ValidationError, match="input IDs must be unique"):
        ScenarioDefinition.model_validate({**base.model_dump(), "inputs": base.inputs * 2})
    with pytest.raises(ValidationError, match="preconditions must be unique"):
        ScenarioDefinition.model_validate(
            {**base.model_dump(), "preconditions": base.preconditions * 2}
        )
    with pytest.raises(ValidationError, match="tolerance subjects must be unique"):
        ScenarioDefinition.model_validate({**base.model_dump(), "tolerances": base.tolerances * 2})
    with pytest.raises(ValidationError, match="cleanup actions must be unique"):
        ScenarioDefinition.model_validate({**base.model_dump(), "cleanup": base.cleanup * 2})
    with pytest.raises(ValidationError, match="evidence requirements must be unique"):
        ScenarioDefinition.model_validate({**base.model_dump(), "evidence": base.evidence * 2})


@pytest.mark.parametrize(
    ("mode", "value"),
    [("exact", 0.1), ("relative", 1.1), ("absolute", float("inf"))],
)
def test_tolerance_rejects_invalid_mode_values(mode: str, value: float) -> None:
    with pytest.raises(ValidationError):
        ScenarioTolerance(subject="voltage", mode=mode, value=value)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 2**80])
def test_scenario_input_rejects_nonfinite_or_oversized_numbers(value: Any) -> None:
    with pytest.raises(ValidationError):
        ScenarioInput(
            input_id="setpoint",
            instrument_id="supply-1",
            operation=InstrumentOperation.STIMULATE,
            value=value,
        )
