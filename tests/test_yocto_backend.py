"""Host-only contract tests for bounded, read-only Yocto inspection."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from antness.core.models import OperationRequest, OperationStatus, ValidationEnvironment
from antness.platforms import (
    PlatformOperation,
    UnsupportedPlatformOperationError,
    YoctoBackend,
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
        operation_id="op-yocto-fixture",
        operation=operation.value,
        parameters=parameters or {},
        backend="linux.yocto",
        requesting_principal="test:yocto",
        correlation_id="corr-yocto-fixture",
        created_at=NOW,
    )


def make_build(root: Path, name: str = "build") -> Path:
    build = root / name
    conf = build / "conf"
    conf.mkdir(parents=True)
    (conf / "local.conf").write_text(
        'MACHINE = "fixture-board"\nDISTRO ?= "fixture-distro"\n', encoding="utf-8"
    )
    (conf / "bblayers.conf").write_text(
        f'BBLAYERS = "{root / "meta-fixture"}"\n', encoding="utf-8"
    )
    layer_conf = root / "meta-fixture" / "conf"
    layer_conf.mkdir(parents=True, exist_ok=True)
    (layer_conf / "layer.conf").write_text(
        'BBFILE_PRIORITY_fixture = "7"\n', encoding="utf-8"
    )
    recipes = root / "meta-fixture" / "recipes-example" / "demo"
    recipes.mkdir(parents=True, exist_ok=True)
    (recipes / "demo_1.0.bb").write_text("do_compile() { :; }\n", encoding="utf-8")
    (recipes / "demo_%.bbappend").write_text("# append fixture\n", encoding="utf-8")
    machine = root / "meta-fixture" / "conf" / "machine"
    machine.mkdir(exist_ok=True)
    (machine / "fixture-board.conf").write_text("# fixture\n", encoding="utf-8")
    return build


def test_detect_requires_real_markers_and_lists_kas_without_execution(tmp_path: Path) -> None:
    (tmp_path / "kas-product.yml").write_text("header:\n", encoding="utf-8")
    (tmp_path / "build-name-only").mkdir()
    backend = YoctoBackend(tmp_path)

    result = dispatch_backend(backend, request(PlatformOperation.DETECT))

    assert result.status is OperationStatus.SUCCESS
    assert result.details["build_directories"] == ()
    assert result.details["kas_descriptors"] == (str(tmp_path / "kas-product.yml"),)


def test_inspect_reports_static_hints_and_bounded_layer_metadata(tmp_path: Path) -> None:
    make_build(tmp_path)
    backend = YoctoBackend(tmp_path)

    result = dispatch_backend(backend, request(PlatformOperation.INSPECT))

    assert result.status is OperationStatus.SUCCESS
    assert result.validated_on is ValidationEnvironment.HOST
    assert result.details["configuration"]["MACHINE"]["literal_candidates"] == (
        "fixture-board",
    )
    assert result.details["configuration"]["MACHINE"]["effective_value"] is None
    assert result.details["configuration"]["BBLAYERS"]["literal_candidates"] == (
        str(tmp_path / "meta-fixture"),
    )
    layer = result.details["layers"][0]
    assert layer["status"] == "ok"
    assert layer["recipe_count_bounded"] == 1
    assert layer["bbappend_count_bounded"] == 1
    assert layer["machine_metadata"] == ("fixture-board",)
    assert result.details["bitbake_executed"] is False
    assert result.details["environment_script_sourced"] is False


def test_dynamic_values_are_not_reported_as_effective(tmp_path: Path) -> None:
    build = make_build(tmp_path)
    local = build / "conf" / "local.conf"
    local.write_text('MACHINE = "${MACHINEOVERRIDES}"\n', encoding="utf-8")
    backend = YoctoBackend(tmp_path)

    result = dispatch_backend(backend, request(PlatformOperation.INSPECT))

    assert result.details["configuration"]["MACHINE"]["literal_candidates"] == ()
    assert result.details["configuration"]["MACHINE"]["unresolved_candidates"] == (
        "${MACHINEOVERRIDES}",
    )
    assert result.details["configuration"]["MACHINE"]["effective_value"] is None


def test_multiple_build_directories_require_explicit_selection(tmp_path: Path) -> None:
    make_build(tmp_path, "one")
    make_build(tmp_path, "two")

    result = dispatch_backend(YoctoBackend(tmp_path), request(PlatformOperation.INSPECT))

    assert result.status is OperationStatus.DENIED
    assert "multiple" in result.errors[0].message
    assert len(result.details["build_directory_candidates"]) == 2

    selected = dispatch_backend(
        YoctoBackend(tmp_path, build_directory="two"), request(PlatformOperation.INSPECT)
    )
    assert selected.status is OperationStatus.SUCCESS
    assert selected.details["build_directory"] == str(tmp_path / "two")


def test_explicit_selection_must_be_marker_valid_and_inside_workspace(tmp_path: Path) -> None:
    make_build(tmp_path, "valid")
    (tmp_path / "ordinary").mkdir()
    outside = tmp_path.parent / "outside-build"
    outside.mkdir()
    with pytest.raises(ValueError, match="inside the workspace"):
        YoctoBackend(tmp_path, build_directory=outside)

    result = dispatch_backend(
        YoctoBackend(tmp_path, build_directory="ordinary"),
        request(PlatformOperation.INSPECT),
    )
    assert result.status is OperationStatus.DENIED
    assert "lacks the required" in result.errors[0].message


def test_symlinked_configured_layer_is_rejected(tmp_path: Path) -> None:
    build = make_build(tmp_path)
    outside = tmp_path.parent / "external-layer"
    (outside / "conf").mkdir(parents=True)
    (outside / "conf" / "layer.conf").write_text("# external\n", encoding="utf-8")
    link = tmp_path / "linked-layer"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    (build / "conf" / "bblayers.conf").write_text(
        f'BBLAYERS = "{link}"\n', encoding="utf-8"
    )

    result = dispatch_backend(YoctoBackend(tmp_path), request(PlatformOperation.VALIDATE))

    assert result.status is OperationStatus.FAILED
    assert result.details["layers"][0]["status"] == "outside_workspace_or_symlink"


def test_artifacts_require_explicit_bounded_in_workspace_directory(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "image.wic").write_bytes(b"fixture-image")
    (artifacts / "nested").mkdir()
    backend = YoctoBackend(tmp_path)

    missing = dispatch_backend(backend, request(PlatformOperation.ARTIFACTS))
    result = dispatch_backend(
        backend,
        request(PlatformOperation.ARTIFACTS, parameters={"artifact_directory": "artifacts"}),
    )
    escape = dispatch_backend(
        backend,
        request(
            PlatformOperation.ARTIFACTS,
            parameters={"artifact_directory": str(tmp_path.parent)},
        ),
    )

    assert missing.status is OperationStatus.DENIED
    assert result.status is OperationStatus.SUCCESS
    assert result.details["files"][0]["name"] == "image.wic"
    assert result.details["files"][0]["size_bytes"] == len(b"fixture-image")
    assert result.details["hashes_computed"] is False
    assert escape.status is OperationStatus.DENIED


def test_artifact_results_are_sorted_and_truncation_is_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts = tmp_path / "images"
    artifacts.mkdir()
    for name in ("z.wic", "a.wic", "m.wic"):
        (artifacts / name).write_bytes(name.encode())
    monkeypatch.setattr("antness.platforms.yocto._MAX_ARTIFACT_FILES", 2)

    result = dispatch_backend(
        YoctoBackend(tmp_path),
        request(PlatformOperation.ARTIFACTS, parameters={"artifact_directory": "images"}),
    )

    assert [item["name"] for item in result.details["files"]] == ["a.wic", "m.wic"]
    assert result.details["scan_truncated"] is True


def test_diagnostics_only_checks_path_and_build_operations_are_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = {"bitbake": "/opt/yocto/bin/bitbake", "bitbake-layers": None}
    monkeypatch.setattr("antness.platforms.yocto.shutil.which", lambda name: paths[name])
    backend = YoctoBackend(tmp_path)

    result = dispatch_backend(backend, request(PlatformOperation.DIAGNOSTICS))
    unsupported = backend.execute(request(PlatformOperation.BUILD))

    assert result.details["bitbake"] == paths["bitbake"]
    assert result.details["execution"] == "not_run"
    assert result.details["environment_script"] == "not_sourced"
    assert unsupported.status is OperationStatus.UNAVAILABLE
    with pytest.raises(UnsupportedPlatformOperationError):
        require_supported_operation(backend, PlatformOperation.BUILD)


def test_dispatch_rejects_another_backend(tmp_path: Path) -> None:
    backend = YoctoBackend(tmp_path)
    wrong = request(PlatformOperation.DETECT).model_copy(update={"backend": "mcu.tools"})

    result = backend.execute(wrong)

    assert result.status is OperationStatus.DENIED
