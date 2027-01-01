"""Round 3 Track 3D end-to-end integration tests (3A precedent + 3B hypothesis_engine + storage + FastAPI REST).

Verifies real cross-module delegation (no fallback), full PrecedentCheckResult persistence fidelity,
frontend-backend contract alignment (overlap_score scale, Chinese criteria_breakdown keys, status
enums, zero Elo leakage), multi/single/zero model pairwise review, and local_only privacy firewall.
"""
from __future__ import annotations

import asyncio
import functools
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import hypothesis_engine, lit_library, precedent
from app.agents.llm_client import LLMResponse
from app.config import ChatModelConfig, ModelProfile, PrivacyConfig
from app.main import app


def _pdf_text(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return ("BT /F1 12 Tf 72 720 Td (" + escaped + ") Tj ET\n").encode("latin-1")


def _make_multipage_pdf() -> bytes:
    page_texts = [
        "Abstract: Single-atom Fe-N-C catalyst activates peroxymonosulfate for bisphenol A degradation. DOI: 10.1021/acscatal.4c09901.",
        "Results: Operando XPS confirmed Fe-N4 sites delivered k_obs=0.46 min-1 with 99.1 percent bisphenol A removal.",
        "Limitations: Severe Fe leaching and catalyst deactivation occurred after five acidic cycles at pH 3.0.",
    ]
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R 6 0 R 9 0 R] /Count 3 >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    for page_id, content_id, text in zip((3, 6, 9), (5, 8, 11), page_texts):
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


def _assert_no_elo(obj: Any, path: str = "root") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert str(k).lower() not in {"elo", "elo_score", "elo_rating"}, f"Forbidden Elo key at {path}.{k}"
            _assert_no_elo(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_elo(item, f"{path}[{idx}]")


def _configure_models(
    *,
    primary_key: str = "",
    pool_count: int = 0,
    privacy_mode: str = "shield",
) -> None:
    cfg = config.load_config()
    cfg.chat = ChatModelConfig(
        provider_type="openai",
        base_url="https://api.example.invalid/v1",
        api_key=primary_key,
        model="mock-primary",
    )
    cfg.model_pool = [
        ModelProfile(
            id=f"reviewer_{idx}",
            name=f"Reviewer {idx}",
            vendor="openai",
            provider_type="openai",
            base_url="https://api.example.invalid/v1",
            api_key=f"key-{idx}",
            model=f"mock-reviewer-{idx}",
            enabled=True,
        )
        for idx in range(1, pool_count + 1)
    ]
    cfg.privacy = PrivacyConfig(mode=privacy_mode)
    config.save_config(cfg)


def _ingest_paper(project_id: str) -> dict[str, Any]:
    return asyncio.run(
        lit_library.ingest_local_pdf(
            project_id,
            _make_multipage_pdf(),
            "fe_nc_acid_leaching.pdf",
            {
                "title": "Single-atom Fe-N-C catalyst activating peroxymonosulfate for bisphenol A degradation",
                "authors": ["Lin A", "Chen B"],
                "year": 2024,
                "journal": "ACS Catalysis",
                "doi": "10.1021/acscatal.4c09901",
                "abstract": "Single-atom Fe-N-C catalyst activates peroxymonosulfate for bisphenol A degradation.",
            },
        )
    )


def _fake_academic_search(papers: list[dict[str, Any]]):
    async def _search(_executor, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "query": args.get("query", ""),
            "counts": {"OpenAlex": len(papers)},
            "errors": {},
            "warnings": [],
            "papers": list(papers),
        }

    return _search


def test_integration_meta_capabilities_advertised() -> None:
    client = TestClient(app)
    resp = client.get("/api/meta")
    assert resp.status_code == 200
    caps = resp.json()["capabilities"]
    assert caps["literature_library"] is True
    assert caps["hypothesis_engine"] is True
    assert caps["precedent_check"] is True


def test_integration_hypothesis_engine_delegates_to_real_precedent_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirm hypothesis_engine genuinely hits Track 3A precedent.extract_research_gaps and precedent.check_precedent."""
    _configure_models(primary_key="", pool_count=0, privacy_mode="shield")
    assert hypothesis_engine.precedent is precedent

    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "R3 Delegation Project"}).json()["project"]["id"]
    _ingest_paper(project_id)

    calls: list[str] = []
    orig_extract = precedent.extract_research_gaps
    orig_check = precedent.check_precedent

    @functools.wraps(orig_extract)
    async def spy_extract(*args, **kwargs):
        calls.append("extract_research_gaps")
        return await orig_extract(*args, **kwargs)

    @functools.wraps(orig_check)
    async def spy_check(*args, **kwargs):
        calls.append("check_precedent")
        return await orig_check(*args, **kwargs)

    def boom_fallback_gaps(*_args, **_kwargs):
        raise AssertionError("Should never invoke fallback gap extractor when precedent.py is present")

    async def boom_fallback_check(*_args, **_kwargs):
        raise AssertionError("Should never invoke fallback precedent checker when precedent.py is present")

    monkeypatch.setattr(precedent, "extract_research_gaps", spy_extract)
    monkeypatch.setattr(precedent, "check_precedent", spy_check)
    monkeypatch.setattr(hypothesis_engine, "_fallback_extract_research_gaps", boom_fallback_gaps)
    monkeypatch.setattr(hypothesis_engine, "_fallback_check_precedent", boom_fallback_check)
    monkeypatch.setattr(
        precedent.literature,
        "search",
        _fake_academic_search([
            {
                "title": "Single-atom Fe catalyst activating peroxymonosulfate for bisphenol A degradation",
                "authors": ["Wang Z"],
                "year": 2023,
                "venue": "Applied Catalysis B",
                "doi": "10.1016/j.apcatb.2023.122001",
                "url": "https://doi.org/10.1016/j.apcatb.2023.122001",
                "openalex_id": "W900001",
                "sources": ["OpenAlex"],
                "abstract": "Fe single-atom catalyst activates peroxymonosulfate for bisphenol A degradation.",
            }
        ]),
    )

    # 1. Trigger gap extraction via generate_hypotheses (no model -> deterministic gaps via Track 3A)
    gen_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/generate",
        json={"focus": "Fe leaching acidic stability"},
    )
    assert gen_resp.status_code == 200
    assert "extract_research_gaps" in calls

    # 2. Trigger standalone precedent check via REST -> Track 3A check_precedent
    pc_resp = client.post(
        f"/api/projects/{project_id}/library/precedent-check",
        json={
            "idea_text": "单原子铁催化剂活化过一硫酸盐降解双酚A",
            "title": "Fe-SAC / PMS 降解双酚A",
        },
    )
    assert pc_resp.status_code == 200
    assert "check_precedent" in calls

    check = pc_resp.json()["check"]
    assert check["novelty_verdict"] == "likely_duplicate"
    assert check["verdict_label"] == "疑似撞车"
    assert isinstance(check["summary"], str) and len(check["summary"]) > 10
    assert isinstance(check["differentiation_advice"], str) and len(check["differentiation_advice"]) > 10
    assert isinstance(check["queries_used"], list) and len(check["queries_used"]) >= 1
    assert "OpenAlex" in check["sources_checked"]
    assert check["local_only"] is False
    assert isinstance(check["decomposed_facets"], dict) and check["decomposed_facets"].get("core_system")

    # Verify full-fidelity hydration on GET /library/precedent-checks
    listed = client.get(f"/api/projects/{project_id}/library/precedent-checks").json()["checks"]
    assert len(listed) == 1
    hydrated = listed[0]
    for field in (
        "verdict_label",
        "summary",
        "differentiation_advice",
        "queries_used",
        "sources_checked",
        "precedents",
        "local_only",
        "warnings",
        "errors",
        "decomposed_facets",
    ):
        assert hydrated[field] == check[field], f"Field mismatch after SQLite round-trip: {field}"


def test_integration_honest_empty_library_and_no_model_verified_excerpts() -> None:
    _configure_models(primary_key="", pool_count=0, privacy_mode="shield")
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "R3 Honest Degradation"}).json()["project"]["id"]

    # Empty library -> requires_library=True
    empty_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/generate",
        json={"topic": "Fe-N-C 稳定性"},
    )
    assert empty_resp.status_code == 200
    empty_body = empty_resp.json()
    assert empty_body["ok"] is False
    assert empty_body["requires_library"] is True
    assert empty_body["requires_model"] is False
    assert empty_body["hypotheses"] == []
    assert "文献库为空" in empty_body["warning"]

    # Non-empty library, no configured model -> requires_model=True + verified limitation excerpts
    _ingest_paper(project_id)
    no_model_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/generate",
        json={"focus": "acidic cycles deactivation"},
    )
    assert no_model_resp.status_code == 200
    nm_body = no_model_resp.json()
    assert nm_body["ok"] is False
    assert nm_body["requires_library"] is False
    assert nm_body["requires_model"] is True
    assert nm_body["hypotheses"] == []
    assert len(nm_body["gaps"]) >= 1
    first_anchor = nm_body["gaps"][0]["evidence_anchors"][0]
    assert first_anchor["quote_verified"] is True
    assert first_anchor["page_number"] == 3
    assert first_anchor["source_scope"] == "fulltext"
    _assert_no_elo(nm_body)


def test_integration_generate_hypothesis_verifies_quotes_and_persists_precedent_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_models(primary_key="primary-key", pool_count=0, privacy_mode="shield")
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "R3 End-to-End Generate"}).json()["project"]["id"]
    paper_id = _ingest_paper(project_id)["paper"]["id"]

    monkeypatch.setattr(
        precedent.literature,
        "search",
        _fake_academic_search([
            {
                "title": "Axial P-coordinated Fe-N-C catalyst for peroxymonosulfate oxidation of bisphenol A",
                "authors": ["Zhao H", "Xu M"],
                "year": 2023,
                "venue": "Environmental Science & Technology",
                "doi": "10.1021/acs.est.3c07711",
                "url": "https://doi.org/10.1021/acs.est.3c07711",
                "openalex_id": "W900010",
                "sources": ["OpenAlex"],
                "abstract": "P-doped Fe-N4 single-atom catalyst activates PMS for BPA degradation with lower Fe leaching.",
            }
        ]),
    )

    async def fake_complete_chat(*, usage_purpose: str = "", **_kwargs):
        assert usage_purpose == "hypothesis_generation"
        return LLMResponse(
            text=json.dumps(
                {
                    "gaps": [
                        {
                            "title": "酸性条件下 Fe-N4 浸出失活",
                            "description": "pH 3.0 连续 5 轮循环后 Fe 浸出导致失活。",
                            "paper_ids": [paper_id],
                        }
                    ],
                    "hypotheses": [
                        {
                            "title": "轴向 P 配位调控 Fe-N4 抗酸浸出假说",
                            "gap_summary": "pH 3.0 循环工况下 Fe-N4 存在明显金属浸出失活。",
                            "hypothesis_statement": "在 Fe-N4 活性位引入轴向 P 配位（Fe-N4-P1），可在 pH 3.0 PMS 降解双酚A体系中将 5 轮循环铁溶出率降低 50% 以上。",
                            "mechanism_rationale": "轴向 P 供电子增强 Fe-N 键解离能并优化 PMS 吸附。",
                            "elo": 1600,
                            "evidence_anchors": [
                                {
                                    "paper_id": paper_id,
                                    "exact_quote": "Operando XPS confirmed Fe-N4 sites delivered k_obs=0.46 min-1 with 99.1 percent bisphenol A removal.",
                                    "page_number": 2,
                                },
                                {
                                    "paper_id": paper_id,
                                    "exact_quote": "Quantum cryogenic neutron diffraction showed zero iron dissolution over 1000 hours at pH 0.5.",
                                    "page_number": 2,
                                },
                            ],
                            "feasibility": {
                                "synthesis_or_impl_difficulty": "中等：ZIF-8 浸渍植酸 900 C 热解。",
                                "required_characterization_or_data": ["XPS", "EXAFS", "ICP-OES"],
                                "compute_or_resource_cost": "常规管式炉与 16 核时 DFT。",
                                "key_failure_modes": ["磷过量生成 FeP 杂相"],
                                "mitigation_plan": "酸洗除杂并分温区控磷。",
                            },
                            "falsification_test": {
                                "mvp_experiment": "pH 3.0 条件下对比 Fe-N4-P1 与 Fe-N4 连续 5 轮 BPA 降解及 ICP-OES 铁溶出。",
                                "control_groups": ["未掺杂 Fe-N4", "无金属 P-N-C 阴性对照"],
                                "quantitative_metrics": ["k_obs (min-1)", "5 轮活性保持率 (%)", "Fe 溶出浓度 (ug/L)"],
                                "falsification_threshold": "若 5 轮活性保持率 < 85% 或铁溶出降低 < 50% 则证伪。",
                                "expected_timeline": "3 周",
                            },
                        }
                    ],
                },
                ensure_ascii=False,
            )
        )

    monkeypatch.setattr(hypothesis_engine, "complete_chat", fake_complete_chat)

    resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/generate",
        json={"focus": "抗酸浸出 Fe-N4", "count": 1, "run_precedent_check": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert len(body["hypotheses"]) == 1
    _assert_no_elo(body)

    hyp = body["hypotheses"][0]
    anchors = hyp["evidence_anchors"]
    assert len(anchors) == 2
    assert anchors[0]["quote_verified"] is True
    assert anchors[0]["page_number"] == 2
    assert anchors[0]["source_scope"] == "fulltext"
    assert anchors[1]["quote_verified"] is False
    assert anchors[1]["source_scope"] == "unverified"
    assert anchors[1]["page_number"] is None

    # Precedent check attached on hypothesis AND persisted in GET /library/precedent-checks
    pc = hyp["precedent_check"]
    assert isinstance(pc, dict)
    assert isinstance(pc["summary"], str) and pc["summary"]
    assert isinstance(pc["differentiation_advice"], str) and pc["differentiation_advice"]
    assert isinstance(pc["queries_used"], list) and len(pc["queries_used"]) >= 1
    assert isinstance(pc["sources_checked"], list) and "library" in pc["sources_checked"]
    assert isinstance(pc["local_only"], bool)
    assert len(pc["precedents"]) >= 1
    for item in pc["precedents"]:
        assert 0.0 <= float(item["overlap_score"]) <= 1.0
        assert set(item["comparison"].keys()) == {"system_overlap", "method_overlap", "key_difference"}

    checks_resp = client.get(f"/api/projects/{project_id}/library/precedent-checks")
    assert checks_resp.status_code == 200
    checks = checks_resp.json()["checks"]
    assert len(checks) == 1
    assert checks[0]["id"] == pc["id"]
    assert checks[0]["hypothesis_id"] == hyp["id"]
    assert checks[0]["summary"] == pc["summary"]
    assert checks[0]["queries_used"] == pc["queries_used"]
    assert checks[0]["sources_checked"] == pc["sources_checked"]
    _assert_no_elo(checks_resp.json())


def test_integration_pairwise_review_tiers_and_frontend_criteria_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify 2-model, 1-model, and 0-model pairwise review + 100% Chinese label coverage in HypothesisWorkbench.tsx."""
    # Static contract check: every backend CRITERIA_KEYS entry must be mapped in HypothesisWorkbench.tsx DIMENSION_LABELS
    workbench_src = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "components"
        / "HypothesisWorkbench.tsx"
    ).read_text(encoding="utf-8")
    m = re.search(r"const DIMENSION_LABELS:\s*Record<string,\s*string>\s*=\s*\{([\s\S]*?)\};", workbench_src)
    assert m is not None
    dim_block = m.group(1)
    for key in hypothesis_engine.CRITERIA_KEYS:
        assert f"{key}:" in dim_block, f"Frontend DIMENSION_LABELS missing backend criteria key: {key}"

    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "R3 Pairwise Review Tiers"}).json()["project"]["id"]
    hyp_a = storage.create_research_hypothesis(
        project_id,
        title="假说 A：轴向 P 配位 Fe-N4",
        hypothesis_statement="轴向 P 配位抑制 pH 3.0 铁溶出。",
        falsification_test={"falsification_threshold": "循环保持率 < 85% 证伪"},
    )
    hyp_b = storage.create_research_hypothesis(
        project_id,
        title="假说 B：介孔 SiO2 限域壳层",
        hypothesis_statement="4 nm 介孔 SiO2 壳层抑制碳载体氧化。",
        falsification_test={"falsification_threshold": "初速率下降 > 25% 证伪"},
    )

    # 1) 0 models -> requires_model=True
    _configure_models(primary_key="", pool_count=0, privacy_mode="shield")
    zero_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/pairwise-review",
        json={"hypothesis_ids": [hyp_a["id"], hyp_b["id"]]},
    )
    assert zero_resp.status_code == 200
    zero_body = zero_resp.json()
    assert zero_body["ok"] is False
    assert zero_body["review_mode"] == "requires_model"
    assert zero_body["requires_model"] is True

    # 2) 1 model -> single_model_review + warning
    _configure_models(primary_key="solo-key", pool_count=0, privacy_mode="shield")

    async def fake_chat(*, cfg: ChatModelConfig, messages: list[dict[str, Any]], **_kwargs):
        user_msg = messages[-1]["content"]
        if "单模型批判性同行审稿" in user_msg:
            return LLMResponse(
                text=json.dumps(
                    {
                        "rationale": f"{cfg.model} 单模型审稿：需补充 pH 梯度对照。",
                        "criteria_breakdown": {
                            "novelty_vs_precedents": "针对酸性浸出边界明确",
                            "falsifiability": "定量阈值可执行",
                            "feasibility": "表征条件常规",
                            "scientific_rigor": "需补三组平行样",
                        },
                        "revision_suggestion": "增加三组独立重复实验与 ICP-OES 检出限说明。",
                    },
                    ensure_ascii=False,
                )
            )
        return LLMResponse(
            text=json.dumps(
                {
                    "winner_id": hyp_a["id"],
                    "loser_id": hyp_b["id"],
                    "outcome": "win",
                    "rationale": f"{cfg.model} 认为假说 A 机理解释与阈值闭环更优。",
                    "criteria_breakdown": {
                        "novelty_vs_precedents": "A 对酸性失活痛点聚焦更精准",
                        "falsifiability": "A 双指标阈值更清晰",
                        "feasibility": "A 无额外传质扩散风险",
                        "scientific_rigor": "A 阴性对照设置完整",
                    },
                    "revision_suggestions": {
                        hyp_a["id"]: "补充原位 XAS 验证 Fe-P 配位稳定性。",
                        hyp_b["id"]: "评估壳层厚度对传质阻力影响。",
                    },
                },
                ensure_ascii=False,
            )
        )

    monkeypatch.setattr(hypothesis_engine, "complete_chat", fake_chat)

    one_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/pairwise-review",
        json={"hypothesis_ids": [hyp_a["id"], hyp_b["id"]]},
    )
    assert one_resp.status_code == 200
    one_body = one_resp.json()
    assert one_body["ok"] is True
    assert one_body["review_mode"] == "single_model_review"
    assert "单模型审稿" in one_body["warning"]
    assert len(one_body["critiques"]) == 2
    assert set(one_body["critiques"][0]["criteria_breakdown"].keys()) == set(hypothesis_engine.CRITERIA_KEYS)

    # 3) 2 models -> multi_model_pairwise + persisted wins/losses & review_history
    _configure_models(primary_key="", pool_count=2, privacy_mode="shield")
    two_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/pairwise-review",
        json={"hypothesis_ids": [hyp_a["id"], hyp_b["id"]], "profile_ids": ["reviewer_1", "reviewer_2"]},
    )
    assert two_resp.status_code == 200
    two_body = two_resp.json()
    assert two_body["ok"] is True
    assert two_body["review_mode"] == "multi_model_pairwise"
    assert len(two_body["matches"]) == 1
    match = two_body["matches"][0]
    assert match["winner_id"] == hyp_a["id"]
    assert match["review_mode"] == "multi_model_pairwise"
    assert len(match["reviewer_models"]) == 2
    assert set(match["criteria_breakdown"].keys()) == set(hypothesis_engine.CRITERIA_KEYS)
    _assert_no_elo(two_body)

    listed = client.get(f"/api/projects/{project_id}/library/hypotheses").json()["hypotheses"]
    by_id = {h["id"]: h for h in listed}
    assert by_id[hyp_a["id"]]["pairwise_wins"] == 1
    assert by_id[hyp_a["id"]]["pairwise_losses"] == 0
    assert by_id[hyp_b["id"]]["pairwise_wins"] == 0
    assert by_id[hyp_b["id"]]["pairwise_losses"] == 1
    latest_a = by_id[hyp_a["id"]]["review_history"][-1]
    assert latest_a["review_mode"] == "multi_model_pairwise"
    assert latest_a["outcome"] == "win"
    assert latest_a["opponent_title"] == hyp_b["title"]
    assert set(latest_a["criteria_breakdown"].keys()) == set(hypothesis_engine.CRITERIA_KEYS)
    assert "原位 XAS" in latest_a["revision_suggestion"]


def test_integration_patch_status_handoff_delete_and_local_only_rest_firewall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_models(primary_key="", pool_count=0, privacy_mode="local_only")
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "R3 CRUD & Local Firewall"}).json()["project"]["id"]
    _ingest_paper(project_id)

    hyp = storage.create_research_hypothesis(
        project_id,
        title="局部配位微调 Fe-N4 假说",
        hypothesis_statement="局部轴向配位抑制酸性铁溶出。",
        evidence_anchors=[
            {
                "paper_id": "p_1",
                "title": "Fe-N-C Study",
                "year": 2024,
                "doi": "10.1021/acscatal.4c09901",
                "page_number": 2,
                "exact_quote": "Operando XPS confirmed Fe-N4 sites delivered k_obs=0.46 min-1.",
                "quote_verified": True,
                "source_scope": "fulltext",
            }
        ],
        feasibility={"synthesis_or_impl_difficulty": "中等", "required_characterization_or_data": ["XPS", "ICP-OES"]},
        falsification_test={"mvp_experiment": "5 轮酸性循环测试", "falsification_threshold": "活性保持率 < 85% 证伪"},
    )

    # PATCH status through frontend UI statuses: selected -> verified -> rejected -> draft
    for st in ("selected", "verified", "rejected", "draft"):
        p_resp = client.patch(
            f"/api/projects/{project_id}/library/hypotheses/{hyp['id']}",
            json={"status": st},
        )
        assert p_resp.status_code == 200, f"Status {st} failed: {p_resp.text}"
        assert p_resp.json()["hypothesis"]["status"] == st

    # POST handoff-prompt
    handoff = client.post(
        f"/api/projects/{project_id}/library/hypotheses/{hyp['id']}/handoff-prompt"
    )
    assert handoff.status_code == 200
    h_body = handoff.json()
    assert h_body["ok"] is True
    assert h_body["hypothesis_id"] == hyp["id"]
    assert "局部配位微调 Fe-N4 假说" in h_body["prompt"]
    assert "10.1021/acscatal.4c09901" in h_body["prompt"]
    assert "活性保持率 < 85% 证伪" in h_body["prompt"]

    # REST POST /library/precedent-check under privacy.mode="local_only" -> 0 external HTTP
    external_calls: list[dict[str, Any]] = []

    async def boom_external(_executor, args: dict[str, Any]):
        external_calls.append(args)
        raise AssertionError("local_only mode must NEVER issue outbound academic HTTP requests!")

    monkeypatch.setattr(precedent.literature, "search", boom_external)

    pc_resp = client.post(
        f"/api/projects/{project_id}/library/precedent-check",
        json={
            "idea_text": "Single-atom Fe-N-C catalyst activating peroxymonosulfate for bisphenol A degradation",
            "title": "本地隐私反查新测试",
            "hypothesis_id": hyp["id"],
        },
    )
    assert pc_resp.status_code == 200
    assert external_calls == []
    pc_body = pc_resp.json()
    assert pc_body["ok"] is True
    assert pc_body["check"]["local_only"] is True
    assert pc_body["check"]["sources_checked"] == ["library"]
    assert pc_body["check"]["novelty_verdict"] == "likely_duplicate"
    assert len(pc_body["check"]["precedents"]) == 1
    assert pc_body["check"]["precedents"][0]["source_origin"] == "library"

    # DELETE hypothesis
    del_resp = client.delete(f"/api/projects/{project_id}/library/hypotheses/{hyp['id']}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "hypothesis_id": hyp["id"]}
    assert client.get(f"/api/projects/{project_id}/library/hypotheses").json()["total"] == 0
