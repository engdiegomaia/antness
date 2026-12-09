from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_HOST_AREAS = (
    "Core contracts and configuration",
    "CLI",
    "Toolchain selection",
    "USB, serial, and debug probes",
    "Agent providers",
)


def test_package_metadata_does_not_claim_unverified_os_independence() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    classifiers = project["classifiers"]

    assert "Operating System :: POSIX :: Linux" in classifiers
    assert "Operating System :: OS Independent" not in classifiers
    assert project["requires-python"] == ">=3.12"


def test_support_matrix_covers_each_requested_area_and_unvalidated_hosts() -> None:
    matrix = (ROOT / "docs/reference/PLATFORM_SUPPORT.md").read_text()

    assert all(area in matrix for area in EXPECTED_HOST_AREAS)
    rows = [
        line.strip().strip("|").split("|") for line in matrix.splitlines() if line.startswith("|")
    ]
    headers = [cell.strip() for cell in rows[0]]
    linux_column = headers.index("Linux, CPython 3.12")
    for host in ("Native Windows", "WSL", "macOS"):
        assert host in headers
        host_column = headers.index(host)
        for row in rows[2:]:
            assert row[host_column].strip() == "Not validated"
    expected_linux_results = {
        "Core contracts and configuration": "Host tests passed",
        "CLI": "Parser/application tests passed",
        "Toolchain selection": "Host tests passed",
        "USB, serial, and debug probes": "Host tests passed",
        "Agent providers": "Mock/provider contract tests passed",
    }
    for row in rows[2:]:
        assert row[linux_column].strip() == expected_linux_results[row[0].strip()]
    assert "Linux with CPython 3.12 is the only host validated" in matrix
    assert "no USB device or probe was accessed" in matrix
    assert "No live Claude, Codex, or other provider connection" in matrix
