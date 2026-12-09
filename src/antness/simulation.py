"""Vendor-neutral, plan-safe contracts for simulator integrations."""

from __future__ import annotations

from typing import Annotated, Literal, Protocol, Self

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_SHA256 = r"^[a-f0-9]{64}$"
_MAX_SIMULATION_TIMEOUT_SECONDS = 86_400
_MAX_SIMULATION_OUTPUT_BYTES = 16 * 1024 * 1024
_MAX_OBSERVATIONS = 256


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


SimulationObservationChannel = Literal["serial", "event", "trace", "console"]
SimulationStatus = Literal["passed", "failed", "cancelled", "timed_out"]
_ArtifactIdentifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=_IDENTIFIER),
]


class SimulatorIdentity(ContractModel):
    """Stable simulator identity supplied by a trusted backend implementation."""

    simulator_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    version: str = Field(min_length=1, max_length=128)


class SimulatorCapabilities(ContractModel):
    """Explicit bounded models, observations, and execution limits of one simulator."""

    simulator: SimulatorIdentity
    machine_models: Annotated[tuple[str, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1,
        max_length=64,
    )
    observation_channels: Annotated[
        tuple[SimulationObservationChannel, ...], BeforeValidator(_as_tuple)
    ] = Field(min_length=1, max_length=4)
    max_timeout_seconds: int = Field(ge=1, le=_MAX_SIMULATION_TIMEOUT_SECONDS)
    max_output_bytes: int = Field(ge=1, le=_MAX_SIMULATION_OUTPUT_BYTES)

    @model_validator(mode="after")
    def validate_unique_capabilities(self) -> Self:
        if len(self.machine_models) != len(set(self.machine_models)):
            raise ValueError("simulator machine models must be unique")
        if len(self.observation_channels) != len(set(self.observation_channels)):
            raise ValueError("simulator observation channels must be unique")
        if any(
            not model.strip() or len(model.encode("utf-8")) > 128 for model in self.machine_models
        ):
            raise ValueError("simulator machine model names must be nonblank and at most 128 bytes")
        return self


class SimulationRequest(ContractModel):
    """One bounded simulator invocation bound to a scenario content digest."""

    run_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    simulator: SimulatorIdentity
    machine_model: str = Field(min_length=1, max_length=128)
    scenario_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    scenario_sha256: str = Field(pattern=_SHA256)
    timeout_seconds: int = Field(ge=1, le=_MAX_SIMULATION_TIMEOUT_SECONDS)
    max_output_bytes: int = Field(ge=1, le=_MAX_SIMULATION_OUTPUT_BYTES)
    observations: Annotated[
        tuple[SimulationObservationChannel, ...], BeforeValidator(_as_tuple)
    ] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def validate_unique_observations(self) -> Self:
        if len(self.observations) != len(set(self.observations)):
            raise ValueError("simulation observation requests must be unique")
        return self


class SimulationObservation(ContractModel):
    """One ordered, bounded observation returned by a simulator backend."""

    sequence: int = Field(ge=0)
    at_ms: int = Field(ge=0, le=_MAX_SIMULATION_TIMEOUT_SECONDS * 1000)
    channel: SimulationObservationChannel
    value: str = Field(max_length=4096)


class SimulationRunResult(ContractModel):
    """Execution identity and terminal outcome reported by a simulator backend."""

    run_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    simulator: SimulatorIdentity
    machine_model: str = Field(min_length=1, max_length=128)
    scenario_sha256: str = Field(pattern=_SHA256)
    status: SimulationStatus
    duration_ms: int = Field(ge=0, le=_MAX_SIMULATION_TIMEOUT_SECONDS * 1000)
    evidence_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)


class SimulationEvidence(ContractModel):
    """Provenance-linked simulator evidence with bounded observations and artifacts."""

    evidence_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    run_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    simulator: SimulatorIdentity
    machine_model: str = Field(min_length=1, max_length=128)
    scenario_id: str = Field(min_length=1, max_length=128, pattern=_IDENTIFIER)
    scenario_sha256: str = Field(pattern=_SHA256)
    status: SimulationStatus
    duration_ms: int = Field(ge=0, le=_MAX_SIMULATION_TIMEOUT_SECONDS * 1000)
    observations: Annotated[tuple[SimulationObservation, ...], BeforeValidator(_as_tuple)] = Field(
        default=(), max_length=_MAX_OBSERVATIONS
    )
    artifact_ids: Annotated[tuple[_ArtifactIdentifier, ...], BeforeValidator(_as_tuple)] = Field(
        default=(),
        max_length=64,
    )

    @model_validator(mode="after")
    def validate_observation_sequence(self) -> Self:
        sequences = [item.sequence for item in self.observations]
        if sequences != sorted(set(sequences)):
            raise ValueError("simulation observations must have unique increasing sequence numbers")
        if len(self.artifact_ids) != len(set(self.artifact_ids)):
            raise ValueError("simulation artifact IDs must be unique")
        return self


class SimulationExecution(ContractModel):
    """Result and evidence returned together for request-bound validation."""

    result: SimulationRunResult
    evidence: SimulationEvidence


class SimulatorBackend(Protocol):
    """Interface implemented by an explicitly configured simulator adapter."""

    @property
    def capabilities(self) -> SimulatorCapabilities:
        """Return the simulator identity and declared execution/observation limits."""

    def run(self, request: SimulationRequest) -> SimulationExecution:
        """Run one validated scenario and return its outcome and bound evidence."""


def validate_simulation_request(
    capabilities: SimulatorCapabilities,
    request: SimulationRequest,
) -> SimulationRequest:
    """Fail closed unless a request fits one simulator's explicit capabilities."""
    if not isinstance(capabilities, SimulatorCapabilities):
        raise TypeError("simulation request validation requires SimulatorCapabilities")
    if not isinstance(request, SimulationRequest):
        raise TypeError("simulation request validation requires a SimulationRequest")
    if request.simulator != capabilities.simulator:
        raise ValueError("simulation request simulator identity does not match capabilities")
    if request.machine_model not in capabilities.machine_models:
        raise ValueError("simulation machine model is not supported by this simulator")
    if not set(request.observations).issubset(capabilities.observation_channels):
        raise ValueError("simulation observation channel is not supported by this simulator")
    if request.timeout_seconds > capabilities.max_timeout_seconds:
        raise ValueError("simulation timeout exceeds the simulator capability limit")
    if request.max_output_bytes > capabilities.max_output_bytes:
        raise ValueError("simulation output limit exceeds the simulator capability limit")
    return request


def validate_simulation_execution(
    request: SimulationRequest,
    execution: SimulationExecution,
) -> SimulationExecution:
    """Validate that returned results and observations belong to the exact request."""
    if not isinstance(request, SimulationRequest):
        raise TypeError("simulation execution validation requires a SimulationRequest")
    if not isinstance(execution, SimulationExecution):
        raise TypeError("simulation execution validation requires a SimulationExecution")
    result = execution.result
    evidence = execution.evidence
    identity = (request.run_id, request.simulator, request.machine_model, request.scenario_sha256)
    if (result.run_id, result.simulator, result.machine_model, result.scenario_sha256) != identity:
        raise ValueError("simulation result identity does not match its request")
    if (
        evidence.run_id,
        evidence.simulator,
        evidence.machine_model,
        evidence.scenario_id,
        evidence.scenario_sha256,
        evidence.status,
        evidence.duration_ms,
    ) != (
        request.run_id,
        request.simulator,
        request.machine_model,
        request.scenario_id,
        request.scenario_sha256,
        result.status,
        result.duration_ms,
    ):
        raise ValueError("simulation evidence provenance does not match its result and request")
    if evidence.evidence_id != result.evidence_id:
        raise ValueError("simulation result evidence ID does not match its evidence record")
    if result.duration_ms > request.timeout_seconds * 1000:
        raise ValueError("simulation result duration exceeds the requested timeout")
    if not {item.channel for item in evidence.observations}.issubset(request.observations):
        raise ValueError("simulation returned an observation channel not requested")
    output_size = sum(len(item.value.encode("utf-8")) for item in evidence.observations)
    if output_size > request.max_output_bytes:
        raise ValueError("simulation observations exceed the requested output limit")
    if any(item.at_ms > result.duration_ms for item in evidence.observations):
        raise ValueError("simulation observation occurs after the reported run duration")
    return execution
