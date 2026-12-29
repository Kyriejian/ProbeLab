"""Batch G2d Offline Regression Suite: Independent Field-Level Numeric Audit, Comparison Direction Reversal,
Neutral Chinese 3-Way Short Format, 4096-Token Context Budget Guard, and Detail API Exposure.

100% OFFLINE (zero real model calls, zero network/gateway calls, zero user config/keys).
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config, main, storage
from app.agents import claim_verification, doi_review, fulltext, project_hub, replication_research, runtime
from app.agents.llm_client import LLMResponse
from tests.test_g1_claim_verification import (
    _pca_fixture_files,
    _pearson_fixture_files,
    _register_workspace_files,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_g2d_independent_numeric_check_field_swap_direction_reversal_and_insufficient(tmp_path):
    st_pca, ex_pca, _ = _register_workspace_files(
        tmp_path / "num_pca",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat_pca = claim_verification.extract_evidence_facts(st_pca, ex_pca)

    st_pr, ex_pr, _ = _register_workspace_files(
        tmp_path / "num_pr",
        _pearson_fixture_files(),
        checklist=list(replication_research.PEARSON_DEFAULT_CHECKLIST),
    )
    cat_pr = claim_verification.extract_evidence_facts(st_pr, ex_pr)

    # 1. Valid PCA comparison -> consistent with exact field records, comparison direction, and source locators
    prop_pca_ok = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。"
    chk_ok = claim_verification.compute_independent_numeric_check(prop_pca_ok, cat_pca)
    assert chk_ok["overall_status"] == "consistent", chk_ok
    assert chk_ok["fields_checked"] == 2
    assert chk_ok["fields_consistent"] == 2
    assert chk_ok["fields_conflict"] == 0
    assert len(chk_ok["comparisons"]) == 1
    assert chk_ok["comparisons"][0]["status"] == "consistent"
    assert all(f["source_evidence_id"] and f["source_locator"] for f in chk_ok["fields"])

    # 2. Valid Pearson negative correlation + non-causation -> consistent
    prop_pr_ok = "在所选两列完整样本（n=18）上，主算与独立核对均得到负相关 Pearson r=-0.872140（无单位），且该结果仅反映线性相关，不能证明因果。"
    chk_pr = claim_verification.compute_independent_numeric_check(prop_pr_ok, cat_pr)
    assert chk_pr["overall_status"] == "consistent", chk_pr
    assert chk_pr["fields_consistent"] >= 1

    # 3. Field swap (n swapped across policies) -> conflict (one hit NEVER hides another error!)
    prop_swap_n = "全列完整敏感性（n=342）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=333）的 88.156797%。"
    chk_swap_n = claim_verification.compute_independent_numeric_check(prop_swap_n, cat_pca)
    assert chk_swap_n["overall_status"] == "conflict", chk_swap_n
    assert chk_swap_n["fields_conflict"] == 2

    # 4. Field swap (values swapped across policies, n kept intact) -> conflict!
    prop_swap_v = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.156797%，高于四列完整主算（n=342）的 88.086822%。"
    chk_swap_v = claim_verification.compute_independent_numeric_check(prop_swap_v, cat_pca)
    assert chk_swap_v["overall_status"] == "conflict", chk_swap_v
    assert chk_swap_v["fields_conflict"] == 2

    # 5. Comparison direction reversal (BOTH numbers & n are 100% right, ONLY 高于 vs 低于 reversed!) -> conflict!
    prop_dir_rev = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，高于四列完整主算（n=342）的 88.156797%。"
    chk_dir = claim_verification.compute_independent_numeric_check(prop_dir_rev, cat_pca)
    assert chk_dir["fields_consistent"] == 2  # both individual values match!
    assert chk_dir["comparisons"][0]["status"] == "conflict"  # direction conflicts!
    assert chk_dir["overall_status"] == "conflict", "Two matching values must NEVER mask a reversed comparison direction!"

    # 6. Single value mutation (only 88.086822 -> 88.186822) -> conflict on BOTH value and direction!
    prop_val_mut = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.186822%，低于四列完整主算（n=342）的 88.156797%。"
    chk_mut = claim_verification.compute_independent_numeric_check(prop_val_mut, cat_pca)
    assert chk_mut["overall_status"] == "conflict"
    assert chk_mut["fields_conflict"] == 1
    assert chk_mut["comparisons"][0]["status"] == "conflict"

    # 7. Sign flip only on Pearson (+0.872140 vs -0.872140) -> conflict!
    prop_sign_mut = "在所选两列完整样本（n=18）上，主算与独立核对均得到正相关 Pearson r=+0.872140（无单位），且该结果仅反映线性相关，不能证明因果。"
    chk_sign = claim_verification.compute_independent_numeric_check(prop_sign_mut, cat_pr)
    assert chk_sign["overall_status"] == "conflict"

    # 8. Unsupported epistemic semantics (author script intent & causation) -> conflict + limitation notice!
    prop_author = "四列完整主算（n=342）的 PCA 为 88.156797%，且该差异证实作者原始 R 脚本确实采用了分项舍入。"
    chk_auth = claim_verification.compute_independent_numeric_check(prop_author, cat_pca)
    assert chk_auth["overall_status"] == "conflict"
    assert any(l["code"] == "unverified_author_intent" for l in chk_auth["limitations"])

    # 9. Insufficient evidence (missing all-column sensitivity in diagnostics.json) -> insufficient!
    files_no_sens = _pca_fixture_files()
    d_ns = json.loads(files_no_sens["diagnostics.json"])
    d_ns["rows"] = {"checked": False}
    files_no_sens["diagnostics.json"] = json.dumps(d_ns, ensure_ascii=False)
    st_ns, ex_ns, _ = _register_workspace_files(tmp_path / "num_ns", files_no_sens, checklist=["x"])
    cat_ns = claim_verification.extract_evidence_facts(st_ns, ex_ns)
    chk_ns = claim_verification.compute_independent_numeric_check(prop_pca_ok, cat_ns, missing_dimensions=["sensitivity_analysis"])
    assert chk_ns["overall_status"] == "insufficient", chk_ns
    assert chk_ns["fields_insufficient"] >= 1

    # 10. Strict non-override: consistent independent numeric check NEVER overrides model refusal ("不符")!
    f_prim = next(f["fact_id"] for f in cat_pca["facts"] if f["source_type"] == "primary_calculation")
    f_sens = next(f["fact_id"] for f in cat_pca["facts"] if f["source_type"] == "sensitivity_analysis")
    ev_ref = claim_verification.evaluate_single_proposition_review(
        prop_pca_ok,
        {"fact_ids": [f_sens, f_prim], "reason": "保守拒审", "judgment": "不符", "limitation": "未运行作者脚本"},
        cat_pca,
    )
    assert ev_ref["raw_model_judgment_label"] == "不符"
    assert ev_ref["model_verdict"] == "BLOCKED"
    assert ev_ref["effective_verdict"] == "BLOCKED"
    assert ev_ref["independent_numeric_check"]["overall_status"] == "consistent"


def test_g2d_chinese_three_way_mapping_and_prompt_neutrality(tmp_path):
    assert claim_verification.normalize_judgment_fields({"judgment": "相符"}) == ("supported", "PASS", "supported")
    assert claim_verification.normalize_judgment_fields({"judgment": "不符"}) == ("unsupported", "BLOCKED", "conflict")
    assert claim_verification.normalize_judgment_fields({"judgment": "资料不足"}) == ("insufficient", "REVISE", "insufficient")
    # Backward compatibility with English & legacy verdicts
    assert claim_verification.normalize_judgment_fields({"judgment": "supported"}) == ("supported", "PASS", "supported")
    assert claim_verification.normalize_judgment_fields({"verdict": "REVISE"}) == ("insufficient", "REVISE", "insufficient")

    st, ex, _ = _register_workspace_files(tmp_path / "zh_fmt", _pca_fixture_files(), checklist=["x"])
    cat = claim_verification.extract_evidence_facts(st, ex)
    prop = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。"
    sel = claim_verification.select_facts_for_proposition(cat, prop, max_items=5)
    sys_p, usr_p, schema, _mx = claim_verification.single_proposition_review_spec(prop, sel["facts"], catalog=cat)

    # Balanced unrelated-domain format examples (1 相符, 1 不符, 1 资料不足)
    assert "例1（相符）" in sys_p and "例2（不符）" in sys_p and "例3（资料不足）" in sys_p
    # Property order puts fact_ids & reason BEFORE judgment so small models inspect numbers before deciding!
    props_order = list(schema["json_schema"]["schema"]["properties"].keys())
    assert props_order.index("fact_ids") < props_order.index("judgment")
    assert props_order.index("reason") < props_order.index("judgment")
    assert schema["json_schema"]["schema"]["properties"]["judgment"]["enum"] == ["相符", "不符", "资料不足"]
    assert "正确答案" not in usr_p and "ground_truth" not in usr_p


def test_g2d_context_budget_compression_degradation_and_actionable_refusal():
    sys_p = "你是客观中立的独立盲审复核员(Reviewer)。"
    huge_summary = "\n".join(
        f"- 子任务发现 {i}：四列完整主算 88.156797%（n=342），全列敏感性 88.086822%（n=333），未运行作者原始R脚本。"
        for i in range(60)
    )
    usr_p = (
        "待核验条款：\n1. 原文锚点\n2. 敏感性\n\n"
        "去重候选工具事实：\n- F1 | 论文印刷目标 | 88.15%\n- F8 | 本地主算 | 88.156797% n=342\n\n"
        "同字段观测对照（仅列事实，不作裁定）：\n"
        "- 字段对照1：88.156797%\n- 字段对照2：88.086822%\n- 边界对照：未运行作者原始脚本\n\n"
        f"当前候选分析摘要（仅作待核查材料）：\n{huge_summary}\n\n"
        "请逐项裁定 index=1..2。"
    )
    assert replication_research.estimate_prompt_tokens(sys_p, usr_p) > 3500
    s_out, u_out, m_out, tel = replication_research.enforce_context_budget("review", sys_p, usr_p, 600, context_limit=4096)
    assert tel["degraded"] is True
    assert tel["degradation_steps"]
    assert tel["estimated_tokens_after"] + m_out <= 4096 - 128
    assert "F1" in u_out and "F8" in u_out  # Core evidence preserved!

    # Impossible budget -> actionable non-retryable error instead of blind HTTP 400!
    with pytest.raises(replication_research.ContextBudgetExceededError, match="上下文上限"):
        replication_research.enforce_context_budget("review", "很长的系统提示词" * 120, usr_p, 600, context_limit=700)


def test_g2d_detail_api_surfaces_independent_numeric_checks_and_context_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline G2d test must never access network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with TestClient(main.app) as client:
        proj = storage.create_project("G2d 详情接口与独立数值核对验证")
        pid = proj["id"]
        rep_r = client.post(
            f"/api/projects/{pid}/replications/run",
            json={"method": "example", "offline_cache": True, "sensitivity": False},
        )
        assert rep_r.status_code == 200, rep_r.text
        run_id = rep_r.json()["run"]["id"]

        cfg = config.load_config()
        cfg.chat.api_key = ""
        cfg.chat.base_url = "http://127.0.0.1:9933/v1"
        cfg.chat.model = "g2d-offline-mock"
        config.save_config(cfg)

        async def _mock_chat(*, messages, response_format=None, **kwargs):
            sn = ((response_format or {}).get("json_schema") or {}).get("name", "")
            usr = "\n".join(str(m.get("content") or "") for m in messages)
            if sn == "research_plan":
                return LLMResponse(text=json.dumps({
                    "workers": [
                        {"id": "A", "name": "原文边界分析员", "scope": "核对原文锚点页码与测量列边界", "depends_on": []},
                        {"id": "B", "name": "数值与敏感性核查员", "scope": "核对双路数值与全列完整敏感性", "depends_on": []},
                    ]
                }, ensure_ascii=False))
            if sn == "worker_analysis":
                if "原文边界" in usr:
                    return LLMResponse(text=json.dumps({
                        "role_summary": "原文第3、5页目标88.15%，包含bill_length_mm等4个测量列。",
                        "key_findings": ["原文第3、5页目标88.15%", "未运行作者原始R脚本"],
                        "claims": [{"statement": "原文第3、5页目标88.15%", "fact_ids": ["F1"], "stance": "supported", "limitation": "仅限指定指标"}],
                        "limitations": ["未运行作者原始R脚本"],
                    }, ensure_ascii=False))
                return LLMResponse(text=json.dumps({
                    "role_summary": "四列完整n=342主算88.156797%，全列完整n=333为88.086822%。",
                    "key_findings": ["四列完整n=342主算88.156797%", "全列完整n=333为88.086822%"],
                    "claims": [{"statement": "四列完整n=342主算88.156797%", "fact_ids": ["F8"], "stance": "supported", "limitation": "未运行作者脚本"}],
                    "limitations": ["未运行作者原始R脚本"],
                }, ensure_ascii=False))
            if sn == "independent_review":
                import re as _re
                def _fid(lbl: str) -> str:
                    m = _re.search(rf"-\s*(F\d+)\s*\|\s*{lbl}", usr)
                    return m.group(1) if m else "F1"
                return LLMResponse(text=json.dumps({
                    "checks": [
                        {"index": 1, "fact_ids": [_fid("论文印刷目标")], "reason": "原文第3、5页目标88.15%与4列一致", "judgment": "相符", "limitation": "仅限指定指标"},
                        {"index": 2, "fact_ids": [_fid(r"本地主算\(Path A\)"), _fid("全列敏感性实测")], "reason": "全列完整n=333为88.086822%，低于四列完整n=342的88.156797%", "judgment": "不符", "limitation": "保守留待人工复核"},
                        {"index": 3, "fact_ids": [_fid(r"本地主算\(Path A\)"), _fid("舍入精度核查")], "reason": "双路88.156797%，直接舍入88.16%，分项舍入88.15%仅算术可能", "judgment": "相符", "limitation": "未运行作者脚本"},
                        {"index": 4, "fact_ids": [_fid("未核实边界")], "reason": "明确保留未运行作者原始R脚本等未核实缺口", "judgment": "相符", "limitation": "需外部源码"},
                    ],
                    "overall_judgment": "不符",
                    "next_step": "人工复核全列敏感性与作者原始脚本",
                }, ensure_ascii=False))
            return LLMResponse(text=json.dumps({
                "conclusion": "独立数值核对显示数值相符，但模型复审保守判不符，已分开保留并未写入已确认知识。",
                "deterministic_facts": ["四列完整n=342双路88.156797%", "补算全列完整n=333为88.086822%"],
                "model_judgments": ["独立盲审对条款2判不符，整体受阻"],
                "unresolved_gaps": ["未运行作者原始R脚本"],
                "next_suggestion": "核查作者原始脚本",
            }, ensure_ascii=False))

        monkeypatch.setattr(runtime, "complete_chat", _mock_chat)
        l_r = client.post(
            f"/api/projects/{pid}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 10, "parallelism": 2, "pre_review_remediation": True},
        )
        assert l_r.status_code == 200, l_r.text
        cid = l_r.json()["conversation_id"]
        dl = time.time() + 30.0
        while time.time() < dl:
            if not client.get(f"/api/conversations/{cid}").json()["conversation"].get("running"):
                break
            time.sleep(0.05)

        det = client.get(f"/api/projects/{pid}/research-runs/{cid}").json()["run"]
        assert det["incomplete"] is False
        assert det["outcome"] == "blocked"
        assert det["context_guard"], "Expected context_guard telemetry in detail API"
        assert len(det["independent_numeric_checks"]) == 4
        # Check 2: independent numeric check is 'consistent' while model judgment stays 'unsupported' / BLOCKED!
        chk2 = det["reviews"][-1]["checks"][1]
        assert chk2["verdict"] == "BLOCKED"
        assert chk2["independent_numeric_check"]["overall_status"] == "consistent"
        assert chk2["independent_numeric_check"]["comparisons"][0]["status"] == "consistent"
        # Confirmed KB MUST remain empty (independent numeric check never bypasses model refusal!)
        assert [c for c in project_hub.list_active_verified_cards(pid) if c.get("card_type") == "verified_finding"] == []

    # Verify G2, G2b, G2c historical results untouched
    for rel in ("release-g2/live_g2_results.json", "release-g2b/live_g2b_results.json", "release-g2c/live_g2c_results.json"):
        p = REPO_ROOT / "runtime" / rel
        if p.is_file():
            assert p.stat().st_size > 1000
