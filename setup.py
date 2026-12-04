"""Include the legacy embedded tools and canonical artwork in built distributions."""
from __future__ import annotations

from pathlib import Path
import shutil

from setuptools import setup
from setuptools.command.build_py import build_py


ROOT = Path(__file__).parent


class BuildPyWithAntnessResources(build_py):
    """Copy source-tree resources into the package build output."""

    def run(self) -> None:
        super().run()
        package_root = Path(self.build_lib) / "antness"
        for source, destination in (
            (ROOT / "assets" / "branding", package_root / "assets" / "branding"),
            (ROOT / "mcu" / "tools", package_root / "resources" / "mcu" / "tools"),
            (
                ROOT / "shared" / "runtime",
                package_root / "resources" / "shared" / "runtime",
            ),
        ):
            shutil.copytree(source, destination, dirs_exist_ok=True)


setup(cmdclass={"build_py": BuildPyWithAntnessResources})
