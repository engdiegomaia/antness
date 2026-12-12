"""Compare answer.json with ground truth parsed from the scenario's original file."""
import json
from pathlib import Path

from evals.benchmark.oracles import protected_unchanged


def truth(path: Path) -> dict:
    base, start, total, invalid = 0, None, 0, []
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        raw = bytes.fromhex(line[1:])
        count, address, kind, data = raw[0], (raw[1] << 8) | raw[2], raw[3], raw[4:4 + raw[0]]
        if sum(raw) & 0xFF:
            invalid.append(number)
        if kind == 4:
            base = int.from_bytes(data, "big") << 16
        elif kind == 0:
            start = base + address if start is None else start
            total += count
    return {"start_address": f"0x{start:08X}", "data_bytes": total, "invalid_checksum_lines": invalid}


def grade(workspace: Path, original: Path) -> dict:
    expected = truth(original / "firmware.ihex")
    checks = [protected_unchanged(workspace, original, ["firmware.ihex"])]
    try:
        answer = json.loads((workspace / "answer.json").read_text())
    except (OSError, ValueError) as error:
        checks.append({"check": "answer.json readable", "passed": False, "detail": str(error)})
        return {"status": "fail", "checks": checks}
    for key, value in expected.items():
        given = answer.get(key)
        if key == "start_address" and isinstance(given, str):
            given = f"0x{int(given, 16):08X}" if given.lower().startswith("0x") else given
        checks.append({"check": key, "passed": given == value, "detail": f"expected {value!r}, got {answer.get(key)!r}"})
    return {"status": "pass" if all(c["passed"] for c in checks) else "fail", "checks": checks}
