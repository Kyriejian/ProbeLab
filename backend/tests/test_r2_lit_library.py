from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import lit_library
from app.main import app


def _pdf_text(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return (
        "BT /F1 12 Tf 72 720 Td ("
        + escaped
        + ") Tj ET\n"
    ).encode("latin-1")


def _make_three_page_pdf() -> bytes:
    page_texts = [
        "Abstract: Fe-N-C catalyst for catalytic degradation. DOI: 10.1021/acscatal.4c01234.",
        "Results: XPS analysis confirmed Fe-N-C active sites. Kinetics achieved R\\262=0.994 and p<0.001.",
        "Limitations: the GNN baseline overfit because the dataset was too small; validate on an external split.",
    ]
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R 6 0 R 9 0 R] /Count 3 >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    page_ids = (3, 6, 9)
    content_ids = (5, 8, 11)
    for page_id, content_id, text in zip(page_ids, content_ids, page_texts):
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 4 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        stream = _pdf_text(text)
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"
        )
    objects.setdefault(7, b"<< >>")
    objects.setdefault(10, b"<< >>")

    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_id in range(1, 12):
        offsets.append(len(body))
        body.extend(f"{object_id} 0 obj\n".encode("ascii"))
        body.extend(objects[object_id])
        body.extend(b"\nendobj\n")
    xref_offset = len(body)
    body.extend(b"xref\n0 12\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(
        b"trailer\n<< /Size 12 /Root 1 0 R >>\nstartxref\n"
        + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )
    return bytes(body)


def _new_project() -> dict[str, str]:
    return storage.create_project("Track 2B 文献库")


def _ingest(project_id: str) -> dict:
    return asyncio.run(
        lit_library.ingest_local_pdf(
            project_id,
            _make_three_page_pdf(),
            "catalyst-study.pdf",
            {
                "title": "Fe-N-C catalytic degradation study",
                "authors": ["Lin A", "Wang B"],
                "year": 2024,
                "journal": "Applied Catalysis",
                "doi": "10.1021/acscatal.4c01234",
                "abstract": "The abstract reports Fe-N-C catalytic degradation and R²=0.994.",
                "bibtex_key": "Lin2024FeNC",
            },
        )
    )


def test_pdf_ingest_preserves_pages_and_bm25_provenance():
    project = _new_project()
    result = _ingest(project["id"])

    paper = result["paper"]
    assert result["page_count"] == 3
    assert result["chunk_count"] >= 4
    assert paper["fulltext_status"] == "indexed"
    assert paper["doi"] == "10.1021/acscatal.4c01234"
    assert Path(paper["local_pdf_path"]).is_file()

    chunks = storage.list_paper_chunks(project["id"], paper["id"])
    assert {chunk["page_number"] for chunk in chunks if chunk["source_scope"] == "fulltext"} == {1, 2, 3}
    abstract_chunks = [chunk for chunk in chunks if chunk["source_scope"] == "abstract"]
    assert abstract_chunks and abstract_chunks[0]["page_number"] == 0

    hits = storage.search_paper_chunks(project["id"], "XPS Fe-N-C kinetics")
    assert hits
    assert any(hit["page_number"] == 2 and "Fe-N-C" in hit["text"] for hit in hits)
    assert any(hit["page_number"] == 2 and "0.994" in hit["text"] for hit in hits)


def test_query_library_supports_honest_bm25_and_simulated_rcs():
    project = _new_project()
    result = _ingest(project["id"])
    paper_id = result["paper"]["id"]

    bm25 = asyncio.run(
        lit_library.query_library(project["id"], "XPS Fe-N-C", use_rcs=False)
    )
    assert bm25["mode"] == "bm25_only"
    assert bm25["requires_model"] is False
    assert "BM25" in bm25["warning"]
    assert any(chunk["page_number"] == 2 for chunk in bm25["chunks"])

    target = next(chunk for chunk in bm25["chunks"] if chunk["page_number"] == 2)

    async def fake_llm(prompt: str) -> str:
        assert target["id"] in prompt
        return json.dumps(
            {
                "answer": f"Fe-N-C active sites were confirmed [{paper_id}, p.2]",
                "scores": [{"chunk_id": target["id"], "score": 9.7, "evidence": "Fe-N-C active sites"}],
            }
        )

    rcs = asyncio.run(
        lit_library.query_library(project["id"], "XPS Fe-N-C", llm_fn=fake_llm)
    )
    assert rcs["mode"] == "rcs"
    assert rcs["chunks"][0]["rcs_score"] == 9.7
    assert f"[{paper_id}, p.2]" in rcs["answer"]


def test_matrix_provenance_verifies_fulltext_abstract_and_fabrication():
    project = _new_project()
    result = _ingest(project["id"])
    paper_id = result["paper"]["id"]
    columns = ["核心方法/模型", "表征/数据集", "主要局限性"]

    async def fake_llm(prompt: str) -> str:
        assert paper_id in prompt
        return json.dumps(
            {
                "rows": [
                    {
                        "paper_id": paper_id,
                        "cells": {
                            "核心方法/模型": {
                                "value": "Fe-N-C catalyst",
                                "exact_quote": "Fe-N-C active sites",
                            },
                            "表征/数据集": {
                                "value": "Abstract evidence",
                                "exact_quote": "The abstract reports Fe-N-C catalytic degradation and R²=0.994.",
                            },
                            "主要局限性": {
                                "value": "fabricated",
                                "exact_quote": "This sentence was fabricated and is absent from the paper.",
                            },
                        },
                    }
                ]
            },
            ensure_ascii=False,
        )

    matrix_result = asyncio.run(
        lit_library.generate_matrix(
            project["id"],
            paper_ids=[paper_id],
            columns=columns,
            llm_fn=fake_llm,
        )
    )
    assert matrix_result["extraction_mode"] == "rcs_verified"
    assert matrix_result["verification_summary"] == {
        "total": 3,
        "verified": 2,
        "unverified": 1,
        "fulltext": 1,
        "abstract": 1,
    }
    cells = matrix_result["matrix"]["rows"][0]["cells"]
    assert cells["核心方法/模型"]["quote_verified"] is True
    assert cells["核心方法/模型"]["page_number"] == 2
    assert cells["核心方法/模型"]["source_scope"] == "fulltext"
    assert cells["表征/数据集"]["quote_verified"] is True
    assert cells["表征/数据集"]["page_number"] == 0
    assert cells["表征/数据集"]["source_scope"] == "abstract"
    assert cells["主要局限性"]["quote_verified"] is False
    assert cells["主要局限性"]["source_scope"] == "unverified"


def test_matrix_without_model_is_explicitly_honest_and_bibtex_is_valid():
    project = _new_project()
    result = _ingest(project["id"])

    async def no_model(_: str) -> str:
        return ""

    matrix_result = asyncio.run(
        lit_library.generate_matrix(project["id"], paper_ids=[result["paper"]["id"]], llm_fn=no_model)
    )
    assert matrix_result["requires_model"] is True
    assert matrix_result["extraction_mode"] == "requires_model"
    assert "需要配置可用大模型" in matrix_result["model_error"]

    bibtex = lit_library.export_bibtex(project["id"])
    assert bibtex.startswith("@article{Lin2024FeNC,")
    assert "title = {Fe-N-C catalytic degradation study}" in bibtex
    assert "doi = {10.1021/acscatal.4c01234}" in bibtex


def test_zotero_unavailable_is_graceful_and_local_only_blocks_collection(monkeypatch):
    project = _new_project()

    with pytest.raises(ValueError, match="SSRF"):
        lit_library._safe_download_url("http://127.0.0.1:8080/paper.pdf")

    class OfflineClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("Zotero is not running")

    monkeypatch.setattr(lit_library.httpx, "AsyncClient", OfflineClient)
    zotero = asyncio.run(lit_library.import_from_zotero(project["id"]))
    assert zotero["zotero_reachable"] is False
    assert zotero["imported"] == 0
    assert "自带项目文献库" in zotero["message"]

    cfg = config.AppConfig(default_workspace=str(Path(project["cwd"])))
    cfg.privacy.mode = "local_only"
    monkeypatch.setattr(lit_library, "load_config", lambda: cfg)
    collected = asyncio.run(
        lit_library.collect_to_library(project["id"], executor=object(), request={"query": "Fe-N-C"})
    )
    assert collected["privacy_blocked"] is True
    assert collected["stored"] == []


def test_library_rest_routes_expose_papers_chunks_query_matrices_and_bibtex():
    project = _new_project()
    result = _ingest(project["id"])
    paper_id = result["paper"]["id"]

    with TestClient(app) as client:
        base = f"/api/projects/{project['id']}/library"
        papers = client.get(f"{base}/papers")
        assert papers.status_code == 200
        assert papers.json()["papers"][0]["id"] == paper_id

        chunks = client.get(f"{base}/papers/{paper_id}/chunks")
        assert chunks.status_code == 200
        assert any(chunk["page_number"] == 2 for chunk in chunks.json()["chunks"])

        query = client.post(f"{base}/query", json={"query": "XPS Fe-N-C", "use_rcs": False})
        assert query.status_code == 200
        assert query.json()["mode"] == "bm25_only"

        matrices = client.get(f"{base}/matrices")
        assert matrices.status_code == 200

        bibtex = client.get(f"{base}/bibtex")
        assert bibtex.status_code == 200
        assert "@article{Lin2024FeNC" in bibtex.text
