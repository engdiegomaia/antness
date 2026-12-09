"""Validate a simulator request against declared capabilities without running it."""

from antness.simulation import (
    SimulationRequest,
    SimulatorCapabilities,
    SimulatorIdentity,
    validate_simulation_request,
)


def main() -> None:
    simulator = SimulatorIdentity(simulator_id="example.simulator", version="contract-only")
    capabilities = SimulatorCapabilities(
        simulator=simulator,
        machine_models=("example.machine",),
        observation_channels=("console",),
        max_timeout_seconds=30,
        max_output_bytes=4096,
    )
    request = SimulationRequest(
        run_id="example-run",
        simulator=simulator,
        machine_model="example.machine",
        scenario_id="example-scenario",
        scenario_sha256="0" * 64,
        timeout_seconds=5,
        max_output_bytes=1024,
        observations=("console",),
    )
    validate_simulation_request(capabilities, request)
    print(f"validated request for {request.simulator.simulator_id}/{request.machine_model}")
    print("No simulator was launched; the example machine is a contract fixture.")


if __name__ == "__main__":
    main()
