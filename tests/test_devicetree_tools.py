"""DEX-24: offline Device Tree inspect/validate/compare on the host.

Compilation tests need the host `dtc` (and `cpp` for #include); they are skipped,
not faked, when the tools are absent.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from antness.application.devicetree_tools import (
    DeviceTreeToolError,
    compare_trees,
    inspect_tree,
    validate_tree,
)
from antness.cli.app import main

FIXTURES = Path(__file__).parent / "fixtures" / "devicetree"
INCLUDE = [FIXTURES / "include"]
needs_dtc = pytest.mark.skipif(
    shutil.which("dtc") is None or shutil.which("cpp") is None, reason="host dtc/cpp not installed"
)


@needs_dtc
def test_source_is_compiled_and_references_are_resolved() -> None:
    result = inspect_tree(FIXTURES / "board.dts", includes=INCLUDE)

    summary = result["summary"]
    assert result["analysis_level"] == "compiled-from-source"
    assert result["compiler"]["preprocessed"] is True
    assert summary["aliases"] == {"i2c0": "/soc/i2c@1000"}
    clocks = summary["references"]["clocks"]["items"]
    assert [(c["target"], c["args"]) for c in clocks] == [
        ("/clock-controller@200", [7]), ("/clock-controller@200", [8])]
    gpio = summary["references"]["gpios"]["items"][0]
    assert gpio["target"] == "/gpio@300" and gpio["args"] == [5, 1]
    assert summary["references"]["regulators"]["items"][0]["target"] == "/regulator-3v3"
    assert summary["interrupts"]["items"][0]["interrupt_parent"] == "/interrupt-controller@100"
    assert summary["non_okay_status"]["items"] == [{"node": "/soc/csi@2000", "status": "disabled"}]
    assert {e["target"] for e in summary["endpoints"]["items"]} == {
        "/soc/csi@2000/port/endpoint", "/soc/i2c@1000/sensor@36/port/endpoint"}
    assert "physical wiring" in summary["interpretation"]


@needs_dtc
def test_node_detail_decodes_strings_cells_and_references() -> None:
    node = inspect_tree(FIXTURES / "board.dts", includes=INCLUDE, node="/soc/i2c@1000")["node"]

    assert node["properties"]["compatible"] == "example,i2c"
    assert node["properties"]["reg"] == "<0x1000 0x100>"
    assert node["properties"]["pinctrl-0"] == "&/pinctrl@400/i2c1grp"


@needs_dtc
def test_overlay_is_analysed_offline_with_its_target_label() -> None:
    overlay = inspect_tree(FIXTURES / "overlay.dtso")["summary"]["overlay"]

    assert overlay["fragments"][0]["target_label"] == "i2c1"
    assert overlay["unresolved_labels"] == ["i2c1"]
    assert "nothing was applied" in overlay["note"]


@needs_dtc
def test_compare_reports_semantic_differences_only() -> None:
    result = compare_trees(FIXTURES / "board.dts", FIXTURES / "board-b.dts", includes=INCLUDE)

    changed = {c["node"]: c["changed"] for c in result["nodes_changed"]["items"]}
    assert changed["/soc/csi@2000"]["status"] == {"from": "disabled", "to": "okay"}
    assert "clocks" in changed["/soc/i2c@1000"]
    assert set(changed) == {"/soc/csi@2000", "/soc/i2c@1000"}


@needs_dtc
def test_compiled_blob_and_its_source_are_identical(tmp_path: Path) -> None:
    import subprocess

    source = tmp_path / "plain.dts"
    source.write_text('/dts-v1/;\n/ { model = "m"; node { status = "okay"; }; };\n')
    subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", str(tmp_path / "plain.dtb"),
                    str(source)], check=True)

    blob = inspect_tree(tmp_path / "plain.dtb", origin="running-capture")
    result = compare_trees(source, tmp_path / "plain.dtb")

    assert blob["analysis_level"] == "compiled-blob"
    assert "did not acquire it" in blob["origin_note"]
    assert result["identical"] is True


@needs_dtc
def test_validation_levels_are_reported_separately(tmp_path: Path) -> None:
    result = validate_tree(FIXTURES / "board.dts", includes=INCLUDE)
    broken = tmp_path / "broken.dts"
    broken.write_text("/dts-v1/;\n/ { node { ; };\n")

    assert result["structural"]["status"] in {"passed", "passed_with_warnings"}
    assert result["binding_schema"]["status"] in {"not_performed", "passed", "findings"}
    assert result["running_state"]["status"] == "not_observed"
    assert validate_tree(broken)["structural"]["status"] == "failed"


@needs_dtc
def test_unresolvable_include_falls_back_to_a_labelled_lexical_scan() -> None:
    result = inspect_tree(FIXTURES / "board.dts")  # no include directory given

    assert result["status"] == "partial"
    assert result["analysis_level"] == "source-lexical"
    assert "example,cam-sensor" in result["lexical"]["compatibles"]
    assert "not a parsed or compiled tree" in result["lexical"]["note"]


def test_invalid_inputs_fail_safely(tmp_path: Path) -> None:
    garbage = tmp_path / "bad.dtb"
    garbage.write_bytes(b"\x00" * 64)
    (tmp_path / "notes.txt").write_text("x")

    with pytest.raises(DeviceTreeToolError, match="not a valid flattened Device Tree"):
        inspect_tree(garbage)
    with pytest.raises(DeviceTreeToolError, match="unsupported file type"):
        inspect_tree(tmp_path / "notes.txt")
    with pytest.raises(DeviceTreeToolError, match="not a readable"):
        inspect_tree(tmp_path / "missing.dts")


@needs_dtc
def test_cli_inspect_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--format", "json", "dt", "inspect", str(FIXTURES / "overlay.dtso")])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["summary"]["overlay"]["fragments"]
