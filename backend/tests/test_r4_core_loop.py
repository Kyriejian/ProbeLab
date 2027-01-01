"""Round 4 Track 4A comprehensive offline regression tests.

Covers:
1. 3 critical runtime bug fixes (_download_pdf real signature, /bib/search real signature, CJK PDF chunk search)
2. Literature library QA (zero 16-hex ID leak, structured citations, clean bm25_only, accurate fulltext_pages)
3. Map-Reduce concurrent literature matrix extraction with bounded per-paper context & provenance verification
4. Chat <-> Library / Hypotheses / Evidence closed-loop tools + harness `@` references + project_hub factual asset index
5. Real Anthropic SSE streaming + cross-chunk <think> state machine + EventBus queue=2000 & part_delta events
6. Paper Studio submission foundation (/bib/import-library, multi-pass LaTeX compilation, true LaTeX -> .docx export)
"""
from __future__ import annotations

import asyncio
import io
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image

from app import config, storage
from app.agents import (
    fulltext,
    harness,
    lit_library,
    literature,
    llm_client,
    paper_studio,
    project_hub,
    runtime,
)
from app.agents.llm_client import StreamingThinkParser, complete_chat
from app.agents.tools import ToolExecutor, tool_definitions
from app.config import ChatModelConfig, PrivacyConfig
from app.main import app
from app.sse.bus import EventBus, event_bus


def _make_cjk_pdf(page_texts: list[str]) -> bytes:
    """Create a genuine multi-page PDF with Type0 Identity-H + ToUnicode CMap for exact CJK extraction."""
    all_chars = sorted({ch for txt in page_texts for ch in txt})
    cmap_lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
        f"{len(all_chars)} beginbfchar",
    ]
    for ch in all_chars:
        code = ord(ch)
        cmap_lines.append(f"<{code:04X}> <{code:04X}>")
    cmap_lines += ["endbfchar", "endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    cmap_bytes = "\n".join(cmap_lines).encode("ascii")

    objects: dict[int, bytes] = {}
    page_ids: list[int] = []
    next_id = 6
    for txt in page_texts:
        pid = next_id
        cid = next_id + 1
        next_id += 2
        page_ids.append(pid)
        hex_str = "".join(f"{ord(c):04X}" for c in txt)
        stream = f"BT /F1 12 Tf 72 720 Td <{hex_str}> Tj ET\n".encode("ascii")
        objects[pid] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>"
        ).encode("ascii")
        objects[cid] = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objects[3] = (
        b"<< /Type /Font /Subtype /Type0 /BaseFont /SimSun /Encoding /Identity-H "
        b"/DescendantFonts [4 0 R] /ToUnicode 5 0 R >>"
    )
    objects[4] = (
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SimSun "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>"
    )
    objects[5] = f"<< /Length {len(cmap_bytes)} >>\nstream\n".encode("ascii") + cmap_bytes + b"\nendstream"

    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for oid in range(1, next_id):
        offsets.append(len(body))
        body.extend(f"{oid} 0 obj\n".encode("ascii"))
        body.extend(objects[oid])
        body.extend(b"\nendobj\n")
    xref_off = len(body)
    body.extend(f"xref\n0 {next_id}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        body.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    body.extend(
        f"trailer\n<< /Size {next_id} /Root 1 0 R >>\nstartxref\n{xref_off}\n%%EOF\n".encode("ascii")
    )
    return bytes(body)


def _make_ascii_pdf(page_texts: list[str]) -> bytes:
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    page_ids: list[int] = []
    next_id = 4
    for txt in page_texts:
        pid = next_id
        cid = next_id + 1
        next_id += 2
        page_ids.append(pid)
        esc = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET\n".encode("latin-1")
        objects[pid] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>"
        ).encode("ascii")
        objects[cid] = f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream"
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for oid in range(1, next_id):
        offsets.append(len(body))
        body.extend(f"{oid} 0 obj\n".encode("ascii"))
        body.extend(objects[oid])
        body.extend(b"\nendobj\n")
    xref_off = len(body)
    body.extend(f"xref\n0 {next_id}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        body.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    body.extend(
        f"trailer\n<< /Size {next_id} /Root 1 0 R >>\nstartxref\n{xref_off}\n%%EOF\n".encode("ascii")
    )
    return bytes(body)


def _new_project(name: str = "R4 Core Project") -> dict[str, Any]:
    return storage.create_project(name)


# ---- 1. Three Critical Runtime Bug Regressions ----


def test_bug1_download_pdf_calls_real_download_academic_pdf_signature_and_cleans_tempdir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bug 1: lit_library._download_pdf must pass dest_dir to fulltext.download_academic_pdf,
    read valid %PDF- bytes from returned path, support DOI fallback, and clean up temp dir."""
    sample_pdf = _make_ascii_pdf(["Page 1: Single-atom Fe-N4 catalysis.", "Page 2: Kinetics k_obs = 0.52 min-1."])
    seen_calls: list[tuple[str, Path]] = []

    orig_download = fulltext.download_academic_pdf

    async def fake_fetch_public_bytes(client, url, *, limit, max_redirects, accept):
        return sample_pdf, url, "application/pdf"

    async def fake_resolve_candidates(client, url_or_doi, *, unpaywall_email=None):
        return [("pdf", "https://arxiv.org/pdf/2401.12345.pdf")], []

    async def spy_download(url_or_doi: str, dest_dir: str | Path, **kwargs: Any) -> dict[str, Any]:
        seen_calls.append((url_or_doi, Path(dest_dir)))
        return await orig_download(url_or_doi, dest_dir, **kwargs)

    monkeypatch.setattr(fulltext, "validate_public_http_url", lambda u: u)
    monkeypatch.setattr(fulltext, "_fetch_public_bytes", fake_fetch_public_bytes)
    monkeypatch.setattr(fulltext, "_resolve_oa_candidates", fake_resolve_candidates)
    monkeypatch.setattr(fulltext, "download_academic_pdf", spy_download)

    # 1) Direct public URL
    raw_url = asyncio.run(lit_library._download_pdf("https://example.org/oa/paper.pdf"))
    assert raw_url.startswith(b"%PDF-")
    assert len(seen_calls) == 1
    assert seen_calls[0][0] == "https://example.org/oa/paper.pdf"
    assert not seen_calls[0][1].exists(), "Temporary download directory must be cleaned up after reading PDF"

    # 2) Bare DOI fallback via fetch_fulltext when oa_pdf_url is absent
    proj = _new_project("Bug1 DOI Fallback")
    paper = storage.upsert_project_paper(
        proj["id"],
        {
            "title": "DOI Only Open-Access Study",
            "authors": ["Chen X"],
            "year": 2025,
            "doi": "10.1021/acscatal.5c00001",
            "oa_pdf_url": "",
        },
    )
    res = asyncio.run(lit_library.fetch_fulltext(proj["id"], paper["id"]))
    assert res["ok"] is True
    assert res["page_count"] == 2
    assert res["paper"]["fulltext_status"] == "indexed"
    assert len(seen_calls) == 2
    assert seen_calls[1][0] == "10.1021/acscatal.5c00001"
    assert not seen_calls[1][1].exists()


def test_bug2_paper_bib_search_uses_real_literature_search_signature_and_respects_local_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bug 2: POST /api/papers/{id}/bib/search must invoke literature.search(executor, args_dict)
    and enforce privacy local_only blocking."""
    with TestClient(app) as client:
        proj = _new_project("Bug2 Bib Search")
        paper = client.post(
            "/api/papers",
            json={"project_id": proj["id"], "title": "Paper Studio Bib Fix", "venue_id": "acl-2027-arr"},
        ).json()["paper"]

        recorded: list[tuple[Any, dict[str, Any]]] = []

        async def fake_lit_search(executor: Any, args: dict[str, Any]) -> dict[str, Any]:
            assert isinstance(executor, ToolExecutor)
            assert isinstance(args, dict)
            recorded.append((executor, args))
            return {
                "query": args["query"],
                "counts": {"OpenAlex": 2},
                "warnings": [],
                "papers": [
                    {
                        "title": "Fe-N-C Single-Atom Catalysis for PMS Activation",
                        "authors": ["Wei Zhang", "Li Chen"],
                        "year": 2024,
                        "venue": "ACS Catalysis",
                        "doi": "10.1021/acscatal.4c00111",
                    },
                    {
                        "title": "Fe-N-C Dual-Site Synergistic Oxidation",
                        "authors": ["Wei Zhang"],
                        "year": 2024,
                        "venue": "Applied Catalysis B",
                        "doi": "10.1016/j.apcatb.2024.123456",
                    },
                ],
            }

        monkeypatch.setattr(literature, "search", fake_lit_search)

        resp = client.post(f"/api/papers/{paper['id']}/bib/search", json={"query": "Fe-N-C PMS", "limit": 5})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(recorded) == 1
        assert recorded[0][0].project_id == proj["id"]
        assert recorded[0][1]["query"] == "Fe-N-C PMS"
        assert recorded[0][1]["limit"] == 5
        assert len(body["papers"]) == 2
        keys = [p["cite_key"] for p in body["papers"]]
        assert len(set(keys)) == 2, "Returned cite keys must be deduplicated"
        assert "@article{" in body["papers"][0]["bibtex"]

        # Verify privacy.mode == local_only blocks online bib search with 403
        cfg = config.load_config()
        cfg.privacy = PrivacyConfig(mode="local_only")
        config.save_config(cfg)
        blocked = client.post(f"/api/papers/{paper['id']}/bib/search", json={"query": "Fe-N-C PMS"})
        assert blocked.status_code == 403
        assert len(recorded) == 1, "local_only must not call literature.search"


def test_bug3_chinese_pdf_ingest_and_cjk_phrase_search_hits_exact_pages() -> None:
    """Bug 3: Chinese PDFs indexed into paper_chunks must match Chinese phrases like
    '单原子铁', '过一硫酸盐', '高价铁氧' with exact page numbers."""
    proj = _new_project("Bug3 CJK Search")
    cjk_pdf = _make_cjk_pdf(
        [
            "摘要与引言：本研究构筑了高分散单原子铁催化剂用于难降解有机污染物去除。",
            "实验结果：该催化剂在中性条件下高效活化过一硫酸盐，双酚A表观速率常数提升四倍。",
            "机理表征：原位拉曼与探针实验证实高价铁氧物种主导了非自由基选择性氧化路径。",
        ]
    )
    ingested = asyncio.run(
        lit_library.ingest_local_pdf(
            proj["id"],
            cjk_pdf,
            "chinese_fe_sac.pdf",
            {
                "title": "单原子铁活化过一硫酸盐产生高价铁氧研究",
                "authors": ["林明", "陈华"],
                "year": 2025,
                "journal": "环境化学学报",
            },
        )
    )
    assert ingested["ok"] is True
    assert ingested["page_count"] == 3

    for phrase, expected_page in (
        ("单原子铁", 1),
        ("过一硫酸盐", 2),
        ("高价铁氧", 3),
    ):
        hits = storage.search_paper_chunks(proj["id"], phrase, limit=5)
        assert hits, f"Expected CJK phrase '{phrase}' to hit indexed Chinese PDF chunks"
        assert hits[0]["page_number"] == expected_page, f"Top hit for '{phrase}' should be page {expected_page}, got {hits[0]}"
        assert phrase in hits[0]["text"]


# ---- 2. Library QA (No Hex ID Leak, Citations, BM25 Cleanliness, fulltext_pages) & Map-Reduce Matrix ----


def test_query_library_no_hex_id_leak_structured_citations_and_clean_bm25_only() -> None:
    proj = _new_project("R4 Query Cleanliness")
    pdf = _make_ascii_pdf(
        [
            "Introduction: Iron single-atom catalysts activate peroxymonosulfate rapidly.",
            "Results: Operando Mossbauer spectroscopy verified Fe(IV)=O species with k_obs=0.49 min-1.",
        ]
    )
    ingested = asyncio.run(
        lit_library.ingest_local_pdf(
            proj["id"],
            pdf,
            "mossbauer.pdf",
            {
                "title": "Operando Mossbauer study of Fe(IV)=O",
                "authors": ["Lin A", "Wang B"],
                "year": 2024,
                "doi": "10.1021/acscatal.4c07777",
            },
        )
    )
    paper_id = ingested["paper"]["id"]

    # 1) bm25_only returns empty answer/synthesis (no repeated chunk wall) + clear warning + structured hits & citations
    bm25 = asyncio.run(lit_library.query_library(proj["id"], "Mossbauer Fe(IV)=O", use_rcs=False))
    assert bm25["mode"] == "bm25_only"
    assert bm25["answer"] == ""
    assert bm25["synthesis"] == ""
    assert bm25["warning"]
    assert bm25["hits"]
    assert bm25["citations"]
    cite0 = bm25["citations"][0]
    assert cite0["index"] == 1
    assert cite0["paper_id"] == paper_id
    assert cite0["label"] == "[Lin等, 2024, p.2]"
    assert cite0["year"] == 2024
    assert cite0["page_number"] == 2
    assert "Mossbauer" in cite0["exact_quote"]

    # 2) Even if LLM outputs raw 16-hex paper_id or chunk_id, query_library sanitizes both out completely
    target_chunk = next(c for c in bm25["chunks"] if c["page_number"] == 2)

    async def leaky_llm(_prompt: str) -> str:
        return json.dumps(
            {
                "answer": (
                    f"Operando spectroscopy confirmed Fe(IV)=O [{paper_id}, p.2] "
                    f"as also noted in {paper_id} and chunk [{target_chunk['id']}]."
                ),
                "scores": [{"chunk_id": target_chunk["id"], "score": 9.5, "evidence": "verified Fe(IV)=O species"}],
            }
        )

    rcs = asyncio.run(lit_library.query_library(proj["id"], "Mossbauer Fe(IV)=O", llm_fn=leaky_llm))
    assert rcs["mode"] == "rcs"
    assert paper_id not in rcs["answer"]
    assert target_chunk["id"] not in rcs["answer"]
    assert not re.search(r"\b[0-9a-f]{16}\b", rcs["answer"])
    assert "[Lin等, 2024, p.2]" in rcs["answer"]
    assert rcs["citations"] and rcs["citations"][0]["label"] == "[Lin等, 2024, p.2]"


def test_library_papers_fulltext_pages_counts_distinct_pages_not_raw_chunks() -> None:
    proj = _new_project("R4 Fulltext Pages Stat")
    paper = storage.upsert_project_paper(
        proj["id"],
        {
            "title": "Long Multi-Chunk Paper",
            "authors": ["Zhao Q"],
            "year": 2025,
            "abstract": "Short abstract.",
        },
    )
    # 5 fulltext chunks spanning only 2 distinct pages + 1 abstract chunk = 6 total chunks
    storage.replace_paper_chunks(
        proj["id"],
        paper["id"],
        [
            {"page_number": 1, "chunk_index": 0, "source_scope": "fulltext", "text": "Page 1 part A"},
            {"page_number": 1, "chunk_index": 1, "source_scope": "fulltext", "text": "Page 1 part B"},
            {"page_number": 1, "chunk_index": 2, "source_scope": "fulltext", "text": "Page 1 part C"},
            {"page_number": 2, "chunk_index": 0, "source_scope": "fulltext", "text": "Page 2 part A"},
            {"page_number": 2, "chunk_index": 1, "source_scope": "fulltext", "text": "Page 2 part B"},
            {"page_number": 0, "chunk_index": 0, "source_scope": "abstract", "text": "Short abstract."},
        ],
    )
    with TestClient(app) as client:
        resp = client.get(f"/api/projects/{proj['id']}/library/papers")
        assert resp.status_code == 200
        payload = resp.json()
        p0 = payload["papers"][0]
        assert p0["chunk_count"] == 6
        assert p0["fulltext_pages"] == 2
        assert payload["stats"]["chunk_count"] == 6
        assert payload["stats"]["fulltext_pages"] == 2


def test_generate_matrix_map_reduce_per_paper_bounded_context_and_provenance() -> None:
    proj = _new_project("R4 MapReduce Matrix")
    paper_ids: list[str] = []
    for idx in range(1, 4):
        p = storage.upsert_project_paper(
            proj["id"],
            {
                "title": f"Catalyst Paper {idx}",
                "authors": [f"Author{idx} A"],
                "year": 2023 + idx,
                "doi": f"10.1000/cat.{idx}",
                "abstract": f"Abstract of catalyst paper {idx}.",
            },
        )
        # 14 large chunks per paper so naive single-prompt concatenation would explode context
        chunks = [
            {
                "page_number": pg,
                "chunk_index": 0,
                "source_scope": "fulltext",
                "text": (
                    f"Paper {idx} Page {pg}: Fe-N4-C{idx} catalyst achieved k_obs={0.3 + idx * 0.1:.2f} min-1. "
                    + ("Filler experimental detail for context pressure test. " * 25)
                ),
            }
            for pg in range(1, 15)
        ]
        storage.replace_paper_chunks(proj["id"], p["id"], chunks)
        paper_ids.append(p["id"])

    prompts_seen: list[str] = []

    async def map_llm(prompt: str) -> str:
        prompts_seen.append(prompt)
        matched_ids = [pid for pid in paper_ids if pid in prompt]
        assert len(matched_ids) == 1, f"Each Map prompt must cover exactly 1 paper, saw {matched_ids}"
        assert len(prompt) < 10000, f"Per-paper Map prompt should stay bounded, got {len(prompt)} chars"
        pid = matched_ids[0]
        p_idx = paper_ids.index(pid) + 1
        return json.dumps(
            {
                "paper_id": pid,
                "cells": {
                    "研究体系/对象": {
                        "value": f"Fe-N4-C{p_idx}",
                        "page_number": 1,
                        "exact_quote": f"Fe-N4-C{p_idx} catalyst achieved k_obs={0.3 + p_idx * 0.1:.2f} min-1.",
                    },
                    "主要局限性": {
                        "value": "hallucinated limitation",
                        "page_number": 5,
                        "exact_quote": "This completely fabricated quote does not exist anywhere in the paper.",
                    },
                },
            },
            ensure_ascii=False,
        )

    res = asyncio.run(
        lit_library.generate_matrix(
            proj["id"],
            paper_ids=paper_ids,
            columns=["研究体系/对象", "主要局限性"],
            llm_fn=map_llm,
        )
    )
    assert res["ok"] is True
    assert len(prompts_seen) == 3, "Map stage must invoke LLM once per paper"
    assert res["verification_summary"]["total"] == 6
    assert res["verification_summary"]["verified"] == 3
    assert res["verification_summary"]["unverified"] == 3
    for row in res["matrix"]["rows"]:
        assert row["cells"]["研究体系/对象"]["quote_verified"] is True
        assert row["cells"]["研究体系/对象"]["source_scope"] == "fulltext"
        assert row["cells"]["主要局限性"]["quote_verified"] is False
        assert row["cells"]["主要局限性"]["source_scope"] == "unverified"


# ---- 3. Chat <-> Library / Hypotheses / Hub Context Loop ----


def test_tool_definitions_include_europepmc_s2_and_five_closed_loop_tools() -> None:
    names = {t["function"]["name"] for t in tool_definitions()}
    required = {
        "search_europepmc",
        "search_semantic_scholar",
        "search_project_library",
        "get_library_paper_pages",
        "import_papers_to_library",
        "list_project_hypotheses",
        "record_hypothesis_evidence",
    }
    assert required <= names


def test_closed_loop_library_and_hypothesis_tools_via_tool_executor() -> None:
    proj = _new_project("R4 Tool Loop")
    pid = proj["id"]
    executor = ToolExecutor(proj["cwd"], project_id=pid)

    # 1) import_papers_to_library (with deduplication)
    imp_out, imp_err, _ = asyncio.run(
        executor.execute(
            "import_papers_to_library",
            {
                "papers": [
                    {
                        "title": "Single-Atom Fe-N4 PMS Oxidation",
                        "authors": ["Lin A", "Zhou B"],
                        "year": 2024,
                        "venue": "ACS Catalysis",
                        "doi": "10.1021/acscatal.4c08888",
                        "abstract": "Single-atom Fe-N4 activates PMS via high-valent iron-oxo pathway.",
                    },
                    {
                        "title": "Single-Atom Fe-N4 PMS Oxidation",
                        "authors": ["Lin A", "Zhou B"],
                        "year": 2024,
                        "doi": "10.1021/acscatal.4c08888",
                        "abstract": "Duplicate DOI should deduplicate.",
                    },
                ]
            },
        )
    )
    assert imp_err is False
    imp_data = json.loads(imp_out)
    assert imp_data["ok"] is True
    assert imp_data["added"] == 1
    assert imp_data["updated"] == 1
    assert imp_data["library_count"] == 1

    # Ingest a 2-page PDF for fulltext search & page reading
    pdf = _make_cjk_pdf(["第一页：单原子铁配位环境。", "第二页：高价铁氧在pH 7下占主导。"])
    ing = asyncio.run(
        lit_library.ingest_local_pdf(
            pid,
            pdf,
            "cjk_loop.pdf",
            {"title": "单原子铁与高价铁氧机理", "authors": ["赵明"], "year": 2025},
        )
    )
    pdf_paper_id = ing["paper"]["id"]

    # 2) search_project_library
    srch_out, srch_err, _ = asyncio.run(
        executor.execute("search_project_library", {"query": "高价铁氧", "limit": 5})
    )
    assert srch_err is False
    srch_data = json.loads(srch_out)
    assert srch_data["ok"] is True
    assert srch_data["count"] >= 1
    assert srch_data["hits"][0]["paper_id"] == pdf_paper_id
    assert srch_data["hits"][0]["page_number"] == 2
    assert srch_data["citations"]

    # 3) get_library_paper_pages
    pg_out, pg_err, _ = asyncio.run(
        executor.execute("get_library_paper_pages", {"paper_id": pdf_paper_id, "pages": [2]})
    )
    assert pg_err is False
    pg_data = json.loads(pg_out)
    assert pg_data["ok"] is True
    assert len(pg_data["chunks"]) == 1
    assert pg_data["chunks"][0]["page_number"] == 2
    assert "高价铁氧" in pg_data["chunks"][0]["text"]

    # 4) list_project_hypotheses + 5) record_hypothesis_evidence across validated / falsified / inconclusive
    hyp = storage.create_research_hypothesis(
        pid,
        title="轴向P配位抑制酸性铁溶出假说",
        hypothesis_statement="Fe-N4-P1在pH 3.0循环中铁溶出降低50%以上。",
        novelty_verdict="novel_with_caveats",
    )
    list_out, list_err, _ = asyncio.run(executor.execute("list_project_hypotheses", {}))
    assert list_err is False
    list_data = json.loads(list_out)
    assert list_data["count"] == 1
    assert list_data["hypotheses"][0]["id"] == hyp["id"]

    for verdict in ("inconclusive", "falsified", "validated"):
        rec_out, rec_err, _ = asyncio.run(
            executor.execute(
                "record_hypothesis_evidence",
                {
                    "hypothesis_id": hyp["id"],
                    "verdict": verdict,
                    "summary": f"Observed {verdict} outcome in 5-cycle ICP-OES test.",
                    "metrics": {"fe_leaching_reduction_pct": 63.2, "cycles": 5},
                },
            )
        )
        assert rec_err is False, rec_out
        rec_data = json.loads(rec_out)
        assert rec_data["hypothesis"]["status"] == verdict
        assert rec_data["recorded_evidence"]["verdict"] == verdict

    persisted = storage.get_research_hypothesis(pid, hyp["id"])
    assert persisted is not None
    assert persisted["status"] == "validated"
    assert len(persisted["review_history"]) == 3
    assert len(persisted["falsification_test"]["evidence_records"]) == 3


def test_harness_at_references_library_paper_and_hypothesis() -> None:
    proj = _new_project("R4 Harness Refs")
    pid = proj["id"]
    pdf = _make_ascii_pdf(["Page 1: Axial phosphorus coordination stabilizes Fe-N4 sites."])
    paper = asyncio.run(
        lit_library.ingest_local_pdf(
            pid,
            pdf,
            "axial_p.pdf",
            {
                "title": "Axial P-Coordinated Fe-N4 Catalysts",
                "authors": ["Sun Y", "Li K"],
                "year": 2025,
                "doi": "10.1021/jacs.5c00009",
                "abstract": "Axial P improves acid stability.",
            },
        )
    )["paper"]
    hyp = storage.create_research_hypothesis(
        pid,
        title="轴向P配位抗酸假说",
        hypothesis_statement="轴向P配位提升酸性循环稳定性。",
        status="selected",
    )

    lp_refs = harness.search_references(project_id=pid, kind="library_paper", query="Axial")
    assert any(r["uri"] == f"probelab://library_paper/{paper['id']}" for r in lp_refs)

    hyp_refs = harness.search_references(project_id=pid, kind="hypothesis", query="轴向P")
    assert any(r["uri"] == f"probelab://hypothesis/{hyp['id']}" for r in hyp_refs)

    resolved_lp = harness.resolve_reference(f"probelab://library_paper/{paper['id']}", full=True)
    assert resolved_lp is not None
    assert "10.1021/jacs.5c00009" in resolved_lp["content"]
    assert "Axial phosphorus coordination" in resolved_lp["content"]

    resolved_hyp = harness.resolve_reference(f"probelab://hypothesis/{hyp['id']}", full=True)
    assert resolved_hyp is not None
    assert "轴向P配位提升酸性循环稳定性" in resolved_hyp["content"]

    rendered = harness.extract_and_render_references(
        f"请对比 @[Axial P](probelab://library_paper/{paper['id']}) 与 @[假说](probelab://hypothesis/{hyp['id']})"
    )
    assert "<referenced_objects>" in rendered
    assert "Axial P-Coordinated Fe-N4 Catalysts" in rendered
    assert "轴向P配位抗酸假说" in rendered


def test_project_hub_factual_asset_index_and_pipeline_stats_respect_human_gate() -> None:
    proj = _new_project("R4 Project Hub Index")
    pid = proj["id"]

    # Add unreviewed candidate knowledge card (must NEVER leak into context!)
    storage.upsert_knowledge_card(
        project_id=pid,
        card_type="verified_finding",
        title="Unreviewed Candidate Secret 99.9%",
        summary="Must stay quarantined.",
        status="candidate",
        review_state="pending",
        verification_source="auto_tool",
    )

    # Add factual assets: 2 indexed library papers, 1 selected hypothesis, 1 precedent check, 1 replication run
    for i in (1, 2):
        pdf = _make_ascii_pdf([f"Page 1 content for factual paper {i}."])
        asyncio.run(
            lit_library.ingest_local_pdf(
                pid,
                pdf,
                f"fact_{i}.pdf",
                {"title": f"Factual Asset Paper {i}", "year": 2024 + i, "doi": f"10.1000/fact.{i}"},
            )
        )
    hyp = storage.create_research_hypothesis(
        pid,
        title="Factual Selected Hypothesis",
        hypothesis_statement="Testing factual index propagation.",
        status="selected",
    )
    storage.save_precedent_check(
        pid,
        idea_text="Testing factual index propagation.",
        hypothesis_id=hyp["id"],
        novelty_verdict="novel_with_caveats",
        verdict_label="具有新意",
    )
    rep_conv = storage.create_conversation(project_id=pid, title="Replication Run Conversation")
    storage.upsert_replication_run(
        project_id=pid,
        conversation_id=rep_conv["id"],
        run_id="rep_r4_1",
        paper_ref="Penguins Replication Benchmark",
        method="pca",
        effective_method="pca",
        status="passed_exact",
    )

    ctx = project_hub.build_knowledge_context(pid, target="chat")
    assert ctx != "", "Context must include factual asset index when library/hypotheses/replications exist"
    assert "项目事实资产索引" in ctx
    assert "Factual Asset Paper 1" in ctx
    assert "Factual Selected Hypothesis" in ctx
    assert "Penguins Replication Benchmark" in ctx
    assert "Unreviewed Candidate Secret 99.9%" not in ctx, "Unreviewed candidate card must remain quarantined"

    # Toggle auto_inject_knowledge=False must still silence context completely
    storage.update_project_pipeline_record(pid, auto_inject_knowledge=False)
    assert project_hub.build_knowledge_context(pid, target="chat") == ""
    storage.update_project_pipeline_record(pid, auto_inject_knowledge=True)

    pipe = project_hub.compute_project_pipeline(pid)
    assert pipe["assets_summary"]["library_papers"] == 2
    assert pipe["assets_summary"]["library_fulltext_papers"] == 2
    assert pipe["assets_summary"]["hypotheses"] == 1
    assert pipe["assets_summary"]["precedent_checks"] == 1
    assert pipe["assets_summary"]["replication_runs"] == 1
    assert pipe["assets_summary"]["completed_replication_runs"] == 1
    stages = {s["id"]: s for s in pipe["stages"]}
    assert stages["ideation"]["status"] == "completed"
    assert stages["literature"]["status"] == "completed"
    assert stages["experiments"]["status"] == "completed"


# ---- 4. True Streaming SSE (Anthropic SSE + <think> State Machine + part_delta + Queue=2000) ----


def test_streaming_think_parser_and_openai_sse_never_leak_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    parser = StreamingThinkParser()
    chunks = ["前导 ", "<", "th", "ink>", "思考过程A ", "p < 0.05 ", "</th", "ink>", "最终答案 p < 0.01"]
    texts: list[str] = []
    reasons: list[str] = []
    for ch in chunks:
        t, r = parser.feed(ch)
        if t:
            texts.append(t)
        if r:
            reasons.append(r)
    t_tail, r_tail = parser.flush()
    if t_tail:
        texts.append(t_tail)
    if r_tail:
        reasons.append(r_tail)
    joined_t = "".join(texts)
    joined_r = "".join(reasons)
    assert "<think>" not in joined_t and "</think>" not in joined_t
    assert "思考过程A" not in joined_t
    assert "最终答案 p < 0.01" in joined_t
    assert "思考过程A p < 0.05" in joined_r

    # Verify OpenAI streaming path routes split <think> live to on_reasoning_delta and keeps on_text_delta clean
    sse_lines = [
        'data: {"choices":[{"delta":{"content":"<th"}}]}',
        'data: {"choices":[{"delta":{"content":"ink>internal step 1"}}]}',
        'data: {"choices":[{"delta":{"content":"</thi"}}]}',
        'data: {"choices":[{"delta":{"content":"nk>Clean scientific answer."}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
        "data: [DONE]",
    ]

    class FakeStreamResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            for ln in sse_lines:
                yield ln

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, **kwargs):
            return FakeStreamResponse()

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", FakeAsyncClient)

    streamed_text: list[str] = []
    streamed_reason: list[str] = []

    async def _run() -> Any:
        cfg = ChatModelConfig(
            provider_type="openai",
            base_url="https://api.example.invalid/v1",
            api_key="sk-test-key",
            model="deepseek-r1",
        )
        return await complete_chat(
            cfg=cfg,
            messages=[{"role": "user", "content": "Explain kinetics."}],
            on_text_delta=lambda d: asyncio.sleep(0, result=streamed_text.append(d)),
            on_reasoning_delta=lambda d: asyncio.sleep(0, result=streamed_reason.append(d)),
            stream=True,
            privacy_override=PrivacyConfig(mode="off"),
        )

    resp = asyncio.run(_run())
    assert "<think>" not in "".join(streamed_text)
    assert "</think>" not in "".join(streamed_text)
    assert "internal step 1" not in "".join(streamed_text)
    assert "".join(streamed_text) == "Clean scientific answer."
    assert "".join(streamed_reason) == "internal step 1"
    assert resp.text == "Clean scientific answer."
    assert resp.reasoning == "internal step 1"


def test_anthropic_sse_streaming_and_bus_part_delta_and_queue_capacity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Anthropic Messages API SSE parsing (thinking_delta, text_delta, input_json_delta,
    message_stop), EventBus QUEUE_MAXSIZE=2000, and runtime part_delta + backward-compatible part events."""
    assert EventBus.QUEUE_MAXSIZE == 2000

    captured_requests: list[dict[str, Any]] = []
    anthropic_sse = [
        "event: message_start",
        'data: {"type":"message_start","message":{"id":"msg_1","usage":{"input_tokens":42}}}',
        "event: content_block_start",
        'data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}}',
        "event: content_block_delta",
        'data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"Checking Fe-N4 kinetics."}}',
        "event: content_block_stop",
        'data: {"type":"content_block_stop","index":0}',
        "event: content_block_start",
        'data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}',
        "event: content_block_delta",
        'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"Confirmed "}}',
        "event: content_block_delta",
        'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"k_obs = 0.46 min-1."}}',
        "event: content_block_stop",
        'data: {"type":"content_block_stop","index":1}',
        "event: content_block_start",
        'data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"toolu_1","name":"search_project_library","input":{}}}',
        "event: content_block_delta",
        'data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"query\\": "}}',
        "event: content_block_delta",
        'data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"\\"Fe-N4\\"}"}}',
        "event: content_block_stop",
        'data: {"type":"content_block_stop","index":2}',
        "event: message_delta",
        'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":28}}',
        "event: message_stop",
        'data: {"type":"message_stop"}',
    ]

    class FakeAnthropicStream:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            for ln in anthropic_sse:
                yield ln

    class FakeAnthropicClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, **kwargs):
            captured_requests.append({"method": method, "url": url, "json": kwargs.get("json")})
            return FakeAnthropicStream()

    monkeypatch.setattr(llm_client.httpx, "AsyncClient", FakeAnthropicClient)

    text_deltas: list[str] = []
    reason_deltas: list[str] = []

    async def _call_anthropic():
        cfg = ChatModelConfig(
            provider_type="anthropic",
            base_url="https://api.anthropic.com",
            api_key="sk-ant-test",
            model="claude-3-7-sonnet",
        )
        return await complete_chat(
            cfg=cfg,
            messages=[{"role": "user", "content": "Check library"}],
            on_text_delta=lambda d: asyncio.sleep(0, result=text_deltas.append(d)),
            on_reasoning_delta=lambda d: asyncio.sleep(0, result=reason_deltas.append(d)),
            stream=True,
            privacy_override=PrivacyConfig(mode="off"),
        )

    res = asyncio.run(_call_anthropic())
    assert captured_requests and captured_requests[0]["json"]["stream"] is True
    assert reason_deltas == ["Checking Fe-N4 kinetics."]
    assert text_deltas == ["Confirmed ", "k_obs = 0.46 min-1."]
    assert res.text == "Confirmed k_obs = 0.46 min-1."
    assert res.reasoning == "Checking Fe-N4 kinetics."
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].id == "toolu_1"
    assert res.tool_calls[0].name == "search_project_library"
    assert res.tool_calls[0].arguments == {"query": "Fe-N4"}
    assert res.usage["prompt_tokens"] == 42
    assert res.usage["completion_tokens"] == 28

    # Test runtime._run_react_loop emits part_delta + backward-compatible part events + uses stream=True for Anthropic
    proj = _new_project("R4 Runtime Stream")
    conv = storage.create_conversation(project_id=proj["id"], title="Anthropic Stream Test")
    msg = storage.add_message(conv["id"], "assistant", "", parts=[])
    cfg = config.load_config()
    cfg.chat = ChatModelConfig(
        provider_type="anthropic",
        base_url="https://api.anthropic.com",
        api_key="sk-ant-test",
        model="claude-3-7-sonnet",
    )
    config.save_config(cfg)

    stream_flags: list[bool] = []

    async def fake_complete_chat(*, on_text_delta=None, on_reasoning_delta=None, stream=True, **kwargs):
        stream_flags.append(bool(stream))
        if on_reasoning_delta:
            await on_reasoning_delta("Plan step")
        if on_text_delta:
            await on_text_delta("Final ")
            await on_text_delta("answer.")
        return llm_client.LLMResponse(text="Final answer.", reasoning="Plan step", finish_reason="end_turn")

    monkeypatch.setattr(runtime, "complete_chat", fake_complete_chat)

    async def _run_react_and_collect():
        frames: list[dict[str, Any]] = []
        sub_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=EventBus.QUEUE_MAXSIZE)
        event_bus._subscribers.setdefault(conv["id"], set()).add(sub_q)
        state = event_bus.start_run(conv["id"], "run_r4_sse", msg["id"])
        try:
            executor = ToolExecutor(conv["cwd"], project_id=proj["id"])
            answer = await runtime._run_react_loop(
                conversation_id=conv["id"],
                run_state=state,
                system_prompt="Be concise.",
                messages=[{"role": "user", "content": "Hi"}],
                executor=executor,
                max_turns=2,
            )
            while not sub_q.empty():
                frames.append(sub_q.get_nowait())
            return answer, frames
        finally:
            event_bus.finish_run(conv["id"], status="completed")
            event_bus._subscribers.get(conv["id"], set()).discard(sub_q)

    ans, frames = asyncio.run(_run_react_and_collect())
    assert ans == "Final answer."
    assert stream_flags == [True], "Anthropic must use stream=True in interactive runtime"
    delta_frames = [f for f in frames if f.get("t") == "part_delta"]
    part_frames = [f for f in frames if f.get("t") == "part"]
    assert any(f["field"] == "reasoning" and f["delta"] == "Plan step" for f in delta_frames)
    assert any(f["field"] == "text" and f["delta"] == "Final " for f in delta_frames)
    assert any(f["field"] == "text" and f["delta"] == "answer." for f in delta_frames)
    assert any(f["part"]["type"] == "text" and f["part"]["text"] == "Final answer." for f in part_frames)


# ---- 5. Paper Studio Submission Foundation ----


def test_paper_studio_import_library_bibtex_deduplicates_and_merges() -> None:
    with TestClient(app) as client:
        proj = _new_project("R4 Bib Import")
        pid = proj["id"]
        p1 = storage.upsert_project_paper(
            pid,
            {
                "title": "Fe-N-C Single Atom Catalyst Study",
                "authors": ["Lin A", "Wang B"],
                "year": 2024,
                "journal": "ACS Catalysis",
                "doi": "10.1021/acscatal.4c01111",
                "bibtex_key": "Lin2024FeNC",
            },
        )
        p2 = storage.upsert_project_paper(
            pid,
            {
                "title": "High-Valent Iron-Oxo Nonradical Oxidation",
                "authors": ["Chen X"],
                "year": 2025,
                "journal": "Environmental Science & Technology",
                "doi": "10.1021/acs.est.5c02222",
            },
        )
        paper = client.post(
            "/api/papers",
            json={
                "project_id": pid,
                "title": "Manuscript With Library Bib",
                "venue_id": "jacs-2027",
                "references_bib": "@article{Lin2024FeNC,\n  title = {{Fe-N-C Single Atom Catalyst Study}},\n  author = {Lin A and Wang B},\n  year = {2024},\n  doi = {10.1021/acscatal.4c01111},\n}\n",
            },
        ).json()["paper"]

        # First import: p1 already exists by DOI, so only p2 is imported
        resp1 = client.post(f"/api/papers/{paper['id']}/bib/import-library", json={})
        assert resp1.status_code == 200, resp1.text
        body1 = resp1.json()
        assert body1["ok"] is True
        assert body1["imported"] == 1
        assert body1["total_entries"] == 2
        assert "Lin2024FeNC" in body1["bib_keys"]
        assert len(body1["bib_keys"]) == 2
        assert "10.1021/acs.est.5c02222" in body1["references_bib"]

        # Second import: idempotent, 0 new duplicates
        resp2 = client.post(f"/api/papers/{paper['id']}/bib/import-library", json={"paper_ids": [p1["id"], p2["id"]]})
        assert resp2.status_code == 200
        body2 = resp2.json()
        assert body2["imported"] == 0
        assert body2["total_entries"] == 2


def test_paper_studio_compile_latex_multipass_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    proj = _new_project("R4 LaTeX Compile")
    paper = storage.create_paper_project(
        project_id=proj["id"],
        title="Multi-Pass Compile Study",
        venue_id="acl-2027-arr",
        manuscript_tex="\\documentclass{article}\n\\begin{document}\nHello \\cite{Ref1}.\n\\bibliography{references}\n\\end{document}\n",
        references_bib="@article{Ref1,\n  title = {{Ref 1}},\n  author = {Doe J},\n  year = {2024},\n}\n",
    )

    commands_recorded: list[list[str]] = []

    def fake_run(cmd, cwd=None, **kwargs):
        commands_recorded.append(list(cmd))
        # Simulate main.pdf creation on pdflatex calls
        if "pdflatex" in Path(cmd[0]).name.lower() and cwd:
            (Path(cwd) / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        return SimpleNamespace(returncode=0, stdout="Output written on main.pdf.", stderr="")

    monkeypatch.setattr(paper_studio.subprocess, "run", fake_run)

    # Case A: references.bib + bibtex available -> pdflatex -> bibtex -> pdflatex -> pdflatex
    monkeypatch.setattr(
        paper_studio.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"pdflatex", "bibtex"} else None,
    )
    res_with_bib = paper_studio.compile_paper_latex(paper)
    assert res_with_bib["compiled"] is True
    assert [Path(c[0]).name for c in commands_recorded] == ["pdflatex", "bibtex", "pdflatex", "pdflatex"]
    assert commands_recorded[1][1] == "main"

    # Case B: bibtex unavailable -> 2x pdflatex to resolve cross-references
    commands_recorded.clear()
    monkeypatch.setattr(
        paper_studio.shutil,
        "which",
        lambda name: "/usr/bin/pdflatex" if name == "pdflatex" else None,
    )
    res_no_bib = paper_studio.compile_paper_latex(paper)
    assert res_no_bib["compiled"] is True
    assert [Path(c[0]).name for c in commands_recorded] == ["pdflatex", "pdflatex"]

    # Case C: bibtex available but manuscript has no citations/bibliography -> 2x pdflatex
    commands_recorded.clear()
    monkeypatch.setattr(
        paper_studio.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"pdflatex", "bibtex"} else None,
    )
    no_cite_paper = {
        **paper,
        "manuscript_tex": "\\documentclass{article}\n\\begin{document}\nNo citations here.\n\\end{document}\n",
    }
    res_no_cite = paper_studio.compile_paper_latex(no_cite_paper)
    assert res_no_cite["compiled"] is True
    assert [Path(c[0]).name for c in commands_recorded] == ["pdflatex", "pdflatex"]


def test_paper_studio_export_docx_has_sections_figure_table_refs_and_zero_raw_latex() -> None:
    with TestClient(app) as client:
        proj = _new_project("R4 Export DOCX")
        paper = client.post(
            "/api/papers",
            json={
                "project_id": proj["id"],
                "title": "Single-Atom Fe-N4 Catalysis for Water Purification",
                "venue_id": "jacs-2027",
                "authors": "Alice Lin and Bob Wang",
            },
        ).json()["paper"]

        # Upload a real PNG figure into the paper workspace
        img_buf = io.BytesIO()
        Image.new("RGB", (600, 400), color=(24, 96, 152)).save(img_buf, format="PNG")
        fig_resp = client.post(
            f"/api/papers/{paper['id']}/figures",
            files={"file": ("kinetics_plot.png", img_buf.getvalue(), "image/png")},
            data={"title": "Degradation Kinetics", "caption": "Bisphenol A removal over Fe-N4 catalysts."},
        )
        assert fig_resp.status_code == 200
        fig = fig_resp.json()["figure"]

        tex = rf"""\documentclass[11pt,twocolumn]{{article}}
\usepackage[utf8]{{inputenc}}
\usepackage{{amsmath,amssymb,graphicx,booktabs}}
\title{{Single-Atom Fe-N4 Catalysis for Water Purification}}
\author{{Alice Lin and Bob Wang}}
\date{{}}

\begin{{document}}
\maketitle

\begin{{abstract}}
We demonstrate that \textbf{{axial P-coordinated Fe-N4}} activates peroxymonosulfate with $k_{{obs}} = 0.48\text{{ min}}^{{-1}}$ and achieves 99.2\% removal \cite{{Lin2024FeNC, Wang2025PMS}}.
\end{{abstract}}

\section{{Introduction}}
Prior catalysts suffer from leaching \cite{{Lin2024FeNC}}. Our main contributions are:
\begin{{itemize}}
  \item Synthesis of \emph{{atomically dispersed}} Fe-N4-P1 sites.
  \item Direct spectroscopic identification of high-valent iron-oxo intermediates.
\end{{itemize}}

\subsection{{Kinetic Model}}
The apparent rate equation follows:
\begin{{equation}}
\frac{{dC}}{{dt}} = -k_{{obs}} \cdot C \quad (\alpha = 0.05)
\end{{equation}}

\subsubsection{{Experimental Protocol}}
\begin{{enumerate}}
  \item Disperse 10 mg catalyst in 50 mL solution.
  \item Add 0.5 mM peroxymonosulfate and sample periodically.
\end{{enumerate}}

\section{{Results and Discussion}}
As illustrated in Figure~\ref{{{fig['label']}}} and Table~\ref{{tab:perf}}, Fe-N4-P1 outperforms the baseline \cite{{Wang2025PMS}}.
\begin{{quote}}
High-valent Fe(IV)=O dominates the selective oxidation pathway.
\end{{quote}}

\begin{{figure}}[t]
  \centering
  \includegraphics[width=0.95\linewidth]{{{fig['file_path']}}}
  \caption{{Kinetics of bisphenol A degradation over \textbf{{Fe-N4-P1}} compared with Fe-N4.}}
  \label{{{fig['label']}}}
\end{{figure}}

\begin{{table}}[t]
  \centering
  \caption{{Catalytic performance comparison across acidic cycles.}}
  \label{{tab:perf}}
  \begin{{tabular}}{{lcc}}
    \toprule
    Catalyst & Rate Constant ($k_{{obs}}$) & Fe Leaching (\%) \\
    \midrule
    Fe-N4 & 0.21 & 8.4 \\
    Fe-N4-P1 & 0.48 & 2.1 \\
    \bottomrule
  \end{{tabular}}
\end{{table}}

\bibliographystyle{{plain}}
\bibliography{{references}}
\end{{document}}
"""
        bib = """@article{Lin2024FeNC,
  title = {{Fe-N-C Single-Atom Catalysis for PMS Activation}},
  author = {Lin, Alice and Zhou, Ming},
  journal = {ACS Catalysis},
  year = {2024},
  doi = {10.1021/acscatal.4c01111},
}

@article{Wang2025PMS,
  title = {{High-Valent Iron-Oxo Intermediates in Nonradical Oxidation}},
  author = {Wang, Bob},
  journal = {Environmental Science & Technology},
  year = {2025},
  doi = {10.1021/acs.est.5c02222},
}
"""
        patch_r = client.patch(
            f"/api/papers/{paper['id']}",
            json={"manuscript_tex": tex, "references_bib": bib},
        )
        assert patch_r.status_code == 200

        export_resp = client.post(f"/api/papers/{paper['id']}/export-docx")
        assert export_resp.status_code == 200, export_resp.text
        assert "wordprocessingml.document" in export_resp.headers.get("content-type", "")
        assert export_resp.content[:2] == b"PK", "DOCX must be a valid OOXML ZIP archive"

        doc = Document(io.BytesIO(export_resp.content))
        all_paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        table_texts = [cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells]
        full_text = "\n".join(all_paragraphs + table_texts)

        # Structural assertions: headings, figure, table, citations, references
        assert "Single-Atom Fe-N4 Catalysis for Water Purification" in full_text
        assert "Abstract" in all_paragraphs
        assert "Introduction" in all_paragraphs
        assert "Kinetic Model" in all_paragraphs
        assert "Experimental Protocol" in all_paragraphs
        assert "Results and Discussion" in all_paragraphs
        assert "References" in all_paragraphs
        assert len(doc.inline_shapes) == 1, "DOCX must embed the local figure image"
        assert any("Figure 1." in p and "Fe-N4-P1" in p for p in all_paragraphs)
        assert len(doc.tables) == 1, "DOCX must render real Word table from tabular environment"
        assert "Fe-N4-P1" in table_texts and "0.48" in table_texts
        assert "[1, 2]" in full_text
        assert "[1] Lin, Alice and Zhou, Ming (2024)." in full_text
        assert "[2] Wang, Bob (2025)." in full_text
        assert "Figure 1" in full_text and "Table 1" in full_text

        # Strict zero-raw-LaTeX assertion
        assert "High-valent Fe(IV)=O dominates the selective oxidation pathway." in full_text
        assert "quote" not in full_text.lower()
        forbidden_latex = (
            "\\documentclass",
            "\\usepackage",
            "\\section{",
            "\\subsection{",
            "\\subsubsection{",
            "\\begin{figure}",
            "\\end{figure}",
            "\\begin{table}",
            "\\begin{tabular}",
            "\\begin{quote}",
            "\\end{quote}",
            "\\begin{document}",
            "\\end{document}",
            "\\includegraphics",
            "\\cite{",
            "\\maketitle",
            "\\toprule",
            "\\midrule",
            "\\bottomrule",
        )
        for token in forbidden_latex:
            assert token not in full_text, f"Raw LaTeX token leaked into DOCX: {token}\n{full_text}"
