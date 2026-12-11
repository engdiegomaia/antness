"""DEX-38: executable simulator scenarios (real QEMU when installed; never hardware)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from antness.application import simulation_scenarios as sim
from antness.application.evidence_index import collect

needs_qemu = pytest.mark.skipif(shutil.which("qemu-system-x86_64") is None, reason="QEMU x86 not installed")


def test_boot_sector_is_a_valid_512_byte_mbr() -> None:
    sector = sim.boot_sector()
    assert len(sector) == 512 and sector[-2:] == b"\x55\xaa"
    assert sim.BOOT_MARKER.encode() in sector


@needs_qemu
def test_managed_qemu_scenario_executes_guest_code(tmp_path: Path) -> None:
    result = sim.run_scenario(tmp_path, "qemu-x86-bootsector", timeout=60)

    assert result["status"] == "passed" and result["stopped_by"] == "pattern"
    assert sim.BOOT_MARKER in (tmp_path / result["serial_log"]).read_text()
    assert result["validated_on"] == "simulator" and result["simulator_version"]
    record = next(r for r in collect(tmp_path) if r.kind == "simulation")
    assert record.observed_validation_environment == "simulator"
    assert not record.satisfies_physical_qualification


@needs_qemu
def test_explicit_disk_without_expected_output_fails_within_timeout(tmp_path: Path) -> None:
    (tmp_path / "disk.img").write_bytes(sim.boot_sector())
    result = sim.run_scenario(tmp_path, "qemu-x86-disk", artifact="disk.img", expect="LOGIN:", timeout=3)
    assert result["status"] == "failed" and result["pattern_matched"] is False
    assert result["artifact"] == "disk.img" and len(result["artifact_sha256"]) == 64


@pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not installed")
def test_native_sim_runs_the_built_executable(tmp_path: Path) -> None:
    (tmp_path / "s.c").write_text('#include <stdio.h>\nint main(void){puts("*** Booting Zephyr ***");return 0;}\n')
    (tmp_path / "build").mkdir()
    subprocess.run(["gcc", "-o", str(tmp_path / "build/zephyr.exe"), str(tmp_path / "s.c")], check=True)

    result = sim.run_scenario(tmp_path, "native-sim", artifact="build/zephyr.exe", expect="Booting Zephyr")

    assert result["status"] == "passed"


def test_inputs_are_explicit_and_confined(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("x")
    with pytest.raises(sim.SimulationError, match="--artifact"):
        sim.run_scenario(tmp_path, "native-sim", expect="x")
    with pytest.raises(sim.SimulationError, match="not an ELF"):
        sim.run_scenario(tmp_path, "native-sim", artifact="notes.txt", expect="x")
    with pytest.raises(sim.SimulationError, match="inside the project"):
        sim.run_scenario(tmp_path, "native-sim", artifact="/bin/true", expect="x")
    with pytest.raises(sim.SimulationError, match="timeout"):
        sim.run_scenario(tmp_path, "qemu-x86-bootsector", timeout=9999)
    with pytest.raises(sim.SimulationError, match="unknown scenario"):
        sim.run_scenario(tmp_path, "run-my-script.resc")


def test_renode_reports_precise_instructions(tmp_path: Path) -> None:
    result = sim.run_scenario(tmp_path, "renode", artifact="fw.elf", expect="x")
    assert result["status"] == "unavailable"
    assert any("renode.io" in step for step in result["instructions"])
