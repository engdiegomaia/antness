"""Host-key-verified OpenSSH transport for bounded Embedded Linux diagnostics.

This adapter deliberately exposes a finite set of read-only operations. It does not
provide a shell, deployment, file transfer, forwarding, or interactive login API.
All network execution requires an injected trusted authorizer and an exact target.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import shlex
import shutil
import stat
import tempfile
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from threading import Event
from types import MappingProxyType
from typing import Protocol

from antness.core.models import (
    OperationError,
    OperationErrorCode,
    OperationRequest,
    OperationResult,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
)
from antness.platforms.base import BackendDescriptor, PlatformOperation, PlatformTrack
from antness.runtime.process import (
    ProcessExecutor,
    ProcessRequest,
    ProcessResult,
    ProcessStatus,
    redact_text,
)

_BACKEND_NAME = "linux.ssh"
_MAX_REQUEST_TIMEOUT = 300
_MAX_OUTPUT_BYTES_PER_STREAM = 500_000
_MAX_KNOWN_HOSTS_BYTES = 2_000_000
_USERNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
_DNS_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.IGNORECASE)


class SSHRemoteDiagnostic(StrEnum):
    """Fixed, read-only commands supported by the SSH diagnostics adapter."""

    KERNEL = "kernel"
    OS_RELEASE = "os_release"
    UPTIME = "uptime"
    MEMORY = "memory"
    STORAGE = "storage"
    PERIPHERALS_USB = "peripherals_usb"
    PERIPHERALS_IIO = "peripherals_iio"
    PERIPHERALS_I2C = "peripherals_i2c"
    PERIPHERALS_SPI = "peripherals_spi"
    NETWORK_INTERFACES = "network_interfaces"
    MEDIA_VIDEO = "media_video"
    MEDIA_SOUND = "media_sound"
    ARCHITECTURE = "architecture"
    KERNEL_CMDLINE = "kernel_cmdline"
    BLOCK_DEVICES = "block_devices"
    MOUNTS = "mounts"
    MODULES = "modules"
    INTERRUPTS = "interrupts"
    KERNEL_LOG = "kernel_log"
    SYSTEM_LOG = "system_log"
    SERVICES_FAILED = "services_failed"
    VIDEO_DEVICES = "video_devices"
    VIDEO0_FORMATS = "video0_formats"
    MEDIA0_TOPOLOGY = "media0_topology"
    GSTREAMER_ELEMENTS = "gstreamer_elements"
    DOCKER_VERSION = "docker_version"
    COMPOSE_VERSION = "compose_version"
    CONTAINERS = "containers"
    CONTAINER_STATS = "container_stats"
    DOCKER_NETWORKS = "docker_networks"
    CONTAINER_LOGS = "container_logs"


_REMOTE_COMMANDS = MappingProxyType(
    {
        SSHRemoteDiagnostic.KERNEL: ("uname", "-a"),
        SSHRemoteDiagnostic.OS_RELEASE: ("cat", "/etc/os-release"),
        SSHRemoteDiagnostic.UPTIME: ("uptime",),
        SSHRemoteDiagnostic.MEMORY: ("cat", "/proc/meminfo"),
        SSHRemoteDiagnostic.STORAGE: ("df", "-P"),
        SSHRemoteDiagnostic.PERIPHERALS_USB: ("ls", "-1", "/sys/bus/usb/devices"),
        SSHRemoteDiagnostic.PERIPHERALS_IIO: ("ls", "-1", "/sys/bus/iio/devices"),
        SSHRemoteDiagnostic.PERIPHERALS_I2C: ("ls", "-1", "/sys/bus/i2c/devices"),
        SSHRemoteDiagnostic.PERIPHERALS_SPI: ("ls", "-1", "/sys/bus/spi/devices"),
        SSHRemoteDiagnostic.NETWORK_INTERFACES: ("ip", "-brief", "address"),
        SSHRemoteDiagnostic.MEDIA_VIDEO: ("ls", "-1", "/sys/class/video4linux"),
        SSHRemoteDiagnostic.MEDIA_SOUND: ("ls", "-1", "/sys/class/sound"),
        SSHRemoteDiagnostic.ARCHITECTURE: ("uname", "-m"),
        SSHRemoteDiagnostic.KERNEL_CMDLINE: ("cat", "/proc/cmdline"),
        SSHRemoteDiagnostic.BLOCK_DEVICES: ("cat", "/proc/partitions"),
        SSHRemoteDiagnostic.MOUNTS: ("cat", "/proc/mounts"),
        SSHRemoteDiagnostic.MODULES: ("cat", "/proc/modules"),
        SSHRemoteDiagnostic.INTERRUPTS: ("cat", "/proc/interrupts"),
        SSHRemoteDiagnostic.KERNEL_LOG: ("dmesg",),
        SSHRemoteDiagnostic.SYSTEM_LOG: ("journalctl", "--no-pager", "-n", "200", "-p", "warning"),
        SSHRemoteDiagnostic.SERVICES_FAILED: ("systemctl", "--no-pager", "--plain", "--failed"),
        SSHRemoteDiagnostic.VIDEO_DEVICES: ("v4l2-ctl", "--list-devices"),
        SSHRemoteDiagnostic.VIDEO0_FORMATS: ("v4l2-ctl", "-d", "/dev/video0", "--list-formats-ext"),
        SSHRemoteDiagnostic.MEDIA0_TOPOLOGY: ("media-ctl", "-d", "/dev/media0", "-p"),
        SSHRemoteDiagnostic.GSTREAMER_ELEMENTS: ("gst-inspect-1.0",),
        SSHRemoteDiagnostic.DOCKER_VERSION: (
            "docker", "version", "--format", "{{.Client.Version}}\t{{.Server.Version}}",
        ),
        SSHRemoteDiagnostic.COMPOSE_VERSION: ("docker", "compose", "version", "--short"),
        # Explicit fields only: `docker inspect` and `{{json .}}` would expose environment
        # values and full commands.
        SSHRemoteDiagnostic.CONTAINERS: (
            "docker", "ps", "--all", "--no-trunc", "--format",
            "{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Status}}\t{{.Networks}}\t{{.Mounts}}\t{{.Ports}}",
        ),
        SSHRemoteDiagnostic.CONTAINER_STATS: (
            "docker", "stats", "--no-stream", "--format",
            "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.PIDs}}",
        ),
        SSHRemoteDiagnostic.DOCKER_NETWORKS: (
            "docker", "network", "ls", "--format", "{{.Name}}\t{{.Driver}}\t{{.Scope}}",
        ),
        SSHRemoteDiagnostic.CONTAINER_LOGS: ("docker", "logs", "--tail", "200", "--timestamps"),
    }
)


# Diagnostics that take exactly one caller argument, appended after the fixed command.
_ARGUMENT_PATTERNS = MappingProxyType(
    {SSHRemoteDiagnostic.CONTAINER_LOGS: re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")}
)


def remote_command(diagnostic: SSHRemoteDiagnostic, argument: str | None = None) -> tuple[str, ...]:
    """Return the exact argv run remotely; raise ValueError for an invalid argument."""
    pattern = _ARGUMENT_PATTERNS.get(diagnostic)
    if pattern is None:
        if argument is not None:
            raise ValueError(f"diagnostic {diagnostic.value} takes no argument")
        return _REMOTE_COMMANDS[diagnostic]
    if argument is None or not pattern.fullmatch(argument):
        raise ValueError(f"diagnostic {diagnostic.value} needs one argument matching {pattern.pattern}")
    return (*_REMOTE_COMMANDS[diagnostic], argument)


def takes_argument(diagnostic: SSHRemoteDiagnostic) -> bool:
    return diagnostic in _ARGUMENT_PATTERNS


class SSHOperationAuthorizer(Protocol):
    """Trusted application-layer decision point for a canonical remote request."""

    def authorize(self, request: OperationRequest) -> bool:
        """Authorize this exact target, endpoint, diagnostic, and timeout."""


def _normalize_hostname(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 253:
        raise ValueError("SSH hostname must be a DNS name or IP address")
    if value.startswith("-") or any(char in value for char in "\x00\r\n%/@"):
        raise ValueError("SSH hostname contains unsupported characters")
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        if all(char.isdigit() or char == "." for char in value):
            raise ValueError("numeric SSH hostname is not a valid IP address") from None
        try:
            hostname = value.encode("idna").decode("ascii").lower()
        except UnicodeError as error:
            raise ValueError("SSH hostname must be a valid DNS name") from error
        if len(hostname) > 253 or any(not _DNS_LABEL.fullmatch(label) for label in hostname.split(".")):
            raise ValueError("SSH hostname must be a valid DNS name or IP address")
        return hostname


def _read_profile_file(path: Path, *, private: bool, max_bytes: int | None = None) -> bytes:
    """Read a configured trust/key file without following its final symlink."""
    if not isinstance(path, Path):
        raise TypeError("SSH trust and identity files must be pathlib.Path values")
    if not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("SSH profile files require host support for no-follow opens; use POSIX or WSL")
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW
        descriptor = os.open(path.expanduser(), flags)
    except OSError as error:
        raise ValueError("configured SSH file is unavailable") from error
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("configured SSH file must be a regular non-symlink file")
        if metadata.st_mode & 0o022:
            raise ValueError("configured SSH file must not be group- or world-writable")
        if private and metadata.st_mode & 0o077:
            raise ValueError("SSH identity file must be accessible only to its owner")
        if private and hasattr(os, "getuid") and metadata.st_uid != os.getuid():
            raise ValueError("SSH identity file must be owned by the current user")
        if max_bytes is not None and metadata.st_size > max_bytes:
            raise ValueError("configured SSH file exceeds the supported size")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            content = stream.read(max_bytes + 1 if max_bytes is not None else -1)
    except OSError as error:
        raise ValueError("configured SSH file could not be read") from error
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if max_bytes is not None and len(content) > max_bytes:
        raise ValueError("configured SSH file exceeds the supported size")
    if private and not content:
        raise ValueError("SSH identity file must not be empty")
    return content


@dataclass(frozen=True, slots=True)
class SSHHostProfile:
    """Explicit remote identity and local OpenSSH trust/authentication settings."""

    target: TargetIdentity
    hostname: str
    username: str
    known_hosts: Path
    identity_file: Path
    port: int = 22
    connect_timeout_seconds: int = 10
    operation_timeout_seconds: int = 60
    max_output_bytes: int = 128_000

    def __post_init__(self) -> None:
        if not isinstance(self.target, TargetIdentity) or self.target.kind not in {
            "board",
            "host",
            "network",
        }:
            raise ValueError("SSH target must be an explicit board, host, or network TargetIdentity")
        object.__setattr__(self, "hostname", _normalize_hostname(self.hostname))
        if not isinstance(self.username, str) or not _USERNAME.fullmatch(self.username):
            raise ValueError("SSH username has an unsupported format")
        for label, value, maximum in (
            ("port", self.port, 65535),
            ("connect timeout", self.connect_timeout_seconds, 30),
            ("operation timeout", self.operation_timeout_seconds, _MAX_REQUEST_TIMEOUT),
            ("maximum output size per stream", self.max_output_bytes, _MAX_OUTPUT_BYTES_PER_STREAM),
        ):
            if type(value) is not int or value < 1 or value > maximum:
                raise ValueError(f"SSH {label} must be between 1 and {maximum}")
        if not isinstance(self.known_hosts, Path) or not isinstance(self.identity_file, Path):
            raise TypeError("SSH known_hosts and identity_file must be pathlib.Path values")
        _read_profile_file(self.known_hosts, private=False, max_bytes=_MAX_KNOWN_HOSTS_BYTES)
        _read_profile_file(self.identity_file, private=True, max_bytes=1_000_000)
        object.__setattr__(self, "known_hosts", Path(os.path.abspath(self.known_hosts.expanduser())))
        object.__setattr__(self, "identity_file", Path(os.path.abspath(self.identity_file.expanduser())))


class SSHTransportBackend:
    """Policy-bound SSH adapter exposing only fixed read-only diagnostics."""

    descriptor = BackendDescriptor(
        name=_BACKEND_NAME,
        version="1.0",
        track=PlatformTrack.LINUX,
        operations=frozenset({PlatformOperation.DIAGNOSTICS}),
    )

    def __init__(
        self,
        profile: SSHHostProfile,
        *,
        workspace: str | Path,
        authorizer: SSHOperationAuthorizer | None,
        executor: ProcessExecutor | None = None,
    ) -> None:
        self.profile = profile
        self.workspace = Path(workspace).expanduser().resolve()
        if not self.workspace.is_dir():
            raise ValueError("SSH backend workspace must be an existing directory")
        self.authorizer = authorizer
        self.executor = executor or ProcessExecutor()
        self.ssh_executable = shutil.which("ssh")

    def execute(self, request: OperationRequest) -> OperationResult:
        return self.execute_with_context(request)

    def execute_with_context(
        self, request: OperationRequest, *, cancellation: Event | None = None
    ) -> OperationResult:
        started = time.monotonic()
        if not isinstance(request, OperationRequest):
            raise TypeError("SSH backend requires a validated OperationRequest")
        if cancellation is not None and cancellation.is_set():
            return self._result(
                request,
                OperationStatus.CANCELLED,
                OperationErrorCode.CANCELLED,
                "operation cancelled before authorization; no network process was started",
                details={"side_effect_state": "not_started"},
            )
        if request.operation != PlatformOperation.DIAGNOSTICS.value:
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.UNSUPPORTED,
                "SSH transport only implements registered read-only diagnostics",
            )
        if request.backend not in (None, self.descriptor.name):
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.TARGET_MISMATCH,
                "request selects a different SSH backend",
            )
        if request.target != self.profile.target:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.TARGET_MISMATCH,
                "request target does not match the configured SSH profile",
            )
        if set(request.parameters) not in ({"diagnostic"}, {"diagnostic", "argument"}):
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "SSH diagnostics accept only a registered diagnostic name and its argument",
            )
        try:
            diagnostic = SSHRemoteDiagnostic(request.parameters["diagnostic"])
        except (TypeError, ValueError):
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                "requested SSH diagnostic is not registered",
            )
        argument = request.parameters.get("argument")
        try:
            command = remote_command(diagnostic, argument)
        except ValueError as error:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                str(error),
            )
        if not self.ssh_executable:
            return self._result(
                request,
                OperationStatus.UNAVAILABLE,
                OperationErrorCode.DEPENDENCY_MISSING,
                "OpenSSH client executable was not found",
            )
        try:
            known_hosts = _read_profile_file(
                self.profile.known_hosts, private=False, max_bytes=_MAX_KNOWN_HOSTS_BYTES
            )
            identity = _read_profile_file(self.profile.identity_file, private=True, max_bytes=1_000_000)
            if not known_hosts.strip():
                raise ValueError("configured known_hosts file is empty")
        except (OSError, TypeError, ValueError) as error:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.INVALID_REQUEST,
                str(error),
            )
        effective_timeout = min(request.timeout_seconds, self.profile.operation_timeout_seconds)
        canonical = OperationRequest(
            operation_id=request.operation_id,
            operation=request.operation,
            target=request.target,
            requesting_principal=request.requesting_principal,
            correlation_id=request.correlation_id,
            created_at=request.created_at,
            backend=self.descriptor.name,
            timeout_seconds=effective_timeout,
            parameters={
                "diagnostic": diagnostic.value,
                "argument": argument,
                "hostname": self.profile.hostname,
                "port": self.profile.port,
                "username": self.profile.username,
                "known_hosts_sha256": hashlib.sha256(known_hosts).hexdigest(),
                "identity_sha256": hashlib.sha256(identity).hexdigest(),
                "connect_timeout_seconds": min(
                    self.profile.connect_timeout_seconds, effective_timeout
                ),
                "max_output_bytes": self.profile.max_output_bytes,
            },
        )
        if self.authorizer is None:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.APPROVAL_REQUIRED,
                "a trusted authorizer is required for remote SSH diagnostics",
                details={"side_effect_state": "not_started"},
            )
        try:
            authorized = self.authorizer.authorize(canonical)
        except Exception:  # noqa: BLE001 - fail closed before network access
            authorized = False
        if authorized is not True:
            return self._result(
                request,
                OperationStatus.DENIED,
                OperationErrorCode.APPROVAL_REQUIRED,
                "trusted authorization was not granted for this SSH target and diagnostic",
                details={"side_effect_state": "not_started"},
            )

        try:
            with tempfile.TemporaryDirectory(prefix="antness-ssh-") as temp_dir:
                snapshot_dir = Path(temp_dir)
                if any(character in str(snapshot_dir) for character in "%, \t\r\n"):
                    return self._result(
                        request,
                        OperationStatus.DENIED,
                        OperationErrorCode.INVALID_REQUEST,
                        "temporary SSH snapshot path contains OpenSSH option separators",
                        details={"side_effect_state": "not_started"},
                    )
                trust_snapshot = snapshot_dir / "known_hosts"
                trust_snapshot.write_bytes(known_hosts)
                trust_snapshot.chmod(0o600)
                identity_snapshot = snapshot_dir / "identity_key"
                identity_snapshot.write_bytes(identity)
                identity_snapshot.chmod(0o600)
                process = self.executor.execute(
                    ProcessRequest(
                        argv=self._argv(
                            command,
                            trust_snapshot,
                            identity_snapshot,
                            canonical.timeout_seconds,
                        ),
                        cwd=self.workspace,
                        timeout_seconds=canonical.timeout_seconds,
                        environment={"LANG": "C", "LC_ALL": "C"},
                        inherit_environment=False,
                        max_output_bytes=self.profile.max_output_bytes,
                        cancellation=cancellation,
                        terminate_grace_seconds=0.5,
                    )
                )
        except (OSError, ValueError, TypeError) as error:
            return self._result(
                request,
                OperationStatus.FAILED,
                OperationErrorCode.EXECUTION_FAILED,
                f"SSH process could not be prepared ({type(error).__name__})",
                duration_ms=int((time.monotonic() - started) * 1000),
                details={"side_effect_state": "not_started"},
            )
        return self._from_process(request, diagnostic, process, started)

    def _argv(
        self,
        command: tuple[str, ...],
        trust_file: Path,
        identity_file: Path,
        timeout: int,
    ) -> tuple[str, ...]:
        """Build an OpenSSH argument vector around an immutable registered command."""
        profile = self.profile
        connect_timeout = min(profile.connect_timeout_seconds, timeout)
        remote_line = shlex.join(command)
        options = (
            ("BatchMode", "yes"),
            ("StrictHostKeyChecking", "yes"),
            ("UserKnownHostsFile", str(trust_file)),
            ("GlobalKnownHostsFile", os.devnull),
            ("UpdateHostKeys", "no"),
            ("VerifyHostKeyDNS", "no"),
            ("CheckHostIP", "no"),
            ("PasswordAuthentication", "no"),
            ("KbdInteractiveAuthentication", "no"),
            ("PreferredAuthentications", "publickey"),
            ("IdentityFile", str(identity_file)),
            ("IdentitiesOnly", "yes"),
            ("IdentityAgent", "none"),
            ("ForwardAgent", "no"),
            ("ForwardX11", "no"),
            ("ClearAllForwardings", "yes"),
            ("PermitLocalCommand", "no"),
            ("RequestTTY", "no"),
            ("ProxyCommand", "none"),
            ("ProxyJump", "none"),
            ("ControlMaster", "no"),
            ("ControlPath", "none"),
            ("ConnectTimeout", str(connect_timeout)),
            ("ConnectionAttempts", "1"),
            ("ServerAliveInterval", str(max(1, min(10, connect_timeout)))),
            ("ServerAliveCountMax", "1"),
            ("CanonicalizeHostname", "no"),
        )
        argv = [self.ssh_executable or "ssh", "-F", os.devnull]
        for name, value in options:
            argv.extend(("-o", f"{name}={value}"))
        argv.extend(("-p", str(profile.port), f"{profile.username}@{profile.hostname}", remote_line))
        return tuple(argv)

    def _from_process(
        self,
        request: OperationRequest,
        diagnostic: SSHRemoteDiagnostic,
        process: ProcessResult,
        started: float,
    ) -> OperationResult:
        status_map = {
            ProcessStatus.SUCCESS: OperationStatus.SUCCESS,
            ProcessStatus.TIMED_OUT: OperationStatus.TIMED_OUT,
            ProcessStatus.CANCELLED: OperationStatus.CANCELLED,
            ProcessStatus.NOT_FOUND: OperationStatus.UNAVAILABLE,
            ProcessStatus.PERMISSION_DENIED: OperationStatus.DENIED,
        }
        status = status_map.get(process.status, OperationStatus.FAILED)
        if process.status is ProcessStatus.SUCCESS and process.exit_code != 0:
            status = OperationStatus.FAILED
        error_code = {
            OperationStatus.TIMED_OUT: OperationErrorCode.TIMEOUT,
            OperationStatus.CANCELLED: OperationErrorCode.CANCELLED,
            OperationStatus.UNAVAILABLE: OperationErrorCode.DEPENDENCY_MISSING,
            OperationStatus.DENIED: OperationErrorCode.POLICY_DENIED,
        }.get(status, OperationErrorCode.EXECUTION_FAILED)
        errors: tuple[OperationError, ...] = ()
        if status is not OperationStatus.SUCCESS:
            detail = process.error_message or f"OpenSSH exited with status {process.exit_code}"
            errors = (OperationError(code=error_code, message=detail),)
        details = {
            "diagnostic": diagnostic.value,
            "stdout": redact_text(process.stdout),
            "stderr": redact_text(process.stderr),
            "stdout_truncated": process.stdout_truncated,
            "stderr_truncated": process.stderr_truncated,
            "process_termination_confirmed": process.process_termination_confirmed,
            "process_group_termination_confirmed": process.process_group_termination_confirmed,
            "side_effect_state": process.side_effect_state,
            "remote_execution_confirmed": status is OperationStatus.SUCCESS,
        }
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=status,
            risk=RiskLevel.R2,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=(
                ValidationEnvironment.HARDWARE
                if status is OperationStatus.SUCCESS and request.target is not None
                and request.target.kind == "board"
                else ValidationEnvironment.HOST
            ),
            duration_ms=process.duration_ms or int((time.monotonic() - started) * 1000),
            details=details,
            errors=errors,
            exit_code=process.exit_code,
        )

    def _result(
        self,
        request: OperationRequest,
        status: OperationStatus,
        code: OperationErrorCode,
        message: str,
        *,
        duration_ms: int = 0,
        details: dict[str, object] | None = None,
    ) -> OperationResult:
        return OperationResult(
            operation_id=request.operation_id,
            operation=request.operation,
            status=status,
            risk=RiskLevel.R2,
            target=request.target,
            backend=self.descriptor.name,
            validated_on=ValidationEnvironment.HOST,
            duration_ms=duration_ms,
            details=details or {},
            errors=(OperationError(code=code, message=message),),
        )
