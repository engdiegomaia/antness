"""Host-only serial CLI contracts; all port access is replaced with fakes."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _load_serial_cli() -> ModuleType:
    script = Path(__file__).resolve().parents[1] / "mcu/tools/serial/scripts/serial_cli.py"
    name = "antness_test_serial_cli"
    spec = importlib.util.spec_from_file_location(name, script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_safe_pattern_supports_console_literals_and_bounded_repeats() -> None:
    module = _load_serial_cli()

    assert module.compile_safe_pattern("^Booting.*", "pattern").search("Booting Zephyr")
    assert module.compile_safe_pattern("uart:.*$", "pattern").search("uart:123")
    assert module.compile_safe_pattern("foo$", "pattern").search("foo foo") == "foo"


@pytest.mark.parametrize(
    "pattern",
    ["(", "(a|aa)+$", r"(a)\1", "a{257}", "a" * 257, "a.*a.*b", "a.*a.*a.*a.*z"],
)
def test_safe_pattern_rejects_invalid_or_unbounded_features(pattern: str) -> None:
    module = _load_serial_cli()

    with pytest.raises(module.ConfigError):
        module.compile_safe_pattern(pattern, "pattern")


def test_payload_decoder_bounds_and_rejects_malformed_data() -> None:
    module = _load_serial_cli()

    assert module.unescape(r"status\r\n") == b"status\r\n"
    with pytest.raises(module.ConfigError):
        module.unescape(r"\xGG")
    with pytest.raises(module.ConfigError, match="exceeds 4096 bytes"):
        module.unescape("x" * 4097)


def test_invalid_wait_pattern_returns_structured_error_before_opening_port(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_serial_cli()

    class Resolver:
        operation_mode = "guarded"

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def resolve(self, key, cli, **kwargs):
            return cli if cli is not None else kwargs.get("default")

    opened: list[str] = []
    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(
        module,
        "resolve_serial_port",
        lambda _requested: {
            "resolved": "/dev/ttyUSB0",
            "port": {"stable_id": "/dev/serial/by-id/fixture"},
        },
    )
    monkeypatch.setattr(module, "open_port", lambda *_args, **_kwargs: opened.append("opened"))

    result = module.main(
        [
            "wait-for",
            "--port",
            "/dev/serial/by-id/fixture",
            "--pattern",
            "(",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["status"] == "error"
    assert opened == []


def test_unstable_or_partial_port_identity_is_rejected_before_opening(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_serial_cli()

    class Resolver:
        operation_mode = "guarded"

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def resolve(self, key, cli, **kwargs):
            return cli if cli is not None else kwargs.get("default")

    opened: list[str] = []
    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(
        module,
        "resolve_serial_port",
        lambda _requested: {
            "resolved": "/dev/ttyUSB0",
            "port": {"stable_id": ""},
        },
    )
    monkeypatch.setattr(module, "open_port", lambda *_args, **_kwargs: opened.append("opened"))

    result = module.main(["capture", "--port", "/dev/ttyUSB0"])

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["status"] == "error"
    assert "exact stable" in payload["summary"]
    assert opened == []


@pytest.mark.parametrize(
    "argv",
    [
        ["capture", "--port", "/dev/serial/by-id/fixture", "--pattern", "Booting"],
        ["send", "--port", "/dev/serial/by-id/fixture", "--data", "status", "--pattern", "OK"],
        ["wait-for", "--port", "/dev/serial/by-id/fixture", "--pattern", "Ready", "--duration", "2"],
    ],
)
def test_action_rejects_irrelevant_options_before_resolution(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> None:
    module = _load_serial_cli()
    monkeypatch.setattr(module, "Resolver", lambda *_args, **_kwargs: pytest.fail("resolver called"))

    result = module.main(argv)

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["status"] == "error"
    assert "options do not apply" in payload["summary"]


def test_capture_opens_the_exact_stable_identity_not_the_enumerated_node(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_serial_cli()
    stable_id = "/dev/serial/by-id/usb-fixture"
    opened: list[str] = []

    class Resolver:
        operation_mode = "guarded"

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def resolve(self, key, cli, **kwargs):
            return cli if cli is not None else kwargs.get("default")

        def parameter_context(self):
            return {}

        def commit(self, **_kwargs):
            pass

    class Port:
        in_waiting = 0

        def read(self, _size):
            return b""

        def close(self):
            pass

    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(
        module,
        "resolve_serial_port",
        lambda _requested: {
            "resolved": "/dev/ttyUSB8",
            "port": {"stable_id": stable_id},
        },
    )
    monkeypatch.setattr(module, "check_operation", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(module, "require_pyserial", lambda: object())

    def fake_open(_serial, device, _baud, timeout):
        assert timeout == 0.2
        opened.append(device)
        return Port()

    monkeypatch.setattr(module, "open_port", fake_open)
    result = module.main(
        ["capture", "--port", stable_id, "--duration", "0.001"]
    )

    payload = json.loads(capsys.readouterr().out)
    assert result == 0
    assert payload["status"] == "ok"
    assert opened == [stable_id]


def test_send_close_failure_reports_uncertain_side_effect(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_serial_cli()
    stable_id = "/dev/serial/by-id/usb-fixture"

    class Resolver:
        operation_mode = "guarded"

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def resolve(self, key, cli, **kwargs):
            return cli if cli is not None else kwargs.get("default")

        def commit(self, **_kwargs):
            pass

    class Port:
        in_waiting = 0

        def reset_input_buffer(self):
            pass

        def write(self, data):
            return len(data)

        def flush(self):
            pass

        def read(self, _size):
            return b""

        def close(self):
            raise OSError("fixture close failure")

    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(
        module,
        "resolve_serial_port",
        lambda _requested: {
            "resolved": "/dev/ttyUSB8",
            "port": {"stable_id": stable_id},
        },
    )
    monkeypatch.setattr(module, "check_operation", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(module, "require_pyserial", lambda: object())
    monkeypatch.setattr(module, "open_port", lambda *_args, **_kwargs: Port())

    result = module.main(
        ["send", "--port", stable_id, "--data", "status", "--timeout", "0.001"]
    )

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["status"] == "error"
    assert payload["details"]["side_effect_state"] == "uncertain"


def test_direct_send_requires_high_risk_confirmation_before_opening_port(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    module = _load_serial_cli()
    stable_id = "/dev/serial/by-id/usb-fixture"
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", str(tmp_path / "serial-approvals.sqlite3"))

    class Resolver:
        operation_mode = 2

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def resolve(self, key, cli, **kwargs):
            return cli if cli is not None else kwargs.get("default")

    opened: list[str] = []
    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(
        module,
        "resolve_serial_port",
        lambda _requested: {
            "resolved": "/dev/ttyUSB8",
            "port": {"stable_id": stable_id},
        },
    )
    monkeypatch.setattr(module, "open_port", lambda *_args, **_kwargs: opened.append("opened"))

    result = module.main(["send", "--port", stable_id, "--data", "status"])

    payload = json.loads(capsys.readouterr().out)
    assert result == 3
    assert payload["status"] == "confirmation_required"
    assert payload["risk"] == "high"
    assert opened == []


def test_direct_send_approval_binds_operation_and_cannot_be_replayed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    module = _load_serial_cli()
    stable_id = "/dev/serial/by-id/usb-fixture"
    relative_database = "serial-approval-relative-test.sqlite3"
    monkeypatch.setenv("ANTNESS_SERIAL_APPROVAL_DB", relative_database)

    class Resolver:
        operation_mode = 2

        def __init__(self, *_args, **_kwargs) -> None:
            self.workspace = tmp_path

        def resolve(self, key, cli, **kwargs):
            return cli if cli is not None else kwargs.get("default")

        def parameter_context(self):
            return {}

        def commit(self, **_kwargs):
            pass

    class Port:
        in_waiting = 0

        def reset_input_buffer(self):
            pass

        def write(self, data):
            assert data == b"status\r\n"
            return len(data)

        def flush(self):
            pass

        def read(self, _size):
            return b""

        def close(self):
            pass

    opened: list[str] = []
    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(
        module,
        "resolve_serial_port",
        lambda _requested: {
            "resolved": "/dev/ttyUSB8",
            "port": {"stable_id": stable_id},
        },
    )
    monkeypatch.setattr(module, "require_pyserial", lambda: object())

    def fake_open(_serial, device, _baud, timeout):
        assert timeout == 0.2
        opened.append(device)
        return Port()

    monkeypatch.setattr(module, "open_port", fake_open)
    base = ["send", "--port", stable_id, "--data", r"status\r\n", "--timeout", "0.001"]

    legacy_token = module.confirm_token("send", stable_id)
    assert module.main([*base, "--confirm", legacy_token]) == 1
    assert "different serial parameters" in json.loads(capsys.readouterr().out)["summary"]
    assert opened == []

    assert module.main(base) == 3
    initial = json.loads(capsys.readouterr().out)
    token = initial["details"]["confirm_token"]
    assert token
    assert initial["details"]["operation"]["baud"] == 115200
    assert initial["details"]["operation"]["payload_bytes"] == len(b"status\r\n")
    assert initial["details"]["operation"]["approval_single_use"] is True
    assert initial["details"]["operation"]["approval_ttl_seconds"] == 300
    assert opened == []

    altered = base.copy()
    altered[altered.index("status\\r\\n")] = "erase"
    altered.extend(["--confirm", token])
    assert module.main(altered) == 1
    mismatch = json.loads(capsys.readouterr().out)
    assert "different serial parameters" in mismatch["summary"]
    assert opened == []

    approved = [*base, "--confirm", token]
    assert module.main(approved) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert opened == [stable_id]
    assert (tmp_path / relative_database).is_file()
    assert not (Path.cwd() / relative_database).exists()

    assert module.main(approved) == 1
    replay = json.loads(capsys.readouterr().out)
    assert "already consumed" in replay["summary"]
    assert opened == [stable_id]


def test_fractional_configured_baud_is_rejected_before_resolution_or_opening(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_serial_cli()

    class Resolver:
        operation_mode = 2

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def resolve(self, key, cli, **kwargs):
            if key == "baud":
                return 115200.5
            return cli if cli is not None else kwargs.get("default")

    monkeypatch.setattr(module, "Resolver", Resolver)
    monkeypatch.setattr(module, "resolve_serial_port", lambda *_args: pytest.fail("port resolved"))
    monkeypatch.setattr(module, "open_port", lambda *_args, **_kwargs: pytest.fail("port opened"))

    result = module.main(["capture", "--port", "/dev/serial/by-id/fixture"])

    payload = json.loads(capsys.readouterr().out)
    assert result == 1
    assert payload["status"] == "error"
    assert payload["summary"] == "baud must be an integer"
