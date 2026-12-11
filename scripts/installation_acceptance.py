#!/usr/bin/env python3
"""Installation acceptance suite for the Antness SDK (DEX-11).

Builds the wheel from this checkout, inspects its contents, then installs it into fresh
virtual environments created outside the checkout and exercises the user journey there:
version, capability discovery, profiles, init, adopt, doctor, setup, MCP startup, and
uninstall. Every command runs with ``PYTHONPATH`` removed and a working directory outside
the repository, so the installed package cannot borrow modules or files from the source
tree. An editable install is checked separately.

Nothing here touches hardware, global agent configuration or the network beyond what the
package installer needs to resolve declared dependencies (use ``--offline`` to forbid it).

Prints one JSON report and exits non-zero when any check fails.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
COMMAND_TIMEOUT_SECONDS = 300

REQUIRED_ENTRIES = {
    "python_modules": ("antness/__init__.py", "antness/cli/app.py", "antness/mcp/server.py"),
    "schemas": ("antness/schemas/operation_request.schema.json",),
    "skills": ("antness/skill_catalog/index.json",),
    "profiles": ("antness/profile_catalog/profiles.json",),
    "branding": ("antness/assets/branding/logo-unicode.txt", "antness/assets/branding/logo.png"),
    "legacy_tools": (
        "antness/resources/mcu/tools/flow/scripts/flow_cli.py",
        "antness/resources/shared/runtime/antness_runtime/__init__.py",
    ),
    "simulator_profiles": ("antness/simulators/profiles/",),
}
FORBIDDEN_PARTS = ("__pycache__", ".pyc", ".antness-development", "tests/", ".pytest_cache")
MIN_SKILLS = 30


def inspect_wheel(wheel: Path) -> dict[str, Any]:
    """Check the wheel carries required resources and no development-only files."""
    names = zipfile.ZipFile(wheel).namelist()
    groups = {
        group: all(any(name.startswith(entry) for name in names) for entry in entries)
        for group, entries in REQUIRED_ENTRIES.items()
    }
    skills = sum(
        1 for name in names if name.startswith("antness/skill_catalog/") and name.endswith("/SKILL.md")
    )
    forbidden = sorted(name for name in names if any(part in name for part in FORBIDDEN_PARTS))
    passed = all(groups.values()) and skills >= MIN_SKILLS and not forbidden
    return {
        "wheel": wheel.name,
        "entries": len(names),
        "groups": groups,
        "skills": skills,
        "forbidden": forbidden[:20],
        "passed": passed,
    }


def _environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
    env.pop("VIRTUAL_ENV", None)
    env["NO_COLOR"] = "1"
    return env


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # fixed argument vectors, no shell
        command,
        cwd=cwd,
        env=_environment(),
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_SECONDS,
        check=False,
    )


class Scenario:
    """One isolated environment and the checks recorded against it."""

    def __init__(self, name: str, base: Path) -> None:
        self.name = name
        self.base = base / name
        self.base.mkdir()
        self.venv = self.base / "venv"
        self.checks: list[dict[str, Any]] = []

    @property
    def python(self) -> str:
        return str(self.venv / "bin" / "python")

    @property
    def antness(self) -> str:
        return str(self.venv / "bin" / "antness")

    def record(self, check: str, passed: bool, detail: str = "") -> bool:
        self.checks.append({"check": check, "passed": passed, "detail": detail[-600:]})
        return passed

    def cli(self, check: str, args: list[str], *, codes: tuple[int, ...] = (0,)) -> Any:
        result = _run([self.antness, *args], self.base)
        detail = (result.stdout + result.stderr).strip()
        self.record(check, result.returncode in codes, f"exit {result.returncode}: {detail}")
        if "--format" in args:
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                return None
        return result

    def report(self) -> dict[str, Any]:
        return {
            "scenario": self.name,
            "passed": all(check["passed"] for check in self.checks),
            "checks": self.checks,
        }


def _create_venv(scenario: Scenario) -> bool:
    result = _run(["uv", "venv", "-q", "--python", sys.executable, str(scenario.venv)], scenario.base)
    return scenario.record("venv_created", result.returncode == 0, result.stderr)


def _install(scenario: Scenario, requirement: str, *, offline: bool, editable: bool = False) -> bool:
    command = ["uv", "pip", "install", "-q", "--python", scenario.python]
    command += ["--offline"] if offline else []
    command += ["-e", requirement] if editable else [requirement]
    result = _run(command, scenario.base)
    return scenario.record("installed", result.returncode == 0, result.stderr)


def _package_location(scenario: Scenario) -> str:
    probe = "import antness, pathlib; print(pathlib.Path(antness.__file__).resolve())"
    result = _run([scenario.python, "-I", "-c", probe], scenario.base)
    return result.stdout.strip()


def _journey(scenario: Scenario, *, expect_mcp: bool) -> None:
    location = _package_location(scenario)
    scenario.record(
        "package_outside_checkout",
        bool(location) and not location.startswith(str(ROOT)),
        location,
    )
    scenario.cli("version", ["--version"])
    capabilities = scenario.cli("capabilities", ["--format", "json", "capabilities"])
    scenario.record("capabilities_listed", bool(capabilities), "")
    profiles = scenario.cli("profiles", ["--format", "json", "profile", "list"])
    ids = {row["id"] for row in (profiles or {}).get("profiles", [])}
    scenario.record("profiles_available", {"torizon", "zephyr"} <= ids, ",".join(sorted(ids)))

    fresh = scenario.base / "fresh-project"
    fresh.mkdir()
    scenario.cli("init_apply", ["--project", str(fresh), "init", "--profile", "torizon", "--apply"])
    skills = list((fresh / ".ai/skills").glob("*/*/SKILL.md"))
    scenario.record("init_installed_skills", len(skills) >= 5, f"{len(skills)} skills")
    scenario.record("init_wrote_config", (fresh / ".antness/project.json").is_file())

    existing = scenario.base / "existing-project"
    existing.mkdir()
    agents = existing / "AGENTS.md"
    agents.write_text("# Team instructions\n", encoding="utf-8")
    scenario.cli("adopt_apply", ["--project", str(existing), "adopt", "--apply"])
    scenario.record(
        "adopt_preserved_agents_md",
        agents.read_text(encoding="utf-8") == "# Team instructions\n",
    )
    scenario.cli("adopt_uninstall", ["--project", str(existing), "adopt", "--uninstall"])
    scenario.record(
        "adopt_uninstall_kept_user_file",
        agents.is_file() and not (existing / ".ai/ANTNESS.md").exists(),
    )

    # Doctor exits 5 when configuration is incomplete; it must still produce a summary.
    doctor = scenario.cli("doctor", ["--project", str(fresh), "doctor"], codes=(0, 1, 5))
    scenario.record("doctor_summary", doctor is not None and "Summary:" in doctor.stdout)
    setup = scenario.cli("setup", ["--project", str(fresh), "--format", "json", "setup"])
    extras = (setup or {}).get("extras", {})
    scenario.record(
        "extras_reported",
        extras.get("mcp", {}).get("available") is expect_mcp,
        json.dumps(extras),
    )
    if expect_mcp:
        scenario.cli("harness_configure", ["--project", str(fresh), "harness", "configure", "claude", "--apply"])
        validation = scenario.cli(
            "harness_validate", ["--project", str(fresh), "--format", "json", "harness", "validate", "claude"]
        )
        checks = {c["id"]: c["status"] for c in (validation or {}).get("checks", [])}
        scenario.record("mcp_handshake", checks.get("mcp_handshake") == "pass", json.dumps(checks))
    else:
        result = scenario.cli(
            "mcp_missing_explained", ["--project", str(fresh), "mcp", "serve"], codes=(1, 2, 3, 4, 5, 69)
        )
        text = (result.stdout + result.stderr).lower() if result is not None else ""
        scenario.record("mcp_missing_mentions_extra", "mcp" in text and "install" in text, text)


def _uninstall(scenario: Scenario) -> None:
    result = _run(["uv", "pip", "uninstall", "-q", "--python", scenario.python, "antness-sdk"], scenario.base)
    scenario.record("uninstalled", result.returncode == 0, result.stderr)
    scenario.record("entrypoint_removed", not Path(scenario.antness).exists())
    scenario.record(
        "project_files_survive_uninstall",
        (scenario.base / "fresh-project/.antness/project.json").is_file(),
    )


def build_wheel(output: Path) -> Path:
    result = _run(["uv", "build", "--wheel", "-q", "-o", str(output), str(ROOT)], output)
    if result.returncode != 0:
        raise RuntimeError(f"wheel build failed: {result.stderr}")
    return next(output.glob("antness_sdk-*.whl"))


def run(offline: bool, keep: bool) -> dict[str, Any]:
    base = Path(tempfile.mkdtemp(prefix="antness-install-"))
    try:
        wheel = build_wheel(base)
        report: dict[str, Any] = {"wheel": inspect_wheel(wheel), "scenarios": []}
        plans = (
            ("wheel-core", str(wheel), False, False),
            ("wheel-extras", f"{wheel}[mcp,skills]", True, False),
            ("editable", f"{ROOT}[mcp,skills]", True, True),
        )
        for name, requirement, expect_mcp, editable in plans:
            scenario = Scenario(name, base)
            if _create_venv(scenario) and _install(
                scenario, requirement, offline=offline, editable=editable
            ):
                if editable:
                    location = _package_location(scenario)
                    scenario.record("editable_points_at_checkout", location.startswith(str(ROOT)), location)
                    scenario.cli("version", ["--version"])
                    scenario.cli("profiles", ["profile", "list"])
                else:
                    _journey(scenario, expect_mcp=expect_mcp)
                    _uninstall(scenario)
            report["scenarios"].append(scenario.report())
        report["passed"] = report["wheel"]["passed"] and all(
            item["passed"] for item in report["scenarios"]
        )
        report["validated_on"] = "host"
        report["workspace"] = str(base) if keep else None
        return report
    finally:
        if not keep:
            shutil.rmtree(base, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--offline", action="store_true", help="resolve dependencies from the uv cache only")
    parser.add_argument("--keep", action="store_true", help="keep the temporary workspace for inspection")
    args = parser.parse_args(argv)
    if shutil.which("uv") is None:
        print(json.dumps({"passed": False, "error": "uv is required on PATH"}))
        return 2
    report = run(args.offline, args.keep)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
