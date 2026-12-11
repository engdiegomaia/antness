"""DEX-46: replay docs/tutorials/host-engineering-loop.md with its exact commands."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from antness.cli.app import main

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs/tutorials/host-engineering-loop.md"

pytestmark = pytest.mark.skipif(not (shutil.which("make") and shutil.which("cc")), reason="needs make and cc")


def _blocks(lang: str) -> list[str]:
    return re.findall(rf"```{lang}\n(.*?)```", TUTORIAL.read_text(encoding="utf-8"), flags=re.DOTALL)


def _run(project: Path, capsys: pytest.CaptureFixture[str], *args: str) -> dict:  # type: ignore[type-arg]
    capsys.readouterr()
    assert main(["--project", str(project), "--format", "json", *args]) == 0, args
    return json.loads(capsys.readouterr().out)  # type: ignore[no-any-return]


def test_tutorial_replays_on_the_host(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = tmp_path / "sensor-app"
    app.mkdir()
    main_c, test_c = _blocks("c")
    (app / "main.c").write_text(main_c)
    (app / "test_main.c").write_text(test_c)
    (app / "Makefile").write_text(_blocks("make")[0])
    assert main(["--project", str(app), "init", "--apply"]) == 0
    (app / ".antness/project.json").write_text(_blocks("json")[0])
    _run(app, capsys, "project", "validate")

    assert _run(app, capsys, "--track", "linux", "build")["status"] == "ok"
    assert _run(app, capsys, "--track", "linux", "test")["status"] == "ok"
    run = _run(app, capsys, "workflow", "run", "engineering")
    assert run["status"] == "completed"
    assert {step["status"] for step in run["steps"].values()} == {"completed"}

    exported = _run(app, capsys, "evidence", "export", f"run:{run['run_id']}", "--as", "junit", "--bundle")
    bundle = app / exported["bundle"]
    assert {p.name for p in bundle.iterdir()} >= {"manifest.json", "report.md", "junit.xml"}

    cases = tmp_path / "cases"
    _run(cases, capsys, "case", "create", "slow-sensor", "--title", "Sensor reading doubles unexpectedly",
         "--expected", "reading=21", "--observed", "reading=42")
    case = cases / "slow-sensor"
    result = next((app / ".antness/results").glob("*-linux-test.json"))
    shutil.copy(result, case / "logs")
    assert _run(case, capsys, "case", "observe", "--result", f"logs/{result.name}",
                "--summary", "unit test result")["observation"]["id"] == "O-1"
    _run(case, capsys, "case", "observe", "--note", "scale() multiplies by 2 by design")
    _run(case, capsys, "case", "hypothesis", "add", "The doubling is intended scaling, not a bug")
    _run(case, capsys, "case", "hypothesis", "update", "H-1", "--state", "supported", "--evidence", "O-2",
         "--reviewer", "Your Name")
    _run(case, capsys, "case", "finding", "scale() applies the documented x2 gain", "--evidence", "O-1",
         "--evidence", "O-2", "--reviewer", "Your Name")
    _run(case, capsys, "case", "status", "--set", "resolved", "--summary", "expected behavior")
    report = _run(case, capsys, "case", "report", "--sanitize")
    assert (case / report["markdown"]).is_file()
