#!/usr/bin/env python3
"""Generate docs/reference/CONFIGURATION_REFERENCE.md and schemas/config/*.schema.json.

The field tables and JSON Schemas come from the Pydantic models in
``antness.config.models`` and ``antness.workflows.contracts``. Every example on the page is
validated against the models during generation, and generation fails if one does not
validate. ``--check`` exits 1 when any output is stale.

    python3 scripts/generate_config_reference.py [--check]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import types
import typing
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from antness.config import models as m
from antness.core.models import TargetIdentity
from antness.workflows.contracts import WorkflowDefinition

DOC = ROOT / "docs/reference/CONFIGURATION_REFERENCE.md"
SCHEMAS = {
    "project": (m.ProjectConfiguration, ROOT / "schemas/config/project.schema.json"),
    "local": (m.LocalConfiguration, ROOT / "schemas/config/local.schema.json"),
    "state": (m.StateConfiguration, ROOT / "schemas/config/state.schema.json"),
    "workflow-definition": (WorkflowDefinition, ROOT / "schemas/config/workflow-definition.schema.json"),
}

PROJECT_EXAMPLE = {
    "schema_version": 1,
    "project": {"name": "sensor-gateway"},
    "tracks": {
        "mcu": {"build": {"command": "west build -b nrf52840dk/nrf52840 app", "timeout": 1800},
                "test": {"command": "west twister -T tests -p native_sim", "validated_on": "simulator"}},
        "linux": {"build": {"command": "make -C linux-app", "timeout": 600},
                  "yocto": {"kas_file": "kas/gateway.yml", "target": "core-image-minimal"}},
    },
    "targets": [{"target_id": "nrf-1", "kind": "board", "vendor": "Nordic", "model": "nRF52840_xxAA"},
                {"target_id": "verdin-1", "kind": "board", "vendor": "Toradex", "model": "Verdin iMX8M Plus"}],
    "target_facts": {"verdin-1": {"source": "user-declared", "profiles": ["verdin"], "architecture": "aarch64",
                                  "recovery_procedure": "USB recovery mode via the carrier's recovery button"}},
    "workflows": {"ci": [{"track": "mcu", "operation": "build"}, {"track": "mcu", "operation": "test"}]},
    "evidence": {"directory": ".antness/results"},
}
LOCAL_EXAMPLE = {
    "schema_version": 1,
    "device_mappings": {"nrf-1": {"port": "/dev/serial/by-id/usb-SEGGER_J-Link_000683000000-if00"}},
    "ssh_targets": {"verdin-1": {"hostname": "192.0.2.10", "username": "torizon",
                                 "known_hosts": "~/.antness/known_hosts", "identity_file": "~/.ssh/id_ed25519"}},
    "yocto_build_trusted": False,
}
STATE_EXAMPLE = {"schema_version": 1}

OWNERSHIP = [
    ("`.antness/project.json`", "versioned", ("Project facts shared by the team: tracks, commands, targets, "
     "declared target facts, workflows, evidence directory."), "yes"),
    ("`.antness/local.json`", "local machine", ("Tool paths, serial ports, probe serials, SSH reachability, "
     "trust decisions such as `yocto_build_trusted`."), "**no** (gitignored)"),
    ("`.antness/state.json`", "runtime-generated", "Last observed values. A fallback, never the source of truth.",
     "no"),
    ("`.antness/state/`", "runtime-generated", "Evidence database, context index, approvals, artifact digests.",
     "no"),
    ("`.antness/results/`", "runtime-generated", "Operation results, logs, reports and exports.", "no"),
    ("Managed harness files", "managed installation metadata", ("Files written by `antness harness install`, "
     "tracked in a manifest with digests."), "per project policy"),
    ("Credentials", "secret references only", ("Antness stores paths to keys (`identity_file`) and never key "
     "material, tokens or passwords."), "**never**"),
]


def _type_name(annotation: Any) -> str:
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        return " \\| ".join(_type_name(a) for a in typing.get_args(annotation))
    if origin is typing.Literal:
        return " \\| ".join(f"`{json.dumps(a)}`" for a in typing.get_args(annotation))
    if origin in (list, tuple):
        return f"list[{_type_name(typing.get_args(annotation)[0])}]"
    if origin is dict:
        key, value = typing.get_args(annotation)
        return f"map[{_type_name(key)} → {_type_name(value)}]"
    if annotation is type(None):
        return "null"
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return f"[{annotation.__name__}](#{annotation.__name__.lower()})"
    return getattr(annotation, "__name__", str(annotation))


def _constraints(field: Any) -> str:
    parts = []
    for item in field.metadata:
        for attribute in ("min_length", "max_length", "ge", "le", "pattern"):
            value = getattr(item, attribute, None)
            if value is not None:
                parts.append(f"{attribute} {value}")
    return ", ".join(parts).replace("|", "\\|")


def _default(field: Any) -> str:
    if field.is_required():
        return ""
    if field.default_factory is not None:
        return f"`{json.dumps(field.default_factory(), default=str)}`"
    return "" if field.default is PydanticUndefined else f"`{json.dumps(field.default, default=str)}`"


def _model_section(model: type[BaseModel]) -> list[str]:
    doc = (model.__doc__ or "").strip().splitlines()
    lines = [f"### {model.__name__}", "", *([doc[0], ""] if doc else []),
             "| Field | Type | Required | Default | Constraints |", "|---|---|---|---|---|"]
    for name, field in model.model_fields.items():
        lines.append(f"| `{name}` | {_type_name(field.annotation)} | {'yes' if field.is_required() else ''} | "
                     f"{_default(field)} | {_constraints(field)} |")
    return [*lines, ""]


def _validated_examples() -> None:
    m.ProjectConfiguration.model_validate(PROJECT_EXAMPLE)
    m.LocalConfiguration.model_validate(LOCAL_EXAMPLE)
    m.StateConfiguration.model_validate(STATE_EXAMPLE)


def render() -> dict[pathlib.Path, str]:
    _validated_examples()
    models = [m.ProjectConfiguration, m.ProjectFacts, m.TrackSettings, m.BuildTestSettings, m.YoctoBuildSettings,
              TargetIdentity, m.TargetFacts, m.WorkflowStep, m.EvidenceSettings, m.LocalConfiguration,
              m.SSHTargetSettings, m.StateConfiguration]
    lines = ["# Configuration reference", "",
             ("<!-- Generated by scripts/generate_config_reference.py from antness.config.models. "
              "Do not edit by hand. -->"), "",
             ("For precedence and placement rules (`CLI > project > local > state > PATH > default`, and which "
              "keys belong in which file) see [CONFIGURATION.md](../architecture/CONFIGURATION.md). For "
              "migrating legacy files see [MIGRATION.md](../MIGRATION.md)."), "",
             "## Ownership", "", "| File | Kind | Holds | Commit to Git |", "|---|---|---|---|",
             *[f"| {a} | {b} | {c} | {d} |" for a, b, c, d in OWNERSHIP], "",
             ("Unknown fields are preserved as extras for forward compatibility. Placement rules reject "
              "local-only keys (`port`, `probe_serial`, `serial_no`, `*_exe`, ...) in `project.json` and project "
              "facts in `local.json`."), "",
             ("`tracks.<track>.build|test.validated_on` declares where a configured command validates. It is "
              "recorded as the *requested* environment; evidence reports the command as executed and observed on "
              "the host (see [evidence guide](../guides/evidence.md))."), "",
             "## Validated examples", "",
             "These examples are validated against the models whenever this page is generated.", "",
             "`.antness/project.json`:", "", "```json", json.dumps(PROJECT_EXAMPLE, indent=2), "```", "",
             "`.antness/local.json` (never committed):", "", "```json", json.dumps(LOCAL_EXAMPLE, indent=2),
             "```", "", ("`.antness/state.json` is written by Antness; a minimal valid document is "
             f"`{json.dumps(STATE_EXAMPLE)}`."), "",
             "## JSON Schemas", "",
             *[f"- `{path.relative_to(ROOT)}` ({name})" for name, (_model, path) in SCHEMAS.items()], "",
             ("Workflow definitions for `antness workflow run NAME --definition FILE` follow "
              "`workflow-definition.schema.json`; engineering profiles are documented in "
              "[PROFILES.md](PROFILES.md); the knowledge-base catalog in "
              "[datasheets-and-hardware-docs.md](../guides/datasheets-and-hardware-docs.md)."), "",
             "## Models", ""]
    for model in models:
        lines += _model_section(model)
    outputs = {DOC: "\n".join(lines)}
    for (model, path) in SCHEMAS.values():
        outputs[path] = json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"
    return outputs


def main() -> int:
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--check", action="store_true", help="exit 1 if any output is stale")
    options = arguments.parse_args()
    stale = []
    for path, content in render().items():
        if options.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)}")
    if stale:
        print("stale: " + ", ".join(stale) + "; run python3 scripts/generate_config_reference.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
