"""DEX-11: installation acceptance suite (wheel inspection; full run is opt-in)."""

from __future__ import annotations

import importlib.util
import json
import os
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "installation_acceptance.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("installation_acceptance", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wheel(tmp_path: Path, names: list[str]) -> Path:
    path = tmp_path / "antness_sdk-0.0.0-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "x")
    return path


def _complete(module: ModuleType) -> list[str]:
    names = [entry + ("x.json" if entry.endswith("/") else "") for group in
             module.REQUIRED_ENTRIES.values() for entry in group]
    names += [f"antness/skill_catalog/shared/s{i}/SKILL.md" for i in range(module.MIN_SKILLS)]
    return names


def test_complete_wheel_passes(tmp_path: Path) -> None:
    module = _load()

    report = module.inspect_wheel(_wheel(tmp_path, _complete(module)))

    assert report["passed"], report


def test_missing_resource_group_fails(tmp_path: Path) -> None:
    module = _load()
    names = [n for n in _complete(module) if "profile_catalog" not in n]

    report = module.inspect_wheel(_wheel(tmp_path, names))

    assert report["groups"]["profiles"] is False
    assert not report["passed"]


def test_bytecode_and_development_records_are_rejected(tmp_path: Path) -> None:
    module = _load()
    names = [*_complete(module), "antness/resources/x/__pycache__/a.cpython-312.pyc",
             "antness/.antness-development/tasks.json"]

    report = module.inspect_wheel(_wheel(tmp_path, names))

    assert len(report["forbidden"]) == 2
    assert not report["passed"]


@pytest.mark.skipif(
    os.environ.get("ANTNESS_INSTALL_ACCEPTANCE") != "1",
    reason="builds and installs wheels into fresh environments; set ANTNESS_INSTALL_ACCEPTANCE=1",
)
def test_full_installation_acceptance() -> None:
    module = _load()

    report = module.run(offline=os.environ.get("ANTNESS_INSTALL_OFFLINE") == "1", keep=False)

    assert report["passed"], json.dumps(report, indent=2)[-4000:]
