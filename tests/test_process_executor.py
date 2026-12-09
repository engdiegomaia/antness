"""Host tests for the bounded SDK process executor."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from antness.runtime.process import (
    ProcessErrorCode,
    ProcessExecutor,
    ProcessRequest,
    ProcessStatus,
    redact_argument_vector,
    redact_text,
)


def request(*args: str, **kwargs: object) -> ProcessRequest:
    return ProcessRequest(argv=(sys.executable, "-c", *args), cwd=Path.cwd(), **kwargs)


def test_process_executes_argv_in_explicit_directory_with_selected_environment() -> None:
    result = ProcessExecutor().execute(
        request(
            "import os; print(os.getenv('ANTNESS_ONLY')); print(os.getenv('PATH', 'missing'))",
            environment={"ANTNESS_ONLY": "selected"},
            inherit_environment=False,
        )
    )

    assert result.ok
    assert result.returncode == result.exit_code == 0
    assert result.stdout.splitlines() == ["selected", "missing"]
    assert result.stderr == ""
    assert result.side_effect_state == "completed"


def test_process_delivers_bounded_stdin_and_reports_complete_input() -> None:
    result = ProcessExecutor().execute(
        request("import sys; print(sys.stdin.read())", stdin_data=b"simulator-qmp-input")
    )

    assert result.ok
    assert result.stdout == "simulator-qmp-input\n"
    assert not result.stdin_delivery_incomplete


def test_process_request_rejects_invalid_or_oversized_stdin() -> None:
    with pytest.raises(TypeError, match="stdin_data must be bytes"):
        request("pass", stdin_data="text")
    with pytest.raises(ValueError, match="1000000-byte limit"):
        request("pass", stdin_data=b"x" * 1_000_001)


def test_pre_cancelled_process_reports_requested_stdin_as_undelivered() -> None:
    cancellation = threading.Event()
    cancellation.set()

    result = ProcessExecutor().execute(
        request("pass", stdin_data=b"not-delivered", cancellation=cancellation)
    )

    assert result.status is ProcessStatus.CANCELLED
    assert result.stdin_delivery_incomplete


def test_nonzero_exit_and_missing_executable_have_distinct_results() -> None:
    failed = ProcessExecutor().execute(request("raise SystemExit(7)"))
    missing = ProcessExecutor().execute(
        ProcessRequest(argv=("/antness/nonexistent-executable",), cwd=Path.cwd())
    )

    assert failed.status is ProcessStatus.FAILED
    assert failed.returncode == failed.exit_code == 7
    assert failed.error_code is ProcessErrorCode.EXECUTION_FAILED
    assert failed.side_effect_state == "uncertain"
    assert missing.status is ProcessStatus.NOT_FOUND
    assert missing.returncode is None
    assert missing.exit_code == 127
    assert missing.error_code is ProcessErrorCode.DEPENDENCY_MISSING
    assert missing.side_effect_state == "not_started"


def test_permission_denied_is_a_structured_launch_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def deny_launch(*_args: object, **_kwargs: object) -> subprocess.Popen[bytes]:
        raise PermissionError("permission denied")

    monkeypatch.setattr(subprocess, "Popen", deny_launch)
    result = ProcessExecutor().execute(request("print('unreachable')"))

    assert result.status is ProcessStatus.PERMISSION_DENIED
    assert result.error_code is ProcessErrorCode.PERMISSION_DENIED
    assert result.returncode is None
    assert result.exit_code == 126
    assert result.side_effect_state == "not_started"


@pytest.mark.skipif(os.name != "posix", reason="negative subprocess return codes are POSIX-specific")
def test_signal_termination_is_reported_as_a_crash() -> None:
    result = ProcessExecutor().execute(
        request("import os,signal; os.kill(os.getpid(), signal.SIGTERM)")
    )

    assert result.status is ProcessStatus.CRASHED
    assert result.returncode == -signal.SIGTERM
    assert result.error_code is ProcessErrorCode.EXECUTION_FAILED
    assert "SIGTERM" in (result.error_message or "")
    assert result.side_effect_state == "uncertain"


def test_output_is_bounded_and_secret_assignments_are_redacted_before_callbacks() -> None:
    events: list[tuple[str, str]] = []
    result = ProcessExecutor().execute(
        request(
            "import sys; sys.stdout.write('token=super'); sys.stdout.flush(); "
            "sys.stdout.write('secret\\n' + 'x'*200 + '\\n')",
            max_output_bytes=48,
            on_output=lambda stream, text: events.append((stream, text)),
        )
    )

    assert result.ok
    assert "supersecret" not in result.stdout
    assert len(result.stdout.encode()) <= 48
    assert result.stdout_truncated
    combined_events = "".join(text for _stream, text in events)
    assert "token=[REDACTED]" in combined_events
    assert "supersecret" not in combined_events
    assert events and all(stream == "stdout" for stream, _text in events)


def test_verbatim_stdout_capture_keeps_callbacks_and_stderr_redacted() -> None:
    events: list[tuple[str, str]] = []
    result = ProcessExecutor().execute(
        request(
            "import sys; print('password=parser-content'); "
            "print('password=diagnostic', file=sys.stderr)",
            capture_stdout_verbatim=True,
            on_output=lambda stream, text: events.append((stream, text)),
        )
    )

    assert result.ok
    assert result.stdout == "password=parser-content\n"
    assert result.stderr == "password=[REDACTED]\n"
    assert set(events) == {
        ("stdout", "password=[REDACTED]\n"),
        ("stderr", "password=[REDACTED]\n"),
    }


def test_long_single_line_is_omitted_before_it_can_bypass_redaction_bounds() -> None:
    result = ProcessExecutor().execute(request("print('secret=' + 'x'*70000, end='')"))

    assert result.ok
    assert "x" * 100 not in result.stdout
    assert "line omitted" in result.stdout


def test_stdout_and_stderr_have_independent_capture_limits() -> None:
    result = ProcessExecutor().execute(
        request("import sys; print('a'*100); print('b'*100, file=sys.stderr)", max_output_bytes=32)
    )

    assert result.stdout_truncated and result.stderr_truncated
    assert len(result.stdout.encode()) <= 32
    assert len(result.stderr.encode()) <= 32


def test_timeout_is_distinct_and_marks_side_effect_state_uncertain() -> None:
    result = ProcessExecutor().execute(
        request("import time; print('started', flush=True); time.sleep(5)", timeout_seconds=0.75)
    )

    assert result.status is ProcessStatus.TIMED_OUT
    assert result.error_code is ProcessErrorCode.TIMEOUT
    assert result.exit_code == 124
    assert result.process_termination_confirmed is True
    assert result.process_group_termination_confirmed is True
    assert result.termination_scope == "process_group"
    assert result.side_effect_state == "uncertain"
    assert "started" in result.stdout


def test_cancellation_event_stops_process_without_retry() -> None:
    cancellation = threading.Event()
    timer = threading.Timer(0.75, cancellation.set)
    timer.start()
    try:
        result = ProcessExecutor().execute(
            request("import time; print('running', flush=True); time.sleep(5)", cancellation=cancellation)
        )
    finally:
        timer.cancel()

    assert result.status is ProcessStatus.CANCELLED
    assert result.error_code is ProcessErrorCode.CANCELLED
    assert result.exit_code == 130
    assert result.process_group_termination_confirmed is True
    assert result.termination_scope == "process_group"
    assert result.side_effect_state == "uncertain"
    assert "running" in result.stdout


def test_pre_cancelled_process_is_not_launched() -> None:
    cancellation = threading.Event()
    cancellation.set()

    result = ProcessExecutor().execute(request("print('must not run')", cancellation=cancellation))

    assert result.status is ProcessStatus.CANCELLED
    assert result.error_code is ProcessErrorCode.CANCELLED
    assert result.side_effect_state == "not_started"
    assert result.process_termination_confirmed is True
    assert result.stdout == ""


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group lifecycle")
def test_timeout_escalates_process_group_after_direct_child_exits() -> None:
    code = (
        "import signal, subprocess, sys, time; "
        "child = subprocess.Popen([sys.executable, '-c', "
        "'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)']); "
        "print(child.pid, flush=True); time.sleep(30)"
    )
    result = ProcessExecutor().execute(
        request(code, timeout_seconds=0.75, terminate_grace_seconds=0.15)
    )

    assert result.status is ProcessStatus.TIMED_OUT
    assert result.process_termination_confirmed is True
    assert result.process_group_termination_confirmed is True
    assert result.termination_scope == "process_group"
    assert not any("process-tree termination could not be confirmed" in item for item in result.warnings)


def test_callback_errors_are_reported_without_changing_process_outcome() -> None:
    def fail_callback(_stream: str, _text: str) -> None:
        raise RuntimeError("consumer failure")

    result = ProcessExecutor().execute(request("print('ok')", on_output=fail_callback))

    assert result.ok
    assert result.output_callback_error == "RuntimeError"
    assert result.stdout == "ok\n"


def test_slow_output_callback_does_not_block_process_pipe_drain_indefinitely() -> None:
    entered = threading.Event()
    release = threading.Event()

    def slow_callback(_stream: str, _text: str) -> None:
        entered.set()
        release.wait(timeout=2)

    try:
        start = time.monotonic()
        result = ProcessExecutor().execute(request("print('done')", on_output=slow_callback))
        elapsed = time.monotonic() - start
    finally:
        release.set()

    assert entered.is_set()
    assert elapsed < 1
    assert result.ok
    assert result.output_delivery_incomplete


def test_argument_display_and_output_redaction_cover_separated_and_inline_secrets() -> None:
    safe = redact_argument_vector(("tool", "--password", "two words", "--api_key=secret"))

    assert safe == ("tool", "--password", "[REDACTED]", "--api_key=[REDACTED]")
    assert redact_text("token=inline password: quoted") == (
        "token=[REDACTED] password: [REDACTED]"
    )


def test_request_repr_does_not_disclose_command_arguments_or_environment() -> None:
    process_request = ProcessRequest(
        argv=("tool", "--token", "hidden-argument"),
        cwd=Path.cwd(),
        environment={"API_KEY": "hidden-environment"},
    )

    representation = repr(process_request)
    assert "hidden-argument" not in representation
    assert "hidden-environment" not in representation


def test_secret_values_from_environment_are_redacted_even_when_echoed_without_key() -> None:
    result = ProcessExecutor().execute(
        request(
            "import os; print(os.environ['SENSOR_API_TOKEN'])",
            environment={"SENSOR_API_TOKEN": "bare-secret-value"},
        )
    )

    assert result.ok
    assert "bare-secret-value" not in result.stdout
    assert "[REDACTED]" in result.stdout


def test_short_credential_values_are_redacted_as_standalone_tokens() -> None:
    result = ProcessExecutor().execute(
        request(
            "import os; print(os.environ['PASSWORD']); print(os.environ['ACCESS_TOKEN'])",
            environment={"PASSWORD": "1", "ACCESS_TOKEN": "xy"},
        )
    )

    assert result.ok
    assert result.stdout.splitlines() == ["[REDACTED]", "[REDACTED]"]


def test_short_credentials_do_not_redact_larger_words_or_numbers() -> None:
    result = ProcessExecutor().execute(
        request(
            "import os; print('xylo 1234 ' + os.environ['PASSWORD'])",
            environment={"PASSWORD": "1"},
        )
    )

    assert result.ok
    assert result.stdout == "xylo 1234 [REDACTED]\n"


@pytest.mark.parametrize(
    ("argv", "cwd", "options"),
    [
        ((), Path.cwd(), {}),
        (("",), Path.cwd(), {}),
        (("tool", "bad\x00arg"), Path.cwd(), {}),
        (("tool",), Path("/path/that/does/not/exist"), {}),
        (("tool",), Path.cwd(), {"timeout_seconds": 0}),
        (("tool",), Path.cwd(), {"timeout_seconds": True}),
        (("tool",), Path.cwd(), {"max_output_bytes": -1}),
    ],
)
def test_invalid_process_requests_fail_before_start(
    argv: tuple[str, ...], cwd: Path, options: dict[str, object]
) -> None:
    with pytest.raises((TypeError, ValueError)):
        ProcessRequest(argv=argv, cwd=cwd, **options)


def test_a_single_command_string_is_not_accepted_as_an_argument_vector() -> None:
    with pytest.raises(TypeError, match="sequence of argument strings"):
        ProcessRequest(argv="echo unsafe", cwd=Path.cwd())


def test_launch_is_always_shell_false(monkeypatch: pytest.MonkeyPatch) -> None:
    original = subprocess.Popen
    observed: list[bool] = []

    def inspect_popen(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        observed.append(kwargs["shell"] is False)
        return original(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", inspect_popen)
    result = ProcessExecutor().execute(request("print('vector')"))

    assert result.ok
    assert observed == [True]
