"""DEX-13..16: local document knowledge base (add, index, search, catalog, incremental)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from antness.application.knowledge import (
    KnowledgeError,
    add_source,
    index_sources,
    inspect_document,
    list_documents,
    remove_document,
    search_documents,
    status,
)
from antness.cli.app import main


def _project(tmp_path: Path) -> Path:
    docs = tmp_path / "docs" / "manuals"
    docs.mkdir(parents=True)
    (docs / "dma.md").write_text(
        "# DMA controller\n\nIntro.\n\n## Channel setup\n\nConfigure the DMA channel priority.\n",
        encoding="utf-8",
    )
    (docs / "board.dts").write_text("/ { uart1: serial@30860000 { status = \"okay\"; }; };\n")
    (docs / "notes.docx").write_bytes(b"PK\x03\x04binary")
    (docs / ".env").write_text("TOKEN=secret\n")
    (docs / "build").mkdir()
    (docs / "build" / "generated.md").write_text("DMA generated output\n")
    return tmp_path


def test_add_records_declared_metadata_and_keeps_unknowns_explicit(tmp_path: Path) -> None:
    root = _project(tmp_path)

    add_source(root, "docs/manuals", revision="2.1", targets=["board-a"])

    declared = json.loads((root / ".antness/context.json").read_text())["sources"][0]
    assert declared["path"] == "docs/manuals"
    assert declared["revision"] == "2.1"
    assert declared["vendor"] == "unknown"
    assert declared["license"] == "unknown"
    assert declared["confidentiality"] == "local-only"
    assert declared["targets"] == ["board-a"]


@pytest.mark.parametrize("path", ["../outside", "/etc", "docs/missing"])
def test_add_rejects_paths_outside_or_missing(tmp_path: Path, path: str) -> None:
    root = _project(tmp_path)
    with pytest.raises(KnowledgeError):
        add_source(root, path)


def test_add_rejects_symlink_source(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / "link").symlink_to(root / "docs")
    with pytest.raises(KnowledgeError, match="symlink"):
        add_source(root, "link")


def test_dry_run_reports_inventory_without_writing_index(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals")

    report = index_sources(root, dry_run=True)

    assert {item["path"] for item in report["to_index"]} == {
        "docs/manuals/dma.md", "docs/manuals/board.dts",
    }
    skipped = {item["path"]: item["reason"] for item in report["skipped"]}
    assert skipped["docs/manuals/notes.docx"] == "unsupported format"
    assert skipped["docs/manuals/.env"] == "sensitive file"
    assert skipped["docs/manuals/build"] == "excluded directory"
    assert not (root / ".antness/state/context-search.sqlite3").exists()


def test_index_then_search_from_fresh_call_with_location(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals", revision="2.1", targets=["board-a"])
    index_sources(root)

    results = search_documents(root, "DMA channel priority")["results"]

    assert results[0]["path"] == "docs/manuals/dma.md"
    assert results[0]["revision"] == "2.1"
    assert results[0]["location"]["line"] == 7
    assert results[0]["location"]["section"] == "Channel setup"
    assert results[0]["location"]["page"] is None
    assert results[0]["citation"].startswith("docs/manuals/dma.md, revision 2.1, line 7")
    assert results[0]["reference"].startswith("sha256:")


def test_target_and_revision_filters(tmp_path: Path) -> None:
    root = _project(tmp_path)
    other = root / "docs" / "other"
    other.mkdir()
    (other / "dma-b.md").write_text("DMA channel on board B\n")
    add_source(root, "docs/manuals", revision="2.1", targets=["board-a"])
    add_source(root, "docs/other", revision="1.0", targets=["board-b"])
    index_sources(root)

    only_b = search_documents(root, "DMA channel", target="board-b")["results"]
    rev = search_documents(root, "DMA channel", revision="2.1")["results"]

    assert [r["path"] for r in only_b] == ["docs/other/dma-b.md"]
    assert {r["path"] for r in rev} == {"docs/manuals/dma.md"}


def test_incremental_skips_unchanged_and_reindexes_changes(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals")
    first = index_sources(root)
    assert first["counts"]["indexed"] == 2

    second = index_sources(root)
    assert second["counts"] == {"indexed": 0, "unchanged": 2, "removed": 0, "failed": 0}

    (root / "docs/manuals/dma.md").write_text("# DMA\n\nBurst length is sixteen beats.\n")
    (root / "docs/manuals/board.dts").unlink()
    third = index_sources(root)

    assert third["counts"] == {"indexed": 1, "unchanged": 0, "removed": 1, "failed": 0}
    assert search_documents(root, "burst length")["results"]
    assert search_documents(root, "channel priority")["results"] == []
    assert search_documents(root, "serial okay")["results"] == []


def test_metadata_or_target_change_triggers_reindex(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals", revision="1.0")
    index_sources(root)

    add_source(root, "docs/manuals", revision="2.0", targets=["board-a"])
    report = index_sources(root)

    assert report["counts"]["indexed"] == 2
    assert {r["revision"] for r in search_documents(root, "DMA")["results"]} == {"2.0"}


def test_catalog_list_inspect_and_remove_keep_source_files(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals", vendor="ExampleCorp")
    index_sources(root)
    documents = list_documents(root)["documents"]
    dma = next(d for d in documents if d["path"].endswith("dma.md"))

    detail = inspect_document(root, dma["document_id"][:12])
    assert detail["vendor"] == "ExampleCorp"
    assert detail["parser_id"] == "utf8-source-v1"
    assert detail["index_status"] == "indexed"

    remove_document(root, dma["document_id"])

    assert (root / "docs/manuals/dma.md").is_file()
    assert search_documents(root, "channel priority")["results"] == []
    assert index_sources(root)["counts"]["indexed"] == 0


def test_status_reports_integrity_and_recovers_from_interrupted_state(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals")
    index_sources(root)
    (root / ".antness/state/context-index.json").unlink()

    report = status(root)
    assert report["integrity"] == "ok"
    assert report["orphaned"] == 2

    index_sources(root)
    assert status(root)["orphaned"] == 0


def test_rebuild_recreates_index(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals")
    index_sources(root)

    report = index_sources(root, rebuild=True)

    assert report["counts"]["indexed"] == 2


def test_search_rejects_invalid_queries(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals")
    index_sources(root)
    with pytest.raises(KnowledgeError):
        search_documents(root, "x" * 600)
    with pytest.raises(KnowledgeError):
        search_documents(root, "DMA", limit=0)


def test_cli_round_trip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _project(tmp_path)
    base = ["--project", str(root), "--format", "json", "context"]

    assert main([*base, "add", "docs/manuals", "--revision", "2.1"]) == 0
    assert main([*base, "index"]) == 0
    capsys.readouterr()
    assert main([*base, "search", "channel priority"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["results"][0]["location"]["line"] == 7
    assert main([*base, "status"]) == 0
    assert main([*base, "list"]) == 0


def _minimal_pdf(pages: list[str]) -> bytes:
    """Build a tiny uncompressed PDF with one text line per page (synthetic fixture)."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    kids = []
    for i, text in enumerate(pages):
        page_id, content_id = 4 + 2 * i, 5 + 2 * i
        kids.append(f"{page_id} 0 R")
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        page = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        )
        objects += [page, f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
    objects.insert(2, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def test_pdf_page_numbers_are_derived_from_real_page_breaks(tmp_path: Path) -> None:
    import re
    import shutil
    import subprocess

    executable = shutil.which("pdftotext")
    if executable is None:
        pytest.skip("Poppler pdftotext is not installed")
    banner = subprocess.run([executable, "-v"], capture_output=True, text=True, check=False)
    version = re.search(r"version (\d+\.\d+\.\d+)", banner.stdout + banner.stderr)
    assert version is not None
    manuals = tmp_path / "manuals"
    manuals.mkdir()
    (manuals / "rm.pdf").write_bytes(
        _minimal_pdf(["Clock tree overview", "Watchdog timeout register WDOG_WCR"])
    )
    add_source(tmp_path, "manuals", revision="2.1")

    index_sources(tmp_path, pdf_executable=executable, pdf_version=version.group(1))
    hit = search_documents(tmp_path, "watchdog timeout")["results"][0]

    assert hit["location"]["page"] == 2
    assert hit["location"]["line"] is None
    assert hit["parser_id"] == f"poppler-pdftotext-{version.group(1)}"
    assert "page 2" in hit["citation"]


def test_pdf_without_configured_parser_is_reported_not_guessed(tmp_path: Path) -> None:
    manuals = tmp_path / "manuals"
    manuals.mkdir()
    (manuals / "rm.pdf").write_bytes(_minimal_pdf(["text"]))
    add_source(tmp_path, "manuals")

    report = index_sources(tmp_path, dry_run=True)

    assert report["skipped"] == [{"path": "manuals/rm.pdf", "reason": "pdf parser not configured"}]


def test_location_prefers_most_terms_and_flags_partial_matches() -> None:
    from antness.application.knowledge import locate

    text = "# Watchdog (WDOG)\n\nWDOG_CTRL enables it.\nRELOAD sets the period of WDOG.\n"

    location = locate(text, ["WDOG", "RELOAD"], "text/plain", ".md")
    partial = locate("WDOG here\n\nRELOAD there\n", ["WDOG", "RELOAD"], "text/plain", ".md")

    assert location["line"] == 4
    assert "partial" not in location["basis"]
    assert partial["line"] == 1
    assert "partial match (1 of 2 terms" in partial["basis"]


def test_directory_title_is_not_applied_to_every_file(tmp_path: Path) -> None:
    root = _project(tmp_path)
    add_source(root, "docs/manuals", title="DMA manual")
    index_sources(root)

    rows = list_documents(root)["documents"]

    assert all(row["title"] is None for row in rows)
