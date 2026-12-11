"""kas configuration inspection, host preflight and build-log classification (DEX-27).

Everything here is static. The kas YAML is read with the bounded safe loader, and
includes are followed only for files inside the project. BitBake metadata is never
evaluated: machine, distro and target are what the kas files declare, not BitBake's
effective configuration.
"""
from __future__ import annotations

import hashlib
import locale
import os
import re
import shutil
from pathlib import Path
from typing import Any

from antness.platforms.torizon import _load_yaml, _redact_string

_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
_MAX_INCLUDES = 16
HOST_TOOLS = ("kas", "git", "python3", "gcc", "g++", "make", "chrpath", "diffstat", "gawk",
              "lz4", "zstd", "file", "cpio", "wget", "tar", "xz")


class KasError(ValueError):
    """The kas configuration cannot be read safely."""


def _inside(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise KasError(f"{path} is outside the project")
    if not resolved.is_file():
        raise KasError(f"{path} does not exist")
    if resolved.stat().st_size > 1_000_000:
        raise KasError(f"{path} exceeds 1 MB")
    return resolved


def _load(root: Path, path: Path, seen: list[Path]) -> list[tuple[Path, dict[str, Any]]]:
    resolved = _inside(root, path)
    if resolved in seen:
        return []
    if len(seen) >= _MAX_INCLUDES:
        raise KasError("too many kas includes")
    seen.append(resolved)
    document = _load_yaml(resolved.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("header"), dict):
        raise KasError(f"{path} is not a kas configuration (missing header)")
    chain: list[tuple[Path, dict[str, Any]]] = []
    for include in document["header"].get("includes") or []:
        if isinstance(include, str):
            chain += _load(root, resolved.parent / include, seen)
        elif isinstance(include, dict):
            chain.append((resolved, {"_external_include": str(include.get("repo"))}))
    chain.append((resolved, document))
    return chain


def _pin(spec: dict[str, Any]) -> tuple[str, str | None]:
    if spec.get("path") and not spec.get("url"):
        return "local", str(spec["path"])
    commit = spec.get("commit")
    if isinstance(commit, str) and _SHA.fullmatch(commit):
        return "commit", commit
    if isinstance(commit, str):
        return "ref-in-commit-field", commit
    if spec.get("tag"):
        return "tag", str(spec["tag"])
    if spec.get("branch") or spec.get("refspec"):
        return "branch", str(spec.get("branch") or spec.get("refspec"))
    return "none", None


def inspect_kas(project: Path, kas_file: str) -> dict[str, Any]:
    """Return the merged, declared kas configuration and the pin state of each repo."""
    root = project.expanduser().resolve()
    chain = _load(root, root / kas_file, [])
    merged: dict[str, Any] = {"repos": {}, "local_conf_header": [], "env": []}
    external = []
    for _path, document in chain:
        if "_external_include" in document:
            external.append(document["_external_include"])
            continue
        for key in ("machine", "distro", "target", "build_system"):
            if key in document:
                merged[key] = document[key]
        for name, spec in (document.get("repos") or {}).items():
            merged["repos"][name] = {**merged["repos"].get(name, {}), **(spec or {})}
        merged["local_conf_header"] += list((document.get("local_conf_header") or {}).keys())
        merged["env"] += list((document.get("env") or {}).keys())
    lock = root / kas_file
    lock = lock.with_name(lock.name.replace(".yml", ".lock.yml").replace(".yaml", ".lock.yaml"))
    repos = []
    for name, spec in merged["repos"].items():
        kind, value = _pin(spec)
        repos.append({"name": name, "url": _redact_string(str(spec["url"])) if spec.get("url") else None,
                      "pin": kind, "ref": value,
                      "layers": sorted((spec.get("layers") or {}).keys())})
    unpinned = [r["name"] for r in repos if r["pin"] in {"branch", "none"}]
    return {
        "kas_file": kas_file,
        "files": [{"path": str(path.relative_to(root)),
                   "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                  for path in dict.fromkeys(path for path, _doc in chain)],
        "external_includes": external,
        "machine": merged.get("machine"),
        "distro": merged.get("distro"),
        "target": merged.get("target"),
        "repos": repos,
        "unpinned_repos": unpinned,
        "lock_file": str(lock.relative_to(root)) if lock.is_file() else None,
        "local_conf_header_sections": merged["local_conf_header"],
        "env_names": merged["env"],
        "note": "declared kas configuration; BitBake's effective configuration was not evaluated",
    }


def preflight(project: Path, kas: dict[str, Any] | None = None) -> dict[str, Any]:
    """Report host prerequisites without running BitBake or kas."""
    root = project.expanduser().resolve()
    usage = shutil.disk_usage(root)
    encoding = locale.getpreferredencoding(False)
    tools = {name: shutil.which(name) for name in HOST_TOOLS}
    missing = [name for name, path in tools.items() if path is None]
    checks = {
        "tools": tools,
        "missing_tools": missing,
        "free_disk_gib": round(usage.free / 2**30, 1),
        "cpu_count": os.cpu_count(),
        "locale_utf8": encoding.lower().replace("-", "") == "utf8",
        "unpinned_repos": (kas or {}).get("unpinned_repos", []),
        "lock_file": (kas or {}).get("lock_file"),
    }
    blockers = []
    if "kas" in missing:
        blockers.append("kas is not installed (pip install kas, or use kas-container)")
    if not checks["locale_utf8"]:
        blockers.append("BitBake requires a UTF-8 locale")
    return {**checks, "blockers": blockers,
            "note": "compare free disk space and tools with the Yocto Project system requirements "
                    "for your release; Antness does not assume a threshold"}


_FAILURES = (
    ("disk_full", re.compile(r"No space left on device")),
    ("fetch", re.compile(r"Fetcher failure|do_fetch.*failed|Unable to fetch URL")),
    ("parse", re.compile(r"ParseError|ExpansionError|Failure expanding variable")),
    ("dependency", re.compile(r"Nothing PROVIDES|Nothing RPROVIDES|missing or unbuildable dependency")),
    ("qa", re.compile(r"QA Issue")),
    ("compile", re.compile(r"do_compile.*failed|Task .*do_compile\) failed")),
    ("install_package", re.compile(r"do_(install|package|rootfs|image\w*).*failed")),
    ("kas_config", re.compile(r"kas.*(ERROR|error).*(config|repo|checkout)", re.IGNORECASE)),
)


def classify_build_log(text: str) -> dict[str, Any]:
    """Classify a failed build log by its first matching cause; keep matching lines."""
    errors = [line for line in text.splitlines() if line.startswith(("ERROR:", "ERROR ")) or " ERROR " in line]
    recipes = sorted(set(re.findall(
        r"Task \((?:mc:[\w-]+:)?(?:[^)]*/)?([\w.+-]+?)_[^/)]*\.bb:do_\w+\) failed", text)))
    category = next((name for name, pattern in _FAILURES if pattern.search(text)), "unknown")
    return {"category": category, "failed_recipes": recipes, "error_lines": errors[-40:],
            "note": "heuristic classification of the log text; read the log for the cause"}
