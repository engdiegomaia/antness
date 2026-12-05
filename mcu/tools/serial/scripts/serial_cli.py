#!/usr/bin/env python3
"""Serial console operations: enumerate, capture, send, and monitor for patterns.

Devices are addressed by stable id. /dev/ttyUSB0 is whichever adapter
enumerated first; on a bench with three boards that is a coin flip, and the
coin decides whose board you just talked to. This tool refuses to pick when
several candidates match.

    serial_cli.py list
    serial_cli.py capture --duration 10 --out boot.log
    serial_cli.py send --data "help\\r\\n" --expect "uart:~$"
    serial_cli.py wait-for --pattern "Booting Zephyr" --timeout 30
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _bootstrap import setup  # noqa: E402

setup(__file__)

from antness_runtime import ConfigError, Resolver, emit, fail, ok  # noqa: E402
from antness_runtime.discover import list_serial_ports, resolve_serial_port  # noqa: E402
from antness_runtime.result import Result, Timer  # noqa: E402
from antness_runtime.risk import ConfirmationRequired, check_operation, confirm_token  # noqa: E402
from antness_runtime.serial_approval import (  # noqa: E402
    SerialApprovalError,
    consume_serial_approval,
    decode_serial_payload,
    issue_serial_approval,
    serial_approval_database_path,
    serial_operation,
)

SECTION = "serial"

# Reading is harmless. Writing is not: a console command can reset a board,
# erase configuration, or enter a bootloader.
ACTION_RISK = {"list": "low", "capture": "low", "wait-for": "low", "send": "high"}

MAX_CAPTURE_BYTES = 1_000_000
MAX_SERIAL_PAYLOAD_BYTES = 4096
MAX_PATTERN_LENGTH = 256


class SafePattern:
    """Linear-time matcher for literal text and one optional ``.*``/``.+`` gap."""

    def __init__(
        self,
        prefix: str,
        suffix: str,
        anchored_start: bool,
        anchored_end: bool,
        wildcard: Optional[int],
    ) -> None:
        self.prefix = prefix
        self.suffix = suffix
        self.anchored_start = anchored_start
        self.anchored_end = anchored_end
        self.wildcard = wildcard

    def search(self, text: str) -> Optional[str]:
        if self.wildcard is None:
            if self.anchored_end:
                if not text.endswith(self.prefix):
                    return None
                start = len(text) - len(self.prefix)
                if self.anchored_start and start != 0:
                    return None
                return text[start:]
            if self.anchored_start:
                if not text.startswith(self.prefix):
                    return None
                start = 0
            else:
                start = text.find(self.prefix)
                if start < 0:
                    return None
            end = start + len(self.prefix)
            return text[start:end]

        if self.anchored_start:
            if self.prefix and not text.startswith(self.prefix):
                return None
            start = 0
        elif self.prefix:
            start = text.find(self.prefix)
            if start < 0:
                return None
        else:
            start = 0
        prefix_end = start + len(self.prefix)
        suffix_search = prefix_end + int(self.wildcard)
        if self.suffix:
            if self.anchored_end:
                suffix_start = len(text) - len(self.suffix)
                if suffix_start < suffix_search or not text.endswith(self.suffix):
                    return None
            else:
                suffix_start = text.find(self.suffix, suffix_search)
                if suffix_start < 0:
                    return None
            return text[start : suffix_start + len(self.suffix)]
        if self.anchored_end and prefix_end + int(self.wildcard) > len(text):
            return None
        if prefix_end + int(self.wildcard) > len(text):
            return None
        return text[start:]


def compile_safe_pattern(value: str, name: str) -> SafePattern:
    """Compile a linear-time literal/wildcard pattern before opening a port."""
    if not value or len(value) > MAX_PATTERN_LENGTH:
        raise ConfigError("{} must be non-empty and no longer than {} characters".format(name, MAX_PATTERN_LENGTH))
    anchored_start = value.startswith("^")
    anchored_end = value.endswith("$") and not value.endswith(r"\$")
    body = value[int(anchored_start) : len(value) - int(anchored_end) if anchored_end else None]
    prefix: List[str] = []
    suffix: List[str] = []
    current = prefix
    wildcard: Optional[int] = None
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 1
            if index >= len(body) or body[index] not in r".^$*+\\":
                raise ConfigError("{} uses an unsupported escape".format(name))
            current.append(body[index])
        elif char == "." and index + 1 < len(body) and body[index + 1] in "*+":
            if wildcard is not None:
                raise ConfigError("{} supports at most one .* or .+ wildcard".format(name))
            wildcard = 0 if body[index + 1] == "*" else 1
            current = suffix
            index += 1
        elif char in "^$*+?()[]{}|.":
            raise ConfigError("{} uses unsupported pattern syntax".format(name))
        else:
            current.append(char)
        index += 1
    if not prefix and not suffix and wildcard is None:
        raise ConfigError("{} must contain literal text or a wildcard".format(name))
    return SafePattern("".join(prefix), "".join(suffix), anchored_start, anchored_end, wildcard)


def require_pyserial() -> Any:
    try:
        import serial  # type: ignore

        return serial
    except ImportError:
        raise ConfigError(
            "pyserial is not installed. Install it with `pip install pyserial`.\n"
            "`serial list` works without it by reading /dev/serial/by-id."
        )


def open_port(serial_mod: Any, device: str, baud: int, timeout: float) -> Any:
    try:
        return serial_mod.Serial(device, baudrate=baud, timeout=timeout)
    except Exception as exc:  # pyserial raises several unrelated types
        raise ConfigError(
            "cannot open {} at {} baud: {}\n"
            "If this is a permission error, add yourself to the dialout group "
            "and log out and back in. Do not run the tool as root — the capture "
            "files end up root-owned and the real problem stays.".format(device, baud, exc)
        )


def decode(chunk: bytes) -> str:
    return chunk.decode("utf-8", errors="replace")


def read_until(port: Any, deadline: float, pattern: Optional[SafePattern], sink: List[str]) -> Optional[str]:
    """Read until the deadline or until `pattern` matches. Returns the matching line."""
    buffer = ""
    total = 0
    while time.monotonic() < deadline:
        waiting = getattr(port, "in_waiting", 0) or 1
        chunk = port.read(max(1, min(waiting, 4096)))
        if not chunk:
            continue
        text = decode(chunk)
        total += len(chunk)
        sink.append(text)
        if total > MAX_CAPTURE_BYTES:
            sink.append("\n[capture truncated at {} bytes]\n".format(MAX_CAPTURE_BYTES))
            return None
        if pattern:
            buffer += text
            match = pattern.search(buffer)
            if match is not None:
                return match
            buffer = buffer[-8192:]
    return None


def unescape(data: str) -> bytes:
    """Interpret \\r \\n \\t \\xNN in a shell-supplied string."""
    try:
        return decode_serial_payload(data)
    except SerialApprovalError as exc:
        raise ConfigError(str(exc)) from exc


def confirmation_result(
    exc: ConfirmationRequired, operation_details: Optional[Dict[str, Any]] = None
) -> Result:
    details = exc.details()
    if operation_details is not None:
        details["operation"] = operation_details
    return Result(status="confirmation_required", action=exc.action,
                  summary="{} needs explicit approval".format(exc.action),
                  risk=exc.risk, details=details, validated_on="host")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="serial", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=sorted(ACTION_RISK))
    parser.add_argument("--port", help="exact stable device ID from serial list")
    parser.add_argument("--baud", type=int, help="baud rate (default 115200)")
    parser.add_argument("--duration", type=float, help="capture seconds")
    parser.add_argument("--timeout", type=float, help="wait-for/send seconds")
    parser.add_argument("--pattern", help="bounded literal/wildcard pattern to wait for")
    parser.add_argument("--expect", help="bounded literal/wildcard pattern expected after send")
    parser.add_argument("--data", help="text to send; \\r \\n \\xNN are interpreted")
    parser.add_argument("--out", help="write the capture to this file as well")
    parser.add_argument("--confirm", help="one-time approval token from a previous refusal")
    parser.add_argument("--workspace", help="workspace root (default: discovered)")
    parser.add_argument("--json", action="store_true", default=True)
    parser.add_argument("--text", dest="json", action="store_false")
    args = parser.parse_args(argv)

    has_port = args.port is not None
    has_baud = args.baud is not None
    has_duration = args.duration is not None
    has_timeout = args.timeout is not None
    has_pattern = args.pattern is not None
    has_expect = args.expect is not None
    has_data = args.data is not None
    has_out = args.out is not None
    invalid_options = (
        (args.action == "list" and any((has_port, has_baud, has_duration, has_timeout, has_pattern, has_expect, has_data, has_out)))
        or (args.action == "capture" and any((has_timeout, has_pattern, has_expect, has_data)))
        or (args.action == "wait-for" and any((has_duration, has_expect, has_data, has_out)))
        or (args.action == "send" and any((has_duration, has_pattern, has_out)))
    )
    if invalid_options:
        return emit(fail(args.action, "one or more options do not apply to this serial action"), args.json)

    duration = args.duration if args.duration is not None else 10.0
    timeout = args.timeout if args.timeout is not None else 30.0

    try:
        r = Resolver(SECTION, Path(args.workspace) if args.workspace else None)
    except ConfigError as exc:
        return emit(fail("init", str(exc)), args.json)

    if args.action == "list":
        ports = list_serial_ports()
        return emit(
            ok("list", "{} serial device(s)".format(len(ports)),
               details={"ports": ports},
               warnings=["some devices have no by-id entry; addressing them is not stable"]
               if any(not p["stable_id"] for p in ports) else [],
               next_steps=["serial capture --port <stable_id> --duration 10"] if ports else
                          ["no devices — check the cable, the adapter, and dialout group membership"]),
            args.json,
        )

    requested = r.resolve("port", args.port, layers=("cli", "local", "state"))
    try:
        resolved_baud = r.resolve(
            "baud", args.baud, default=115200, layers=("cli", "project", "state", "default")
        )
        if type(resolved_baud) is int:
            baud = resolved_baud
        elif isinstance(resolved_baud, str) and resolved_baud and all(
            character in "0123456789" for character in resolved_baud
        ):
            baud = int(resolved_baud)
        else:
            raise ConfigError("baud must be an integer")
        if not 50 <= baud <= 4_000_000:
            raise ConfigError("baud must be between 50 and 4000000")
        if not 0 < duration <= 3600 or not 0 < timeout <= 3600:
            raise ConfigError("duration and timeout must be greater than 0 and at most 3600 seconds")
        pattern = compile_safe_pattern(args.pattern, "pattern") if args.pattern else None
        expected = compile_safe_pattern(args.expect, "expect") if args.expect else None
        send_data = unescape(args.data) if args.action == "send" and args.data else None
        if args.action == "send" and send_data is None:
            raise ConfigError("--data is required")
        if args.action == "wait-for" and pattern is None:
            raise ConfigError("--pattern is required")
    except (ValueError, TypeError, ConfigError) as exc:
        return emit(fail(args.action, str(exc)), args.json)

    resolution = resolve_serial_port(requested if isinstance(requested, str) else None)
    if not resolution.get("resolved"):
        return emit(
            fail(args.action, str(resolution.get("error")),
                 details={"candidates": resolution.get("candidates", [])},
                 parameter_context=r.parameter_context(),
                 next_steps=["Name the device: --port <stable id from `serial list`>",
                             "Or pin it for this machine in .antness/local.json: "
                             '{"serial": {"port": "/dev/serial/by-id/..."}}']),
            args.json,
        )
    device = str(resolution["resolved"])
    resolved_port = resolution.get("port", {})
    stable = resolved_port.get("stable_id") if isinstance(resolved_port, dict) else None
    if (
        not isinstance(stable, str)
        or not stable.startswith("/dev/serial/by-id/")
        or requested != stable
        or stable.rsplit("/", 1)[-1] in {"", ".", ".."}
    ):
        return emit(
            fail(
                args.action,
                "serial operations require the exact stable /dev/serial/by-id identity",
                details={"device": device},
            ),
            args.json,
        )

    reasons = ["console input can reset the board, change its configuration, or enter a bootloader"]
    try:
        if args.action == "send":
            assert send_data is not None
            approval_database = serial_approval_database_path(getattr(r, "workspace", None))
            approval = serial_operation(
                args.action, stable, baud, send_data, timeout, args.expect
            )
            if args.confirm:
                try:
                    consumed = consume_serial_approval(
                        args.confirm, approval, database_path=approval_database
                    )
                except SerialApprovalError as exc:
                    return emit(fail(args.action, str(exc)), args.json)
                if not consumed:
                    return emit(
                        fail(
                            args.action,
                            "approval is invalid, expired, already consumed, or bound to different serial parameters",
                            details={"device": stable},
                            next_steps=["Repeat the unchanged command to request a new, one-time approval"],
                        ),
                        args.json,
                    )
                confirmed = confirm_token(args.action, stable)
            else:
                confirmed = None
            try:
                warnings = check_operation(
                    args.action,
                    ACTION_RISK[args.action],
                    r.operation_mode,
                    target=stable,
                    reasons=reasons,
                    recovery="power-cycle the board",
                    confirmed=confirmed,
                )
            except ConfirmationRequired as exc:
                try:
                        exc.token = issue_serial_approval(
                            approval, database_path=approval_database
                        )
                except SerialApprovalError as error:
                    return emit(fail(args.action, str(error)), args.json)
                return emit(
                    confirmation_result(
                        exc,
                        {
                            "target": stable,
                            "baud": baud,
                            "payload_bytes": len(send_data),
                            "payload_sha256": approval["payload_sha256"],
                            "timeout_seconds": float(timeout),
                            "expect_pattern": args.expect,
                            "approval_ttl_seconds": 300,
                            "approval_single_use": True,
                        },
                    ),
                    args.json,
                )
        else:
            warnings = check_operation(
                args.action,
                ACTION_RISK[args.action],
                r.operation_mode,
                target=stable,
                recovery="power-cycle the board",
                confirmed=args.confirm,
            )
    except ConfirmationRequired as exc:
        return emit(confirmation_result(exc), args.json)

    try:
        serial_mod = require_pyserial()
        port = open_port(serial_mod, stable, baud, timeout=0.2)
    except ConfigError as exc:
        return emit(fail(args.action, str(exc),
                         details={"device": device, "baud": baud}), args.json)

    sink: List[str] = []
    matched: Optional[str] = None
    close_error: Optional[Exception] = None
    try:
        with Timer() as timer:
            if args.action == "send":
                port.reset_input_buffer()
                assert send_data is not None
                written = port.write(send_data)
                if written != len(send_data):
                    raise ConfigError("serial transmission was incomplete; outcome may be partial")
                port.flush()
                matched = read_until(port, time.monotonic() + timeout, expected, sink)
            elif args.action == "capture":
                matched = read_until(port, time.monotonic() + duration, None, sink)
            elif args.action == "wait-for":
                matched = read_until(port, time.monotonic() + timeout,
                                     pattern, sink)
    except Exception as exc:  # serial drivers expose platform-specific failure types
        message = str(exc) if isinstance(exc, ConfigError) else type(exc).__name__
        return emit(
            fail(
                args.action,
                "serial operation failed: {}".format(message),
                details={
                    "device": device,
                    "baud": baud,
                    "side_effect_state": "uncertain" if args.action == "send" else "read_only",
                },
            ),
            args.json,
        )
    finally:
        try:
            port.close()
        except Exception as exc:
            close_error = exc

    if close_error is not None:
        return emit(
            fail(
                args.action,
                "serial port close failed ({})".format(type(close_error).__name__),
                details={
                    "device": device,
                    "baud": baud,
                    "side_effect_state": "uncertain" if args.action == "send" else "read_only",
                },
            ),
            args.json,
        )

    captured = "".join(sink)
    if args.out:
        try:
            Path(args.out).write_text(captured, encoding="utf-8")
        except OSError as exc:
            warnings.append("could not write {}: {}".format(args.out, exc))

    details: Dict[str, Any] = {
        "device": device,
        "stable_id": stable,
        "baud": baud,
        "bytes": len(captured),
        "matched": matched,
        "output": captured[-8000:],
    }
    if args.out:
        details["log_file"] = args.out

    expecting = args.pattern or args.expect
    if expecting and not matched:
        return emit(
            fail(args.action, "pattern {!r} not seen within the timeout".format(expecting),
                 details=details, parameter_context=r.parameter_context(), warnings=warnings,
                 duration_ms=timer.ms, validated_on="hardware",
                 next_steps=["Garbage instead of text usually means a baud mismatch, which "
                             "usually means a clock configuration problem",
                             "Silence usually means wrong pin, no power, or a reset loop",
                             "See .ai/skills/shared/serial-console-debug"]),
            args.json,
        )

    r.commit(state={"port": device, "baud": baud})
    summary = "matched {!r}".format(matched) if matched else "captured {} bytes".format(len(captured))
    return emit(
        ok(args.action, summary, details=details, parameter_context=r.parameter_context(),
           warnings=warnings, duration_ms=timer.ms, validated_on="hardware"),
        args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
