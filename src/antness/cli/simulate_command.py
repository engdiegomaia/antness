"""`antness simulate list|run` (DEX-38)."""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from antness.application import simulation_scenarios as sim
from antness.cli.exit_codes import ExitCode
from antness.cli.rendering import emit_error, emit_output


def run_simulate(args: argparse.Namespace) -> int:
    if args.subcommand == "list":
        listing = {name: {"description": s.description, "simulator": s.simulator,
                          "available": s.simulator == "host" or (name != "renode" and shutil.which(s.simulator)
                                                                 is not None),
                          "explicit_inputs": list(s.explicit_inputs), "limitations": s.limitations}
                   for name, s in sim.SCENARIOS.items()}
        emit_output({"status": "ok", "scenarios": listing}, args.format, text="\n".join(
            f"{n:<20} {'available' if v['available'] else 'unavailable':<12} {v['description']}"
            for n, v in listing.items()))
        return int(ExitCode.SUCCESS)
    try:
        result = sim.run_scenario(Path(args.project), args.scenario, artifact=args.artifact, expect=args.expect,
                                  machine=args.machine, timeout=args.timeout)
    except (sim.SimulationError, OSError) as error:
        emit_error(str(error), args.format)
        return int(ExitCode.INVALID_REQUEST)
    if result["status"] == "unavailable":
        emit_output(result, args.format, text="\n".join(["Simulator unavailable:", *result["instructions"]]))
        return int(ExitCode.UNAVAILABLE)
    emit_output(result, args.format, text=(
        f"{result['scenario']}: {result['status']} (pattern {result['expected_pattern']!r}, "
        f"stopped by {result['stopped_by']}, {result['duration_ms']} ms)\n"
        f"Serial log: {result['serial_log']}\n{result['note']}"))
    return int(ExitCode.SUCCESS if result["status"] == "passed" else ExitCode.OPERATION_FAILED)
