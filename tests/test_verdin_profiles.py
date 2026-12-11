"""DEX-22: Verdin/Torizon profiles and user-declared target facts (host only)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from antness.application.linux_diagnostics import inspect_device, profile_diagnostics
from antness.application.profiles import ProfileError, resolve_profiles
from antness.cli.app import main
from antness.config.models import ProjectConfiguration

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/linux/verdin-targets"


def test_verdin_profile_resolves_skills_and_diagnostics() -> None:
    resolved = resolve_profiles(["verdin", "camera"])

    assert {"board-bringup", "embedded-linux-bsp", "device-tree"} <= set(resolved["skills"])
    assert {"kernel", "block_devices", "media_video"} <= set(resolved["diagnostics"])
    assert resolved["tracks"] == ["linux"]


def test_profiles_reject_unregistered_diagnostics() -> None:
    catalog = {"x": {"skills": [], "diagnostics": ["reboot"]}}
    with pytest.raises(ProfileError, match="unregistered diagnostics"):
        resolve_profiles(["x"], catalog=catalog)


def test_example_declares_two_verdin_targets_marked_as_example() -> None:
    config = ProjectConfiguration.model_validate(
        json.loads((EXAMPLE / ".antness/project.json").read_text())
    )

    assert [t.target_id for t in config.targets or []] == ["verdin-imx95-01", "verdin-imx8mp-01"]
    assert {f.source for f in (config.target_facts or {}).values()} == {"example"}
    assert "hostname" not in (EXAMPLE / ".antness/project.json").read_text()
    assert not (EXAMPLE / ".antness/local.json").exists()


def test_facts_for_undeclared_targets_are_rejected() -> None:
    document = json.loads((EXAMPLE / ".antness/project.json").read_text())
    document["target_facts"]["ghost"] = {"soc": "x"}
    with pytest.raises(ValidationError, match="undeclared target"):
        ProjectConfiguration.model_validate(document)


def test_device_inspect_reports_declared_facts_as_unverified(tmp_path: Path) -> None:
    shutil.copytree(EXAMPLE, tmp_path / "lab")

    result = inspect_device(tmp_path / "lab", "verdin-imx95-01")

    assert result["declared_facts"]["soc"] == "NXP i.MX 95"
    assert result["facts_verified"] is False and result["contacted"] is False
    assert result["ssh"] is None


def test_profile_diagnostics_feed_the_diagnose_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lab = tmp_path / "lab"
    shutil.copytree(EXAMPLE, lab)
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    (keys / "kh").write_text("192.0.2.22 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample\n")
    (keys / "kh").chmod(0o644)
    (keys / "id").write_text("key\n")
    (keys / "id").chmod(0o600)
    local = json.loads((lab / "local.json.example").read_text())
    for entry in local["ssh_targets"].values():
        entry.update(known_hosts=str(keys / "kh"), identity_file=str(keys / "id"))
    (lab / ".antness/local.json").write_text(json.dumps(local))

    code = main(["--project", str(lab), "--format", "json", "diagnose", "linux",
                 "verdin-imx8mp-01", "--profile", "camera", "--dry-run"])

    planned = [d["diagnostic"] for d in json.loads(capsys.readouterr().out)["diagnostics"]]
    assert code == 0
    assert planned == profile_diagnostics(["camera"])
