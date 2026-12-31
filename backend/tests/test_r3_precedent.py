"""Round 3 Track 3A offline unit tests: library-grounded research gap extraction
and FutureHouse Owl-style mandatory precedent checker."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app import config, storage
from app.agents import lit_library, precedent
from app.agents.tools import ToolExecutor


def _pdf_text(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return ("BT /F1 12 Tf 72 720 Td (" + escaped + ") Tj ET\n").encode("latin-1")


def _make_three_page_pdf(page_texts: list[str] | None = None) -> bytes:
    pages = page_texts or [
        "Abstract: Fe-N-C single-atom catalyst for peroxymonosulfate degradation of bisphenol A. DOI: 10.1021/acscatal.4c01234.",
        "Results: XPS analysis confirmed Fe-N4 active sites and singlet oxygen pathway with k=0.45 min-1.",
        "Limitations: Fe leaching and catalyst deactivation occurred after three cycles; the GNN baseline overfit on small datasets.",
    ]
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R 6 0 R 9 0 R] /Count 3 >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    for page_id, content_id, text in zip((3, 6, 9), (5, 8, 11), pages):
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


def _new_project(name: str = "Track 3A Test Project") -> dict[str, str]:
    return storage.create_project(name)


def _ingest_sample_paper(project_id: str) -> dict:
    return asyncio.run(
        lit_library.ingest_local_pdf(
            project_id,
            _make_three_page_pdf(),
            "fe-nc-pms-study.pdf",
            {
                "title": "Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
                "authors": ["Lin A", "Wang B"],
                "year": 2024,
                "journal": "Applied Catalysis B",
                "doi": "10.1021/acscatal.4c01234",
                "abstract": "Atomically dispersed Fe-N-C single-atom catalyst activates peroxymonosulfate for bisphenol A degradation via singlet oxygen.",
            },
        )
    )


def _set_privacy_mode(mode: str) -> None:
    cfg = config.load_config()
    cfg.privacy.mode = mode
    config.save_config(cfg)


# ---------------------------------------------------------------------------
# 1. Research Gap Extraction tests
# ---------------------------------------------------------------------------


def test_extract_gaps_empty_library_returns_honest_requires_library():
    project = _new_project("Empty Library Project")
    res = asyncio.run(precedent.extract_research_gaps(project["id"], topic="Fe-N-C catalysis"))
    assert res == {
        "ok": False,
        "requires_library": True,
        "requires_model": False,
        "mode": "empty_library",
        "warning": "当前项目文献库为空，请先自动检索建库或上传本地 PDF 后再挖掘研究空白。",
        "gaps": [],
    }


def test_extract_gaps_llm_verifies_real_pages_and_flags_fabricated_quotes():
    project = _new_project("Gap Verification Project")
    ingested = _ingest_sample_paper(project["id"])
    paper_id = ingested["paper"]["id"]

    async def fake_llm(prompt: str) -> str:
        assert paper_id in prompt
        return json.dumps(
            {
                "gaps": [
                    {
                        "id": "gap_real_stability",
                        "title": "Fe 浸出与循环失活瓶颈",
                        "gap_type": "limitation",
                        "description": "现有 Fe-N4 活性位点在多轮氧化循环中发生金属浸出与失活，且小样本 GNN 存在过拟合风险。",
                        "evidence_anchors": [
                            {
                                "paper_id": paper_id,
                                "value": "XPS confirmed Fe-N4 active sites",
                                "exact_quote": "XPS analysis confirmed Fe-N4 active sites and singlet oxygen pathway",
                            },
                            {
                                "paper_id": paper_id,
                                "value": "Leaching and deactivation limitation",
                                "exact_quote": "Fe leaching and catalyst deactivation occurred after three cycles",
                            },
                        ],
                        "suggested_angle": "通过配位微环境调控抑制 Fe 浸出并引入外部跨体系数据集验证 GNN 泛化性。",
                    },
                    {
                        "id": "gap_fabricated_check",
                        "title": "含伪造引文的测试空白",
                        "gap_type": "methodology",
                        "description": "测试反校验器对编造原句的拦截能力。",
                        "evidence_anchors": [
                            {
                                "paper_id": paper_id,
                                "value": "Fabricated claim",
                                "exact_quote": "Superconducting quantum gravity completely eliminated metal leaching at 900 Kelvin.",
                            }
                        ],
                        "suggested_angle": "核验未通过的证据不应直接采信。",
                    },
                ]
            },
            ensure_ascii=False,
        )

    res = asyncio.run(
        precedent.extract_research_gaps(
            project["id"],
            topic="Fe-N-C catalyst stability",
            max_gaps=5,
            llm_fn=fake_llm,
        )
    )
    assert res["ok"] is True
    assert res["requires_library"] is False
    assert res["requires_model"] is False
    assert res["mode"] == "llm_verified"
    assert len(res["gaps"]) == 2

    gap1_anchors = res["gaps"][0]["evidence_anchors"]
    assert len(gap1_anchors) == 2
    assert gap1_anchors[0]["quote_verified"] is True
    assert gap1_anchors[0]["page_number"] == 2
    assert gap1_anchors[0]["source_scope"] == "fulltext"
    assert gap1_anchors[0]["match_score"] >= 0.72
    assert gap1_anchors[0]["doi"] == "10.1021/acscatal.4c01234"
    assert gap1_anchors[0]["year"] == 2024
    assert "Fe-N-C" in gap1_anchors[0]["title"]

    assert gap1_anchors[1]["quote_verified"] is True
    assert gap1_anchors[1]["page_number"] == 3
    assert gap1_anchors[1]["source_scope"] == "fulltext"

    fab_anchor = res["gaps"][1]["evidence_anchors"][0]
    assert fab_anchor["quote_verified"] is False
    assert fab_anchor["source_scope"] == "unverified"
    assert fab_anchor["page_number"] is None
    assert fab_anchor["match_score"] == 0.0
    assert res["verification_summary"]["verified"] == 2
    assert res["verification_summary"]["unverified"] == 1


def test_extract_gaps_without_model_returns_only_verified_limitation_excerpts():
    project = _new_project("No Model Gap Project")
    ingested = _ingest_sample_paper(project["id"])
    paper_id = ingested["paper"]["id"]

    # Seed a literature matrix with a verified 主要局限性 cell
    verified_cell = lit_library.verify_cell_provenance(
        project["id"],
        paper_id,
        {
            "value": "循环失活与小样本过拟合",
            "exact_quote": "Fe leaching and catalyst deactivation occurred after three cycles",
        },
    )
    assert verified_cell["quote_verified"] is True
    storage.save_literature_matrix(
        project["id"],
        "文献对比矩阵",
        ["主要局限性"],
        [{"paper_id": paper_id, "cells": {"主要局限性": verified_cell}}],
        {"total": 1, "verified": 1, "unverified": 0},
        "rcs_verified",
    )

    # Ensure no chat API key is configured (cloud default URL with empty key -> no model)
    cfg = config.load_config()
    cfg.chat.api_key = ""
    cfg.chat.base_url = "https://api.openai.com/v1"
    config.save_config(cfg)

    res = asyncio.run(precedent.extract_research_gaps(project["id"], topic="Fe leaching"))
    assert res["ok"] is True
    assert res["requires_library"] is False
    assert res["requires_model"] is True
    assert res["mode"] == "matrix_limitations_only"
    assert "需要配置可用大模型" in res["model_error"]
    assert len(res["gaps"]) >= 1
    for gap in res["gaps"]:
        assert gap["gap_type"] == "limitation"
        assert gap["suggested_angle"] == ""
        assert gap["evidence_anchors"]
        for anchor in gap["evidence_anchors"]:
            assert anchor["quote_verified"] is True
            assert anchor["source_scope"] == "fulltext"
            assert anchor["page_number"] == 3


# ---------------------------------------------------------------------------
# 2. Facet Decomposition & Bilingual Query Translation tests
# ---------------------------------------------------------------------------


def test_decompose_chinese_materials_idea_produces_english_queries():
    facets = precedent.decompose_idea_facets("单原子铁催化剂活化过一硫酸盐降解抗生素")
    assert facets["core_system"]
    assert facets["method_or_mechanism"]
    assert facets["target_task"]
    assert facets["keywords"]
    assert 2 <= len(facets["queries_used"]) <= 3

    joined_queries = " | ".join(facets["queries_used"]).casefold()
    assert "single atom" in joined_queries
    assert "peroxymonosulfate" in joined_queries
    assert "degradation" in joined_queries
    assert "antibiotic" in joined_queries

    facets_mof = precedent.decompose_idea_facets("基于金属有机框架的压电光催化析氢体系")
    joined_mof = " | ".join(facets_mof["queries_used"]).casefold()
    assert "mof" in joined_mof
    assert "hydrogen evolution" in joined_mof


# ---------------------------------------------------------------------------
# 3. Owl-style Precedent Checker tests
# ---------------------------------------------------------------------------


def test_check_precedent_mature_idea_detects_duplicate_collision(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("Collision Test Project")

    async def fake_search(_executor, args):
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 3, "PubMed": 1},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "Atomically dispersed Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
                    "authors": ["Zhang Wei", "Li Hua"],
                    "year": 2023,
                    "venue": "Environmental Science & Technology",
                    "doi": "10.1021/acs.est.3c00111",
                    "url": "https://doi.org/10.1021/acs.est.3c00111",
                    "openalex_id": "W430000001",
                    "sources": ["OpenAlex", "PubMed"],
                    "abstract": "Fe-N-C single-atom catalysts activate peroxymonosulfate (PMS) via singlet oxygen for rapid bisphenol A (BPA) degradation in wastewater.",
                },
                {
                    "title": "Co-N-C single-atom catalyst for peroxymonosulfate activation and tetracycline removal",
                    "authors": ["Chen Ming"],
                    "year": 2022,
                    "venue": "Applied Catalysis B",
                    "doi": "10.1016/j.apcatb.2022.121000",
                    "url": "https://doi.org/10.1016/j.apcatb.2022.121000",
                    "openalex_id": "W430000002",
                    "sources": ["OpenAlex"],
                    "abstract": "Cobalt single-atom sites activate PMS for antibiotic degradation.",
                },
                {
                    "title": "Biochar-supported Fenton-like oxidation of organic dyes",
                    "authors": ["Sun Q"],
                    "year": 2021,
                    "venue": "Water Research",
                    "doi": "10.1016/j.watres.2021.117000",
                    "url": "https://doi.org/10.1016/j.watres.2021.117000",
                    "openalex_id": "W430000003",
                    "sources": ["OpenAlex"],
                    "abstract": "Porous biochar catalysts activate hydrogen peroxide for dye removal.",
                },
            ],
        }

    monkeypatch.setattr(precedent.literature, "search", fake_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
            title="Fe-N-C/PMS bisphenol A degradation",
        )
    )
    assert res["ok"] is True
    assert res["project_id"] == project["id"]
    assert res["hypothesis_id"] == ""
    assert res["mode"] == "deterministic_retrieval"
    assert res["local_only"] is False
    assert res["novelty_verdict"] == "likely_duplicate"
    assert res["verdict_label"] == "疑似撞车"
    assert res["confidence"] >= 0.72
    assert len(res["precedents"]) == 3
    top = res["precedents"][0]
    assert top["doi"] == "10.1021/acs.est.3c00111"
    assert top["source_origin"] == "external"
    assert top["overlap_score"] >= 0.78
    assert len(top["matched_terms"]) >= 3
    assert set(top["comparison"].keys()) == {"system_overlap", "method_overlap", "key_difference"}
    assert set(res["decomposed_facets"].keys()) == {
        "core_system",
        "method_or_mechanism",
        "target_task",
        "keywords",
    }
    assert res["queries_used"]
    assert "OpenAlex" in res["sources_checked"]


def test_check_precedent_chinese_idea_matches_english_prior_art(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("Crosslingual Collision Project")

    seen_queries: list[str] = []

    async def fake_search(_executor, args):
        seen_queries.append(args["query"])
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 1},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "Single-atom Fe catalyst activating peroxymonosulfate for efficient antibiotic degradation",
                    "authors": ["Zhao K"],
                    "year": 2024,
                    "venue": "Journal of Hazardous Materials",
                    "doi": "10.1016/j.jhazmat.2024.133000",
                    "url": "https://doi.org/10.1016/j.jhazmat.2024.133000",
                    "openalex_id": "W440000101",
                    "sources": ["OpenAlex"],
                    "abstract": "Atomically dispersed Fe single-atom catalysts activate peroxymonosulfate to degrade tetracycline antibiotics.",
                }
            ],
        }

    monkeypatch.setattr(precedent.literature, "search", fake_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="单原子铁催化剂活化过一硫酸盐降解抗生素",
        )
    )
    assert seen_queries
    assert any("peroxymonosulfate" in q.casefold() and "single atom" in q.casefold() for q in seen_queries)
    assert res["novelty_verdict"] == "likely_duplicate"
    assert res["precedents"][0]["overlap_score"] >= 0.78


def test_check_precedent_hard_floor_prevents_llm_from_sugarcoating_collision(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("Hard Floor Project")

    async def fake_search(_executor, args):
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 1},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
                    "authors": ["Wu Y"],
                    "year": 2023,
                    "venue": "Chemical Engineering Journal",
                    "doi": "10.1016/j.cej.2023.140001",
                    "url": "https://doi.org/10.1016/j.cej.2023.140001",
                    "openalex_id": "W440000201",
                    "sources": ["OpenAlex"],
                    "abstract": "Fe-N-C single-atom catalysts activate peroxymonosulfate for bisphenol A degradation.",
                }
            ],
        }

    async def overly_optimistic_llm(prompt: str) -> str:
        if "检索查询" in prompt:
            return json.dumps(
                {
                    "core_system": "Fe-N-C single atom catalyst",
                    "method_or_mechanism": "peroxymonosulfate activation",
                    "target_task": "bisphenol A degradation",
                    "keywords": ["Fe-N-C", "single atom", "peroxymonosulfate", "bisphenol A"],
                    "queries": ["Fe-N-C single atom catalyst peroxymonosulfate bisphenol A degradation"],
                }
            )
        return json.dumps(
            {
                "novelty_verdict": "high_novelty",
                "summary": "This looks completely novel!",
                "differentiation_advice": "Proceed directly.",
                "comparisons": [
                    {
                        "paper_id": "W440000201",
                        "system_overlap": "Same Fe-N-C catalyst",
                        "method_overlap": "Same PMS activation",
                        "key_difference": "Minimal difference",
                    }
                ],
            }
        )

    monkeypatch.setattr(precedent.literature, "search", fake_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
            llm_fn=overly_optimistic_llm,
        )
    )
    assert res["mode"] == "llm_assisted"
    assert res["novelty_verdict"] == "likely_duplicate"
    assert res["verdict_label"] == "疑似撞车"
    assert any("反撞车硬底线" in w for w in res["warnings"])
    assert res["precedents"][0]["comparison"]["system_overlap"] == "Same Fe-N-C catalyst"

    # Also verify the 0.68 <= overlap_score < 0.78 floor: LLM cannot sugarcoat to high_novelty
    verdict_floor, overridden = precedent._enforce_novelty_floor(
        "high_novelty",
        0.71,
        3,
        has_candidates=True,
        local_only=False,
        all_external_failed=False,
    )
    assert verdict_floor == "partial_overlap"
    assert overridden is True


def test_check_precedent_partial_overlap_tier(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("Partial Overlap Project")

    async def fake_search(_executor, args):
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 2},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "Co-N-C single-atom catalyst activating peroxymonosulfate for sulfamethoxazole degradation",
                    "authors": ["Liu J"],
                    "year": 2024,
                    "venue": "Applied Catalysis B",
                    "doi": "10.1016/j.apcatb.2024.123456",
                    "url": "https://doi.org/10.1016/j.apcatb.2024.123456",
                    "openalex_id": "W440000301",
                    "sources": ["OpenAlex"],
                    "abstract": "Cobalt single-atom sites activate peroxymonosulfate for sulfamethoxazole degradation.",
                }
            ],
        }

    monkeypatch.setattr(precedent.literature, "search", fake_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
        )
    )
    assert res["novelty_verdict"] == "partial_overlap"
    assert res["verdict_label"] == "部分重合需聚焦差异"
    assert 0.45 <= res["precedents"][0]["overlap_score"] < 0.78


def test_check_precedent_orthogonal_novel_idea_returns_high_novelty(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("Novel Orthogonal Project")

    async def fake_search(_executor, args):
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 3},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "CRISPR-Cas13 diagnostic assay for respiratory viral RNA",
                    "authors": ["Kim S"],
                    "year": 2023,
                    "venue": "Nature Biotechnology",
                    "doi": "10.1038/s41587-023-00001-1",
                    "url": "https://doi.org/10.1038/s41587-023-00001-1",
                    "openalex_id": "W440000401",
                    "sources": ["OpenAlex"],
                    "abstract": "Collateral cleavage of CRISPR-Cas13 enables point-of-care respiratory RNA diagnostics.",
                },
                {
                    "title": "Architectural acoustic metamaterials for urban traffic noise attenuation",
                    "authors": ["Park H"],
                    "year": 2022,
                    "venue": "Applied Acoustics",
                    "doi": "10.1016/j.apacoust.2022.108001",
                    "url": "https://doi.org/10.1016/j.apacoust.2022.108001",
                    "openalex_id": "W440000402",
                    "sources": ["OpenAlex"],
                    "abstract": "Helmholtz resonators attenuate low-frequency traffic sound waves in buildings.",
                },
                {
                    "title": "Biocompatible alginate hydrogels for skin wound healing",
                    "authors": ["Miller R"],
                    "year": 2021,
                    "venue": "Biomaterials",
                    "doi": "10.1016/j.biomaterials.2021.120001",
                    "url": "https://doi.org/10.1016/j.biomaterials.2021.120001",
                    "openalex_id": "W440000403",
                    "sources": ["OpenAlex"],
                    "abstract": "Crosslinked hydrogels accelerate dermal tissue regeneration.",
                },
            ],
        }

    monkeypatch.setattr(precedent.literature, "search", fake_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Acoustic metamaterial phased-array with CRISPR-Cas13 hydrogel biosensor for hydrothermal vent biofilm telemetry",
        )
    )
    assert res["ok"] is True
    assert res["novelty_verdict"] == "high_novelty"
    assert res["verdict_label"] == "高新颖性"
    assert res["precedents"]
    assert res["precedents"][0]["overlap_score"] < 0.45


def test_check_precedent_local_only_privacy_blocks_external_with_zero_calls(monkeypatch):
    _set_privacy_mode("local_only")
    project = _new_project("Local Only Precedent Project")
    ingested = _ingest_sample_paper(project["id"])
    local_paper_id = ingested["paper"]["id"]

    external_calls: list[dict] = []

    async def boom_search(_executor, args):
        external_calls.append(args)
        raise AssertionError("External literature.search must NEVER be called in local_only mode!")

    monkeypatch.setattr(precedent.literature, "search", boom_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
        )
    )
    assert external_calls == []
    assert res["ok"] is True
    assert res["local_only"] is True
    assert res["sources_checked"] == ["library"]
    assert precedent.LOCAL_ONLY_PRECEDENT_WARNING in res["warnings"]
    assert len(res["precedents"]) == 1
    assert res["precedents"][0]["source_origin"] == "library"
    assert res["precedents"][0]["paper_id"] == local_paper_id
    assert res["precedents"][0]["overlap_score"] >= 0.78
    assert res["novelty_verdict"] == "likely_duplicate"

    # Empty local library under local_only must report insufficient_evidence (not false high_novelty)
    empty_proj = _new_project("Local Only Empty Project")
    res_empty = asyncio.run(
        precedent.check_precedent(
            empty_proj["id"],
            idea_text="Unseen cryogenic superconductor topology",
        )
    )
    assert external_calls == []
    assert res_empty["local_only"] is True
    assert res_empty["sources_checked"] == ["library"]
    assert res_empty["novelty_verdict"] == "insufficient_evidence"
    assert res_empty["verdict_label"] == "检索证据不足"


def test_check_precedent_propagates_partial_source_timeout_transparently(monkeypatch, tmp_path):
    _set_privacy_mode("shield")
    project = _new_project("Partial Source Error Project")

    async def fake_openalex(self, args):
        return json.dumps(
            {
                "papers": [
                    {
                        "title": "Perovskite solar cell stability prediction via graph neural network",
                        "authors": ["Tanaka K"],
                        "year": 2024,
                        "venue": "Nature Energy",
                        "doi": "10.1038/s41560-024-00010-1",
                        "openalex_id": "W440000501",
                        "abstract": "Graph neural networks predict halide perovskite optoelectronic stability.",
                    }
                ]
            }
        )

    async def timeout_pubmed(self, args):
        raise httpx.TimeoutException("PubMed read timed out")

    monkeypatch.setattr(ToolExecutor, "_tool_search_openalex", fake_openalex)
    monkeypatch.setattr(ToolExecutor, "_tool_search_pubmed", timeout_pubmed)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Graph neural network for perovskite solar cell stability prediction",
            sources=["OpenAlex", "PubMed"],
            executor=ToolExecutor(tmp_path),
        )
    )
    assert res["ok"] is True
    assert "PubMed" in res["errors"]
    assert "超时" in res["errors"]["PubMed"]
    assert any("PubMed" in w for w in res["warnings"])
    assert len(res["precedents"]) == 1
    assert res["precedents"][0]["doi"] == "10.1038/s41560-024-00010-1"
    assert res["novelty_verdict"] in {"likely_duplicate", "partial_overlap"}


def test_check_precedent_deduplicates_library_and_external_across_queries(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("Dedup Precedent Project")
    ingested = _ingest_sample_paper(project["id"])
    local_paper_id = ingested["paper"]["id"]

    call_count = 0

    async def fake_search(_executor, args):
        nonlocal call_count
        call_count += 1
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 1, "EuropePMC": 1},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
                    "authors": ["Lin A", "Wang B"],
                    "year": 2024,
                    "venue": "Applied Catalysis B",
                    "doi": "https://doi.org/10.1021/acscatal.4c01234",
                    "openalex_id": "W9990001",
                    "sources": ["OpenAlex"] if call_count == 1 else ["EuropePMC"],
                    "abstract": "Atomically dispersed Fe-N-C single-atom catalyst activates peroxymonosulfate for bisphenol A degradation via singlet oxygen.",
                }
            ],
        }

    monkeypatch.setattr(precedent.literature, "search", fake_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Fe-N-C single-atom catalyst activating peroxymonosulfate for bisphenol A degradation",
        )
    )
    assert call_count == 2
    assert len(res["precedents"]) == 1
    merged = res["precedents"][0]
    assert merged["source_origin"] == "library"
    assert merged["paper_id"] == local_paper_id
    assert "library" in merged["sources"]
    assert "OpenAlex" in merged["sources"]
    assert "EuropePMC" in merged["sources"]


def test_check_precedent_all_sources_failed_reports_insufficient_evidence(monkeypatch):
    _set_privacy_mode("shield")
    project = _new_project("All Failed Project")

    async def all_failed_search(_executor, args):
        return {
            "query": args["query"],
            "counts": {},
            "errors": {"OpenAlex": "请求超时", "arXiv": "HTTP 503"},
            "warnings": ["OpenAlex: 请求超时", "arXiv: HTTP 503"],
            "papers": [],
        }

    monkeypatch.setattr(precedent.literature, "search", all_failed_search)

    res = asyncio.run(
        precedent.check_precedent(
            project["id"],
            idea_text="Solid-state sodium-ion battery electrolyte interface stabilization",
            sources=["OpenAlex", "arXiv"],
        )
    )
    assert res["ok"] is True
    assert res["novelty_verdict"] == "insufficient_evidence"
    assert res["verdict_label"] == "检索证据不足"
    assert res["errors"]["OpenAlex"] == "请求超时"
    assert res["errors"]["arXiv"] == "HTTP 503"
    assert res["precedents"] == []


def test_check_precedent_rejects_empty_input():
    project = _new_project("Empty Input Project")
    with pytest.raises(ValueError, match="研究想法"):
        asyncio.run(precedent.check_precedent(project["id"], idea_text="   ", title=""))
