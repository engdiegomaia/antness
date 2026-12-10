"""Host-side contracts for the reproducible embedded reference projects."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "examples" / "embedded-linux" / "app" / "antness-reference.sh"


def test_shared_linux_application_runs_and_rejects_unknown_arguments() -> None:
    result = subprocess.run(
        ["sh", str(APP)], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0
    assert result.stdout == "antness-reference: ready\n"

    check = subprocess.run(
        ["sh", str(APP), "--check"], check=False, capture_output=True, text=True
    )
    assert check.returncode == 0
    assert check.stdout == "antness-reference: ready\n"

    invalid = subprocess.run(
        ["sh", str(APP), "--unsafe"], check=False, capture_output=True, text=True
    )
    assert invalid.returncode == 64
    assert invalid.stdout == ""

    extra = subprocess.run(
        ["sh", str(APP), "--check", "ignored"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert extra.returncode == 64

    source = APP.read_bytes()
    assert (
        ROOT
        / "examples"
        / "yocto"
        / "meta-antness"
        / "recipes-apps"
        / "antness-reference"
        / "files"
        / "antness-reference.sh"
    ).read_bytes() == source
    assert (ROOT / "examples" / "torizon" / "app" / "antness-reference.sh").read_bytes() == source


def test_zephyr_reference_is_pinned_and_uses_virtual_mcu() -> None:
    project = ROOT / "examples" / "mcu-zephyr"
    manifest = (project / "manifest" / "west.yml").read_text()
    app_config = (project / "app" / "prj.conf").read_text()
    source = (project / "app" / "src" / "main.c").read_text()
    guide = (project / "AGENTS.md").read_text()

    assert "revision: bbbf8b30094dacd0d6830946ba206bcec8af6b0c" in manifest
    assert "import:" not in manifest
    assert "qemu_cortex_m3" in guide
    assert "CONFIG_PRINTK=y" in app_config
    assert "printk(\"antness-reference: ready\\n\")" in source
    assert "west init -l manifest" in guide
    assert "west build -p always -b qemu_cortex_m3 app" in guide
    assert "manifest was validated on the host with temporary west 1.2.0" in " ".join(guide.lower().split())
    assert "not validated on physical hardware" in " ".join(guide.lower().split())


def test_linux_reference_has_a_clean_host_build_and_run_command() -> None:
    project = ROOT / "examples" / "embedded-linux"
    guide = (project / "AGENTS.md").read_text()
    assert "sh app/antness-reference.sh --check" in guide
    assert "host Linux" in guide
    assert "not run on a target, simulator, or hardware" in " ".join(guide.lower().split())


def test_yocto_recipe_packages_the_shared_application_from_a_pinned_layer() -> None:
    project = ROOT / "examples" / "yocto"
    kas = (project / "kas.yml").read_text()
    recipe = (project / "meta-antness" / "recipes-apps" / "antness-reference" / "antness-reference.bb").read_text()
    license_text = (project / "meta-antness" / "recipes-apps" / "antness-reference" / "files" / "LICENSE").read_bytes()
    guide = (project / "AGENTS.md").read_text()

    assert "commit: 51fd94a67fa17650a9ff623492005972bbc7d26f" in kas
    assert "commit: 0f03c732a0a2d0506b41b1abe60b3f368b2300dc" in kas
    assert "commit: 7c25b11156553145fa6b241a2d4f65d94438f804" in kas
    assert 'IMAGE_INSTALL:append = " antness-reference"' in kas
    assert "SRC_URI" in recipe and "antness-reference.sh" in recipe
    assert hashlib.md5(license_text).hexdigest() in recipe
    assert 'KAS_WORK_DIR="$PWD/build/yocto" kas build examples/yocto/kas.yml' in guide
    assert "qemux86-64" in guide
    assert "manifest parsed with temporary kas 5.2" in " ".join(guide.lower().split())
    assert "bitbake was not available" in " ".join(guide.lower().split())


def test_torizon_reference_is_arm64_pinned_and_does_not_request_hardware_access() -> None:
    project = ROOT / "examples" / "torizon"
    compose = (project / "docker-compose.yml").read_text()
    dockerfile = (project / "Dockerfile").read_text()
    guide = (project / "AGENTS.md").read_text()

    assert "platform: linux/arm64" in compose
    assert "devices:" not in compose
    assert "privileged:" not in compose
    assert "torizon/debian:4.20.0@sha256:b7b000069ace34044ff48a21d00280c8bbab7865643bda7dc6f4c233eedbb27c" in dockerfile
    assert "docker compose build" in guide
    assert "compose syntax was validated on the host" in " ".join(guide.lower().split())
    assert "not deployed to a toradex device" in " ".join(guide.lower().split())
