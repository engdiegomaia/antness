"""Host contract tests for vendor-neutral simulator interfaces."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from antness.simulation import (
    SimulationEvidence,
    SimulationExecution,
    SimulationObservation,
    SimulationRequest,
    SimulationRunResult,
    SimulatorCapabilities,
    SimulatorIdentity,
    validate_simulation_execution,
    validate_simulation_request,
)


def _capabilities() -> SimulatorCapabilities:
    return SimulatorCapabilities(
        simulator=SimulatorIdentity(simulator_id="simulator.test", version="1.2.3"),
        machine_models=("machine.test",),
        observation_channels=("serial", "event"),
        max_timeout_seconds=120,
        max_output_bytes=8192,
    )


def _request(**overrides: object) -> SimulationRequest:
    values: dict[str, object] = {
        "run_id": "run.test.1",
        "simulator": _capabilities().simulator,
        "machine_model": "machine.test",
        "scenario_id": "scenario.boot",
        "scenario_sha256": "a" * 64,
        "timeout_seconds": 60,
        "max_output_bytes": 4096,
        "observations": ("serial", "event"),
    }
    values.update(overrides)
    return SimulationRequest.model_validate(values)


def _execution(request: SimulationRequest) -> SimulationExecution:
    result = SimulationRunResult(
        run_id=request.run_id,
        simulator=request.simulator,
        machine_model=request.machine_model,
        scenario_sha256=request.scenario_sha256,
        status="passed",
        duration_ms=250,
        evidence_id="evidence.sim.1",
    )
    evidence = SimulationEvidence(
        evidence_id=result.evidence_id,
        run_id=request.run_id,
        simulator=request.simulator,
        machine_model=request.machine_model,
        scenario_id=request.scenario_id,
        scenario_sha256=request.scenario_sha256,
        status=result.status,
        duration_ms=result.duration_ms,
        observations=(
            SimulationObservation(sequence=0, at_ms=100, channel="serial", value="booting"),
            SimulationObservation(sequence=1, at_ms=200, channel="event", value="ready"),
        ),
        artifact_ids=("artifact.trace.1",),
    )
    return SimulationExecution(result=result, evidence=evidence)


def test_simulation_contracts_round_trip_and_bind_evidence_to_request() -> None:
    request = _request()
    restored_request = SimulationRequest.model_validate_json(request.model_dump_json())
    execution = _execution(request)
    restored_execution = SimulationExecution.model_validate_json(execution.model_dump_json())

    assert restored_request == request
    assert restored_execution == execution
    assert validate_simulation_request(_capabilities(), restored_request) is restored_request
    assert validate_simulation_execution(restored_request, restored_execution) is restored_execution


def test_simulation_request_fails_closed_on_capability_mismatches() -> None:
    capabilities = _capabilities()
    with pytest.raises(ValueError, match="identity does not match"):
        validate_simulation_request(
            capabilities,
            _request(simulator=SimulatorIdentity(simulator_id="simulator.other", version="1.2.3")),
        )
    with pytest.raises(ValueError, match="machine model is not supported"):
        validate_simulation_request(capabilities, _request(machine_model="machine.unknown"))
    with pytest.raises(ValueError, match="observation channel is not supported"):
        validate_simulation_request(capabilities, _request(observations=("console",)))
    with pytest.raises(ValueError, match="timeout exceeds"):
        validate_simulation_request(capabilities, _request(timeout_seconds=121))
    with pytest.raises(ValueError, match="output limit exceeds"):
        validate_simulation_request(capabilities, _request(max_output_bytes=8193))


def test_simulation_execution_rejects_result_identity_or_evidence_mismatch() -> None:
    request = _request()
    execution = _execution(request)

    wrong_result = execution.model_copy(
        update={
            "result": execution.result.model_copy(update={"machine_model": "machine.other"}),
        }
    )
    with pytest.raises(ValueError, match="result identity does not match"):
        validate_simulation_execution(request, wrong_result)

    wrong_evidence = execution.model_copy(
        update={
            "evidence": execution.evidence.model_copy(update={"scenario_id": "scenario.other"}),
        }
    )
    with pytest.raises(ValueError, match="evidence provenance"):
        validate_simulation_execution(request, wrong_evidence)


def test_simulation_execution_enforces_observation_and_time_budgets() -> None:
    request = _request(max_output_bytes=5, observations=("serial",))
    execution = _execution(request)
    with pytest.raises(ValueError, match="channel not requested"):
        validate_simulation_execution(request, execution)

    serial_only = execution.model_copy(
        update={
            "evidence": execution.evidence.model_copy(
                update={
                    "observations": (
                        SimulationObservation(
                            sequence=0,
                            at_ms=100,
                            channel="serial",
                            value="123456",
                        ),
                    )
                }
            )
        }
    )
    with pytest.raises(ValueError, match="exceed the requested output limit"):
        validate_simulation_execution(request, serial_only)


def test_simulation_evidence_rejects_unbounded_artifact_identifiers() -> None:
    evidence = _execution(_request()).evidence
    payload = json.loads(evidence.model_dump_json())
    payload["artifact_ids"] = ["a" * 129]

    with pytest.raises(ValidationError):
        SimulationEvidence.model_validate_json(json.dumps(payload))
