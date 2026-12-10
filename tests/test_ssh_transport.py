"""Host-only contract tests for the guarded Embedded Linux SSH transport."""
from __future__ import annotations

import os
import shlex
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest

from antness.core.models import (
    OperationRequest,
    OperationStatus,
    RiskLevel,
    TargetIdentity,
    ValidationEnvironment,
)
from antness.hardware.transports.ssh import (
    _REMOTE_COMMANDS,
    SSHHostProfile,
    SSHRemoteDiagnostic,
    SSHTransportBackend,
)
from antness.platforms.base import PlatformOperation, dispatch_backend
from antness.runtime.process import ProcessRequest, ProcessResult, ProcessStatus

NOW = datetime(2026, 12, 5, tzinfo=UTC)
pytestmark = pytest.mark.skipif(
    not hasattr(os, "O_NOFOLLOW"),
    reason="SSH profile execution requires host no-follow file opens; see test_ssh_platform.py",
)
TARGET = TargetIdentity(target_id="linux-test-board", kind="network", vendor="Test", model="Fixture")


class FakeAuthorizer:
    def __init__(self, decision: object = True, *, raises: bool = False) -> None:
        self.decision = decision
        self.raises = raises
        self.requests: list[OperationRequest] = []

    def authorize(self, request: OperationRequest) -> bool:
        self.requests.append(request)
        if self.raises:
            raise RuntimeError("authorization backend unavailable")
        return self.decision is True


class FakeExecutor:
    def __init__(
        self,
        *,
        status: ProcessStatus = ProcessStatus.SUCCESS,
        stdout: str = "Linux fixture 6.1\n",
        stderr: str = "",
        exit_code: int = 0,
    ) -> None:
        self.status = status
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code
        self.requests: list[ProcessRequest] = []
        self.trust_file_contents: list[bytes] = []
        self.identity_file_contents: list[bytes] = []
        self.identity_file_modes: list[int] = []

    def execute(self, request: ProcessRequest) -> ProcessResult:
        self.requests.append(request)
        argv = tuple(request.argv)
        trust_arg = next(value.split("=", 1)[1] for value in argv if value.startswith("UserKnownHostsFile="))
        self.trust_file_contents.append(Path(trust_arg).read_bytes())
        identity_arg = next(value.split("=", 1)[1] for value in argv if value.startswith("IdentityFile="))
        identity_file = Path(identity_arg)
        self.identity_file_contents.append(identity_file.read_bytes())
        self.identity_file_modes.append(identity_file.stat().st_mode & 0o777)
        stdout = self.stdout.encode("utf-8")
        truncated = len(stdout) > request.max_output_bytes
        if truncated:
            stdout = stdout[-request.max_output_bytes :]
        return ProcessResult(
            argv=argv,
            status=self.status,
            returncode=self.exit_code,
            exit_code=self.exit_code,
            stdout=stdout.decode("utf-8", errors="replace"),
            stderr=self.stderr,
            duration_ms=14,
            stdout_truncated=truncated,
            process_termination_confirmed=self.status is not ProcessStatus.TIMED_OUT,
            process_group_termination_confirmed=self.status is not ProcessStatus.TIMED_OUT,
            side_effect_state="uncertain" if self.status is ProcessStatus.TIMED_OUT else "completed",
        )


def profile(tmp_path: Path, *, target: TargetIdentity = TARGET, mode: int = 0o600) -> SSHHostProfile:
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("board.example ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA-fixture\n", encoding="ascii")
    known_hosts.chmod(0o600)
    key = tmp_path / "id_ed25519"
    key.write_text("fixture private key material\n", encoding="ascii")
    key.chmod(mode)
    return SSHHostProfile(
        target=target,
        hostname="board.example",
        username="engineer",
        known_hosts=known_hosts,
        identity_file=key,
        port=2222,
        connect_timeout_seconds=8,
        operation_timeout_seconds=45,
        max_output_bytes=2048,
    )


def request(
    *,
    diagnostic: str = "kernel",
    target: TargetIdentity = TARGET,
    parameters: dict[str, object] | None = None,
    timeout: int = 90,
    backend: str | None = "linux.ssh",
) -> OperationRequest:
    return OperationRequest(
        operation_id="op-ssh-contract",
        operation=PlatformOperation.DIAGNOSTICS.value,
        parameters=parameters or {"diagnostic": diagnostic},
        target=target,
        backend=backend,
        requesting_principal="test:ssh",
        correlation_id="corr-ssh-contract",
        created_at=NOW,
        timeout_seconds=timeout,
    )


def make_backend(
    tmp_path: Path,
    *,
    authorizer: FakeAuthorizer | None = None,
    executor: FakeExecutor | None = None,
) -> tuple[SSHTransportBackend, FakeAuthorizer, FakeExecutor]:
    trusted = authorizer or FakeAuthorizer()
    process = executor or FakeExecutor()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("antness.hardware.transports.ssh.shutil.which", lambda _name: "/test/ssh")
        backend = SSHTransportBackend(
            profile(tmp_path),
            workspace=tmp_path,
            authorizer=trusted,
            executor=process,  # type: ignore[arg-type]
        )
    return backend, trusted, process


def test_descriptor_exposes_only_remote_diagnostics() -> None:
    assert SSHTransportBackend.descriptor.track.value == "linux"
    assert SSHTransportBackend.descriptor.operations == frozenset({PlatformOperation.DIAGNOSTICS})
    with pytest.raises(TypeError):
        _REMOTE_COMMANDS[SSHRemoteDiagnostic.KERNEL] = ("sh", "-c", "unexpected")  # type: ignore[index]


@pytest.mark.parametrize(
    ("diagnostic", "remote_argv"),
    [
        ("peripherals_usb", ("ls", "-1", "/sys/bus/usb/devices")),
        ("peripherals_iio", ("ls", "-1", "/sys/bus/iio/devices")),
        ("peripherals_i2c", ("ls", "-1", "/sys/bus/i2c/devices")),
        ("peripherals_spi", ("ls", "-1", "/sys/bus/spi/devices")),
        ("network_interfaces", ("ip", "-brief", "address")),
        ("media_video", ("ls", "-1", "/sys/class/video4linux")),
        ("media_sound", ("ls", "-1", "/sys/class/sound")),
    ],
)
def test_registered_linux_diagnostics_use_fixed_bounded_commands(
    tmp_path: Path, diagnostic: str, remote_argv: tuple[str, ...]
) -> None:
    backend, authorizer, executor = make_backend(tmp_path)

    result = backend.execute(request(diagnostic=diagnostic))

    assert result.status is OperationStatus.SUCCESS
    assert authorizer.requests[0].parameters["diagnostic"] == diagnostic
    assert executor.requests[0].argv[-1] == shlex.join(remote_argv)
    assert executor.requests[0].timeout_seconds == 45
    assert executor.requests[0].max_output_bytes == 2048


def test_ssh_profile_validates_endpoint_and_private_key_mode(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="owner"):
        profile(tmp_path, mode=0o644)


def test_ssh_profile_rejects_symlink_trust_file(tmp_path: Path) -> None:
    original = tmp_path / "original_known_hosts"
    original.write_text("fixture\n", encoding="ascii")
    alias = tmp_path / "known_hosts"
    alias.symlink_to(original)
    key = tmp_path / "id_ed25519"
    key.write_text("fixture private key\n", encoding="ascii")
    key.chmod(0o600)

    with pytest.raises(ValueError, match="unavailable"):
        SSHHostProfile(TARGET, "board.example", "engineer", alias, key)


def test_profile_rejects_invalid_hostname_and_unbounded_timeouts(tmp_path: Path) -> None:
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("fixture\n", encoding="ascii")
    known_hosts.chmod(0o600)
    key = tmp_path / "id_ed25519"
    key.write_text("fixture private key\n", encoding="ascii")
    key.chmod(0o600)

    with pytest.raises(ValueError, match="hostname"):
        SSHHostProfile(TARGET, "-oProxyCommand=bad", "engineer", known_hosts, key)
    with pytest.raises(ValueError, match="operation timeout"):
        SSHHostProfile(
            TARGET, "board.example", "engineer", known_hosts, key, operation_timeout_seconds=301
        )


def test_authorization_binds_endpoint_trust_key_and_effective_timeout(tmp_path: Path) -> None:
    backend, authorizer, executor = make_backend(tmp_path)

    result = dispatch_backend(backend, request(timeout=90))

    assert result.status is OperationStatus.SUCCESS
    assert result.risk is RiskLevel.R2
    assert result.validated_on is ValidationEnvironment.HOST
    assert result.exit_code == 0
    canonical = authorizer.requests[0]
    assert canonical.timeout_seconds == 45
    assert canonical.parameters["hostname"] == "board.example"
    assert canonical.parameters["port"] == 2222
    assert canonical.parameters["username"] == "engineer"
    assert canonical.parameters["diagnostic"] == "kernel"
    assert isinstance(canonical.parameters["known_hosts_sha256"], str)
    assert isinstance(canonical.parameters["identity_sha256"], str)
    with pytest.raises(TypeError):
        canonical.parameters["hostname"] = "other.example"  # type: ignore[index]
    assert len(executor.requests) == 1
    assert executor.trust_file_contents == [b"board.example ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA-fixture\n"]
    assert executor.identity_file_contents == [b"fixture private key material\n"]
    assert executor.identity_file_modes == [0o600]
    assert not Path(
        next(value.split("=", 1)[1] for value in executor.requests[0].argv if value.startswith("UserKnownHostsFile="))
    ).exists()


def test_openssh_arguments_require_pinned_host_key_and_disable_implicit_paths(tmp_path: Path) -> None:
    backend, _, executor = make_backend(tmp_path)

    backend.execute(request(diagnostic="os_release"))

    argv = executor.requests[0].argv
    options = {argv[index + 1].split("=", 1)[0]: argv[index + 1].split("=", 1)[1]
               for index, value in enumerate(argv[:-1]) if value == "-o"}
    assert "-F" in argv and argv[argv.index("-F") + 1]
    assert options["StrictHostKeyChecking"] == "yes"
    assert options["UpdateHostKeys"] == "no"
    assert options["GlobalKnownHostsFile"]
    assert options["PasswordAuthentication"] == "no"
    assert options["KbdInteractiveAuthentication"] == "no"
    assert options["ProxyCommand"] == "none"
    assert options["ProxyJump"] == "none"
    assert options["ForwardAgent"] == "no"
    assert options["RequestTTY"] == "no"
    assert argv[-1] == "cat /etc/os-release"
    assert executor.requests[0].timeout_seconds == 45
    assert executor.requests[0].max_output_bytes == 2048
    assert executor.requests[0].inherit_environment is False
    key_arg = next(value.split("=", 1)[1] for value in executor.requests[0].argv if value.startswith("IdentityFile="))
    assert not Path(key_arg).exists()


@pytest.mark.parametrize(
    "parameters",
    [
        {"diagnostic": "kernel", "command": "touch /tmp/pwned"},
        {"diagnostic": "../../etc/passwd"},
        {"diagnostic": "kernel; id"},
    ],
)
def test_arbitrary_remote_commands_are_rejected_before_authorization(
    tmp_path: Path, parameters: dict[str, object]
) -> None:
    backend, authorizer, executor = make_backend(tmp_path)

    result = backend.execute(request(parameters=parameters))

    assert result.status is OperationStatus.DENIED
    assert authorizer.requests == []
    assert executor.requests == []


def test_unsupported_operation_and_target_substitution_fail_closed(tmp_path: Path) -> None:
    backend, authorizer, executor = make_backend(tmp_path)
    other_target = TargetIdentity(target_id="another-board", kind="network")

    result = backend.execute(request(target=other_target))
    unsupported = backend.execute(request().model_copy(update={"operation": "deploy"}))

    assert result.status is OperationStatus.DENIED
    assert unsupported.status is OperationStatus.UNAVAILABLE
    assert authorizer.requests == []
    assert executor.requests == []


@pytest.mark.parametrize("authorizer", [None, FakeAuthorizer(False), FakeAuthorizer(raises=True)])
def test_missing_denied_or_failed_authorization_never_launches_ssh(
    tmp_path: Path, authorizer: FakeAuthorizer | None
) -> None:
    executor = FakeExecutor()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("antness.hardware.transports.ssh.shutil.which", lambda _name: "/test/ssh")
        backend = SSHTransportBackend(
            profile(tmp_path),
            workspace=tmp_path,
            authorizer=authorizer,
            executor=executor,  # type: ignore[arg-type]
        )

    result = backend.execute(request())

    assert result.status is OperationStatus.DENIED
    assert executor.requests == []
    if authorizer is not None:
        assert len(authorizer.requests) == 1


def test_cancelled_request_is_not_authorized_or_started(tmp_path: Path) -> None:
    backend, authorizer, executor = make_backend(tmp_path)
    cancellation = Event()
    cancellation.set()

    result = backend.execute_with_context(request(), cancellation=cancellation)

    assert result.status is OperationStatus.CANCELLED
    assert result.details["side_effect_state"] == "not_started"
    assert authorizer.requests == []
    assert executor.requests == []


def test_missing_openssh_dependency_fails_before_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("antness.hardware.transports.ssh.shutil.which", lambda _name: None)
    authorizer = FakeAuthorizer()
    executor = FakeExecutor()
    backend = SSHTransportBackend(
        profile(tmp_path),
        workspace=tmp_path,
        authorizer=authorizer,
        executor=executor,  # type: ignore[arg-type]
    )

    result = backend.execute(request())

    assert result.status is OperationStatus.UNAVAILABLE
    assert authorizer.requests == []
    assert executor.requests == []


@pytest.mark.parametrize("unsafe_character", ["%h", "space path", "comma,path"])
def test_unsafe_temp_path_is_denied_before_ssh_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unsafe_character: str
) -> None:
    authorizer = FakeAuthorizer()
    executor = FakeExecutor()
    backend, _, _ = make_backend(tmp_path, authorizer=authorizer, executor=executor)
    unsafe_root = tmp_path / f"tmp-{unsafe_character}"
    unsafe_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(unsafe_root))

    result = backend.execute(request())

    assert result.status is OperationStatus.DENIED
    assert result.details["side_effect_state"] == "not_started"
    assert len(authorizer.requests) == 1
    assert executor.requests == []


@pytest.mark.parametrize(
    ("process_status", "exit_code", "expected"),
    [
        (ProcessStatus.TIMED_OUT, 124, OperationStatus.TIMED_OUT),
        (ProcessStatus.CANCELLED, 130, OperationStatus.CANCELLED),
        (ProcessStatus.NOT_FOUND, 127, OperationStatus.UNAVAILABLE),
        (ProcessStatus.FAILED, 255, OperationStatus.FAILED),
    ],
)
def test_remote_process_failures_preserve_status_and_uncertain_outcome(
    tmp_path: Path,
    process_status: ProcessStatus,
    exit_code: int,
    expected: OperationStatus,
) -> None:
    executor = FakeExecutor(status=process_status, exit_code=exit_code)
    backend, _, _ = make_backend(tmp_path, executor=executor)

    result = backend.execute(request())

    assert result.status is expected
    assert result.exit_code == exit_code
    assert result.errors
    if process_status is ProcessStatus.TIMED_OUT:
        assert result.details["side_effect_state"] == "uncertain"
        assert result.details["process_group_termination_confirmed"] is False


def test_hardware_validation_provenance_requires_successful_board_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("antness.hardware.transports.ssh.shutil.which", lambda _name: "/test/ssh")
    board = TargetIdentity(target_id="board-1", kind="board")
    executor = FakeExecutor()
    backend = SSHTransportBackend(
        profile(tmp_path, target=board),
        workspace=tmp_path,
        authorizer=FakeAuthorizer(),
        executor=executor,  # type: ignore[arg-type]
    )

    result = backend.execute(request(target=board))

    assert result.validated_on is ValidationEnvironment.HARDWARE
    assert result.details["remote_execution_confirmed"] is True


def test_remote_output_is_bounded_by_process_executor_contract(tmp_path: Path) -> None:
    executor = FakeExecutor(stdout="x" * 5000 + "\npassword=do-not-show\n")
    backend, _, _ = make_backend(tmp_path, executor=executor)

    result = backend.execute(request())

    assert len(result.details["stdout"].encode("utf-8")) <= 2048
    assert result.details["stdout_truncated"] is True
    assert "password=[REDACTED]" in result.details["stdout"]
    assert "do-not-show" not in result.details["stdout"]
    assert executor.requests[0].max_output_bytes == 2048
