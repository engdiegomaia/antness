"""Evidence-based, read-only inspection for Yocto/OpenEmbedded workspaces.

Static configuration text is reported as a hint only. This backend does not source
environment scripts, execute BitBake, parse recipe Python, or infer expanded variables.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from antness.core.models import (
    OperationError,
    OperationErrorCode,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    ValidationEnvironment,
)
from antness.platforms.base import BackendDescriptor, PlatformOperation, PlatformTrack

_BACKEND_NAME = "linux.yocto"
_MAX_CONFIG_BYTES = 1_000_000
_MAX_SCAN_DIRECTORIES = 20_000
_MAX_SCAN_DEPTH = 8
_MAX_RECIPE_FILES = 30_000
_MAX_REPORTED_ITEMS = 200
_MAX_ARTIFACT_FILES = 1_000
_MAX_ARTIFACT_DIRECTORY_FILES = 100_000
_IGNORED_DIRECTORIES = frozenset(
    {".git", ".hg", ".svn", ".venv", "__pycache__", "downloads", "sstate-cache", "node_modules"}
)
_LITERAL_ASSIGNMENT = re.compile(
    r"^\s*([A-Z][A-Z0-9_]*)\s*(\?\?=|\?=|\+=|=\+|:=|=)\s*(['\"])(.*)$"
)
_SUPPORTED_STATIC_VARIABLES = frozenset({"BBLAYERS", "MACHINE", "DISTRO", "PACKAGE_CLASSES"})
_UNRESOLVED_VARIABLE = re.compile(r"\$\{|\$\(|\b(?:@|python)\b")


@dataclass(frozen=True, slots=True)
class _Assignment:
    name: str
    operator: str
    value: str
    line: int


def _read_text(path: Path, *, root: Path, max_bytes: int = _MAX_CONFIG_BYTES) -> str:
    """Read one bounded, regular workspace file without following its final symlink."""
    if not _within(root, path) or _contains_symlink(root, path):
        raise ValueError("configuration path escapes the selected workspace")
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError("configuration file is unavailable") from error
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("configuration entry must be a regular non-symlink file")
    if metadata.st_size > max_bytes:
        raise ValueError("configuration file exceeds the supported size")
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise ValueError("safe no-follow file access is unavailable on this platform")
    flags = os.O_RDONLY | nofollow
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as stream:
            raw = stream.read(max_bytes + 1)
    except OSError as error:
        raise ValueError("configuration file could not be read safely") from error
    if len(raw) > max_bytes:
        raise ValueError("configuration file exceeds the supported size")
    return raw.decode("utf-8", errors="replace")


def _quoted_end(value: str, quote: str) -> int | None:
    escaped = False
    for index, character in enumerate(value):
        if character == quote and not escaped:
            return index
        if character == "\\" and not escaped:
            escaped = True
        else:
            escaped = False
    return None


def _parse_static_assignments(text: str, names: frozenset[str]) -> tuple[_Assignment, ...]:
    """Extract simple quoted values only; never evaluate BitBake expressions."""
    lines = text.splitlines()
    assignments: list[_Assignment] = []
    index = 0
    while index < len(lines):
        start_line = index + 1
        match = _LITERAL_ASSIGNMENT.match(lines[index])
        if not match or match.group(1) not in names:
            index += 1
            continue
        name, operator, quote, first = match.groups()
        chunks: list[str] = []
        current = first
        consumed = 0
        while True:
            end = _quoted_end(current, quote)
            consumed += len(current) + 1
            if consumed > 65_536:
                chunks = []
                break
            if end is not None:
                chunks.append(current[:end])
                break
            chunks.append(current.rstrip().removesuffix("\\"))
            index += 1
            if index >= len(lines):
                chunks = []
                break
            current = lines[index]
        if chunks:
            value = " ".join(chunks).replace("\\", " ").strip()
            assignments.append(_Assignment(name, operator, value, start_line))
        index += 1
    return tuple(assignments)


def _is_static_value(value: str) -> bool:
    return bool(value) and not _UNRESOLVED_VARIABLE.search(value)


def _within(root: Path, candidate: Path) -> bool:
    try:
        # Compare lexical absolute paths first. Resolving the candidate here would
        # erase evidence that an input traversed a symlink before we can reject it.
        Path(os.path.abspath(candidate)).relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _contains_symlink(root: Path, candidate: Path) -> bool:
    try:
        relative = candidate.absolute().relative_to(root.absolute())
    except ValueError:
        return True
    current = root
    for part in relative.parts:
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def _walk_directories(
    root: Path, *, max_depth: int = _MAX_SCAN_DEPTH
) -> Iterator[tuple[Path, list[str]]]:
    for visited, (current_text, directories, files) in enumerate(
        os.walk(root, topdown=True, followlinks=False), start=1
    ):
        current = Path(current_text)
        files.sort()
        depth = len(current.relative_to(root).parts)
        directories[:] = sorted(
            name
            for name in directories
            if name not in _IGNORED_DIRECTORIES
            and not (current / name).is_symlink()
            and depth < max_depth
        )
        if visited > _MAX_SCAN_DIRECTORIES:
            break
        yield current, files


class YoctoBackend:
    """Read-only Yocto workspace backend with bounded filesystem inspection."""

    descriptor = BackendDescriptor(
        name=_BACKEND_NAME,
        version="1.0",
        track=PlatformTrack.LINUX,
        operations=frozenset(
            {
                PlatformOperation.DETECT,
                PlatformOperation.INSPECT,
                PlatformOperation.VALIDATE,
                PlatformOperation.DIAGNOSTICS,
                PlatformOperation.ARTIFACTS,
            }
        ),
    )

    def __init__(
        self,
        workspace: str | Path,
        *,
        build_directory: str | Path | None = None,
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Yocto workspace must be an existing directory")
        self.configured_build_directory: Path | None = None
        if build_directory is not None:
            selected = Path(build_directory).expanduser()
            if not selected.is_absolute():
                selected = self.workspace / selected
            selected = Path(os.path.abspath(selected))
            if not selected.is_dir() or not _within(self.workspace, selected):
                raise ValueError("selected Yocto build directory must be inside the workspace")
            if _contains_symlink(self.workspace, selected):
                raise ValueError("selected Yocto build directory cannot traverse symlinks")
            self.configured_build_directory = selected

    def execute(self, request: OperationRequest) -> OperationResult:
        return self.execute_with_context(request)

    def execute_with_context(
        self, request: OperationRequest, *, cancellation: Event | None = None
    ) -> OperationResult:
        if not isinstance(request, OperationRequest):
            raise TypeError("Yocto backend requires a validated OperationRequest")
        if cancellation is not None and cancellation.is_set():
            return self._result(
                request,
                OperationStatus.CANCELLED,
                OperationErrorCode.CANCELLED,
                "operation cancelled before filesystem inspection",
                details={"side_effect_state": "not_started"},
            )
        if request.backend not in (None, self.descriptor.name):
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.TARGET_MISMATCH,
                "request selects a different platform backend",
            )
        try:
            operation = PlatformOperation(request.operation)
        except ValueError:
            operation = None
        if operation not in self.descriptor.operations:
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.UNSUPPORTED,
                f"Yocto backend does not implement operation {request.operation!r}",
            )
        if operation is PlatformOperation.DETECT:
            return self._detect(request)
        if operation is PlatformOperation.DIAGNOSTICS:
            return self._diagnostics(request)
        if operation is PlatformOperation.ARTIFACTS:
            return self._artifacts(request)
        if request.parameters:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "Yocto inspect and validate operations do not accept caller-controlled paths",
            )
        selected, candidates, selection_error = self._select_build_directory()
        if selection_error:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                selection_error,
                details={"build_directory_candidates": [str(path) for path in candidates]},
            )
        if selected is None:
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.NOT_FOUND,
                "no Yocto build directory was identified by both conf/local.conf and conf/bblayers.conf",
                details={"build_directory_candidates": []},
            )
        try:
            evidence = self._inspect_build(selected)
        except (OSError, ValueError) as error:
            return self._result(
                request,
                OperationStatus.FAILED,
                OperationErrorCode.EXECUTION_FAILED,
                str(error),
                details={"build_directory": str(selected)},
            )
        status = OperationStatus.SUCCESS
        errors: tuple[OperationError, ...] = ()
        if operation is PlatformOperation.VALIDATE and evidence["validation_errors"]:
            status = OperationStatus.FAILED
            errors = tuple(
                OperationError(code=OperationErrorCode.INVALID_REQUEST, message=message)
                for message in evidence["validation_errors"][:20]
            )
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=status,
            risk=RiskLevel.R0,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=0,
            details=evidence,
            errors=errors,
        )

    def _find_build_directories(self) -> list[Path]:
        candidates: list[Path] = []
        for directory, files in _walk_directories(self.workspace):
            if directory.name == "conf" and {"local.conf", "bblayers.conf"}.issubset(files):
                build_dir = directory.parent
                if _within(self.workspace, build_dir) and not _contains_symlink(self.workspace, build_dir):
                    candidates.append(build_dir.resolve())
        return sorted(set(candidates), key=str)[:_MAX_REPORTED_ITEMS]

    def _select_build_directory(self) -> tuple[Path | None, list[Path], str | None]:
        candidates = self._find_build_directories()
        if self.configured_build_directory is not None:
            selected = self.configured_build_directory
            if selected not in candidates:
                return None, candidates, "explicit Yocto build directory lacks the required configuration markers"
            return selected, candidates, None
        if len(candidates) > 1:
            return None, candidates, "multiple Yocto build directories were found; select one explicitly"
        if not candidates:
            return None, candidates, None
        return candidates[0], candidates, None

    def _detect(self, request: OperationRequest) -> OperationResult:
        candidates = self._find_build_directories()
        kas_files: list[str] = []
        layer_markers: list[str] = []
        for directory, files in _walk_directories(self.workspace):
            if directory.name == "conf" and "layer.conf" in files:
                layer_markers.append(str(directory.parent.relative_to(self.workspace)))
            kas_files.extend(
                str(directory / name)
                for name in files
                if name.startswith("kas") and Path(name).suffix.lower() in {".yml", ".yaml"}
            )
            if len(kas_files) >= _MAX_REPORTED_ITEMS or len(layer_markers) >= _MAX_REPORTED_ITEMS:
                break
        found = bool(candidates or kas_files or layer_markers)
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=OperationStatus.SUCCESS if found else OperationStatus.UNAVAILABLE,
            risk=RiskLevel.R0,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=0,
            details={
                "workspace": str(self.workspace),
                "build_directories": [str(path) for path in candidates],
                "layer_markers": layer_markers[:_MAX_REPORTED_ITEMS],
                "kas_descriptors": kas_files[:_MAX_REPORTED_ITEMS],
                "selection": "explicit required" if len(candidates) > 1 else "unique marker evidence",
            },
            errors=() if found else (
                OperationError(
                    code=OperationErrorCode.NOT_FOUND,
                    message="no Yocto build, layer, or KAS markers were found",
                ),
            ),
        )

    def _diagnostics(self, request: OperationRequest) -> OperationResult:
        if request.parameters:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "Yocto diagnostics do not accept parameters",
            )
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=OperationStatus.SUCCESS,
            risk=RiskLevel.R0,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=0,
            details={
                "bitbake": shutil.which("bitbake"),
                "bitbake_layers": shutil.which("bitbake-layers"),
                "execution": "not_run",
                "environment_script": "not_sourced",
            },
        )

    def _inspect_build(self, build_dir: Path) -> dict[str, Any]:
        conf_dir = build_dir / "conf"
        local_text = _read_text(conf_dir / "local.conf", root=self.workspace)
        layers_text = _read_text(conf_dir / "bblayers.conf", root=self.workspace)
        local = _parse_static_assignments(local_text, _SUPPORTED_STATIC_VARIABLES)
        raw_layers = _parse_static_assignments(layers_text, frozenset({"BBLAYERS"}))
        layer_entries: list[dict[str, Any]] = []
        unresolved_layer_values: list[str] = []
        for assignment in raw_layers:
            try:
                candidates = shlex.split(assignment.value, comments=False, posix=True)
            except ValueError:
                unresolved_layer_values.append(assignment.value[:2048])
                continue
            for value in candidates:
                if "${TOPDIR}" in value:
                    value = value.replace("${TOPDIR}", str(build_dir))
                elif _UNRESOLVED_VARIABLE.search(value):
                    unresolved_layer_values.append(value[:2048])
                    continue
                candidate = Path(value)
                if not candidate.is_absolute():
                    unresolved_layer_values.append(value[:2048])
                    continue
                if not _within(self.workspace, candidate) or _contains_symlink(self.workspace, candidate):
                    layer_entries.append(
                        {"configured_path": value, "status": "outside_workspace_or_symlink", "path": None}
                    )
                    continue
                layer_entries.append(self._inspect_layer(value, candidate))
                if len(layer_entries) >= _MAX_REPORTED_ITEMS:
                    break
            if len(layer_entries) >= _MAX_REPORTED_ITEMS:
                break
        static_configuration: dict[str, dict[str, Any]] = {}
        for name in ("MACHINE", "DISTRO", "PACKAGE_CLASSES", "BBLAYERS"):
            assignments = raw_layers if name == "BBLAYERS" else local
            items = [item for item in assignments if item.name == name]
            static_configuration[name] = {
                "literal_candidates": [item.value for item in items if _is_static_value(item.value)],
                "unresolved_candidates": [item.value for item in items if not _is_static_value(item.value)],
                "effective_value": None,
                "source_lines": [item.line for item in items],
            }
        validation_errors = []
        for config_name in ("local.conf", "bblayers.conf"):
            if not (conf_dir / config_name).is_file():
                validation_errors.append(f"missing conf/{config_name}")
        if not raw_layers:
            validation_errors.append("bblayers.conf has no supported literal BBLAYERS assignment")
        for layer in layer_entries:
            if layer["status"] in {"missing_layer_directory", "missing_layer_conf", "outside_workspace_or_symlink"}:
                validation_errors.append(f"configured layer {layer['configured_path']!r}: {layer['status']}")
        return {
            "workspace": str(self.workspace),
            "build_directory": str(build_dir),
            "configuration": static_configuration,
            "configuration_semantics": "literal hints only; BitBake-expanded effective values are not available",
            "layers": layer_entries,
            "unresolved_layer_values": unresolved_layer_values[:_MAX_REPORTED_ITEMS],
            "validation_errors": validation_errors[:_MAX_REPORTED_ITEMS],
            "bitbake_executed": False,
            "environment_script_sourced": False,
        }

    def _inspect_layer(self, configured_path: str, layer_dir: Path) -> dict[str, Any]:
        if not layer_dir.is_dir():
            return {"configured_path": configured_path, "path": str(layer_dir), "status": "missing_layer_directory"}
        layer_conf = layer_dir / "conf" / "layer.conf"
        if not layer_conf.is_file() or layer_conf.is_symlink():
            return {"configured_path": configured_path, "path": str(layer_dir), "status": "missing_layer_conf"}
        text = _read_text(layer_conf, root=self.workspace)
        priority_values: list[str] = []
        for line in text.splitlines():
            match = re.match(r"^\s*BBFILE_PRIORITY_[A-Za-z0-9_-]+\s*(?:\?=|:=|=)\s*['\"]([^'\"]+)['\"]", line)
            if match:
                priority_values.append(match.group(1))
        recipe_names: list[str] = []
        recipe_count = 0
        append_count = 0
        files_seen = 0
        for directory, files in _walk_directories(layer_dir, max_depth=_MAX_SCAN_DEPTH):
            for filename in files:
                if filename.endswith(".bb"):
                    recipe_count += 1
                    if len(recipe_names) < _MAX_REPORTED_ITEMS:
                        recipe_names.append(filename[:-3])
                elif filename.endswith(".bbappend"):
                    append_count += 1
                files_seen += 1
                if files_seen >= _MAX_RECIPE_FILES:
                    break
            if files_seen >= _MAX_RECIPE_FILES:
                break
        machine_dir = layer_dir / "conf" / "machine"
        machines: list[str] = []
        if (
            machine_dir.is_dir()
            and not _contains_symlink(self.workspace, machine_dir)
        ):
            try:
                with os.scandir(machine_dir) as iterator:
                    for index, entry in enumerate(iterator):
                        if index >= _MAX_SCAN_DIRECTORIES:
                            break
                        if (
                            entry.name.endswith(".conf")
                            and entry.is_file(follow_symlinks=False)
                        ):
                            machines.append(Path(entry.name).stem)
            except OSError:
                machines = []
        machines = sorted(machines)[:_MAX_REPORTED_ITEMS]
        return {
            "configured_path": configured_path,
            "path": str(layer_dir),
            "status": "ok",
            "layer_conf": str(layer_conf.relative_to(layer_dir)),
            "priority_literal_hints": priority_values[:20],
            "recipe_count_bounded": recipe_count,
            "bbappend_count_bounded": append_count,
            "recipe_names": sorted(recipe_names),
            "machine_metadata": machines,
            "scan_limit_reached": files_seen >= _MAX_RECIPE_FILES,
        }

    def _artifacts(self, request: OperationRequest) -> OperationResult:
        if set(request.parameters) != {"artifact_directory"}:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "artifact inventory requires one explicit artifact_directory inside the workspace",
            )
        value = request.parameters["artifact_directory"]
        if not isinstance(value, str) or not value or "\x00" in value:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "artifact_directory must be a non-empty in-workspace path",
            )
        directory = Path(value).expanduser()
        if not directory.is_absolute():
            directory = self.workspace / directory
        if not _within(self.workspace, directory) or _contains_symlink(self.workspace, directory):
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.TARGET_MISMATCH,
                "artifact directory escapes the workspace or traverses a symlink",
            )
        if not directory.is_dir():
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.NOT_FOUND,
                "explicit artifact directory does not exist",
            )
        files_seen = 0
        entries: list[dict[str, Any]] = []
        try:
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    files_seen += 1
                    if files_seen > _MAX_ARTIFACT_DIRECTORY_FILES:
                        break
                    if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                    metadata = entry.stat(follow_symlinks=False)
                    entries.append(
                        {
                            "name": entry.name,
                            "path": str(directory / entry.name),
                            "size_bytes": metadata.st_size,
                            "modified_timestamp_ns": metadata.st_mtime_ns,
                        }
                    )
        except OSError as error:
            return self._result(
                request,
                OperationStatus.FAILED,
                OperationErrorCode.EXECUTION_FAILED,
                f"artifact directory could not be inspected ({type(error).__name__})",
            )
        entries.sort(key=lambda item: item["name"])
        scan_truncated = (
            files_seen > _MAX_ARTIFACT_DIRECTORY_FILES
            or len(entries) > _MAX_ARTIFACT_FILES
        )
        entries = entries[:_MAX_ARTIFACT_FILES]
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=OperationStatus.SUCCESS,
            risk=RiskLevel.R0,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=0,
            details={
                "artifact_directory": str(directory),
                "files": entries,
                "reported_count": len(entries),
                "scan_truncated": scan_truncated,
                "hashes_computed": False,
            },
        )

    def _result(
        self,
        request: OperationRequest,
        status: OperationStatus,
        code: OperationErrorCode,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> OperationResult:
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=status,
            risk=RiskLevel.R0,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=0,
            details=details or {},
            errors=(OperationError(code=code, message=message),),
        )
