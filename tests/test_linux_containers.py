"""DEX-26: static Compose inspection (host) and runtime Docker report (fake executor).

Runtime outputs are representative samples of the explicit `--format` strings the
registry uses; they are not captures from a real target.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.linux_containers import container_report, inspect_compose
from antness.application.linux_diagnostics import (
    DIAGNOSTICS,
    LinuxDiagnosticsError,
    run_container_diagnostics,
    run_linux_diagnostics,
)
from tests.test_linux_diagnostics import FakeExecutor, _project

COMPOSE = """services:
  web:
    image: example/web:1.0
    environment:
      API_TOKEN: s3cr3t-value
      LOG_LEVEL: info
    devices:
      - /dev/video0:/dev/video0
    networks: [front]
    healthcheck:
      test: ["CMD", "true"]
networks:
  front:
    driver: bridge
"""
PS = ("web\texample/web:1.0\trunning\tUp 3 minutes (healthy)\tfront\tdata\t0.0.0.0:80->80/tcp\n"
      "worker\texample/worker:1.0\texited\tExited (1) 2 minutes ago\tbridge\t\t\n")
LOGS = "2026-12-11T10:00:00Z starting\n2026-12-11T10:00:01Z db_password=hunter2 connected\n"


def test_static_inspection_reports_names_never_values(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.yml").write_text(COMPOSE)

    result = inspect_compose(tmp_path)

    dumped = json.dumps(result)
    compose = result["compose"][0]
    service = compose["declarations"]["services"]["web"]
    assert service["environment_names"] == ["API_TOKEN", "LOG_LEVEL"]
    assert service["networks"] == ["front"]
    assert compose["declarations"]["networks"] == {"front": {"driver": "bridge", "external": False}}
    assert "s3cr3t-value" not in dumped
    assert compose["config_check"]["status"] in {"passed", "failed", "not_performed"}
    assert result["deployment_executed"] is False


def test_docker_diagnostics_declare_socket_privilege() -> None:
    for name in ("containers", "container_logs", "docker_version"):
        assert "root" in DIAGNOSTICS[name]["privileges"]
    assert "--format" in DIAGNOSTICS["containers"]["command"]
    commands = " ".join(spec["command"] for spec in DIAGNOSTICS.values())
    assert "docker inspect" not in commands and "container inspect" not in commands


def test_runtime_report_and_bounded_sanitized_logs(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor({
        "docker version --format '{{.Client.Version}}\t{{.Server.Version}}'": (0, "27.3.1\t27.3.1\n", ""),
        "docker compose version --short": (0, "2.29.7\n", ""),
        "docker ps --all --no-trunc --format '{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Status}}\t"
        "{{.Networks}}\t{{.Mounts}}\t{{.Ports}}'": (0, PS, ""),
        "docker logs --tail 200 --timestamps web": (0, LOGS, ""),
    })
    plan = run_container_diagnostics(root, "verdin-1", logs=["web"], executor=executor)

    report = run_container_diagnostics(root, "verdin-1", logs=["web"], confirm=plan["token"],
                                       executor=executor)

    containers = report["containers"]
    assert containers["engine"]["server"] == "27.3.1"
    assert containers["containers"][0]["health"] == "healthy"
    assert containers["unhealthy_or_stopped"] == ["worker"]
    assert "hunter2" not in json.dumps(report)
    assert containers["logs"]["web"]["total"] == 2
    assert executor.calls[-1][-1] == "docker logs --tail 200 --timestamps web"


def test_log_argument_is_validated_and_bound_to_the_token(tmp_path: Path) -> None:
    root = _project(tmp_path)
    with pytest.raises(LinuxDiagnosticsError, match="needs one argument"):
        run_container_diagnostics(root, "verdin-1", logs=["web; reboot"], dry_run=True)
    with pytest.raises(LinuxDiagnosticsError, match="takes no argument"):
        run_linux_diagnostics(root, "verdin-1", diagnostics=["kernel=x"], dry_run=True)

    token_web = run_container_diagnostics(root, "verdin-1", logs=["web"], dry_run=True)["token"]
    token_db = run_container_diagnostics(root, "verdin-1", logs=["db"], dry_run=True)["token"]
    executor = FakeExecutor()
    attempt = run_container_diagnostics(root, "verdin-1", logs=["db"], confirm=token_web,
                                        executor=executor)

    assert token_web != token_db
    assert attempt["status"] == "confirmation_required" and executor.calls == []


def test_report_lists_missing_evidence() -> None:
    report = container_report(
        [{"diagnostic": "containers", "argument": None, "status": "privilege_required"}], {})

    assert report["missing_evidence"] == ["containers: privilege_required"]
    assert "environment values" in report["not_inspected"]
