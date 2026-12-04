"""Host contract tests for evidence-based MCU build-system selection."""
from __future__ import annotations

from pathlib import Path

import pytest

from antness.platforms.mcu_build import (
    detect_mcu_build_systems,
    select_mcu_build_backend,
)


def test_detects_zephyr_from_build_declarations(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text(
        "find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})\n", encoding="utf-8"
    )
    (tmp_path / "prj.conf").write_text("CONFIG_MAIN_STACK_SIZE=2048\n", encoding="utf-8")

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("west",)
    assert result.selected_backend == "west"
    assert not result.ambiguous
    assert "CMakeLists.txt calls find_package(Zephyr)" in result.evidence


def test_detects_esp_idf_and_does_not_misclassify_its_cmake(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text(
        'include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(sample)\n',
        encoding="utf-8",
    )
    (tmp_path / "sdkconfig.defaults").write_text("CONFIG_IDF_TARGET=esp32s3\n", encoding="utf-8")

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("idf",)
    assert select_mcu_build_backend(result, "esp-idf") == "idf"
    assert "cmake" not in result.candidates


def test_mixed_zephyr_and_idf_workspace_requires_explicit_selection(tmp_path: Path) -> None:
    (tmp_path / "west.yml").write_text("manifest:\n", encoding="utf-8")
    (tmp_path / "sdkconfig").write_text("CONFIG_IDF_TARGET=esp32\n", encoding="utf-8")

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("idf", "west")
    assert result.selected_backend is None
    assert result.ambiguous
    with pytest.raises(ValueError, match="select one explicitly"):
        select_mcu_build_backend(result, None)
    assert select_mcu_build_backend(result, "zephyr") == "west"
    assert select_mcu_build_backend(result, "idf") == "idf"


def test_backend_selection_must_match_project_evidence(tmp_path: Path) -> None:
    (tmp_path / "west.yml").write_text("manifest:\n", encoding="utf-8")
    result = detect_mcu_build_systems(tmp_path)

    with pytest.raises(ValueError, match="no matching workspace evidence"):
        select_mcu_build_backend(result, "idf")


def test_generic_mixed_build_files_are_not_selected_by_marker_order(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(sample)\n", encoding="utf-8")
    (tmp_path / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("cmake", "make")
    assert result.ambiguous


def test_specific_framework_and_independent_make_entrypoint_remain_ambiguous(
    tmp_path: Path,
) -> None:
    (tmp_path / "sdkconfig").write_text("CONFIG_IDF_TARGET=esp32\n", encoding="utf-8")
    (tmp_path / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    (tmp_path / "CMakeLists.txt").write_text(
        "include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(sample)\n",
        encoding="utf-8",
    )

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("idf", "make")
    assert result.ambiguous


def test_commented_framework_declarations_do_not_select_a_framework(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text(
        "# find_package(Zephyr REQUIRED)\n"
        "# idf_component_register(SRCS fake.c)\n"
        'message("find_package(Zephyr REQUIRED)")\n'
        'message("$ENV{IDF_PATH}/tools/cmake/project.cmake")\n'
        "project(generic)\n",
        encoding="utf-8",
    )

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("cmake",)
    assert not result.ambiguous


@pytest.mark.parametrize("opening, closing", [("#[[", "]]"), ("#[=[", "]=]")])
def test_bracket_comments_do_not_select_a_framework(
    tmp_path: Path,
    opening: str,
    closing: str,
) -> None:
    (tmp_path / "CMakeLists.txt").write_text(
        f"{opening}\nfind_package(Zephyr REQUIRED)\nidf_component_register(SRCS fake.c)\n{closing}\n"
        "project(generic)\n",
        encoding="utf-8",
    )

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("cmake",)


def test_bracket_arguments_do_not_select_a_framework(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text(
        "message([[\nfind_package(Zephyr REQUIRED)\n]])\nproject(generic)\n",
        encoding="utf-8",
    )

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("cmake",)


def test_nested_west_manifest_does_not_override_root_cmake_project(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(root_cmake)\n", encoding="utf-8")
    nested_app = tmp_path / "app"
    nested_app.mkdir()
    (nested_app / "west.yml").write_text("manifest:\n", encoding="utf-8")

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ("cmake",)
    assert result.selected_backend == "cmake"


def test_directory_name_without_build_markers_is_not_evidence(tmp_path: Path) -> None:
    (tmp_path / "zephyr").mkdir()

    result = detect_mcu_build_systems(tmp_path)

    assert result.candidates == ()
    assert result.selected_backend is None


def test_external_symlinked_build_marker_is_ignored(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    external = tmp_path / "outside.yml"
    external.write_text("manifest:\n", encoding="utf-8")
    (workspace / "west.yml").symlink_to(external)

    result = detect_mcu_build_systems(workspace)

    assert result.candidates == ()
