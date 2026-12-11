"""DEX-27: kas inspection, preflight and the gated kas build.

kas/BitBake are not executed: the build tests use a fake process executor and a faked
`kas` lookup. They verify the trust/pin/confirmation gates, log capture, failure
classification and artifact listing - not a real Yocto build.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from antness.application import yocto_build
from antness.application.yocto_build import run_build
from antness.application.yocto_kas import classify_build_log, inspect_kas
from antness.runtime.process import ProcessResult, ProcessStatus

SHA = "a" * 40
KAS = f"""header:
  version: 14
  includes: [common.yml]
machine: qemux86-64
target: core-image-minimal
repos:
  poky:
    url: https://user:pw@git.example.com/poky
    commit: {SHA}
    layers: {{meta: , meta-poky: }}
  meta-app:
    path: meta-app
"""
COMMON = """header:
  version: 14
distro: poky
local_conf_header:
  limits: |
    BB_NUMBER_THREADS = "8"
"""


class FakeKas:
    def __init__(self, code: int = 0, out: str = "NOTE: Tasks Summary: all succeeded\n") -> None:
        self.code, self.out, self.calls = code, out, []

    def execute(self, request: Any) -> ProcessResult:
        self.calls.append(list(request.argv))
        return ProcessResult(argv=tuple(request.argv), status=ProcessStatus.SUCCESS,
                             returncode=self.code, exit_code=self.code, stdout=self.out,
                             stderr="", duration_ms=10)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "kas.yml").write_text(KAS)
    (tmp_path / "common.yml").write_text(COMMON)
    (tmp_path / "meta-app").mkdir()
    (tmp_path / ".antness").mkdir()
    (tmp_path / ".antness/project.json").write_text(json.dumps({
        "schema_version": 1, "project": {"name": "img"},
        "tracks": {"linux": {"yocto": {"kas_file": "kas.yml", "target": "core-image-minimal"}}},
        "evidence": {"directory": ".antness/results"},
    }))
    (tmp_path / ".antness/local.json").write_text('{"schema_version": 1, "yocto_build_trusted": true}')
    real_which = shutil.which
    monkeypatch.setattr(yocto_build.shutil, "which",
                        lambda name: "/opt/kas/bin/kas" if name == "kas" else real_which(name))
    return tmp_path


def test_kas_inspection_merges_includes_and_classifies_pins(project: Path) -> None:
    kas = inspect_kas(project, "kas.yml")

    assert (kas["machine"], kas["distro"], kas["target"]) == ("qemux86-64", "poky", "core-image-minimal")
    pins = {r["name"]: r["pin"] for r in kas["repos"]}
    assert pins == {"poky": "commit", "meta-app": "local"}
    assert kas["unpinned_repos"] == []
    assert "pw@" not in json.dumps(kas)
    assert [f["path"] for f in kas["files"]] == ["common.yml", "kas.yml"]
    assert kas["local_conf_header_sections"] == ["limits"]


def test_dry_run_executes_nothing(project: Path) -> None:
    executor = FakeKas()

    plan = run_build(project, dry_run=True, executor=executor)

    assert plan["status"] == "planned" and executor.calls == []
    assert plan["argv"][-4:] == ["build", "kas.yml", "--target", "core-image-minimal"]
    assert plan["argv"][:3] == [shutil.which("nice") or "nice", "-n", "10"]


def test_untrusted_project_is_blocked(project: Path) -> None:
    (project / ".antness/local.json").write_text('{"schema_version": 1}')

    result = run_build(project, executor=FakeKas())

    assert result["status"] == "blocked"
    assert "yocto_build_trusted" in result["blockers"][0]


def test_unpinned_repo_blocks_until_pinned_locked_or_allowed(project: Path) -> None:
    (project / "kas.yml").write_text(KAS.replace(f"commit: {SHA}", "branch: master"))
    assert run_build(project)["status"] == "blocked"

    (project / "kas.lock.yml").write_text("header:\n  version: 14\n")
    assert run_build(project)["status"] == "confirmation_required"


def test_token_is_bound_to_kas_content(project: Path) -> None:
    token = run_build(project)["token"]
    (project / "common.yml").write_text(COMMON.replace('"8"', '"16"'))

    assert run_build(project)["token"] != token
    assert run_build(project, confirm=token)["status"] == "confirmation_required"


def test_confirmed_build_records_log_and_lists_artifacts(project: Path) -> None:
    images = project / "build/tmp/deploy/images/qemux86-64"
    images.mkdir(parents=True)
    (images / "core-image-minimal-qemux86-64.wic").write_bytes(b"img")
    executor = FakeKas()
    token = run_build(project, executor=executor)["token"]

    result = run_build(project, confirm=token, executor=executor)

    assert result["status"] == "succeeded" and len(executor.calls) == 1
    assert (project / result["log"]).read_text().startswith("NOTE: Tasks Summary")
    assert result["artifacts"]["status"] == "listed"
    assert "core-image-minimal-qemux86-64.wic" in json.dumps(result["artifacts"])
    assert result["deployment_executed"] is False


def test_failed_build_is_classified(project: Path) -> None:
    log = ("ERROR: core-image-minimal-1.0-r0 do_fetch: Fetcher failure: Unable to fetch URL\n"
           "ERROR: Task (/w/meta/recipes-core/images/core-image-minimal.bb:do_fetch) failed\n")
    executor = FakeKas(code=1, out=log)
    token = run_build(project, executor=executor)["token"]

    result = run_build(project, confirm=token, executor=executor)

    assert result["status"] == "failed"
    assert result["failure"]["category"] == "fetch"
    assert result["artifacts"] is None


@pytest.mark.parametrize(("text", "category"), [
    ("ERROR: Nothing PROVIDES 'libfoo'", "dependency"),
    ("ERROR: ParseError at /x/y.bb:3", "parse"),
    ("ERROR: Task (/l/recipes/foo/foo_1.0.bb:do_compile) failed", "compile"),
    ("ERROR: No space left on device", "disk_full"),
    ("WARNING: something", "unknown"),
])
def test_log_classification(text: str, category: str) -> None:
    assert classify_build_log(text)["category"] == category
