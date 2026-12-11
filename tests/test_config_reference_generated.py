"""DEX-45: generated configuration reference and schemas are current; examples validate."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("generate_config_reference",
                                                  ROOT / "scripts/generate_config_reference.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_reference_and_schemas_are_current() -> None:
    for path, content in _generator().render().items():
        assert path.read_text(encoding="utf-8") == content, f"stale {path}; run scripts/generate_config_reference.py"


def test_documented_examples_validate_and_local_secrets_stay_out_of_git() -> None:
    generator = _generator()
    generator._validated_examples()
    assert "identity_file" in json.dumps(generator.LOCAL_EXAMPLE)
    assert ".antness/local.json" in (ROOT / ".gitignore").read_text() or \
        "local.json" in (ROOT / ".gitignore").read_text()


def test_repository_example_projects_validate() -> None:
    from antness.config.models import ProjectConfiguration

    for path in ROOT.glob("examples/**/.antness/project.json"):
        ProjectConfiguration.model_validate(json.loads(path.read_text()))


def test_defaults_in_reference_match_models() -> None:
    from antness.config.models import BuildTestSettings, YoctoBuildSettings

    text = (ROOT / "docs/reference/CONFIGURATION_REFERENCE.md").read_text()
    assert f"| `timeout` | int |  | `{BuildTestSettings.model_fields['timeout'].default}` |" in text
    assert f"`{YoctoBuildSettings.model_fields['nice'].default}`" in text
