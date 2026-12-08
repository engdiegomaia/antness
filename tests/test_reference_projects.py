"""Host contract checks for the EMB-13 reference project fixtures."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def test_reference_project_matrix_has_build_contracts_and_pins() -> None:
    expected = {
        "mcu/zephyr-native-sim": ("AGENTS.md", "app/CMakeLists.txt", "app/src/main.c"),
        "linux/host-app": ("AGENTS.md", "pyproject.toml", "tests/test_app.py"),
        "linux/yocto": ("AGENTS.md", "kas.yml", "meta-antness/conf/layer.conf"),
        "linux/torizon-compose": ("AGENTS.md", "docker-compose.yml", ".antness/project.json"),
    }
    for project, files in expected.items():
        for relative_path in files:
            assert (EXAMPLES / project / relative_path).is_file()

    assert "v4.5.0" in (EXAMPLES / "mcu/zephyr-native-sim/README.md").read_text()
    assert "yocto-6.0.4" in (EXAMPLES / "linux/yocto/kas.yml").read_text()
    compose = (EXAMPLES / "linux/torizon-compose/docker-compose.yml").read_text()
    assert "@sha256:" in compose
    assert "privileged:" not in compose
    assert "devices:" not in compose
