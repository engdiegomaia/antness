"""Bounded, read-only inspection of Torizon Compose and tcbuild workspaces."""

from __future__ import annotations

import importlib
import os
import posixpath
import re
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path
from threading import Event
from typing import Any, cast
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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

_BACKEND_NAME = "linux.torizon"
_MAX_CONFIG_BYTES = 1_000_000
_MAX_SCAN_DIRECTORIES = 20_000
_MAX_SCAN_DEPTH = 8
_MAX_REPORTED_ITEMS = 200
_MAX_ARTIFACT_ENTRIES = 100_000
_MAX_YAML_ALIASES = 64
_MAX_YAML_NODES = 50_000
_MAX_YAML_DEPTH = 80
_COMPOSE_FILES = frozenset(
    {"compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"}
)
_TCBUILD_FILES = frozenset({"tcbuild.yaml", "tcbuild.yml"})
_IGNORED_DIRECTORIES = frozenset(
    {".git", ".hg", ".svn", ".venv", "__pycache__", "node_modules", "build", "deploy"}
)
_INTERPOLATION = re.compile(r"\$(?:\{[^}]+}|[A-Za-z_][A-Za-z0-9_]*)|\$\([^)]+\)")
_USER_INFO = re.compile(r"(://)[^/@\s]+@")
_URI_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class _CancelledInspection(Exception):
    """Raised when a bounded filesystem inspection observes cancellation."""


def _within(root: Path, candidate: Path) -> bool:
    try:
        Path(os.path.abspath(candidate)).relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _contains_symlink(root: Path, candidate: Path) -> bool:
    try:
        parts = Path(os.path.abspath(candidate)).relative_to(root.resolve()).parts
    except (OSError, ValueError):
        return True
    current = root.resolve()
    for part in parts:
        current = current / part
        try:
            if current.is_symlink():
                return True
        except OSError:
            return True
    return False


def _directory_flags() -> int:
    nofollow = getattr(os, "O_NOFOLLOW", None)
    directory = getattr(os, "O_DIRECTORY", None)
    if nofollow is None or directory is None or os.open not in os.supports_dir_fd:
        raise ValueError(
            "safe descriptor-relative no-follow access is unavailable on this platform"
        )
    return cast(int, os.O_RDONLY | nofollow | directory)


def _file_flags() -> int:
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None or os.open not in os.supports_dir_fd:
        raise ValueError(
            "safe descriptor-relative no-follow access is unavailable on this platform"
        )
    return cast(int, os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0))


def _open_workspace_directory(root: Path, candidate: Path) -> int:
    """Open a directory by walking each component relative to trusted directory fds."""
    absolute = Path(os.path.abspath(candidate))
    try:
        relative = absolute.relative_to(root.resolve())
    except (OSError, ValueError) as error:
        raise ValueError("directory path escapes the workspace") from error
    flags = _directory_flags()
    descriptor = os.open(root.resolve(), flags)
    try:
        for component in relative.parts:
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _open_workspace_file(root: Path, path: Path) -> int:
    absolute = Path(os.path.abspath(path))
    try:
        relative = absolute.relative_to(root.resolve())
    except (OSError, ValueError) as error:
        raise ValueError("file path escapes the workspace") from error
    if not relative.parts:
        raise ValueError("a regular workspace file is required")
    directory_fd = _open_workspace_directory(root, root.resolve() / Path(*relative.parts[:-1]))
    try:
        return os.open(relative.parts[-1], _file_flags(), dir_fd=directory_fd)
    finally:
        os.close(directory_fd)


def _read_text(path: Path, *, root: Path) -> str:
    if not _within(root, path):
        raise ValueError("configuration path escapes the workspace or traverses a symlink")
    try:
        descriptor = _open_workspace_file(root, path)
    except OSError as error:
        raise ValueError(
            "configuration file could not be opened safely; symlink traversal or a filesystem race may be present"
        ) from error
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("configuration entry must be a regular non-symlink file")
        if metadata.st_size > _MAX_CONFIG_BYTES:
            raise ValueError("configuration file exceeds the supported size")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            raw = stream.read(_MAX_CONFIG_BYTES + 1)
    except ValueError:
        raise
    except OSError as error:
        raise ValueError("configuration file could not be read safely") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(raw) > _MAX_CONFIG_BYTES:
        raise ValueError("configuration file exceeds the supported size")
    return raw.decode("utf-8", errors="replace")


def _yaml_module() -> Any:
    try:
        return importlib.import_module("yaml")
    except ImportError:
        return None


def _validate_yaml_shape(value: Any) -> None:
    stack: list[tuple[Any, int]] = [(value, 0)]
    seen_containers: set[int] = set()
    visited = 0
    while stack:
        current, depth = stack.pop()
        visited += 1
        if visited > _MAX_YAML_NODES:
            raise ValueError("YAML document exceeds the supported node count")
        if depth > _MAX_YAML_DEPTH:
            raise ValueError("YAML document exceeds the supported nesting depth")
        if isinstance(current, (dict, list, tuple)):
            identity = id(current)
            if identity in seen_containers:
                raise ValueError("YAML aliases or cycles are not supported in inspected data")
            seen_containers.add(identity)
            values = current.items() if isinstance(current, dict) else enumerate(current)
            for key, item in values:
                stack.append((key, depth + 1))
                stack.append((item, depth + 1))


def _load_yaml(text: str) -> Any:
    yaml = _yaml_module()
    if yaml is None:
        raise ModuleNotFoundError("PyYAML is required; install the optional 'torizon' extra")
    aliases = 0
    nodes = 0
    depth = 0
    try:
        for event in yaml.parse(text):
            event_name = type(event).__name__
            if event_name == "AliasEvent":
                aliases += 1
                if aliases > _MAX_YAML_ALIASES:
                    raise ValueError("YAML document exceeds the supported alias count")
            if event_name in {
                "ScalarEvent",
                "AliasEvent",
                "MappingStartEvent",
                "SequenceStartEvent",
            }:
                nodes += 1
                if nodes > _MAX_YAML_NODES:
                    raise ValueError("YAML document exceeds the supported node count")
            if event_name in {"MappingStartEvent", "SequenceStartEvent"}:
                depth += 1
                if depth > _MAX_YAML_DEPTH:
                    raise ValueError("YAML document exceeds the supported nesting depth")
            elif event_name in {"MappingEndEvent", "SequenceEndEvent"}:
                depth -= 1
    except Exception as error:
        if isinstance(error, ValueError) and str(error).startswith("YAML document exceeds"):
            raise
        raise ValueError(f"invalid YAML syntax ({type(error).__name__})") from error

    def construct_unique_mapping(loader: Any, node: Any, deep: bool = False) -> dict[Any, Any]:
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            try:
                duplicate = key in mapping
            except TypeError as error:
                raise ValueError("YAML mapping keys must be scalar values") from error
            if duplicate:
                raise ValueError("duplicate YAML mapping key")
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    loader_type = type(
        "UniqueSafeLoader",
        (yaml.SafeLoader,),
        {"construct_mapping": construct_unique_mapping},
    )
    try:
        value = yaml.load(text, Loader=loader_type)
    except Exception as error:
        raise ValueError(f"invalid or unsupported YAML ({type(error).__name__})") from error
    _validate_yaml_shape(value)
    return value


def _walk_directories(
    root: Path, cancellation: Event | None = None
) -> Iterator[tuple[Path, list[str]]]:
    for visited, (current_text, directories, files) in enumerate(
        os.walk(root, topdown=True, followlinks=False), start=1
    ):
        if cancellation is not None and cancellation.is_set():
            raise _CancelledInspection
        current = Path(current_text)
        files.sort()
        depth = len(current.relative_to(root).parts)
        directories[:] = sorted(
            name
            for name in directories
            if name not in _IGNORED_DIRECTORIES
            and not (current / name).is_symlink()
            and depth < _MAX_SCAN_DEPTH
        )
        if visited > _MAX_SCAN_DIRECTORIES:
            break
        yield current, files


def _safe_value(value: Any, *, limit: int = 512) -> Any:
    if isinstance(value, str):
        value = _redact_string(value)
        if _INTERPOLATION.search(value):
            return {"declared": value[:limit], "resolved": None}
        return value[:limit]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_safe_value(item, limit=limit) for item in value[:_MAX_REPORTED_ITEMS]]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in list(value.items())[:_MAX_REPORTED_ITEMS]:
            if isinstance(key, str):
                normalized = re.sub(r"[^a-z0-9]", "", key.lower())
                if any(
                    marker in normalized
                    for marker in (
                        "password",
                        "passwd",
                        "token",
                        "secret",
                        "apikey",
                        "authorization",
                        "credential",
                        "privatekey",
                        "signature",
                        "sig",
                    )
                ):
                    result[key[:128]] = "[redacted]"
                else:
                    result[key[:128]] = _safe_value(item, limit=limit)
        return result
    return {"declared_type": type(value).__name__, "value": None}


def _redact_string(value: str) -> str:
    value = _USER_INFO.sub(r"\1[redacted]@", value)
    if not _URI_SCHEME.match(value):
        return value
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "remote_uri_redacted"
    query = []
    for key, item in parse_qsl(parsed.query, keep_blank_values=True):
        normalized = re.sub(r"[^a-z0-9]", "", key.lower())
        sensitive = any(
            marker in normalized
            for marker in (
                "password",
                "passwd",
                "token",
                "secret",
                "apikey",
                "authorization",
                "credential",
                "privatekey",
                "signature",
                "sig",
            )
        )
        query.append((key, "[redacted]" if sensitive else item))
    return urlunsplit(parsed._replace(query=urlencode(query)))


def _normalized_host_path(value: str) -> str:
    return posixpath.normpath(value)


def _broad_device_source(value: Any) -> bool:
    source_value: Any
    if isinstance(value, str):
        source_value = value.split(":", 1)[0]
    elif isinstance(value, dict):
        source_value = value.get("path_on_host")
        if not isinstance(source_value, str):
            return False
    else:
        return False
    return _normalized_host_path(source_value) in {"/", "/dev", "/sys", "/proc"}


def _device_source_assessed(value: Any) -> bool:
    return isinstance(value, str) or (
        isinstance(value, dict) and isinstance(value.get("path_on_host"), str)
    )


def _broad_volume_source(value: Any) -> bool:
    source_value: Any
    if isinstance(value, str):
        source_value = value.split(":", 1)[0]
    elif isinstance(value, dict) and value.get("type") == "bind":
        source_value = value.get("source")
        if not isinstance(source_value, str):
            return False
    else:
        return False
    return _normalized_host_path(source_value) in {
        "/",
        "/dev",
        "/sys",
        "/proc",
        "/var/run/docker.sock",
    }


class TorizonBackend:
    """Read-only Torizon project inspection; image builds and deployments are unavailable."""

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
        self, workspace: str | Path, *, project_directory: str | Path | None = None
    ) -> None:
        self.workspace = Path(workspace).expanduser().resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("Torizon workspace must be an existing directory")
        self.configured_project_directory: Path | None = None
        if project_directory is not None:
            selected = Path(project_directory).expanduser()
            if not selected.is_absolute():
                selected = self.workspace / selected
            selected = Path(os.path.abspath(selected))
            if not selected.is_dir() or not _within(self.workspace, selected):
                raise ValueError("selected Torizon project directory must be inside the workspace")
            if _contains_symlink(self.workspace, selected):
                raise ValueError("selected Torizon project directory cannot traverse symlinks")
            self.configured_project_directory = selected

    def execute(self, request: OperationRequest) -> OperationResult:
        return self.execute_with_context(request)

    def execute_with_context(
        self, request: OperationRequest, *, cancellation: Event | None = None
    ) -> OperationResult:
        if not isinstance(request, OperationRequest):
            raise TypeError("Torizon backend requires a validated OperationRequest")
        if cancellation is not None and cancellation.is_set():
            return self._result(
                request,
                OperationStatus.CANCELLED,
                OperationErrorCode.CANCELLED,
                "operation cancelled before filesystem inspection",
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
                f"Torizon backend does not implement operation {request.operation!r}",
            )
        if operation is PlatformOperation.DETECT:
            return self._detect(request, cancellation)
        if operation is PlatformOperation.DIAGNOSTICS:
            return self._diagnostics(request)
        if operation is PlatformOperation.ARTIFACTS:
            return self._artifacts(request, cancellation)
        if request.parameters:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "Torizon inspect and validate operations do not accept caller-controlled paths",
            )
        try:
            selected, candidates, selection_error = self._select_project_directory(cancellation)
        except _CancelledInspection:
            return self._result(
                request,
                OperationStatus.CANCELLED,
                OperationErrorCode.CANCELLED,
                "operation cancelled during project discovery",
            )
        if selection_error:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                selection_error,
                details={"project_directory_candidates": [str(path) for path in candidates]},
            )
        if selected is None:
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.NOT_FOUND,
                "no Compose or TorizonCore Builder project markers were found",
            )
        try:
            details = self._inspect_project(selected, cancellation)
        except _CancelledInspection:
            return self._result(
                request,
                OperationStatus.CANCELLED,
                OperationErrorCode.CANCELLED,
                "operation cancelled during project inspection",
            )
        except ModuleNotFoundError as error:
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.DEPENDENCY_MISSING,
                str(error),
                details={"required_extra": "torizon"},
            )
        except (OSError, ValueError) as error:
            return self._result(
                request,
                OperationStatus.FAILED,
                OperationErrorCode.EXECUTION_FAILED,
                str(error),
                details={"project_directory": str(selected)},
            )
        status = (
            OperationStatus.FAILED
            if operation is PlatformOperation.VALIDATE and details["validation_errors"]
            else OperationStatus.SUCCESS
        )
        errors = (
            tuple(
                OperationError(code=OperationErrorCode.INVALID_REQUEST, message=message)
                for message in details["validation_errors"][:20]
            )
            if status is OperationStatus.FAILED
            else ()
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
            details=details,
            errors=errors,
        )

    def _project_files(self, cancellation: Event | None = None) -> dict[Path, list[Path]]:
        found: dict[Path, list[Path]] = {}
        for directory, files in _walk_directories(self.workspace, cancellation):
            matches = [
                directory / name
                for name in files
                if name in _COMPOSE_FILES or name in _TCBUILD_FILES
            ]
            if matches:
                found[directory] = matches[:_MAX_REPORTED_ITEMS]
            if len(found) >= _MAX_REPORTED_ITEMS:
                break
        return found

    def _select_project_directory(
        self, cancellation: Event | None = None
    ) -> tuple[Path | None, list[Path], str | None]:
        candidates = sorted(self._project_files(cancellation), key=str)
        if self.configured_project_directory is not None:
            selected = self.configured_project_directory
            if selected not in candidates:
                return (
                    None,
                    candidates,
                    "explicit Torizon project directory has no Compose/tcbuild marker",
                )
            return selected, candidates, None
        if len(candidates) > 1:
            return (
                None,
                candidates,
                "multiple Torizon project directories were found; select one explicitly",
            )
        return (candidates[0], candidates, None) if candidates else (None, candidates, None)

    def _detect(
        self, request: OperationRequest, cancellation: Event | None = None
    ) -> OperationResult:
        try:
            project_files = self._project_files(cancellation)
        except _CancelledInspection:
            return self._result(
                request,
                OperationStatus.CANCELLED,
                OperationErrorCode.CANCELLED,
                "operation cancelled during project discovery",
            )
        candidates = sorted(project_files, key=str)
        compose = [
            str(path)
            for paths in project_files.values()
            for path in paths
            if path.name in _COMPOSE_FILES
        ]
        tcbuild = [
            str(path)
            for paths in project_files.values()
            for path in paths
            if path.name in _TCBUILD_FILES
        ]
        found = bool(candidates)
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
                "project_directories": [str(path) for path in candidates],
                "compose_files": compose[:_MAX_REPORTED_ITEMS],
                "tcbuild_files": tcbuild[:_MAX_REPORTED_ITEMS],
                "selection": "explicit required"
                if len(candidates) > 1
                else "unique marker evidence",
            },
            errors=()
            if found
            else (
                OperationError(
                    code=OperationErrorCode.NOT_FOUND, message="no Torizon project markers found"
                ),
            ),
        )

    def _inspect_project(self, project: Path, cancellation: Event | None = None) -> dict[str, Any]:
        compose: list[dict[str, Any]] = []
        tcbuild: list[dict[str, Any]] = []
        validation_errors: list[str] = []
        for path in self._project_files(cancellation).get(project, []):
            if cancellation is not None and cancellation.is_set():
                raise _CancelledInspection
            payload = _load_yaml(_read_text(path, root=self.workspace))
            if not isinstance(payload, dict):
                validation_errors.append(f"{path.name} root must be a mapping")
                continue
            if path.name in _COMPOSE_FILES:
                compose.append(self._inspect_compose(path, payload, validation_errors))
            else:
                tcbuild.append(self._inspect_tcbuild(path, payload, validation_errors))
        return {
            "workspace": str(self.workspace),
            "project_directory": str(project),
            "compose": compose,
            "torizoncore_builder": tcbuild,
            "validation_scope": "bounded static YAML structure and workspace path checks",
            "validation_complete": False,
            "security_audit_performed": False,
            "secret_audit_performed": False,
            "declarations_are_unexpanded": True,
            "external_includes_followed": False,
            "deployment_executed": False,
            "validation_errors": validation_errors[:_MAX_REPORTED_ITEMS],
        }

    def _inspect_compose(
        self, path: Path, payload: dict[str, Any], validation_errors: list[str]
    ) -> dict[str, Any]:
        if "services" not in payload:
            validation_errors.append(f"{path.name}: services section is required")
        services = payload.get("services", {})
        if not isinstance(services, dict):
            validation_errors.append(f"{path.name}: services must be a mapping")
            services = {}
        reported: list[dict[str, Any]] = []
        for name, config in list(services.items())[:_MAX_REPORTED_ITEMS]:
            if not isinstance(name, str) or not isinstance(config, dict):
                validation_errors.append(f"{path.name}: each service must be a named mapping")
                continue
            item: dict[str, Any] = {"name": name[:128]}
            for field in (
                "image",
                "container_name",
                "restart",
                "mem_limit",
                "cpus",
                "pids_limit",
                "privileged",
                "cap_add",
                "cap_drop",
                "user",
                "read_only",
                "network_mode",
            ):
                if field in config:
                    item[field] = _safe_value(config[field])
            for field in ("tmpfs",):
                if field in config:
                    item[field] = _safe_value(config[field])
            if "logging" in config and isinstance(config["logging"], dict):
                logging = config["logging"]
                item["logging"] = {
                    "driver": _safe_value(logging["driver"]) if "driver" in logging else None,
                    "options": {
                        key: _safe_value(logging["options"][key])
                        for key in ("max-size", "max-file")
                        if isinstance(logging.get("options"), dict) and key in logging["options"]
                    },
                }
            if "healthcheck" in config:
                healthcheck = config["healthcheck"]
                item["healthcheck"] = (
                    {
                        key: _safe_value(healthcheck[key])
                        for key in ("interval", "timeout", "retries", "start_period", "disable")
                        if isinstance(healthcheck, dict) and key in healthcheck
                    }
                    if isinstance(healthcheck, dict)
                    else {"declared": True}
                )
            deploy = config.get("deploy")
            resources = deploy.get("resources") if isinstance(deploy, dict) else None
            if isinstance(resources, dict):
                item["resource_limits"] = {
                    key: _safe_value(resources["limits"][key])
                    for key in ("cpus", "memory", "pids")
                    if isinstance(resources.get("limits"), dict) and key in resources["limits"]
                }
                item["resource_reservations"] = {
                    key: _safe_value(resources["reservations"][key])
                    for key in ("cpus", "memory", "pids")
                    if isinstance(resources.get("reservations"), dict)
                    and key in resources["reservations"]
                }
            for field in ("devices", "volumes"):
                if field in config:
                    raw = config[field]
                    if not isinstance(raw, list):
                        validation_errors.append(
                            f"{path.name}: service {name!r} {field} must be a list"
                        )
                    else:
                        item[field] = _safe_value(raw)
                        if field == "devices":
                            if any(_broad_device_source(device) for device in raw):
                                item.setdefault("warnings", []).append(
                                    "broad host device access is declared"
                                )
                            if any(not _device_source_assessed(device) for device in raw):
                                item.setdefault("warnings", []).append(
                                    "long-form device access is not assessed for breadth"
                                )
                        elif any(_broad_volume_source(volume) for volume in raw):
                            item.setdefault("warnings", []).append(
                                "broad host filesystem access may be declared"
                            )
            if config.get("privileged") is True:
                item.setdefault("warnings", []).append("privileged container access is declared")
            if config.get("restart") == "always":
                item.setdefault("warnings", []).append("unconditional restart policy is declared")
            if "build" in config:
                build = config["build"]
                if isinstance(build, dict):
                    item["build"] = {
                        key: _safe_value(build[key]) for key in ("target",) if key in build
                    }
                    if "dockerfile" in build:
                        context = build.get("context", ".")
                        if isinstance(context, str) and _URI_SCHEME.match(context):
                            item["build"]["dockerfile"] = {
                                "declared": "remote_uri_redacted",
                                "status": "unsupported_uri",
                            }
                        elif isinstance(context, str) and not _INTERPOLATION.search(context):
                            context_path = Path(context)
                            if not context_path.is_absolute():
                                context_path = path.parent / context_path
                            item["build"]["dockerfile"] = self._inspect_declared_path(
                                Path(os.path.abspath(context_path)),
                                build["dockerfile"],
                                validation_errors,
                                "Dockerfile",
                                must_exist=True,
                            )
                        else:
                            item["build"]["dockerfile"] = {
                                "declared": "unresolved_path_expression",
                                "status": "unresolved_build_context",
                            }
                else:
                    item["build"] = {"declared_type": type(build).__name__, "value": None}
                    validation_errors.append(
                        f"{path.name}: build for {name!r} must be a mapping or literal context"
                    )
                if isinstance(build, dict) and isinstance(build.get("context"), str):
                    context = build["context"]
                    if _URI_SCHEME.match(context):
                        item["build_context"] = self._inspect_declared_path(
                            path.parent,
                            context,
                            validation_errors,
                            "build context",
                            must_exist=True,
                            must_be_directory=True,
                        )
                        item["build_context_status"] = "unsupported_uri"
                    elif not _INTERPOLATION.search(context):
                        candidate = Path(context)
                        if not candidate.is_absolute():
                            candidate = path.parent / candidate
                        candidate = Path(os.path.abspath(candidate))
                        item["build_context"] = self._inspect_declared_path(
                            path.parent,
                            context,
                            validation_errors,
                            "build context",
                            must_exist=True,
                            must_be_directory=True,
                        )
                        item["build_context_status"] = item["build_context"]["status"]
                    else:
                        item["build_context_status"] = "unresolved_interpolation"
                elif isinstance(build, dict) and "context" in build:
                    item["build_context_status"] = "invalid_path_type"
                    validation_errors.append(
                        f"{path.name}: build context for {name!r} must be a literal path"
                    )
            reported.append(item)
        return {
            "path": str(path.relative_to(self.workspace)),
            "version_hint": _safe_value(payload.get("version")),
            "services": reported,
            "service_count": len(services),
            "external_references": [key for key in ("include", "extends") if key in payload],
            "inspection_scope": [
                "selected service identity, image, restart, resource, privilege, device, volume, build, and health fields"
            ],
            "uninspected_compose_fields": [
                "environment values",
                "commands and entrypoints",
                "secrets and configs",
                "network definitions",
                "full healthcheck command",
                "all other Compose fields",
            ],
        }

    def _inspect_tcbuild(
        self, path: Path, payload: dict[str, Any], validation_errors: list[str]
    ) -> dict[str, Any]:
        def mapping_field(parent: dict[str, Any], key: str, label: str) -> dict[str, Any]:
            value = parent.get(key)
            if key not in parent:
                return {}
            if not isinstance(value, dict):
                validation_errors.append(f"{path.name}: {label} must be a mapping")
                return {}
            return value

        input_section = mapping_field(payload, "input", "input")
        easy_input = mapping_field(input_section, "easy-installer", "input.easy-installer")
        customization = mapping_field(payload, "customization", "customization")
        device_tree = mapping_field(customization, "device-tree", "customization.device-tree")
        overlays = mapping_field(device_tree, "overlays", "device-tree overlays")
        custom_device_tree = device_tree.get("custom")
        include_directories = device_tree.get("include-dirs", [])
        output = mapping_field(payload, "output", "output")
        easy_output = mapping_field(output, "easy-installer", "output.easy-installer")
        overlay_add = overlays.get("add", []) if isinstance(overlays, dict) else []
        if not isinstance(overlay_add, list):
            validation_errors.append(f"{path.name}: device-tree overlays.add must be a list")
            overlay_add = []
        if not isinstance(include_directories, list):
            validation_errors.append(f"{path.name}: device-tree include-dirs must be a list")
            include_directories = []
        if any(not isinstance(item, str) or not item for item in overlay_add):
            validation_errors.append(
                f"{path.name}: each device-tree overlay must be a literal path"
            )
        if any(not isinstance(item, str) or not item for item in include_directories):
            validation_errors.append(f"{path.name}: each include directory must be a literal path")
        overlay_paths = [
            self._inspect_declared_path(
                path.parent, item, validation_errors, "overlay", must_exist=True
            )
            for item in overlay_add[:_MAX_REPORTED_ITEMS]
        ]
        bundle = easy_output.get("bundle", {})
        if "bundle" in easy_output and not isinstance(bundle, dict):
            validation_errors.append(f"{path.name}: output.easy-installer.bundle must be a mapping")
            bundle = {}
        bundle_compose = bundle.get("compose-file") if isinstance(bundle, dict) else None
        toradex_feed = easy_input.get("toradex-feed", {})
        if "toradex-feed" in easy_input and not isinstance(toradex_feed, dict):
            validation_errors.append(
                f"{path.name}: input.easy-installer.toradex-feed must be a mapping"
            )
            toradex_feed = {}
        feed = toradex_feed if isinstance(toradex_feed, dict) else {}
        return {
            "path": str(path.relative_to(self.workspace)),
            "input": {
                "local_image": self._inspect_declared_path(
                    path.parent,
                    easy_input.get("local"),
                    validation_errors,
                    "input image",
                    must_exist=True,
                ),
                "toradex_feed": {
                    key: _safe_value(feed[key])
                    for key in ("version", "machine", "distro", "variant")
                    if key in feed
                },
            },
            "machine_hint": _safe_value(feed.get("machine")),
            "version_hint": _safe_value(feed.get("version")),
            "custom_device_tree": self._inspect_declared_path(
                path.parent,
                custom_device_tree,
                validation_errors,
                "custom device tree",
                must_exist=True,
            ),
            "include_directories": [
                self._inspect_declared_path(
                    path.parent,
                    item,
                    validation_errors,
                    "include directory",
                    must_exist=True,
                    must_be_directory=True,
                )
                for item in include_directories[:_MAX_REPORTED_ITEMS]
            ],
            "overlay_declarations": overlay_paths,
            "output_declarations": {
                "easy_installer_local": self._inspect_declared_path(
                    path.parent, easy_output.get("local"), validation_errors, "output image"
                ),
                "bundle_compose": self._inspect_declared_path(
                    path.parent,
                    bundle_compose,
                    validation_errors,
                    "bundle Compose file",
                    must_exist=True,
                ),
            },
            "bundle_credentials_declared": any(
                isinstance(bundle, dict) and key in bundle
                for key in ("username", "password", "token")
            ),
            "credential_inspection_scope": "output.easy-installer.bundle keys only",
        }

    def _inspect_declared_path(
        self,
        base: Path,
        value: Any,
        validation_errors: list[str] | None = None,
        label: str = "declared path",
        *,
        must_exist: bool = False,
        must_be_directory: bool = False,
    ) -> dict[str, Any]:
        if value is None:
            return {"declared": "not_declared", "status": "not_declared"}
        if not isinstance(value, str) or not value:
            if validation_errors is not None:
                validation_errors.append(f"{label} must be a literal workspace path")
            return {"declared": "not_a_literal_path", "status": "not_a_literal_path"}
        if _URI_SCHEME.match(value):
            if validation_errors is not None:
                validation_errors.append(f"{label} uses an unsupported URI")
            return {"declared": "remote_uri_redacted", "status": "unsupported_uri"}
        if _INTERPOLATION.search(value):
            return {"declared": "unresolved_path_expression", "status": "unresolved_interpolation"}
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = base / candidate
        candidate = Path(os.path.abspath(candidate))
        if not _within(self.workspace, candidate) or _contains_symlink(self.workspace, candidate):
            if validation_errors is not None:
                validation_errors.append(f"{label} escapes the workspace or traverses a symlink")
            return {"declared": "external_path_redacted", "status": "outside_workspace_or_symlink"}
        exists = False
        if must_exist:
            try:
                if must_be_directory:
                    descriptor = _open_workspace_directory(self.workspace, candidate)
                    os.close(descriptor)
                else:
                    descriptor = _open_workspace_file(self.workspace, candidate)
                    try:
                        exists = stat.S_ISREG(os.fstat(descriptor).st_mode)
                    finally:
                        os.close(descriptor)
                if must_be_directory:
                    exists = True
            except (OSError, ValueError):
                exists = False
        else:
            exists = candidate.exists()
        if must_exist and not exists and validation_errors is not None:
            validation_errors.append(f"{label} does not exist inside the workspace")
        return {
            "declared": "workspace_relative_path",
            "workspace_path": str(candidate.relative_to(self.workspace)),
            "exists": exists,
            "status": "in_workspace" if exists or not must_exist else "missing",
        }

    def _diagnostics(self, request: OperationRequest) -> OperationResult:
        if request.parameters:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "Torizon diagnostics do not accept parameters",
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
                "docker": shutil.which("docker"),
                "docker_compose": shutil.which("docker-compose"),
                "torizoncore_builder": shutil.which("torizoncore-builder"),
                "commands_executed": [],
            },
        )

    def _artifacts(
        self, request: OperationRequest, cancellation: Event | None = None
    ) -> OperationResult:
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
        directory = Path(os.path.abspath(directory))
        if not _within(self.workspace, directory) or _contains_symlink(self.workspace, directory):
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.TARGET_MISMATCH,
                "artifact directory escapes the workspace or traverses a symlink",
            )
        try:
            directory_fd = _open_workspace_directory(self.workspace, directory)
        except (OSError, ValueError):
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.NOT_FOUND,
                "explicit artifact directory does not exist",
            )
        entries: list[dict[str, Any]] = []
        visited = 0
        try:
            with os.scandir(directory_fd) as iterator:
                for entry in iterator:
                    if cancellation is not None and cancellation.is_set():
                        return self._result(
                            request,
                            OperationStatus.CANCELLED,
                            OperationErrorCode.CANCELLED,
                            "operation cancelled during artifact inventory",
                        )
                    visited += 1
                    if visited > _MAX_ARTIFACT_ENTRIES:
                        break
                    if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                    metadata = entry.stat(follow_symlinks=False)
                    entries.append(
                        {
                            "name": entry.name,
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
        finally:
            os.close(directory_fd)
        entries.sort(key=lambda item: item["name"])
        truncated = visited > _MAX_ARTIFACT_ENTRIES or len(entries) > _MAX_REPORTED_ITEMS
        entries = entries[:_MAX_REPORTED_ITEMS]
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
                "scan_truncated": truncated,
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
