"""Round 3 Track 3B tests: falsifiable hypothesis cards, precedent checks,
live multi-model pairwise review, honest degradation, and REST routes.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import hypothesis_engine, lit_library, literature
from app.agents.llm_client import LLMResponse
from app.config import AppConfig, ChatModelConfig, ModelProfile, PrivacyConfig
from app.main import app


def _pdf_text(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return ("BT /F1 12 Tf 72 720 Td (" + escaped + ") Tj ET\n").encode("latin-1")


def _make_materials_pdf() -> bytes:
    page_texts = [
        "Abstract: Single-atom Fe-N-C peroxymonosulfate catalyst for water remediation. DOI: 10.1021/acscatal.4c05511.",
        "Results: XPS analysis confirmed Fe-N4 active sites achieving k_obs=0.412 min-1 and 98.6 percent BPA removal.",
        "Limitations: acid leaching caused 34 percent activity degradation after 5 cycles under pH 3.0 conditions.",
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


def _assert_no_elo_key(obj: Any, path: str = "root") -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            assert str(key).lower() not in {"elo", "elo_score", "elo_rating"}, (
                f"Forbidden Elo key found at {path}.{key}"
            )
            _assert_no_elo_key(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_elo_key(item, f"{path}[{idx}]")


def _configure_no_live_models() -> None:
    cfg = config.load_config()
    cfg.chat = ChatModelConfig(
        provider_type="openai",
        base_url="https://api.openai.com/v1",
        api_key="",
        model="gpt-4o",
    )
    cfg.model_pool = []
    cfg.privacy = PrivacyConfig(mode="shield")
    config.save_config(cfg)


def _ingest_materials_paper(project_id: str) -> dict[str, Any]:
    return asyncio.run(
        lit_library.ingest_local_pdf(
            project_id,
            _make_materials_pdf(),
            "fe_nc_pms_catalyst.pdf",
            {
                "title": "Single-atom Fe-N-C catalyst for peroxymonosulfate oxidation",
                "authors": ["Chen X", "Liu Y"],
                "year": 2024,
                "journal": "ACS Catalysis",
                "doi": "10.1021/acscatal.4c05511",
                "abstract": "Single-atom Fe-N-C activates peroxymonosulfate for rapid bisphenol A oxidation.",
                "bibtex_key": "Chen2024FeNC",
            },
        )
    )


def _mock_external_search_factory(papers: list[dict[str, Any]]):
    async def _fake_search(executor, args: dict[str, Any]) -> dict[str, Any]:
        return {
            "query": args.get("query", ""),
            "from_year": None,
            "retrieved": "2026-12-31T02:00:00+00:00",
            "counts": {"OpenAlex": len(papers)},
            "errors": {},
            "warnings": [],
            "papers": list(papers),
        }

    return _fake_search


def _sample_two_hypotheses_json(paper_id: str) -> str:
    payload = {
        "gaps": [
            {
                "title": "Fe-N4 酸性浸出稳定性瓶颈",
                "description": "pH 3.0 条件下 5 次循环后活性衰减 34%，缺乏抑制铁溶出的电子结构调控机制。",
                "paper_ids": [paper_id],
            }
        ],
        "hypotheses": [
            {
                "title": "轴向 P 掺杂保护 Fe-N4 单原子抗酸浸出假说",
                "gap_summary": "常规 Fe-N4 位点在低 pH PMS 体系中易发生 Fe 溶出与活性衰减。",
                "hypothesis_statement": "在 Fe-N4 基底引入轴向 P 配位构建 Fe-N4-P1 构型，可增强 Fe 3d 与配位原子杂化，在 pH 3.0 下将 5 次循环 Fe 溶出率压低至 1% 以下且保持 k_obs >= 0.45 min-1。",
                "mechanism_rationale": "轴向 P 供电子效应提升 Fe-N 键解离能，同时优化 PMS 吸附构型抑制自由基过度攻击碳载体。",
                "elo": 1480,
                "evidence_anchors": [
                    {
                        "paper_id": paper_id,
                        "exact_quote": "XPS analysis confirmed Fe-N4 active sites achieving k_obs=0.412 min-1 and 98.6 percent BPA removal.",
                        "page_number": 2,
                    },
                    {
                        "paper_id": paper_id,
                        "exact_quote": "Operando Mossbauer spectroscopy proved zero Fe leaching over 500 cycles at pH 1.0.",
                        "page_number": 2,
                    },
                ],
                "feasibility": {
                    "synthesis_or_impl_difficulty": "中等：ZIF-8 前驱体共浸渍植酸并在 900 C 氮气热解即可制备。",
                    "required_characterization_or_data": ["XPS (Fe 2p, N 1s, P 2p)", "EXAFS", "ICP-OES Fe 溶出测定"],
                    "compute_or_resource_cost": "常规管式炉热解 + 20 核时 DFT 键能计算。",
                    "key_failure_modes": ["P 过量导致团聚形成 FeP 纳米颗粒", "高温磷挥发致批次不均"],
                    "mitigation_plan": "酸洗除去金属团聚体并采用双温区管式炉精确控磷蒸气压。",
                },
                "falsification_test": {
                    "mvp_experiment": "对比 Fe-N4-P1 与未掺杂 Fe-N4 在 pH 3.0、0.5 mM PMS、20 mg/L BPA 条件下连续 5 轮循环降解与 ICP-OES 铁溶出。",
                    "control_groups": ["未掺杂 Fe-N4 基线", "仅 P 掺杂 N-C 阴性对照", "无催化剂 PMS 空白"],
                    "quantitative_metrics": ["表观速率常数 k_obs (min-1)", "5 轮循环活性保持率 (%)", "ICP-OES 累计 Fe 浸出浓度 (ug/L)"],
                    "falsification_threshold": "若 5 轮循环后活性保持率低于 85% 或 Fe 溶出量未比 Fe-N4 基线降低 50% 以上，则证伪该假说。",
                    "expected_timeline": "3 周（1 周合成表征 + 2 周动力学与循环稳定性测试）",
                },
            },
            {
                "title": "介孔二氧化硅限域包覆抑制 Fe-N-C 碳腐蚀假说",
                "gap_summary": "强氧化自由基在酸性条件下加速碳基底氧化失活。",
                "hypothesis_statement": "在 Fe-N-C 颗粒外层构筑 4 nm 介孔 SiO2 限域壳层，可通过尺寸筛分维持 BPA 传质同时将 5 轮循环失活率由 34% 降至 10% 以下。",
                "mechanism_rationale": "介孔壳层减少高活性硫酸根自由基在局部碳缺陷位点的无序聚集并物理锚定 Fe-N4 颗粒。",
                "elo_score": 1390,
                "evidence_anchors": [
                    {
                        "paper_id": paper_id,
                        "exact_quote": "acid leaching caused 34 percent activity degradation after 5 cycles under pH 3.0 conditions.",
                        "page_number": 3,
                    }
                ],
                "feasibility": {
                    "synthesis_or_impl_difficulty": "中低：CTAB 软模板法室温包覆 TEOS 后焙烧去模板。",
                    "required_characterization_or_data": ["TEM 壳层厚度", "BET 孔径分布", "EPR 自由基鉴定"],
                    "compute_or_resource_cost": "低成本常规湿化学试剂。",
                    "key_failure_modes": ["壳层过厚引入内扩散阻力导致 k_obs 显著下降"],
                    "mitigation_plan": "调控 TEOS/催化剂质量比扫描 2-8 nm 壳层厚度梯度。",
                },
                "falsification_test": {
                    "mvp_experiment": "测定不同壳层厚度 Fe-N-C@mSiO2 与裸 Fe-N-C 在 pH 3.0 的初速率 k_obs 及 5 轮循环衰减曲线。",
                    "control_groups": ["裸 Fe-N-C", "无孔致密 SiO2 包覆对照"],
                    "quantitative_metrics": ["初始 k_obs 保留率 (%)", "5 轮循环衰减幅度 (%)"],
                    "falsification_threshold": "若初始 k_obs 下降超过 25% 或 5 轮循环衰减仍高于 15%，则证伪该假说。",
                    "expected_timeline": "2 周",
                },
            },
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


def test_empty_library_and_no_model_return_honest_responses_without_templates_or_elo() -> None:
    _configure_no_live_models()
    project = storage.create_project("R3 空库与无模型诚实性测试")

    empty_res = asyncio.run(hypothesis_engine.generate_hypotheses(project["id"], topic="Fe-N-C 催化"))
    assert empty_res["ok"] is False
    assert empty_res["requires_library"] is True
    assert empty_res["requires_model"] is False
    assert empty_res["hypotheses"] == []
    assert empty_res["gaps"] == []
    assert "文献库为空" in empty_res["warning"]
    assert storage.list_research_hypotheses(project["id"]) == []
    _assert_no_elo_key(empty_res)

    _ingest_materials_paper(project["id"])
    no_model_res = asyncio.run(hypothesis_engine.generate_hypotheses(project["id"], topic="Fe-N-C 稳定性"))
    assert no_model_res["ok"] is False
    assert no_model_res["requires_library"] is False
    assert no_model_res["requires_model"] is True
    assert "模型配置" in no_model_res["model_error"]
    assert no_model_res["hypotheses"] == []
    assert len(no_model_res["gaps"]) >= 1
    assert any("34 percent" in g["description"] or "acid leaching" in g["description"] for g in no_model_res["gaps"])
    assert storage.list_research_hypotheses(project["id"]) == []
    _assert_no_elo_key(no_model_res)


def test_generate_two_materials_hypotheses_verifies_quotes_persists_constraints_and_strips_elo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = storage.create_project("R3 材料假说生成与原句核验")
    ingested = _ingest_materials_paper(project["id"])
    paper_id = ingested["paper"]["id"]

    monkeypatch.setattr(
        literature,
        "search",
        _mock_external_search_factory([
            {
                "title": "Phosphorus-doped Fe-N-C single-atom catalyst for stable PMS activation",
                "authors": ["Zhang Q", "Li M"],
                "year": 2023,
                "venue": "Applied Catalysis B",
                "doi": "10.1016/j.apcatb.2023.122888",
                "url": "https://doi.org/10.1016/j.apcatb.2023.122888",
                "abstract": "Axial P-coordinated Fe-N4 sites suppress iron leaching during peroxymonosulfate oxidation of BPA.",
                "sources": ["OpenAlex"],
            }
        ]),
    )

    def _mock_llm(_prompt: str) -> str:
        return _sample_two_hypotheses_json(paper_id)

    res = asyncio.run(
        hypothesis_engine.generate_hypotheses(
            project["id"],
            topic="Fe-N-C 抗酸浸出催化降解",
            focus="pH 3.0 稳定性与可证伪对照实验",
            count=2,
            run_precedent_check=True,
            llm_fn=_mock_llm,
        )
    )

    assert res["ok"] is True
    assert res["requires_model"] is False
    assert res["requires_library"] is False
    assert len(res["hypotheses"]) == 2
    assert "unverified" in res["warning"]
    _assert_no_elo_key(res)

    hyp1, hyp2 = res["hypotheses"]
    anchors1 = hyp1["evidence_anchors"]
    assert len(anchors1) == 2

    # 1st anchor: genuine page-2 verbatim quote -> verified with page_number=2
    assert anchors1[0]["quote_verified"] is True
    assert anchors1[0]["page_number"] == 2
    assert anchors1[0]["source_scope"] == "fulltext"
    assert anchors1[0]["doi"] == "10.1021/acscatal.4c05511"
    assert anchors1[0]["year"] == 2024
    assert "Fe-N-C" in anchors1[0]["title"]

    # 2nd anchor: fabricated Mossbauer quote -> MUST be rejected as unverified
    assert anchors1[1]["quote_verified"] is False
    assert anchors1[1]["source_scope"] == "unverified"
    assert anchors1[1]["page_number"] is None

    # 2nd card real page-3 quote -> verified with page_number=3
    assert hyp2["evidence_anchors"][0]["quote_verified"] is True
    assert hyp2["evidence_anchors"][0]["page_number"] == 3

    # Verify feasibility, falsification_test, and precedent_check persisted in SQLite
    stored1 = storage.get_research_hypothesis(project["id"], hyp1["id"])
    assert stored1 is not None
    assert stored1["feasibility"]["synthesis_or_impl_difficulty"]
    assert "EXAFS" in stored1["feasibility"]["required_characterization_or_data"]
    assert stored1["feasibility"]["compute_or_resource_cost"]
    assert len(stored1["feasibility"]["key_failure_modes"]) == 2
    assert stored1["feasibility"]["mitigation_plan"]

    assert stored1["falsification_test"]["mvp_experiment"]
    assert len(stored1["falsification_test"]["control_groups"]) == 3
    assert len(stored1["falsification_test"]["quantitative_metrics"]) == 3
    assert "85%" in stored1["falsification_test"]["falsification_threshold"]
    assert stored1["falsification_test"]["expected_timeline"]

    assert stored1["novelty_verdict"] != "unchecked"
    assert isinstance(stored1["precedent_check"], dict)
    assert len(storage.list_precedent_checks(project["id"])) == 2
    _assert_no_elo_key(stored1)


def test_pairwise_review_two_models_writes_transparent_wins_losses_and_criteria() -> None:
    project = storage.create_project("R3 双模型成对审稿测试")
    hyp_a = storage.create_research_hypothesis(
        project["id"],
        title="假说 A：轴向 P 配位 Fe-N4",
        hypothesis_statement="轴向 P 配位将 pH 3.0 下的铁溶出率降低 50% 以上。",
        feasibility={"synthesis_or_impl_difficulty": "中等"},
        falsification_test={"falsification_threshold": "循环保持率 < 85% 即证伪"},
    )
    hyp_b = storage.create_research_hypothesis(
        project["id"],
        title="假说 B：介孔 SiO2 包覆 Fe-N-C",
        hypothesis_statement="4 nm 介孔壳层抑制自由基碳腐蚀。",
        feasibility={"synthesis_or_impl_difficulty": "中低"},
        falsification_test={"falsification_threshold": "初速率下降 > 25% 即证伪"},
    )

    def reviewer_alpha(_prompt: str) -> str:
        return json.dumps(
            {
                "winner_id": hyp_a["id"],
                "loser_id": hyp_b["id"],
                "outcome": "win",
                "elo": 1520,
                "rationale": "假说 A 的配位键能机制与 ICP-OES 量化证伪阈值更直接。",
                "criteria_breakdown": {
                    "novelty_vs_precedents": "A 对低 pH 浸出边界界定更清晰",
                    "falsifiability": "A 具备双重定量证伪门槛",
                    "feasibility": "两者工艺均可控，B 扩散阻力风险偏高",
                    "scientific_rigor": "A 机理与表征闭环更严谨",
                },
                "revision_suggestions": {
                    hyp_a["id"]: "补充原位 XAS 验证循环前后 Fe-P 键长变化。",
                    hyp_b["id"]: "增加传质扩散限制测试以排除表观动力学假象。",
                },
            },
            ensure_ascii=False,
        )

    async def reviewer_beta(_prompt: str) -> str:
        return json.dumps(
            {
                "winner_id": hyp_a["id"],
                "loser_id": hyp_b["id"],
                "outcome": "win",
                "rationale": "假说 A 直接针对核心溶出根因，且阴性对照设计完整。",
                "criteria_breakdown": {
                    "novelty_vs_precedents": "A 创新聚焦于抗酸溶出配位调控",
                    "falsifiability": "A 证伪阈值清晰可复验",
                    "feasibility": "A 合成与测试周期在 3 周内可执行",
                    "scientific_rigor": "A 因果链条更紧密",
                },
                "revision_suggestions": {
                    hyp_a["id"]: "明确植酸投料比上限并监测 FeP 杂相。",
                    hyp_b["id"]: "增加不同孔径对照验证筛分效应。",
                },
            },
            ensure_ascii=False,
        )

    res = asyncio.run(
        hypothesis_engine.pairwise_review_hypotheses(
            project["id"],
            hypothesis_ids=[hyp_a["id"], hyp_b["id"]],
            llm_fns={"reviewer_alpha": reviewer_alpha, "reviewer_beta": reviewer_beta},
        )
    )

    assert res["ok"] is True
    assert res["review_mode"] == "multi_model_pairwise"
    assert res["requires_model"] is False
    assert len(res["matches"]) == 1
    _assert_no_elo_key(res)

    match = res["matches"][0]
    assert match["winner_id"] == hyp_a["id"]
    assert match["loser_id"] == hyp_b["id"]
    assert match["outcome"] == "win"
    assert "reviewer_alpha" in match["rationale"]
    assert "reviewer_beta" in match["rationale"]
    assert set(match["criteria_breakdown"].keys()) == set(hypothesis_engine.CRITERIA_KEYS)
    assert all(match["criteria_breakdown"][k] for k in hypothesis_engine.CRITERIA_KEYS)
    assert "原位 XAS" in match["revision_suggestions"][hyp_a["id"]]
    assert "扩散" in match["revision_suggestions"][hyp_b["id"]]

    updated_a = storage.get_research_hypothesis(project["id"], hyp_a["id"])
    updated_b = storage.get_research_hypothesis(project["id"], hyp_b["id"])
    assert updated_a is not None and updated_b is not None
    assert updated_a["pairwise_wins"] == 1
    assert updated_a["pairwise_losses"] == 0
    assert updated_b["pairwise_wins"] == 0
    assert updated_b["pairwise_losses"] == 1
    assert updated_a["review_history"][-1]["outcome"] == "win"
    assert updated_b["review_history"][-1]["outcome"] == "loss"
    assert updated_a["review_history"][-1]["revision_suggestion"]
    assert updated_b["review_history"][-1]["revision_suggestion"]
    _assert_no_elo_key(updated_a)
    _assert_no_elo_key(updated_b)


def test_pairwise_review_single_model_honestly_degrades_with_warning() -> None:
    project = storage.create_project("R3 单模型降级审稿测试")
    hyp_a = storage.create_research_hypothesis(
        project["id"],
        title="假说 A",
        hypothesis_statement="表面氟梯度修饰抑制固态电池枝晶。",
    )
    hyp_b = storage.create_research_hypothesis(
        project["id"],
        title="假说 B",
        hypothesis_statement="原位聚合物界面层提升临界电流密度。",
    )

    def solo_reviewer(_prompt: str) -> str:
        return json.dumps(
            {
                "rationale": "单模型审稿指出需补充对称电池临界电流密度基线。",
                "criteria_breakdown": {
                    "novelty_vs_precedents": "需与既有 LiF 人工 SEI 文献对比",
                    "falsifiability": "需补齐短路圈数定量证伪阈值",
                    "feasibility": "常规电化学测试可行",
                    "scientific_rigor": "需附库仑效率统计重复数",
                },
                "revision_suggestion": "补充 3 组独立扣式电池重复与 EIS 演化数据。",
            },
            ensure_ascii=False,
        )

    res = asyncio.run(
        hypothesis_engine.pairwise_review_hypotheses(
            project["id"],
            hypothesis_ids=[hyp_a["id"], hyp_b["id"]],
            llm_fns={"solo_model": solo_reviewer},
        )
    )

    assert res["ok"] is True
    assert res["review_mode"] == "single_model_review"
    assert res["requires_model"] is False
    assert "单模型审稿" in res["warning"]
    assert "≥2" in res["warning"]
    assert res["matches"] == []
    assert len(res["critiques"]) == 2
    _assert_no_elo_key(res)

    for hid in (hyp_a["id"], hyp_b["id"]):
        stored = storage.get_research_hypothesis(project["id"], hid)
        assert stored is not None
        assert stored["pairwise_wins"] == 0
        assert stored["pairwise_losses"] == 0
        assert len(stored["review_history"]) == 1
        assert stored["review_history"][0]["outcome"] == "critique"
        assert "EIS" in stored["review_history"][0]["revision_suggestion"]


def test_pairwise_review_zero_models_honestly_refuses_and_validates_selection() -> None:
    _configure_no_live_models()
    project = storage.create_project("R3 无模型审稿拒绝测试")
    hyp_a = storage.create_research_hypothesis(
        project["id"],
        title="假说 A",
        hypothesis_statement="单原子催化剂降低过电位。",
    )
    hyp_b = storage.create_research_hypothesis(
        project["id"],
        title="假说 B",
        hypothesis_statement="双原子协同调控中间体吸附。",
    )

    with pytest.raises(ValueError):
        asyncio.run(
            hypothesis_engine.pairwise_review_hypotheses(
                project["id"],
                hypothesis_ids=[hyp_a["id"]],
            )
        )

    res = asyncio.run(
        hypothesis_engine.pairwise_review_hypotheses(
            project["id"],
            hypothesis_ids=[hyp_a["id"], hyp_b["id"]],
        )
    )
    assert res["ok"] is False
    assert res["review_mode"] == "requires_model"
    assert res["requires_model"] is True
    assert "至少需要配置 1 个可用大模型" in res["model_error"]
    assert res["matches"] == []
    _assert_no_elo_key(res)


def test_track3a_precedent_delegation_and_local_only_privacy_firewall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = storage.create_project("R3 解耦对接与隐私隔离测试")
    _ingest_materials_paper(project["id"])
    hyp = storage.create_research_hypothesis(
        project["id"],
        title="Fe-N-C 催化降解新方案",
        hypothesis_statement="Single-atom Fe-N-C catalyst for peroxymonosulfate oxidation of bisphenol A.",
    )

    # 1. Verify dynamic Track 3A delegation when precedent module is present
    delegated_calls: list[str] = []

    async def fake_check_precedent(
        project_id: str,
        idea_text: str,
        title: str = "",
        limit: int = 8,
    ) -> dict[str, Any]:
        delegated_calls.append(f"{project_id}:{title}")
        return {
            "idea_text": idea_text,
            "title": title,
            "novelty_verdict": "partial_overlap",
            "verdict_label": "部分重合（Track 3A 委托结果）",
            "queries": ["Fe-N-C peroxymonosulfate oxidation"],
            "precedents": [
                {
                    "title": "Prior Fe-N-C PMS paper",
                    "year": 2022,
                    "doi": "10.1021/es.2022.001",
                    "overlap_score": 0.48,
                    "risk_level": "medium",
                }
            ],
            "summary": {"total_checked": 1, "differentiation_advice": "聚焦酸性长期稳定性"},
            "mode": "track3a_precedent",
        }

    fake_mod = SimpleNamespace(check_precedent=fake_check_precedent)
    monkeypatch.setattr(hypothesis_engine, "precedent", fake_mod)

    delegated = asyncio.run(
        hypothesis_engine.run_standalone_precedent_check(
            project["id"],
            idea_text=hyp["hypothesis_statement"],
            title=hyp["title"],
            hypothesis_id=hyp["id"],
        )
    )
    assert delegated["ok"] is True
    assert delegated_calls == [f"{project['id']}:{hyp['title']}"]
    assert delegated["check"]["novelty_verdict"] == "partial_overlap"
    assert delegated["check"]["mode"] == "track3a_precedent"
    assert delegated["hypothesis"] is not None
    assert delegated["hypothesis"]["novelty_verdict"] == "partial_overlap"

    # 2. Verify local_only firewall in fallback mode (never calls literature.search)
    monkeypatch.setattr(hypothesis_engine, "precedent", None)

    async def _must_not_call_network(*_args, **_kwargs):
        raise AssertionError("local_only 模式严禁发起外部文献网络请求")

    monkeypatch.setattr(literature, "search", _must_not_call_network)
    cfg = config.load_config()
    cfg.privacy = PrivacyConfig(mode="local_only")
    config.save_config(cfg)

    local_res = asyncio.run(
        hypothesis_engine.run_standalone_precedent_check(
            project["id"],
            idea_text="Quantum topological braiding in Majorana nanowire arrays at millikelvin temperatures",
            title="无关主题测试",
        )
    )
    assert local_res["ok"] is True
    assert local_res["check"]["mode"] == "local_only_retrieval"
    assert local_res["check"]["local_only"] is True
    assert local_res["check"]["privacy_blocked"] is True
    assert local_res["check"]["summary_meta"]["privacy_blocked"] is True
    assert isinstance(local_res["check"]["summary"], str)
    assert local_res["check"]["novelty_verdict"] == "insufficient_evidence"


def test_handoff_prompt_structure_and_unverified_exclusion() -> None:
    prompt = hypothesis_engine.build_experiment_handoff_prompt(
        {
            "id": "hyp_demo",
            "title": "轴向 P 配位 Fe-N4 假说",
            "gap_summary": "pH 3.0 条件下 Fe 浸出导致失活。",
            "hypothesis_statement": "轴向 P 配位抑制 Fe 溶出并维持高 k_obs。",
            "mechanism_rationale": "提升 Fe-N 键解离能。",
            "evidence_anchors": [
                {
                    "paper_id": "p1",
                    "title": "Fe-N-C Study",
                    "year": 2024,
                    "doi": "10.1021/acscatal.4c05511",
                    "page_number": 2,
                    "exact_quote": "XPS analysis confirmed Fe-N4 active sites.",
                    "quote_verified": True,
                    "source_scope": "fulltext",
                },
                {
                    "paper_id": "p1",
                    "title": "Fe-N-C Study",
                    "year": 2024,
                    "doi": "10.1021/acscatal.4c05511",
                    "page_number": None,
                    "exact_quote": "Fabricated claim that must not be cited.",
                    "quote_verified": False,
                    "source_scope": "unverified",
                },
            ],
            "novelty_verdict": "partial_overlap",
            "precedent_check": {
                "verdict_label": "部分重合",
                "precedents": [
                    {
                        "title": "Prior P-doped Fe-N-C",
                        "year": 2023,
                        "doi": "10.1016/j.apcatb.2023.122888",
                        "overlap_score": 0.46,
                    }
                ],
            },
            "feasibility": {
                "synthesis_or_impl_difficulty": "中等",
                "required_characterization_or_data": ["XPS", "ICP-OES"],
                "compute_or_resource_cost": "低",
                "key_failure_modes": ["FeP 团聚"],
                "mitigation_plan": "酸洗除杂",
            },
            "falsification_test": {
                "mvp_experiment": "5 轮循环降解与溶出测试",
                "control_groups": ["未掺杂 Fe-N4"],
                "quantitative_metrics": ["k_obs", "Fe 浸出率"],
                "falsification_threshold": "5 轮保持率 < 85% 证伪",
                "expected_timeline": "3 周",
            },
            "review_history": [
                {"revision_suggestion": "补充原位 XAS 验证配位稳定性。"}
            ],
        }
    )

    assert "XPS analysis confirmed Fe-N4 active sites." in prompt
    assert "p.2" in prompt
    assert "10.1021/acscatal.4c05511" in prompt
    assert "Fabricated claim that must not be cited." not in prompt
    assert "1 条未核验引用已排除" in prompt
    assert "10.1016/j.apcatb.2023.122888" in prompt
    assert "FeP 团聚" in prompt
    assert "5 轮保持率 < 85% 证伪" in prompt
    assert "原位 XAS" in prompt


def test_storage_crud_isolation_and_validation() -> None:
    proj_a = storage.create_project("R3 Storage Project A")
    proj_b = storage.create_project("R3 Storage Project B")

    h_a = storage.create_research_hypothesis(
        proj_a["id"],
        title="项目 A 假说",
        hypothesis_statement="项目 A 核心科学假说陈述。",
        status="draft",
    )
    h_b = storage.create_research_hypothesis(
        proj_b["id"],
        title="项目 B 假说",
        hypothesis_statement="项目 B 核心科学假说陈述。",
        status="shortlisted",
    )

    assert storage.get_research_hypothesis(proj_a["id"], h_b["id"]) is None
    assert len(storage.list_research_hypotheses(proj_a["id"])) == 1
    assert len(storage.list_research_hypotheses(proj_b["id"], status="shortlisted")) == 1
    assert storage.list_research_hypotheses(proj_b["id"], status="draft") == []

    updated = storage.update_research_hypothesis(
        proj_a["id"],
        h_a["id"],
        status="approved",
        pairwise_wins=2,
        pairwise_losses=1,
    )
    assert updated is not None
    assert updated["status"] == "approved"
    assert updated["pairwise_wins"] == 2
    assert updated["pairwise_losses"] == 1

    with pytest.raises(ValueError):
        storage.update_research_hypothesis(proj_a["id"], h_a["id"], status="invalid_state")

    pc = storage.save_precedent_check(
        proj_a["id"],
        hypothesis_id=h_a["id"],
        idea_text="项目 A 假说查新文本",
        novelty_verdict="novel",
        queries=["project a query"],
        precedents=[],
        summary={"total_checked": 0},
    )
    assert pc["project_id"] == proj_a["id"]
    assert len(storage.list_precedent_checks(proj_a["id"], hypothesis_id=h_a["id"])) == 1
    assert storage.list_precedent_checks(proj_b["id"]) == []

    assert storage.delete_research_hypothesis(proj_b["id"], h_a["id"]) is False
    assert storage.delete_research_hypothesis(proj_a["id"], h_a["id"]) is True
    assert storage.get_research_hypothesis(proj_a["id"], h_a["id"]) is None


def test_rest_routes_full_coverage_and_meta_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_no_live_models()
    client = TestClient(app)

    # 1. /api/meta capabilities announcement
    meta_resp = client.get("/api/meta")
    assert meta_resp.status_code == 200
    caps = meta_resp.json()["capabilities"]
    assert caps["literature_library"] is True
    assert caps["hypothesis_engine"] is True
    assert caps["precedent_check"] is True

    proj_resp = client.post("/api/projects", json={"name": "R3 REST 路由全覆盖测试"})
    assert proj_resp.status_code == 200
    project_id = proj_resp.json()["project"]["id"]

    # 404 on unknown project
    assert client.get("/api/projects/nonexistent_proj/library/hypotheses").status_code == 404

    # 2. GET /library/hypotheses (initially empty)
    list_empty = client.get(f"/api/projects/{project_id}/library/hypotheses")
    assert list_empty.status_code == 200
    assert list_empty.json() == {"hypotheses": [], "total": 0}

    # 3. POST /library/hypotheses/generate on empty library
    gen_empty = client.post(f"/api/projects/{project_id}/library/hypotheses/generate", json={"topic": "Fe-N-C"})
    assert gen_empty.status_code == 200
    assert gen_empty.json()["requires_library"] is True

    # Ingest materials PDF and enable 2 live model profiles in config + mock complete_chat
    ingested = _ingest_materials_paper(project_id)
    paper_id = ingested["paper"]["id"]

    monkeypatch.setattr(
        literature,
        "search",
        _mock_external_search_factory([
            {
                "title": "Fe-N-C peroxymonosulfate oxidation baseline",
                "authors": ["Wang L"],
                "year": 2023,
                "venue": "Environmental Science & Technology",
                "doi": "10.1021/acs.est.3c01122",
                "url": "https://doi.org/10.1021/acs.est.3c01122",
                "abstract": "Conventional Fe-N-C catalyst degrades BPA via PMS activation.",
                "sources": ["OpenAlex"],
            }
        ]),
    )

    cfg = config.load_config()
    cfg.chat = ChatModelConfig(
        provider_type="openai",
        base_url="https://api.example.invalid/v1",
        api_key="test-key-primary",
        model="mock-primary",
    )
    cfg.model_pool = [
        ModelProfile(
            id="pool_alpha",
            name="Alpha Reviewer",
            vendor="openai",
            provider_type="openai",
            base_url="https://api.example.invalid/v1",
            api_key="test-key-alpha",
            model="mock-alpha",
            enabled=True,
        ),
        ModelProfile(
            id="pool_beta",
            name="Beta Reviewer",
            vendor="openai",
            provider_type="openai",
            base_url="https://api.example.invalid/v1",
            api_key="test-key-beta",
            model="mock-beta",
            enabled=True,
        ),
    ]
    cfg.privacy = PrivacyConfig(mode="shield")
    config.save_config(cfg)

    async def _fake_complete_chat(*, cfg: ChatModelConfig, usage_purpose: str = "", messages: list[dict[str, Any]], **_kwargs):
        if usage_purpose == "hypothesis_generation":
            return LLMResponse(text=_sample_two_hypotheses_json(paper_id))
        # Parse hypothesis ids from user prompt for deterministic pairwise ballot
        user_msg = messages[-1]["content"]
        ids = [line.split('"hypothesis_id": "')[1].split('"')[0] for line in user_msg.splitlines() if '"hypothesis_id": "' in line]
        winner = ids[0] if ids else ""
        loser = ids[1] if len(ids) > 1 else ""
        return LLMResponse(
            text=json.dumps(
                {
                    "winner_id": winner,
                    "loser_id": loser,
                    "outcome": "win",
                    "rationale": f"{cfg.model} 认为首个假说实验阈值与机制支撑更严谨。",
                    "criteria_breakdown": {
                        "novelty_vs_precedents": "差异化明显",
                        "falsifiability": "定量阈值明确",
                        "feasibility": "表征方案闭环",
                        "scientific_rigor": "原句证据核验充分",
                    },
                    "revision_suggestions": {
                        winner: "补充 ICP-OES 检出限与平行样数量。",
                        loser: "量化介孔扩散系数。",
                    },
                },
                ensure_ascii=False,
            )
        )

    monkeypatch.setattr(hypothesis_engine, "complete_chat", _fake_complete_chat)

    gen_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/generate",
        json={"topic": "Fe-N-C 催化稳定性", "count": 2, "run_precedent_check": True},
    )
    assert gen_resp.status_code == 200
    gen_body = gen_resp.json()
    assert gen_body["ok"] is True
    assert len(gen_body["hypotheses"]) == 2
    _assert_no_elo_key(gen_body)
    hyp1_id = gen_body["hypotheses"][0]["id"]
    hyp2_id = gen_body["hypotheses"][1]["id"]

    # GET /library/hypotheses now returns 2
    list_resp = client.get(f"/api/projects/{project_id}/library/hypotheses")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 2

    # 4. PATCH /library/hypotheses/{hypothesis_id}
    patch_resp = client.patch(
        f"/api/projects/{project_id}/library/hypotheses/{hyp1_id}",
        json={"status": "shortlisted", "title": "轴向 P 配位 Fe-N4（精选）"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["ok"] is True
    assert patch_resp.json()["hypothesis"]["status"] == "shortlisted"
    assert patch_resp.json()["hypothesis"]["title"] == "轴向 P 配位 Fe-N4（精选）"

    bad_patch = client.patch(
        f"/api/projects/{project_id}/library/hypotheses/{hyp1_id}",
        json={"status": "unknown_status"},
    )
    assert bad_patch.status_code == 400

    # 5. POST /library/precedent-check (and empty idea -> 400)
    bad_pc = client.post(f"/api/projects/{project_id}/library/precedent-check", json={"idea_text": "   "})
    assert bad_pc.status_code == 400

    pc_resp = client.post(
        f"/api/projects/{project_id}/library/precedent-check",
        json={
            "idea_text": "Axial P-coordinated Fe-N4 single-atom catalyst for acidic peroxymonosulfate BPA oxidation",
            "title": "Fe-N4-P1 反查新",
            "hypothesis_id": hyp1_id,
            "limit": 5,
        },
    )
    assert pc_resp.status_code == 200
    pc_body = pc_resp.json()
    assert pc_body["ok"] is True
    assert pc_body["check"]["hypothesis_id"] == hyp1_id
    assert pc_body["hypothesis"]["id"] == hyp1_id
    assert pc_body["hypothesis"]["novelty_verdict"] == pc_body["check"]["novelty_verdict"]

    # 6. GET /library/precedent-checks
    checks_resp = client.get(
        f"/api/projects/{project_id}/library/precedent-checks",
        params={"hypothesis_id": hyp1_id},
    )
    assert checks_resp.status_code == 200
    assert checks_resp.json()["total"] >= 2

    # 7. POST /library/hypotheses/pairwise-review
    bad_review = client.post(
        f"/api/projects/{project_id}/library/hypotheses/pairwise-review",
        json={"hypothesis_ids": [hyp1_id]},
    )
    assert bad_review.status_code == 400

    review_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/pairwise-review",
        json={
            "hypothesis_ids": [hyp1_id, hyp2_id],
            "profile_ids": ["pool_alpha", "pool_beta"],
        },
    )
    assert review_resp.status_code == 200
    review_body = review_resp.json()
    assert review_body["ok"] is True
    assert review_body["review_mode"] == "multi_model_pairwise"
    assert len(review_body["matches"]) == 1
    assert review_body["matches"][0]["winner_id"] == hyp1_id
    _assert_no_elo_key(review_body)

    # 8. POST /library/hypotheses/{hypothesis_id}/handoff-prompt
    handoff_resp = client.post(
        f"/api/projects/{project_id}/library/hypotheses/{hyp1_id}/handoff-prompt"
    )
    assert handoff_resp.status_code == 200
    handoff_body = handoff_resp.json()
    assert handoff_body["ok"] is True
    assert handoff_body["hypothesis_id"] == hyp1_id
    assert handoff_body["workflow_mode"] == "ideation"
    assert "轴向 P 配位 Fe-N4（精选）" in handoff_body["prompt"]
    assert "10.1021/acscatal.4c05511" in handoff_body["prompt"]
    assert "ICP-OES" in handoff_body["prompt"]

    # 9. DELETE /library/hypotheses/{hypothesis_id}
    del_resp = client.delete(f"/api/projects/{project_id}/library/hypotheses/{hyp2_id}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "hypothesis_id": hyp2_id}

    del_again = client.delete(f"/api/projects/{project_id}/library/hypotheses/{hyp2_id}")
    assert del_again.status_code == 404

    list_after = client.get(f"/api/projects/{project_id}/library/hypotheses")
    assert list_after.status_code == 200
    assert list_after.json()["total"] == 1
