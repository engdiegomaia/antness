"""Contract checks for the committed supply-chain inventory and its scope."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_committed_spdx_inventory_has_unique_versioned_packages() -> None:
    sbom = json.loads(
        (ROOT / "docs/security/antness-sdk-0.1.0.spdx.json").read_text(encoding="utf-8")
    )

    assert sbom["spdxVersion"] == "SPDX-2.3"
    packages = sbom["packages"]
    assert len(packages) == 34
    assert len({package["SPDXID"] for package in packages}) == len(packages)
    assert all(package.get("name") for package in packages)

    project = next(package for package in packages if package["name"] == "antness-sdk")
    assert project["versionInfo"] == "0.1.0"


def test_supply_chain_report_documents_fresh_scan_and_unresolved_scope() -> None:
    report = (ROOT / "docs/security/SUPPLY_CHAIN.md").read_text(encoding="utf-8")

    assert "2026-12-10T13:11:34Z" in report
    assert "2026-12-11T13:11:34Z" in report
    assert "current host scan" in report
    assert "NOASSERTION" in report
    assert "--scanners vuln,secret,license" in report
    assert 'project[0]["versionInfo"] = __version__' in report
    assert "Do not publish or commit the" in report
