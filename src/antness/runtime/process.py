"""Bounded, structured host process execution for SDK application services.

This runner provides controlled command execution, not an OS security sandbox. Build
systems may execute project-controlled scripts and must be isolated separately when the
selected security mode requires that protection.
"""
from __future__ import annotations

import math
import os
import queue
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, BinaryIO

DEFAULT_TIMEOUT_SECONDS = 1800.0
DEFAULT_MAX_OUTPUT_BYTES = 200_000
MAX_TIMEOUT_SECONDS = 86_400.0
MAX_OUTPUT_BYTES = 20_000_000
MAX_SAFE_LINE_BYTES = 65_536
_OUTPUT_QUEUE_SIZE = 128
_REDACTION_PATTERN = re.compile(
    r"(?i)(token|password|secret|api[_-]?key)(\s*[=:]\s*)[^\s\"']+"
)
_SECRET_ARGUMENT = re.compile(r"(?i)^--?(?:token|password|secret|api[_-]?key)$")
_SECRET_ENVIRONMENT_KEY = re.compile(r"(?i)(?:token|password|secret|api[_-]?key)")
OutputCallback = Callable[[str, str], None]


class ProcessStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    CRASHED = "crashed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    LAUNCH_ERROR = "launch_error"


class ProcessErrorCode(StrEnum):
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    DEPENDENCY_MISSING = "dependency_missing"
    PERMISSION_DENIED = "permission_denied"
    EXECUTION_FAILED = "execution_failed"


def redact_text(value: str, secret_values: Sequence[str] = ()) -> str:
    """Redact common inline credential assignments from process output."""
    redacted = _REDACTION_PATTERN.sub(r"\1\2[REDACTED]", value)
    for secret in sorted((item for item in secret_values if item), key=len, reverse=True):
        if len(secret) >= 4:
            redacted = redacted.replace(secret, "[REDACTED]")
            continue
        # Short credentials are common (PINs, one-character test fixtures), but
        # substring replacement would corrupt nearly every line for values such
        # as "1". Replace them when they appear as standalone tokens instead.
        left = r"(?<!\w)" if secret[0].isalnum() or secret[0] == "_" else ""
        right = r"(?!\w)" if secret[-1].isalnum() or secret[-1] == "_" else ""
        redacted = re.sub(left + re.escape(secret) + right, "[REDACTED]", redacted)
    return redacted


def redact_argument_vector(argv: Sequence[str]) -> tuple[str, ...]:
    """Return a display-safe argv while preserving each original argument boundary."""
    redacted: list[str] = []
    redact_next = False
    for argument in argv:
        if redact_next:
            redacted.append("[REDACTED]")
            redact_next = False
            continue
        if _SECRET_ARGUMENT.fullmatch(argument):
            redacted.append(argument)
            redact_next = True
        else:
            redacted.append(redact_text(argument))
    return tuple(redacted)


@dataclass(frozen=True, slots=True)
class ProcessRequest:
    """Validated input for one local process invocation."""

    argv: Sequence[str] = field(repr=False)
    cwd: Path
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    environment: Mapping[str, str] = field(default_factory=dict, repr=False)
    inherit_environment: bool = True
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES
    capture_stdout_verbatim: bool = False
    cancellation: threading.Event | None = field(default=None, repr=False, compare=False)
    on_output: OutputCallback | None = field(default=None, repr=False, compare=False)
    terminate_grace_seconds: float = 1.0
    stdin_data: bytes | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.argv, (str, bytes)):
            raise TypeError("argv must be a sequence of argument strings, not one command string")
        argv = tuple(self.argv)
        if not argv or not argv[0]:
            raise ValueError("argv must contain a non-empty executable")
        if any(not isinstance(argument, str) or "\x00" in argument for argument in argv):
            raise ValueError("argv must contain only NUL-free strings")
        if not isinstance(self.cwd, Path):
            raise TypeError("cwd must be an explicit pathlib.Path")
        if not self.cwd.is_dir():
            raise ValueError(f"working directory does not exist: {self.cwd}")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or not 0 < self.timeout_seconds <= MAX_TIMEOUT_SECONDS
        ):
            raise ValueError(f"timeout_seconds must be in (0, {MAX_TIMEOUT_SECONDS}]")
        if (
            isinstance(self.max_output_bytes, bool)
            or not isinstance(self.max_output_bytes, int)
            or not 0 <= self.max_output_bytes <= MAX_OUTPUT_BYTES
        ):
            raise ValueError(f"max_output_bytes must be between 0 and {MAX_OUTPUT_BYTES}")
        if (
            isinstance(self.terminate_grace_seconds, bool)
            or not isinstance(self.terminate_grace_seconds, (int, float))
            or not math.isfinite(self.terminate_grace_seconds)
            or not 0 <= self.terminate_grace_seconds <= 30
        ):
            raise ValueError("terminate_grace_seconds must be between 0 and 30")
        if not isinstance(self.inherit_environment, bool):
            raise TypeError("inherit_environment must be a bool")
        if not isinstance(self.capture_stdout_verbatim, bool):
            raise TypeError("capture_stdout_verbatim must be a bool")
        if self.stdin_data is not None and not isinstance(self.stdin_data, bytes):
            raise TypeError("stdin_data must be bytes or None")
        if self.stdin_data is not None and len(self.stdin_data) > 1_000_000:
            raise ValueError("stdin_data exceeds the supported 1000000-byte limit")
        if self.cancellation is not None and not isinstance(self.cancellation, threading.Event):
            raise TypeError("cancellation must be a threading.Event or None")
        if self.on_output is not None and not callable(self.on_output):
            raise TypeError("on_output must be callable or None")
        environment = dict(self.environment)
        if len(argv) > 256 or sum(len(argument.encode("utf-8")) for argument in argv) > 1_000_000:
            raise ValueError("argv exceeds the supported argument count or size")
        if len(environment) > 256:
            raise ValueError("environment exceeds the supported variable count")
        environment_size = 0
        for key, value in environment.items():
            if not isinstance(key, str) or not key or "=" in key or "\x00" in key:
                raise ValueError("environment keys must be non-empty strings without '=' or NUL")
            if not isinstance(value, str) or "\x00" in value:
                raise ValueError("environment values must be NUL-free strings")
            if len(key) > 256 or len(value.encode("utf-8")) > 32_768:
                raise ValueError("environment key or value exceeds the supported size")
            environment_size += len(key.encode("utf-8")) + len(value.encode("utf-8"))
        if environment_size > 1_000_000:
            raise ValueError("environment exceeds the supported total size")
        object.__setattr__(self, "argv", argv)
        object.__setattr__(self, "cwd", self.cwd.resolve())
        object.__setattr__(self, "environment", MappingProxyType(environment))


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """Bounded, sanitized result of one process invocation."""

    argv: tuple[str, ...]
    status: ProcessStatus
    returncode: int | None
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    error_code: ProcessErrorCode | None = None
    error_message: str | None = None
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    output_events_dropped: bool = False
    output_delivery_incomplete: bool = False
    output_callback_error: str | None = None
    process_termination_confirmed: bool | None = None
    process_group_termination_confirmed: bool | None = None
    termination_scope: str = "none"
    side_effect_state: str = "completed"
    warnings: tuple[str, ...] = ()
    stdin_delivery_incomplete: bool = False

    @property
    def ok(self) -> bool:
        return self.status is ProcessStatus.SUCCESS


class _TailBuffer:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.value = bytearray()
        self.truncated = False

    def append(self, value: str) -> None:
        self.append_bytes(value.encode("utf-8", errors="replace"))

    def append_bytes(self, encoded: bytes) -> None:
        if self.limit == 0:
            self.truncated |= bool(encoded)
            return
        self.value.extend(encoded)
        excess = len(self.value) - self.limit
        if excess > 0:
            del self.value[:excess]
            self.truncated = True

    def text(self) -> str:
        return bytes(self.value).decode("utf-8", errors="replace")


class _OutputDispatcher:
    """Deliver safe output without allowing a slow consumer to stall pipe readers."""

    def __init__(self, callback: OutputCallback | None) -> None:
        self.callback = callback
        self.events: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=_OUTPUT_QUEUE_SIZE)
        self.closed = threading.Event()
        self.dropped = threading.Event()
        self.callback_error: str | None = None
        self.thread: threading.Thread | None = None
        if callback is not None:
            self.thread = threading.Thread(target=self._deliver, daemon=True, name="antness-output")
            self.thread.start()

    def submit(self, stream: str, text: str) -> None:
        if self.callback is None:
            return
        try:
            self.events.put_nowait((stream, text))
        except queue.Full:
            self.dropped.set()

    def _deliver(self) -> None:
        assert self.callback is not None
        while not self.closed.is_set() or not self.events.empty():
            try:
                stream, text = self.events.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                self.callback(stream, text)
            except Exception as error:  # noqa: BLE001 - returned as structured callback failure
                self.callback_error = type(error).__name__
                self.closed.set()
                return

    def finish(self) -> bool:
        self.closed.set()
        if self.thread is not None:
            self.thread.join(timeout=0.25)
            return self.thread.is_alive() or not self.events.empty()
        return False


@dataclass(frozen=True, slots=True)
class _TerminationOutcome:
    direct_process_confirmed: bool
    process_tree_confirmed: bool | None
    scope: str


class _SafeStream:
    """Buffer complete bounded lines so credentials split across reads stay hidden."""

    def __init__(
        self,
        name: str,
        sink: _TailBuffer,
        dispatcher: _OutputDispatcher,
        *,
        capture_verbatim: bool = False,
    ) -> None:
        self.name = name
        self.sink = sink
        self.dispatcher = dispatcher
        self.capture_verbatim = capture_verbatim
        self.secret_values: tuple[str, ...] = ()
        self.pending = bytearray()
        self.discarding_long_line = False
        self.lock = threading.Lock()
        self.finished = False

    def feed(self, chunk: bytes) -> None:
        with self.lock:
            if self.finished:
                return
            if self.capture_verbatim:
                self.sink.append_bytes(chunk)
            for piece in chunk.splitlines(keepends=True):
                has_newline = piece.endswith((b"\n", b"\r"))
                self._append_piece(piece, has_newline)

    def finish(self) -> None:
        with self.lock:
            if self.finished:
                return
            self.finished = True
            if self.discarding_long_line:
                self._emit("[line omitted: exceeded safe redaction buffer]\n")
            elif self.pending:
                self._emit(self._safe_text(bytes(self.pending)))
            self.pending.clear()

    def _append_piece(self, piece: bytes, has_newline: bool) -> None:
        if self.discarding_long_line:
            if has_newline:
                self.discarding_long_line = False
                self._emit("[line omitted: exceeded safe redaction buffer]\n")
            return
        if len(self.pending) + len(piece) > MAX_SAFE_LINE_BYTES:
            self.pending.clear()
            self.discarding_long_line = not has_newline
            if has_newline:
                self._emit("[line omitted: exceeded safe redaction buffer]\n")
            return
        self.pending.extend(piece)
        if has_newline:
            self._emit(self._safe_text(bytes(self.pending)))
            self.pending.clear()

    def _safe_text(self, value: bytes) -> str:
        return redact_text(value.decode("utf-8", errors="replace"), self.secret_values)

    def _emit(self, safe_text: str) -> None:
        if not self.capture_verbatim:
            self.sink.append(safe_text)
        self.dispatcher.submit(self.name, safe_text)


class ProcessExecutor:
    """Execute one host process with explicit argv, bounds, and structured outcomes."""

    def execute(self, request: ProcessRequest) -> ProcessResult:
        started = time.monotonic()
        safe_argv = redact_argument_vector(request.argv)
        if request.cancellation is not None and request.cancellation.is_set():
            return ProcessResult(
                argv=safe_argv,
                status=ProcessStatus.CANCELLED,
                returncode=None,
                exit_code=130,
                stdout="",
                stderr="",
                duration_ms=0,
                error_code=ProcessErrorCode.CANCELLED,
                error_message="process cancelled before launch",
                stdin_delivery_incomplete=bool(request.stdin_data),
                process_termination_confirmed=True,
                process_group_termination_confirmed=True,
                termination_scope="none",
                side_effect_state="not_started",
            )
        stdout = _TailBuffer(request.max_output_bytes)
        stderr = _TailBuffer(request.max_output_bytes)
        dispatcher = _OutputDispatcher(request.on_output)
        environment = dict(os.environ) if request.inherit_environment else {}
        environment.update(request.environment)
        secret_values = self._secret_values(request.argv, environment)
        environment.setdefault("LC_ALL", "C")
        environment.setdefault("PYTHONUNBUFFERED", "1")
        kwargs: dict[str, Any] = {}
        if os.name == "posix":
            kwargs["start_new_session"] = True
        elif os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

        try:
            process = subprocess.Popen(
                request.argv,
                cwd=request.cwd,
                env=environment,
                stdin=subprocess.PIPE if request.stdin_data is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                close_fds=True,
                **kwargs,
            )
        except FileNotFoundError:
            dispatcher.finish()
            return self._launch_failure(
                safe_argv,
                started,
                ProcessStatus.NOT_FOUND,
                ProcessErrorCode.DEPENDENCY_MISSING,
                f"executable not found: {safe_argv[0]}",
                127,
                stdin_delivery_incomplete=bool(request.stdin_data),
            )
        except PermissionError:
            dispatcher.finish()
            return self._launch_failure(
                safe_argv,
                started,
                ProcessStatus.PERMISSION_DENIED,
                ProcessErrorCode.PERMISSION_DENIED,
                f"permission denied launching executable: {safe_argv[0]}",
                126,
                stdin_delivery_incomplete=bool(request.stdin_data),
            )
        except OSError as error:
            dispatcher.finish()
            return self._launch_failure(
                safe_argv,
                started,
                ProcessStatus.LAUNCH_ERROR,
                ProcessErrorCode.EXECUTION_FAILED,
                f"could not start process ({type(error).__name__})",
                1,
                stdin_delivery_incomplete=bool(request.stdin_data),
            )

        assert process.stdout is not None
        assert process.stderr is not None
        stdin_delivery_incomplete = threading.Event()
        stdin_writer: threading.Thread | None = None
        stdin_data = request.stdin_data
        stdin_stream = process.stdin
        if stdin_data is not None:
            assert stdin_stream is not None

            def write_stdin() -> None:
                try:
                    written = stdin_stream.write(stdin_data)
                    stdin_stream.flush()
                    if written != len(stdin_data):
                        stdin_delivery_incomplete.set()
                except (BrokenPipeError, OSError, ValueError):
                    stdin_delivery_incomplete.set()
                finally:
                    try:
                        stdin_stream.close()
                    except (OSError, ValueError):
                        stdin_delivery_incomplete.set()

            stdin_writer = threading.Thread(
                target=write_stdin,
                name="antness-stdin",
                daemon=True,
            )
            stdin_writer.start()
        out_stream = _SafeStream(
            "stdout", stdout, dispatcher, capture_verbatim=request.capture_stdout_verbatim
        )
        err_stream = _SafeStream("stderr", stderr, dispatcher)
        out_stream.secret_values = secret_values
        err_stream.secret_values = secret_values
        reader_errors: list[str] = []
        reader_errors_lock = threading.Lock()
        readers = [
            threading.Thread(
                target=self._read_stream,
                args=(process.stdout, out_stream, reader_errors, reader_errors_lock),
                daemon=True,
            ),
            threading.Thread(
                target=self._read_stream,
                args=(process.stderr, err_stream, reader_errors, reader_errors_lock),
                daemon=True,
            ),
        ]
        for reader in readers:
            reader.start()

        stop_reason: ProcessStatus | None = None
        while process.poll() is None:
            if request.cancellation is not None and request.cancellation.is_set():
                stop_reason = ProcessStatus.CANCELLED
                break
            if time.monotonic() - started >= request.timeout_seconds:
                stop_reason = ProcessStatus.TIMED_OUT
                break
            time.sleep(0.01)

        termination: _TerminationOutcome | None = None
        if stop_reason is not None:
            termination = self._terminate(process, request.terminate_grace_seconds)
        for reader in readers:
            reader.join(timeout=0.2)
        if stdin_writer is not None:
            stdin_writer.join(timeout=0.2)
            if stdin_writer.is_alive():
                stdin_delivery_incomplete.set()
        readers_incomplete = any(reader.is_alive() for reader in readers)
        out_stream.finish()
        err_stream.finish()
        callback_incomplete = dispatcher.finish()

        returncode = process.poll()
        duration_ms = int((time.monotonic() - started) * 1000)
        callback_error = dispatcher.callback_error
        warnings: list[str] = []
        if readers_incomplete:
            warnings.append(
                "an output pipe remained open after the direct process exited; descendant process state is uncertain"
            )
        if termination is not None and termination.process_tree_confirmed is False:
            warnings.append("process-tree termination could not be confirmed within the bounded cleanup period")
        warnings.extend(reader_errors)
        if dispatcher.dropped.is_set():
            warnings.append("some process output events were dropped because the callback queue was full")
        if callback_incomplete:
            warnings.append("output callback did not finish before the bounded shutdown wait; events may remain in flight")
        if callback_error:
            warnings.append(f"process output callback failed with {callback_error}")
        if stdin_delivery_incomplete.is_set():
            warnings.append("process stdin input was not fully delivered")
        if stop_reason is ProcessStatus.TIMED_OUT:
            status = ProcessStatus.TIMED_OUT
            error_code: ProcessErrorCode | None = ProcessErrorCode.TIMEOUT
            error_message: str | None = (
                f"process exceeded timeout of {request.timeout_seconds:g} seconds"
            )
            exit_code = 124
            side_effect_state = "uncertain"
        elif stop_reason is ProcessStatus.CANCELLED:
            status = ProcessStatus.CANCELLED
            error_code = ProcessErrorCode.CANCELLED
            error_message = "process cancelled by caller"
            exit_code = 130
            side_effect_state = "uncertain"
        else:
            if returncode == 0:
                status = ProcessStatus.SUCCESS
            elif os.name == "posix" and returncode is not None and returncode < 0:
                status = ProcessStatus.CRASHED
            else:
                status = ProcessStatus.FAILED
            error_code = None if returncode == 0 else ProcessErrorCode.EXECUTION_FAILED
            if status is ProcessStatus.CRASHED and returncode is not None:
                try:
                    signal_name = signal.Signals(-returncode).name
                except ValueError:
                    signal_name = str(-returncode)
                error_message = f"process terminated by signal {signal_name}"
            else:
                error_message = None if returncode == 0 else f"process exited with status {returncode}"
            exit_code = returncode if returncode is not None else 1
            # A nonzero exit or crash can occur after a command has already
            # changed external state. Process completion alone is not evidence
            # that those effects were reconciled.
            side_effect_state = (
                "completed"
                if returncode == 0 and not readers_incomplete and not reader_errors
                else "uncertain"
            )

        return ProcessResult(
            argv=safe_argv,
            status=status,
            returncode=returncode,
            exit_code=exit_code,
            stdout=stdout.text(),
            stderr=stderr.text(),
            duration_ms=duration_ms,
            error_code=error_code,
            error_message=error_message,
            stdout_truncated=stdout.truncated,
            stderr_truncated=stderr.truncated,
            output_events_dropped=dispatcher.dropped.is_set(),
            output_delivery_incomplete=callback_incomplete,
            output_callback_error=callback_error,
            stdin_delivery_incomplete=stdin_delivery_incomplete.is_set(),
            process_termination_confirmed=(
                termination.direct_process_confirmed if termination is not None else None
            ),
            process_group_termination_confirmed=(
                termination.process_tree_confirmed if termination is not None else None
            ),
            termination_scope=termination.scope if termination is not None else "none",
            side_effect_state=side_effect_state,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _read_stream(
        pipe: BinaryIO,
        stream: _SafeStream,
        reader_errors: list[str],
        errors_lock: Any,
    ) -> None:
        try:
            while chunk := pipe.read(4096):
                stream.feed(chunk)
        except (OSError, ValueError) as error:
            with errors_lock:
                reader_errors.append(f"{stream.name} pipe read failed ({type(error).__name__})")
        finally:
            stream.finish()

    @staticmethod
    def _terminate(
        process: subprocess.Popen[bytes], grace_seconds: float
    ) -> _TerminationOutcome:
        if os.name == "posix" and process.pid:
            process_group = process.pid
            if not ProcessExecutor._process_group_exists(process_group):
                return _TerminationOutcome(True, True, "process_group")
            try:
                os.killpg(process_group, signal.SIGTERM)
            except ProcessLookupError:
                return _TerminationOutcome(process.poll() is not None, True, "process_group")
            except OSError:
                # Continue to bounded hard termination; confirmation remains false
                # unless the group can be observed as absent afterward.
                pass

            first_deadline = time.monotonic() + grace_seconds
            while time.monotonic() < first_deadline:
                process.poll()  # reap the direct process when it has exited
                if not ProcessExecutor._process_group_exists(process_group):
                    return _TerminationOutcome(process.poll() is not None, True, "process_group")
                time.sleep(min(0.02, max(0.0, first_deadline - time.monotonic())))

            if ProcessExecutor._process_group_exists(process_group):
                try:
                    os.killpg(process_group, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except OSError:
                    pass

            second_deadline = time.monotonic() + max(grace_seconds, 0.1)
            while time.monotonic() < second_deadline:
                process.poll()
                if not ProcessExecutor._process_group_exists(process_group):
                    return _TerminationOutcome(process.poll() is not None, True, "process_group")
                time.sleep(min(0.02, max(0.0, second_deadline - time.monotonic())))
            process.poll()
            return _TerminationOutcome(
                process.poll() is not None,
                not ProcessExecutor._process_group_exists(process_group),
                "process_group",
            )

        if process.poll() is not None:
            return _TerminationOutcome(True, None, "direct_process")
        try:
            process.terminate()
        except ProcessLookupError:
            return _TerminationOutcome(process.poll() is not None, None, "direct_process")
        except OSError:
            pass
        try:
            process.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            except OSError:
                return _TerminationOutcome(process.poll() is not None, None, "direct_process")
            try:
                process.wait(timeout=max(grace_seconds, 0.1))
            except subprocess.TimeoutExpired:
                return _TerminationOutcome(False, None, "direct_process")
        return _TerminationOutcome(process.poll() is not None, None, "direct_process")

    @staticmethod
    def _process_group_exists(process_group: int) -> bool:
        try:
            os.killpg(process_group, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return True
        return True

    @staticmethod
    def _secret_values(argv: Sequence[str], environment: Mapping[str, str]) -> tuple[str, ...]:
        values = {
            value
            for key, value in environment.items()
            if _SECRET_ENVIRONMENT_KEY.search(key) and value
        }
        redact_next = False
        for argument in argv:
            if redact_next:
                if argument:
                    values.add(argument)
                redact_next = False
            elif _SECRET_ARGUMENT.fullmatch(argument):
                redact_next = True
            elif "=" in argument and _SECRET_ARGUMENT.fullmatch(argument.split("=", 1)[0]):
                value = argument.split("=", 1)[1]
                if value:
                    values.add(value)
            elif match := _REDACTION_PATTERN.fullmatch(argument):
                value = match.group(3)
                if value:
                    values.add(value)
        return tuple(sorted(values, key=len, reverse=True))

    @staticmethod
    def _launch_failure(
        argv: tuple[str, ...],
        started: float,
        status: ProcessStatus,
        error_code: ProcessErrorCode,
        error_message: str,
        exit_code: int,
        *,
        stdin_delivery_incomplete: bool = False,
    ) -> ProcessResult:
        return ProcessResult(
            argv=argv,
            status=status,
            returncode=None,
            exit_code=exit_code,
            stdout="",
            stderr="",
            duration_ms=int((time.monotonic() - started) * 1000),
            error_code=error_code,
            error_message=error_message,
            stdin_delivery_incomplete=stdin_delivery_incomplete,
            process_termination_confirmed=None,
            side_effect_state="not_started",
        )
