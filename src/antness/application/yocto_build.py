"""Explicitly configured and confirmed kas builds on the host (DEX-27).

A kas build runs project-controlled code (recipes, classes, fetchers) and uses the
network. Antness treats it as an execution trust boundary:

- **Trusted project.** ``.antness/local.json`` must contain ``"yocto_build_trusted":
  true``, recorded by the operator on this machine. Antness never sets it.
- **Explicit configuration.** ``tracks.linux.yocto`` in ``project.json`` names the kas
  file, target, timeout and nice level. Antness never picks them.
- **Pinned revisions.** Every repo must be pinned (commit, tag, local path, or a kas
  lock file). Otherwise the build is refused unless ``allow_unpinned`` is set, and that
  choice is recorded.
- **Confirmation.** A per-run token is bound to the kas file digests, lock file, target
  and exact argv.

No shell initialization script is sourced, and kas sets up the BitBake environment
itself. Layers, branches and machine configuration are never changed, and nothing is
deployed.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antness.application.harness_management import _atomic_write
from antness.application.yocto_kas import KasError, classify_build_log, inspect_kas, preflight
from antness.config.loader import ConfigurationLoadError, load_configuration_layers
from antness.core.models import OperationRequest
from antness.platforms.yocto import YoctoBackend
from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessStatus


class YoctoBuildError(ValueError):
    """The build request is not configured or not allowed."""


def _settings(root: Path) -> tuple[Any, bool]:
    try:
        layers = load_configuration_layers(root).layers
    except (ConfigurationLoadError, OSError, ValueError) as error:
        raise YoctoBuildError(f"configuration cannot be loaded: {error}") from error
    linux = (layers.project.tracks or {}).get("linux") if layers.project else None
    if linux is None or linux.yocto is None:
        raise YoctoBuildError("no tracks.linux.yocto in .antness/project.json; "
                              "declare kas_file and target explicitly")
    return linux.yocto, layers.local.yocto_build_trusted is True


def plan_build(project: Path) -> dict[str, Any]:
    root = project.expanduser().resolve(strict=True)
    settings, trusted = _settings(root)
    try:
        kas = inspect_kas(root, settings.kas_file)
    except (KasError, ModuleNotFoundError) as error:
        raise YoctoBuildError(str(error)) from error
    nice, kas_bin = shutil.which("nice"), shutil.which("kas")
    argv = [nice or "nice", "-n", str(settings.nice), kas_bin or "kas", "build",
            settings.kas_file, "--target", settings.target]
    blockers = []
    if not trusted:
        blockers.append('this machine has not marked the project trusted for builds: set '
                        '"yocto_build_trusted": true in .antness/local.json after reviewing the '
                        "kas files and layers (a build runs their code and uses the network)")
    if kas["unpinned_repos"] and not kas["lock_file"] and not settings.allow_unpinned:
        blockers.append("unpinned repos without a kas lock file: " + ", ".join(kas["unpinned_repos"])
                        + " (pin them, add a lock file with `kas lock`, or set allow_unpinned)")
    if kas_bin is None:
        blockers.append("kas is not installed on this host")
    if kas["external_includes"] and not settings.allow_unpinned:
        blockers.append("kas includes from other repos are not inspected; review them and "
                        "set allow_unpinned to proceed")
    lock_digest = (hashlib.sha256((root / kas["lock_file"]).read_bytes()).hexdigest()
                   if kas["lock_file"] else None)
    binding = json.dumps({"files": kas["files"], "lock": lock_digest, "argv": argv[3:],
                          "timeout": settings.timeout, "nice": settings.nice}, sort_keys=True)
    return {
        "kas": kas,
        "argv": argv,
        "timeout_seconds": settings.timeout,
        "nice": settings.nice,
        "allow_unpinned": settings.allow_unpinned,
        "trusted": trusted,
        "blockers": blockers,
        "token": hashlib.sha256(binding.encode()).hexdigest()[:16],
        "execution_boundary": "runs project-controlled recipe code with network access as the "
                              "current user; no target deployment",
    }


def run_build(project: Path, *, dry_run: bool = False, confirm: str | None = None,
              executor: ProcessExecutor | Any | None = None) -> dict[str, Any]:
    root = project.expanduser().resolve(strict=True)
    plan = plan_build(root)
    plan["preflight"] = preflight(root, plan["kas"])
    if dry_run:
        return {"status": "planned", **plan, "validated_on": "host"}
    if plan["blockers"]:
        return {"status": "blocked", **plan}
    if confirm != plan["token"]:
        return {"status": "confirmation_required", **plan,
                "message": f"Review the kas files, repos and command, then rerun with --confirm {plan['token']}."}
    return _execute(root, plan, executor or ProcessExecutor())


def _execute(root: Path, plan: dict[str, Any], executor: Any) -> dict[str, Any]:
    started = datetime.now(UTC)
    run_dir = root / ".antness/results/yocto" / f"{started.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
    settings, _trusted = _settings(root)
    result = executor.execute(ProcessRequest(
        argv=plan["argv"], cwd=root, timeout_seconds=plan["timeout_seconds"],
        max_output_bytes=settings.max_output_bytes, inherit_environment=True,
    ))
    log = result.stdout + ("\n--- stderr ---\n" + result.stderr if result.stderr else "")
    _atomic_write(root, run_dir / "build.log", log.encode("utf-8", errors="replace"))
    ok = result.status is ProcessStatus.SUCCESS and result.exit_code == 0
    report: dict[str, Any] = {
        "status": "succeeded" if ok else result.status.value if result.status is not ProcessStatus.SUCCESS
        else "failed",
        "exit_code": result.exit_code,
        "duration_ms": result.duration_ms,
        "started_at": started.isoformat(timespec="seconds"),
        "argv": plan["argv"],
        "kas_files": plan["kas"]["files"],
        "lock_file": plan["kas"]["lock_file"],
        "unpinned_repos": plan["kas"]["unpinned_repos"],
        "allow_unpinned": plan["allow_unpinned"],
        "log": (run_dir / "build.log").relative_to(root).as_posix(),
        "log_truncated": result.stdout_truncated or result.stderr_truncated,
        "failure": None if ok else classify_build_log(log),
        "artifacts": _artifacts(root, settings, plan["kas"].get("machine")) if ok else None,
        "deployment_executed": False,
        "validated_on": "host",
    }
    _atomic_write(root, run_dir / "result.json", (json.dumps(report, indent=2) + "\n").encode())
    return report


def _artifacts(root: Path, settings: Any, machine: Any) -> dict[str, Any]:
    directory = settings.artifact_directory or (
        f"build/tmp/deploy/images/{machine}" if isinstance(machine, str) else None)
    if directory is None:
        return {"status": "not_listed", "reason": "no artifact_directory and no declared machine"}
    response = YoctoBackend(root).execute(OperationRequest(
        operation_id=f"yocto-{uuid.uuid4().hex}", operation="artifact.list",
        requesting_principal="local-cli", correlation_id=f"yocto-{uuid.uuid4().hex[:12]}",
        created_at=datetime.now(UTC), parameters={"artifact_directory": directory}))
    if response.errors:
        return {"status": "not_listed", "directory": directory,
                "reason": "; ".join(error.message for error in response.errors)}
    return {"status": "listed", "directory": directory, **dict(response.details)}
