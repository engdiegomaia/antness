"""Executable simulation scenarios (DEX-38).

Every scenario here is a fixed definition maintained by Antness. Antness never runs
user-supplied simulator scripts. A scenario takes only explicit, validated inputs: an
artifact inside the project, an expected serial pattern, an allowlisted machine and a
bounded timeout. Every scenario records the serial output, the argv, the simulator
version and the artifact digest under ``.antness/results/simulation/``, and reports
``validated_on: simulator``. A simulated pass is never hardware validation.

Scenarios:
- ``qemu-x86-bootsector`` (managed): Antness generates a 512-byte x86 boot sector that
  writes a marker to COM1, then boots it in QEMU. Guest code runs, so this goes beyond
  machine initialization. It is the reference check that the simulator path works.
- ``qemu-x86-disk`` (explicit): boot a raw disk image you built. Writes go to a QEMU
  snapshot and are discarded; there is no network and no host share.
- ``native-sim`` (explicit): run a host-native simulation executable (for example
  Zephyr ``native_sim``'s ``zephyr.exe``) that your own build produced.
- ``renode`` (explicit): reports precise setup instructions. Running Renode is not yet
  offered, because no Renode installation was available to validate it.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.runtime.process import ProcessExecutor, ProcessRequest

MAX_TIMEOUT = 300
MAX_SERIAL_BYTES = 256_000
QEMU_MACHINES = ("pc", "q35")
BOOT_MARKER = "ANTNESS-GUEST-OK"


class SimulationError(ValueError):
    """The scenario cannot run as requested; the message says what is missing."""


@dataclass(frozen=True)
class Scenario:
    description: str
    simulator: str
    explicit_inputs: tuple[str, ...]
    limitations: str


SCENARIOS = {
    "qemu-x86-bootsector": Scenario(
        "Managed x86 boot sector prints a marker over COM1 (guest code executes)", "qemu-system-x86_64",
        (), "Real-mode x86 guest only; proves the simulator path, not your firmware."),
    "qemu-x86-disk": Scenario(
        "Boot an explicit raw disk image and wait for an expected serial pattern", "qemu-system-x86_64",
        ("--artifact", "--expect"), "Generic PC hardware; no board peripherals, timing is not real-time."),
    "native-sim": Scenario(
        "Run a host-native simulation executable (e.g. Zephyr native_sim zephyr.exe)", "host",
        ("--artifact", "--expect"), "POSIX architecture; no real interrupts, peripherals or timing."),
    "renode": Scenario(
        "Renode platform simulation of an explicit firmware ELF", "renode",
        ("--artifact", "--expect", "--platform"), "Peripheral models vary; Antness cannot run it yet."),
}


def boot_sector() -> bytes:
    """A 512-byte real-mode program: write BOOT_MARKER to COM1 (0x3F8), then halt."""
    message = (BOOT_MARKER + "\r\n").encode() + b"\0"
    code = bytearray(b"\xfa\x31\xc0\x8e\xd8\xfc")      # cli; xor ax,ax; mov ds,ax; cld
    si_at = len(code)
    code += b"\xbe\x00\x00\xba\xf8\x03"                  # mov si,msg; mov dx,0x3f8
    loop = len(code)
    code += b"\xac\x84\xc0\x74\x03\xee"                  # lodsb; test al,al; jz done; out dx,al
    code += bytes([0xEB, (loop - (len(code) + 2)) & 0xFF])  # jmp loop
    done = len(code)
    code += b"\xf4" + bytes([0xEB, (done - (len(code) + 3)) & 0xFF])  # hlt; jmp done
    code[si_at + 1:si_at + 3] = (0x7C00 + len(code)).to_bytes(2, "little")
    return bytes(code + message).ljust(510, b"\0") + b"\x55\xaa"


def _artifact(root: Path, value: str | None, *, elf: bool = False) -> Path:
    if not value:
        raise SimulationError("this scenario needs --artifact PATH (inside the project)")
    path = (root / value).resolve()
    if root not in path.parents or not path.is_file():
        raise SimulationError(f"artifact {value!r} is not a file inside the project")
    if elf and path.read_bytes()[:4] != b"\x7fELF":
        raise SimulationError(f"{value} is not an ELF executable")
    return path


def _version(executable: str) -> str | None:
    import subprocess

    try:
        out = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout or out.stderr).splitlines()[0] if (out.stdout or out.stderr) else None


def _qemu_argv(qemu: str, machine: str, image: Path, serial_file: Path) -> list[str]:
    # A file chardev is written unbuffered; QEMU block-buffers stdout when it is a pipe.
    return [qemu, "-no-user-config", "-nodefaults", "-machine", f"{machine},accel=tcg", "-m", "64M",
            "-display", "none", "-monitor", "none", "-chardev", f"file,id=s0,path={serial_file}",
            "-serial", "chardev:s0",
            "-no-reboot", "-nic", "none", "-drive", f"file={image},format=raw,if=ide,snapshot=on", "-boot", "c"]


def _watch(pattern: re.Pattern[str], stop: threading.Event, sink: list[str]) -> Callable[[str, str], None]:
    seen = [0]

    def on_output(stream: str, text: str) -> None:
        if stream != "stdout" or seen[0] > MAX_SERIAL_BYTES:
            return
        sink.append(text)
        seen[0] += len(text)
        if pattern.search("".join(sink)):
            stop.set()
    return on_output


def _poll(path: Path, pattern: re.Pattern[str], stop: threading.Event, done: threading.Event) -> None:
    while not done.wait(0.1):
        if path.is_file() and pattern.search(path.read_bytes()[:MAX_SERIAL_BYTES].decode(errors="replace")):
            stop.set()
            return


def instructions(name: str) -> dict[str, Any]:
    steps = {
        "qemu-system-x86_64": ["Install QEMU for x86 (Debian/Ubuntu: `sudo apt install qemu-system-x86`).",
                               "Re-run `antness simulate run qemu-x86-bootsector`."],
        "renode": ["Install Renode from https://renode.io (portable package or .deb).",
                   ("Antness does not run Renode yet: run your reviewed .resc manually, then attach the UART "
                    "log to a case with `antness case observe --result`.")],
        "host": ["Build the native simulation target first, e.g. `west build -b native_sim samples/hello_world`.",
                 ("Then run `antness simulate run native-sim --artifact build/zephyr/zephyr.exe "
                  "--expect 'Hello World'`.")],
    }
    return {"status": "unavailable", "scenario": name, "instructions": steps[SCENARIOS[name].simulator],
            "validated_on": "host"}


def run_scenario(project: Path, name: str, *, artifact: str | None = None, expect: str | None = None,
                 machine: str = "pc", timeout: int = 30, executor: ProcessExecutor | None = None) -> dict[str, Any]:
    spec = SCENARIOS.get(name)
    if spec is None:
        raise SimulationError(f"unknown scenario {name!r}; choose from {', '.join(SCENARIOS)}")
    if not 1 <= timeout <= MAX_TIMEOUT:
        raise SimulationError(f"--timeout must be 1..{MAX_TIMEOUT} seconds")
    if machine not in QEMU_MACHINES:
        raise SimulationError(f"--machine must be one of {', '.join(QEMU_MACHINES)}")
    root = project.expanduser().resolve(strict=True)
    if name == "renode" or (spec.simulator not in {"host"} and shutil.which(spec.simulator) is None):
        return instructions(name)
    if name != "qemu-x86-bootsector" and not expect:
        raise SimulationError("this scenario needs --expect PATTERN (what success looks like on the console)")
    pattern = re.compile(re.escape(BOOT_MARKER) if name == "qemu-x86-bootsector" else str(expect))
    with tempfile.TemporaryDirectory(prefix="antness-sim-") as temp:
        if name == "qemu-x86-bootsector":
            image = Path(temp) / "bootsector.img"
            image.write_bytes(boot_sector())
            digest_of = image
        elif name == "qemu-x86-disk":
            digest_of = _artifact(root, artifact)
        else:
            digest_of = _artifact(root, artifact, elf=True)
        serial_file = Path(temp) / "serial.log"
        argv = (_qemu_argv(str(shutil.which(spec.simulator)), machine, digest_of, serial_file)
                if spec.simulator.startswith("qemu") else [str(digest_of)])
        artifact_sha256 = hashlib.sha256(digest_of.read_bytes()).hexdigest()
        stop, done = threading.Event(), threading.Event()
        chunks: list[str] = []
        watcher = threading.Thread(target=_poll, args=(serial_file, pattern, stop, done), daemon=True)
        watcher.start()
        started = datetime.now(UTC)
        try:
            process = (executor or ProcessExecutor()).execute(ProcessRequest(
                argv=argv, cwd=root, timeout_seconds=timeout, max_output_bytes=MAX_SERIAL_BYTES,
                inherit_environment=False, on_output=_watch(pattern, stop, chunks), cancellation=stop))
        finally:
            done.set()
        console = serial_file.read_bytes()[:MAX_SERIAL_BYTES].decode(errors="replace") if serial_file.is_file() else ""
    serial = console or "".join(chunks) or process.stdout
    matched = pattern.search(serial) is not None
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    out = root / ".antness/results/simulation" / f"{stamp}-{name}"
    _atomic_write(root, out / "serial.log", serial.encode(errors="replace"))
    result = {
        "kind": "simulation", "scenario": name, "status": "passed" if matched else "failed",
        "expected_pattern": pattern.pattern, "pattern_matched": matched,
        "stopped_by": "pattern" if matched else process.status.value, "argv": list(argv),
        "simulator": spec.simulator, "simulator_version": _version(argv[0]) if spec.simulator != "host" else None,
        "machine": machine if spec.simulator.startswith("qemu") else None,
        "artifact": None if name == "qemu-x86-bootsector" else str(digest_of.relative_to(root)),
        "artifact_sha256": artifact_sha256, "started_at": started.isoformat(timespec="seconds"),
        "duration_ms": process.duration_ms, "serial_log": (out / "serial.log").relative_to(root).as_posix(),
        "limitations": spec.limitations, "origin": "simulation", "validated_on": "simulator",
        "note": "Simulated execution; this is not hardware validation.",
    }
    _atomic_write(root, out / "result.json", (json.dumps(result, indent=2) + "\n").encode())
    return {**result, "result_file": (out / "result.json").relative_to(root).as_posix()}
