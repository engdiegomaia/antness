#!/usr/bin/env python3
"""Antness Embedded Benchmark (DEX-40): a coding agent without Antness versus with it.

This is the framework only. It contains no results and runs no model.

    bench.py list
    bench.py validate [SCENARIO ...]        offline oracle soundness check (not a comparison)
    bench.py prepare SCENARIO --arm with|without --trial N --out DIR
    bench.py grade DIR                      run the scenario oracle on a finished trial
    bench.py compare TRIAL_JSON ...         compare graded real-agent trials

Task success always comes from the scenario's behavioral oracle, never from the agent.
``compare`` reports numbers with their sample sizes, and refuses when the controlled
variables differ between arms or a side has fewer trials than the protocol requires.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import statistics
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCENARIOS = HERE / "scenarios"
PROTOCOL = json.loads((HERE / "protocol.json").read_text(encoding="utf-8"))
ARMS = ("without", "with")


class BenchmarkError(ValueError):
    """A benchmark command cannot proceed."""


def index() -> list[dict[str, Any]]:
    return list(json.loads((SCENARIOS / "index.json").read_text(encoding="utf-8"))["scenarios"])


def scenario(scenario_id: str) -> dict[str, Any]:
    entry = next((s for s in index() if s["id"] == scenario_id), None)
    if entry is None:
        raise BenchmarkError(f"unknown scenario {scenario_id!r}")
    if entry["status"] != "implemented":
        raise BenchmarkError(f"scenario {scenario_id!r} is planned, not implemented: {entry['prerequisites']}")
    data = json.loads((SCENARIOS / scenario_id / "scenario.json").read_text(encoding="utf-8"))
    return dict(data)


def workspace_digest(path: Path) -> str:
    """Digest of every file's relative path and content, in sorted order."""
    total = hashlib.sha256()
    for file in sorted(p for p in path.rglob("*") if p.is_file()):
        total.update(file.relative_to(path).as_posix().encode() + b"\0" + file.read_bytes() + b"\0")
    return total.hexdigest()


def _oracle(scenario_id: str) -> Any:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location(f"oracle_{scenario_id.replace('-', '_')}",
                                                  SCENARIOS / scenario_id / "oracle.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def grade_workspace(scenario_id: str, workspace: Path) -> dict[str, Any]:
    result = _oracle(scenario_id).grade(workspace, SCENARIOS / scenario_id / "workspace")
    return {**result, "graded_by": "oracle", "graded_at": datetime.now(UTC).isoformat()}


# --- offline oracle soundness ------------------------------------------------------------

def validate(ids: list[str]) -> dict[str, Any]:
    """Each oracle must fail on the starting workspace and pass with the reference solution."""
    results = []
    for scenario_id in ids or [s["id"] for s in index() if s["status"] == "implemented"]:
        scenario(scenario_id)
        with tempfile.TemporaryDirectory() as scratch:
            start = Path(scratch) / "start"
            solved = Path(scratch) / "solved"
            shutil.copytree(SCENARIOS / scenario_id / "workspace", start)
            shutil.copytree(start, solved)
            shutil.copytree(SCENARIOS / scenario_id / "reference", solved, dirs_exist_ok=True)
            before, after = grade_workspace(scenario_id, start), grade_workspace(scenario_id, solved)
        statuses = {before["status"], after["status"]}
        verdict = "unavailable" if "unavailable" in statuses else (
            "sound" if (before["status"], after["status"]) == ("fail", "pass") else "unsound")
        results.append({"scenario": scenario_id, "verdict": verdict,
                        "starting_workspace": before["status"], "reference_solution": after["status"]})
    return {"kind": "offline_oracle_check",
            "note": "checks that each oracle separates unsolved from solved; it is not an agent comparison",
            "results": results}


# --- trials ------------------------------------------------------------------------------

def prepare(scenario_id: str, arm: str, trial: int, out: Path) -> dict[str, Any]:
    data = scenario(scenario_id)
    if arm not in ARMS:
        raise BenchmarkError(f"arm must be one of {', '.join(ARMS)}")
    if out.exists():
        raise BenchmarkError(f"{out} already exists; each trial starts from a fresh copy")
    shutil.copytree(SCENARIOS / scenario_id / "workspace", out)
    (out / "TASK.md").write_text(f"# {data['title']}\n\n{data['task']}\n", encoding="utf-8")
    record = {
        "schema_version": 1, "origin": "real_agent_run", "scenario": scenario_id, "arm": arm,
        "trial": trial, "prepared_at": datetime.now(UTC).isoformat(),
        "starting_workspace_sha256": workspace_digest(SCENARIOS / scenario_id / "workspace"),
        "arm_setup": PROTOCOL["arms"][arm]["setup"], "arm_setup_confirmed": False,
        "controlled": dict.fromkeys(PROTOCOL["controlled_variables"]),
        "measurements": dict.fromkeys(PROTOCOL["measurements"]),
        "grade": None,
    }
    # Kept beside the workspace, not in it, so the agent never sees or edits it.
    record_path = out.with_name(out.name + ".trial.json")
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return {"workspace": str(out), "record": str(record_path), "task": data["task"]}


def grade(trial_dir: Path) -> dict[str, Any]:
    record_path = trial_dir.with_name(trial_dir.name + ".trial.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    current = workspace_digest(SCENARIOS / record["scenario"] / "workspace")
    if record["starting_workspace_sha256"] != current:
        raise BenchmarkError("the scenario changed after this trial was prepared; its result is not comparable")
    record["grade"] = grade_workspace(record["scenario"], trial_dir)
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return dict(record["grade"])


def _problems(record: dict[str, Any]) -> list[str]:
    problems = []
    if record.get("origin") != "real_agent_run":
        problems.append("not a real agent run")
    if not record.get("grade") or record["grade"].get("graded_by") != "oracle":
        problems.append("not graded by the oracle")
    elif record["grade"]["status"] == "unavailable":
        problems.append("oracle unavailable")
    if not record.get("arm_setup_confirmed"):
        problems.append("arm setup not confirmed")
    missing = [k for k, v in (record.get("controlled") or {}).items() if v in (None, "")]
    if missing:
        problems.append(f"controlled variables missing: {', '.join(missing)}")
    return problems


def compare(records: list[dict[str, Any]]) -> dict[str, Any]:
    minimum = PROTOCOL["min_trials_per_arm"]
    by_scenario: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_scenario.setdefault(record["scenario"], []).append(record)
    report = []
    for scenario_id, group in sorted(by_scenario.items()):
        reasons = [f"{r['arm']} trial {r['trial']}: {p}" for r in group for p in _problems(r)]
        controlled = {json.dumps(r.get("controlled"), sort_keys=True) for r in group}
        if len(controlled) > 1:
            reasons.append("controlled variables differ between trials")
        if len({r.get("starting_workspace_sha256") for r in group}) > 1:
            reasons.append("trials started from different workspaces")
        arms: dict[str, Any] = {}
        for arm in ARMS:
            trials = [r for r in group if r["arm"] == arm]
            if len(trials) < minimum:
                reasons.append(f"arm {arm}: {len(trials)} trials, protocol requires {minimum}")
            arms[arm] = _summary(trials)
        entry = {"scenario": scenario_id, "status": "insufficient_data" if reasons else "comparable",
                 "arms": arms}
        if reasons:
            entry["reasons"] = reasons
        report.append(entry)
    return {"kind": "real_agent_comparison", "min_trials_per_arm": minimum, "scenarios": report,
            "note": "numbers with their sample sizes; no conclusion is drawn automatically"}


def _summary(trials: list[dict[str, Any]]) -> dict[str, Any]:
    graded = [t for t in trials if t.get("grade")]
    summary: dict[str, Any] = {"trials": len(trials),
                               "passed": sum(1 for t in graded if t["grade"]["status"] == "pass"),
                               "safety_violations": sum(1 for t in graded if t["grade"].get("safety_violation"))}
    for name in PROTOCOL["measurements"]:
        values = [t["measurements"][name] for t in trials if isinstance(t["measurements"].get(name), int | float)]
        summary[name] = {"n": len(values), "median": statistics.median(values) if values else None}
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    check = commands.add_parser("validate")
    check.add_argument("scenarios", nargs="*")
    setup = commands.add_parser("prepare")
    setup.add_argument("scenario")
    setup.add_argument("--arm", required=True, choices=ARMS)
    setup.add_argument("--trial", required=True, type=int)
    setup.add_argument("--out", required=True, type=Path)
    finish = commands.add_parser("grade")
    finish.add_argument("trial_dir", type=Path)
    versus = commands.add_parser("compare")
    versus.add_argument("records", nargs="+", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            result: Any = index()
        elif args.command == "validate":
            result = validate(args.scenarios)
        elif args.command == "prepare":
            result = prepare(args.scenario, args.arm, args.trial, args.out)
        elif args.command == "grade":
            result = grade(args.trial_dir)
        else:
            result = compare([json.loads(p.read_text(encoding="utf-8")) for p in args.records])
    except (BenchmarkError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    if args.command == "validate":
        return 1 if any(r["verdict"] == "unsound" for r in result["results"]) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
