"""Host-only contract tests for Torizon Compose/tcbuild inspection."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest

from antness.core.models import OperationRequest, OperationStatus, ValidationEnvironment
from antness.platforms import (
    PlatformOperation,
    TorizonBackend,
    UnsupportedPlatformOperationError,
    dispatch_backend,
    require_supported_operation,
)

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def request(
    operation: PlatformOperation,
    *,
    parameters: dict[str, object] | None = None,
) -> OperationRequest:
    return OperationRequest(
        operation_id="op-torizon-fixture",
        operation=operation.value,
        parameters=parameters or {},
        backend="linux.torizon",
        requesting_principal="test:torizon",
        correlation_id="corr-torizon-fixture",
        created_at=NOW,
    )


def make_compose(project: Path, filename: str = "docker-compose.yml") -> Path:
    project.mkdir(parents=True, exist_ok=True)
    compose = project / filename
    compose.write_text(
        """services:
  app:
    image: registry.example/app@sha256:abc
    restart: unless-stopped
    mem_limit: 256m
    privileged: true
    deploy:
      resources:
        limits:
          memory: 384M
          cpus: "1.5"
    devices:
      - /dev/i2c-1:/dev/i2c-1
    volumes:
      - app-data:/var/lib/app
    build:
      context: ./app
volumes:
  app-data: {}
""",
        encoding="utf-8",
    )
    (project / "app").mkdir(exist_ok=True)
    return compose


def make_tcbuild(project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    overlays = project / "device-trees" / "overlays"
    overlays.mkdir(parents=True)
    overlay = overlays / "fixture-overlay.dts"
    overlay.write_text("/dts-v1/;\n/plugin/;\n", encoding="utf-8")
    tcbuild = project / "tcbuild.yaml"
    tcbuild.write_text(
        """input:
  easy-installer:
    toradex-feed:
      version: "7.0.0"
      machine: fixture-imx8
      distro: torizon
    local: images/base-image.tar
customization:
  device-tree:
    custom: device-trees/fixture.dts
    include-dirs:
      - device-trees/include
    overlays:
      add:
        - device-trees/overlays/fixture-overlay.dts
output:
  easy-installer:
    local: output/custom-image
    bundle:
      compose-file: docker-compose.yml
      password: fixture-secret
""",
        encoding="utf-8",
    )
    (project / "images").mkdir()
    (project / "images" / "base-image.tar").write_bytes(b"fixture image")
    (project / "device-trees" / "fixture.dts").write_text("/dts-v1/;\n", encoding="utf-8")
    (project / "device-trees" / "include").mkdir()
    return tcbuild


def test_detection_uses_compose_and_tcbuild_markers_not_directory_names(tmp_path: Path) -> None:
    (tmp_path / "torizon-project-name").mkdir()
    compose = make_compose(tmp_path / "product")
    backend = TorizonBackend(tmp_path)

    result = dispatch_backend(backend, request(PlatformOperation.DETECT))

    assert result.status is OperationStatus.SUCCESS
    assert result.details["project_directories"] == (str(compose.parent),)
    assert result.details["compose_files"] == (str(compose),)


def test_compose_inspection_extracts_bounded_service_context(tmp_path: Path) -> None:
    compose = make_compose(tmp_path / "product")
    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    assert result.status is OperationStatus.SUCCESS
    assert result.validated_on is ValidationEnvironment.HOST
    service = result.details["compose"][0]["services"][0]
    assert service["name"] == "app"
    assert service["image"] == "registry.example/app@sha256:abc"
    assert service["privileged"] is True
    assert service["resource_limits"]["memory"] == "384M"
    assert service["devices"] == ("/dev/i2c-1:/dev/i2c-1",)
    assert service["volumes"] == ("app-data:/var/lib/app",)
    assert service["build_context_status"] == "in_workspace"
    assert result.details["compose"][0]["path"] == str(compose.relative_to(tmp_path))
    assert result.details["deployment_executed"] is False


def test_validate_rejects_missing_or_escaping_build_context(tmp_path: Path) -> None:
    compose = make_compose(tmp_path / "product")
    compose.write_text(
        "services:\n  app:\n    build:\n      context: ../../outside\n",
        encoding="utf-8",
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.VALIDATE))

    assert result.status is OperationStatus.FAILED
    assert result.details["compose"][0]["services"][0]["build_context_status"] == (
        "outside_workspace_or_symlink"
    )
    assert "escapes the workspace" in result.errors[0].message


def test_tcbuild_paths_are_confined_and_credentials_are_not_returned(tmp_path: Path) -> None:
    tcbuild = make_tcbuild(tmp_path / "product")
    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    assert result.status is OperationStatus.SUCCESS
    config = result.details["torizoncore_builder"][0]
    assert config["machine_hint"] == "fixture-imx8"
    assert config["version_hint"] == "7.0.0"
    assert config["custom_device_tree"]["status"] == "in_workspace"
    assert config["overlay_declarations"][0]["status"] == "in_workspace"
    assert config["output_declarations"]["bundle_compose"]["exists"] is False
    assert config["bundle_credentials_declared"] is True
    assert result.details["secret_audit_performed"] is False
    assert result.details["validation_complete"] is False
    assert "fixture-secret" not in result.model_dump_json()
    assert config["path"] == str(tcbuild.relative_to(tmp_path))


def test_multiple_project_directories_require_explicit_selection(tmp_path: Path) -> None:
    make_compose(tmp_path / "one")
    make_compose(tmp_path / "two")
    ambiguous = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    selected = dispatch_backend(
        TorizonBackend(tmp_path, project_directory="two"),
        request(PlatformOperation.INSPECT),
    )

    assert ambiguous.status is OperationStatus.DENIED
    assert len(ambiguous.details["project_directory_candidates"]) == 2
    assert selected.status is OperationStatus.SUCCESS
    assert selected.details["project_directory"] == str(tmp_path / "two")


def test_dynamic_fields_remain_unexpanded_and_duplicate_yaml_keys_fail_closed(
    tmp_path: Path,
) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "compose.yaml").write_text(
        'services:\n  app:\n    image: "$IMAGE_REF"\n'
        "include:\n  - path: fragments/app.yaml\n    password: fixture-secret\n",
        encoding="utf-8",
    )
    dynamic = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))
    assert dynamic.details["compose"][0]["services"][0]["image"]["resolved"] is None
    assert dynamic.details["compose"][0]["external_references"] == ("include",)
    assert "fixture-secret" not in dynamic.model_dump_json()

    (project / "compose.yaml").write_text(
        "services:\n  app:\n    image: first\n    image: second\n", encoding="utf-8"
    )
    invalid = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))
    assert invalid.status is OperationStatus.FAILED
    assert "YAML" in invalid.errors[0].message


def test_symlinked_configuration_and_declared_paths_are_rejected(tmp_path: Path) -> None:
    project = tmp_path / "product"
    compose = make_compose(project)
    outside = tmp_path.parent / "outside-compose.yaml"
    outside.write_text("services: {}\n", encoding="utf-8")
    link = project / "compose.yaml"
    try:
        link.symlink_to(outside)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    (project / "tcbuild.yaml").write_text(
        "output:\n  easy-installer:\n    local: ../outside-image\n", encoding="utf-8"
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))
    assert result.status is OperationStatus.FAILED
    assert "symlink" in result.errors[0].message.lower()
    assert compose.exists()


def test_yaml_aliases_are_rejected_to_bound_expansion(tmp_path: Path) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "compose.yml").write_text(
        "defaults: &defaults\n  image: fixture\nservices:\n  app: *defaults\n",
        encoding="utf-8",
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    assert result.status is OperationStatus.FAILED
    assert "alias" in result.errors[0].message.lower()


def test_yaml_alias_count_depth_and_syntax_bounds_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "product"
    project.mkdir()
    compose = project / "compose.yaml"
    compose.write_text("services:\n  app:\n    image: fixture\n", encoding="utf-8")
    monkeypatch.setattr("antness.platforms.torizon._MAX_YAML_DEPTH", 1)
    too_deep = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))
    assert too_deep.status is OperationStatus.FAILED
    assert "nesting depth" in too_deep.errors[0].message

    compose.write_text(
        "defaults: &defaults\n  image: fixture\nservices:\n  app: *defaults\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("antness.platforms.torizon._MAX_YAML_DEPTH", 80)
    monkeypatch.setattr("antness.platforms.torizon._MAX_YAML_ALIASES", 0)
    too_many_aliases = dispatch_backend(
        TorizonBackend(tmp_path), request(PlatformOperation.INSPECT)
    )
    assert too_many_aliases.status is OperationStatus.FAILED
    assert "alias count" in too_many_aliases.errors[0].message

    compose.write_text("services: [unterminated", encoding="utf-8")
    invalid = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))
    assert invalid.status is OperationStatus.FAILED
    assert "YAML" in invalid.errors[0].message


def test_yaml_file_size_limit_and_tcbuild_path_escape_are_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "tcbuild.yaml").write_text(
        "input:\n  easy-installer:\n    local: ../../outside-image.tar\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("antness.platforms.torizon._MAX_CONFIG_BYTES", 64)
    path_escape = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.VALIDATE))
    assert path_escape.status is OperationStatus.FAILED
    assert path_escape.details["torizoncore_builder"][0]["input"]["local_image"]["status"] == (
        "outside_workspace_or_symlink"
    )

    (project / "compose.yml").write_text(
        "services:\n  app:\n    image: " + "x" * 100, encoding="utf-8"
    )
    oversized = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))
    assert oversized.status is OperationStatus.FAILED
    assert "size" in oversized.errors[0].message


@pytest.mark.parametrize(
    "section",
    ["input: invalid", "customization: invalid", "output: invalid"],
)
def test_validate_rejects_malformed_tcbuild_sections(tmp_path: Path, section: str) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "tcbuild.yaml").write_text(f"{section}\n", encoding="utf-8")

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.VALIDATE))

    assert result.status is OperationStatus.FAILED
    assert result.details["validation_complete"] is False
    assert result.details["validation_errors"]


def test_uri_path_credentials_and_query_values_are_redacted(tmp_path: Path) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "tcbuild.yaml").write_text(
        "input:\n  easy-installer:\n    local: https://alice:secret@registry.invalid/image?token=query-secret\n",
        encoding="utf-8",
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.VALIDATE))

    serialized = result.model_dump_json()
    assert result.status is OperationStatus.FAILED
    assert "remote_uri_redacted" in serialized
    assert "alice" not in serialized
    assert "alice:secret@" not in serialized
    assert "query-secret" not in serialized


def test_compose_secret_variants_and_uri_query_credentials_are_redacted(tmp_path: Path) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "compose.yaml").write_text(
        "services:\n  app:\n    image:\n      access_token: nested-secret\n"
        "    container_name: 'https://registry.invalid/app?api_key=query-secret&X-Amz-Signature=aws-signature&sig=short-signature'\n",
        encoding="utf-8",
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    serialized = result.model_dump_json()
    assert "nested-secret" not in serialized
    assert "query-secret" not in serialized
    assert "aws-signature" not in serialized
    assert "short-signature" not in serialized
    assert "[redacted]" in serialized


def test_compose_broad_mount_warnings_do_not_match_ordinary_absolute_paths(
    tmp_path: Path,
) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "compose.yaml").write_text(
        "services:\n"
        "  ordinary:\n    volumes:\n      - /var/lib/myapp/data:/data\n"
        "  broad:\n    devices:\n      - /dev/:/dev\n"
        "    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock\n",
        encoding="utf-8",
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    services = {item["name"]: item for item in result.details["compose"][0]["services"]}
    assert "warnings" not in services["ordinary"]
    assert "broad host device access is declared" in services["broad"]["warnings"]
    assert "broad host filesystem access may be declared" in services["broad"]["warnings"]


def test_long_form_device_access_is_checked_or_reported_unassessed(tmp_path: Path) -> None:
    project = tmp_path / "product"
    project.mkdir()
    (project / "compose.yaml").write_text(
        "services:\n  app:\n    devices:\n"
        "      - path_on_host: /dev/\n        path_in_container: /dev\n        cgroup_permissions: rwm\n",
        encoding="utf-8",
    )

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    warnings = result.details["compose"][0]["services"][0]["warnings"]
    assert "broad host device access is declared" in warnings
    assert "long-form device access is not assessed for breadth" not in warnings


def test_cancel_during_directory_discovery_returns_cancelled(tmp_path: Path) -> None:
    make_compose(tmp_path / "product")

    class CancelAfterFirstCheck(Event):
        checks = 0

        def is_set(self) -> bool:
            self.checks += 1
            return self.checks > 1

    result = TorizonBackend(tmp_path).execute_with_context(
        request(PlatformOperation.DETECT), cancellation=CancelAfterFirstCheck()
    )

    assert result.status is OperationStatus.CANCELLED


def test_missing_yaml_extra_is_structured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_compose(tmp_path / "product")
    monkeypatch.setattr("antness.platforms.torizon._yaml_module", lambda: None)

    result = dispatch_backend(TorizonBackend(tmp_path), request(PlatformOperation.INSPECT))

    assert result.status is OperationStatus.UNAVAILABLE
    assert result.errors[0].code is not None
    assert result.details["required_extra"] == "torizon"


def test_diagnostics_only_locate_tools_and_deployment_is_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = {"docker": "/usr/bin/docker", "docker-compose": None, "torizoncore-builder": None}
    monkeypatch.setattr("antness.platforms.torizon.shutil.which", lambda name: paths[name])
    backend = TorizonBackend(tmp_path)

    diagnostics = dispatch_backend(backend, request(PlatformOperation.DIAGNOSTICS))
    deploy_request = request(PlatformOperation.DEPLOY)
    unavailable = backend.execute(deploy_request)

    assert diagnostics.details["docker"] == "/usr/bin/docker"
    assert diagnostics.details["commands_executed"] == ()
    assert unavailable.status is OperationStatus.UNAVAILABLE
    with pytest.raises(UnsupportedPlatformOperationError):
        require_supported_operation(backend, PlatformOperation.DEPLOY)


def test_pre_cancelled_and_wrong_backend_requests_fail_before_inspection(tmp_path: Path) -> None:
    make_compose(tmp_path / "product")
    backend = TorizonBackend(tmp_path)
    cancellation = Event()
    cancellation.set()
    cancelled = backend.execute_with_context(
        request(PlatformOperation.INSPECT), cancellation=cancellation
    )
    wrong_backend_request = request(PlatformOperation.DETECT).model_copy(
        update={"backend": "mcu.tools"}
    )
    wrong_backend = backend.execute(wrong_backend_request)

    assert cancelled.status is OperationStatus.CANCELLED
    assert wrong_backend.status is OperationStatus.DENIED


def test_explicit_artifact_listing_is_bounded_and_unhashed(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "bundle.tar").write_bytes(b"bundle")

    result = dispatch_backend(
        TorizonBackend(tmp_path),
        request(PlatformOperation.ARTIFACTS, parameters={"artifact_directory": "artifacts"}),
    )
    escaped = dispatch_backend(
        TorizonBackend(tmp_path),
        request(
            PlatformOperation.ARTIFACTS,
            parameters={"artifact_directory": str(tmp_path.parent)},
        ),
    )

    assert result.status is OperationStatus.SUCCESS
    assert result.details["files"][0]["name"] == "bundle.tar"
    assert result.details["hashes_computed"] is False
    assert escaped.status is OperationStatus.DENIED

    invalid_value = dispatch_backend(
        TorizonBackend(tmp_path),
        request(PlatformOperation.ARTIFACTS, parameters={"artifact_directory": ""}),
    )
    missing_directory = dispatch_backend(
        TorizonBackend(tmp_path),
        request(PlatformOperation.ARTIFACTS, parameters={"artifact_directory": "missing"}),
    )
    assert invalid_value.status is OperationStatus.DENIED
    assert missing_directory.status is OperationStatus.UNAVAILABLE
