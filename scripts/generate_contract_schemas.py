"""Regenerate checked-in JSON Schemas from the canonical Pydantic contracts."""
from __future__ import annotations

import json
from pathlib import Path

from antness.core.models import contract_schemas

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIRECTORY = ROOT / "schemas" / "contracts"
PACKAGE_SCHEMA_DIRECTORY = ROOT / "src" / "antness" / "schemas"


def main() -> int:
    SCHEMA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    PACKAGE_SCHEMA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    for model_name, schema in contract_schemas().items():
        destination = SCHEMA_DIRECTORY / f"{_snake_case(model_name)}.schema.json"
        serialized = json.dumps(schema, indent=2, sort_keys=True) + "\n"
        destination.write_text(serialized, encoding="utf-8")
        (PACKAGE_SCHEMA_DIRECTORY / destination.name).write_text(serialized, encoding="utf-8")
    return 0


def _snake_case(value: str) -> str:
    output: list[str] = []
    for index, char in enumerate(value):
        if char.isupper() and index:
            output.append("_")
        output.append(char.lower())
    return "".join(output)


if __name__ == "__main__":
    raise SystemExit(main())
