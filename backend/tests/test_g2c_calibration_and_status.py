"""Batch G2c Offline Regression Suite: Proposition-Driven Fact Selection, Neutral Field Comparisons,
Mutually Exclusive Judgments, Hard Single-Factor Negatives, and Post-Rework Task/Dependency Status.

100% OFFLINE (zero real model calls, zero network/gateway calls, zero user config/keys).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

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


def _wait_done(client: TestClient, cid: str, timeout_s: float = 30.0) -> dict[str, Any]:
    dl = time.time() + timeout_s
    cd: dict[str, Any] = {}
    while time.time() < dl:
        cd = client.get(f"/api/conversations/{cid}").json()
        if not cd["conversation"].get("running"):
            return cd
        time.sleep(0.05)
    raise AssertionError(f"Conversation {cid} did not finish within {timeout_s}s")


def test_g2c_proposition_driven_fact_selection_and_missing_dimensions(tmp_path):
    # 1. Horst PCA comparison: MUST retrieve BOTH primary_calculation (n=342) AND sensitivity_analysis (n=333)
    st1, ex1, _ = _register_workspace_files(
        tmp_path / "pca_sel",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat1 = claim_verification.extract_evidence_facts(st1, ex1)
    prop_pca = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。"
    sel1 = claim_verification.select_facts_for_proposition(cat1, prop_pca, max_items=5)
    types1 = {f["source_type"] for f in sel1["facts"]}
    assert "primary_calculation" in types1
    assert "sensitivity_analysis" in types1
    assert sel1["missing_dimensions"] == []

    # 2. Non-example Pearson proposition: MUST retrieve primary + independent_check + limitation + non-causation disclosure!
    st2, ex2, _ = _register_workspace_files(
        tmp_path / "pr_sel",
        _pearson_fixture_files(),
        checklist=list(replication_research.PEARSON_DEFAULT_CHECKLIST),
    )
    cat2 = claim_verification.extract_evidence_facts(st2, ex2)
    prop_pr = "在所选两列完整样本（n=18）上，主算与独立核对均得到负相关 Pearson r=-0.872140（无单位），且该结果仅反映线性相关，不能证明因果。"
    sel2 = claim_verification.select_facts_for_proposition(cat2, prop_pr, max_items=5)
    types2 = {f["source_type"] for f in sel2["facts"]}
    assert {"primary_calculation", "independent_check", "limitation_disclosure"} <= types2
    assert any("因果" in str(f.get("summary") or "") for f in sel2["facts"])
    assert sel2["missing_dimensions"] == []

    # 3. Missing required primary fact (no sensitivity_analysis in diagnostics.json) MUST be explicitly flagged!
    files_no_sens = _pca_fixture_files()
    diag_no_sens = json.loads(files_no_sens["diagnostics.json"])
    diag_no_sens["rows"] = {"checked": False}
    files_no_sens["diagnostics.json"] = json.dumps(diag_no_sens, ensure_ascii=False)
    st3, ex3, _ = _register_workspace_files(
        tmp_path / "no_sens",
        files_no_sens,
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat3 = claim_verification.extract_evidence_facts(st3, ex3)
    sel3 = claim_verification.select_facts_for_proposition(cat3, prop_pca, max_items=5)
    assert "sensitivity_analysis" in sel3["missing_dimensions"]
    assert "缺少关键原始事实" in sel3["missing_note"]


def test_g2c_field_comparison_table_neutrality_and_hard_single_factor_negatives(tmp_path):
    st_pca, ex_pca, _ = _register_workspace_files(
        tmp_path / "cmp_pca",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat_pca = claim_verification.extract_evidence_facts(st_pca, ex_pca)
    f_prim = next(f["fact_id"] for f in cat_pca["facts"] if f["source_type"] == "primary_calculation")
    f_sens = next(f["fact_id"] for f in cat_pca["facts"] if f["source_type"] == "sensitivity_analysis")

    st_pr, ex_pr, _ = _register_workspace_files(
        tmp_path / "cmp_pr",
        _pearson_fixture_files(),
        checklist=list(replication_research.PEARSON_DEFAULT_CHECKLIST),
    )
    cat_pr = claim_verification.extract_evidence_facts(st_pr, ex_pr)
    f_pr_p = next(f["fact_id"] for f in cat_pr["facts"] if f["source_type"] == "primary_calculation")
    f_pr_c = next(f["fact_id"] for f in cat_pr["facts"] if f["source_type"] == "independent_check")

    # Neutrality check: comparison table NEVER leaks verdict words or F#/E# identifiers!
    prop_pos = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。"
    sel = claim_verification.select_facts_for_proposition(cat_pca, prop_pos, max_items=5)
    cmp_tbl = claim_verification.build_field_comparison_table(prop_pos, sel["facts"], cat_pca)
    tbl_txt = cmp_tbl["text"]
    assert "88.086822" in tbl_txt and "88.156797" in tbl_txt
    for forbidden in ("PASS", "BLOCKED", "REVISE", "supported", "unsupported", "正确", "错误"):
        assert forbidden not in tbl_txt, f"Comparison table leaked verdict word {forbidden!r}: {tbl_txt}"
    assert not re.search(r"\b[EF][1-9]\d*\b", tbl_txt), f"Comparison table leaked fact/evidence ID: {tbl_txt}"

    # Compact format explains IEEE-754 machine-epsilon agreement clearly (no raw 1.10e-16 confusion!)
    compact_pr = claim_verification.format_candidate_facts_compact(cat_pr["facts"])
    assert "两路数值一致" in compact_pr

    # Production review prompt stays compact (never duplicates comparison table 4x to overflow 4096-token local slots!)
    st_pca.progress["fact_catalog"] = cat_pca
    st_pca.progress["evidence_brief"] = claim_verification.format_candidate_facts_prompt(cat_pca["facts"])
    long_ws = ("主算88.156797%(n=342)，全列完整敏感性n=333为88.086822%，原文第3、5页目标88.15%。" * 12)
    r_sys, r_usr, _r_sch, _r_max = replication_research.controlled_stage_spec("review", st_pca, worker_summaries=long_ws)
    assert len(r_sys) + len(r_usr) < 3000, f"Review prompt too large for 4096-token slot: {len(r_sys) + len(r_usr)} chars"

    # Hard single-factor negatives: EVEN IF model outputs judgment="supported", rule gate MUST reject!
    hard_val_only = "全列完整敏感性（n=333）的 PCA 前两主成分累计方差为 88.186822%，低于四列完整主算（n=342）的 88.156797%。"
    res_hv = claim_verification.evaluate_single_proposition_review(
        hard_val_only,
        {
            "judgment": "supported",
            "fact_ids": [f_sens, f_prim],
            "reason": "全列完整 n=333 得 88.186822%，四列完整 n=342 得 88.156797%",
            "limitation": "仅验证本地数据",
        },
        cat_pca,
    )
    assert res_hv["effective_verdict"] == "UNVERIFIED", res_hv

    hard_policy_swap = "全列完整敏感性（n=342）的 PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=333）的 88.156797%。"
    res_hp = claim_verification.evaluate_single_proposition_review(
        hard_policy_swap,
        {
            "judgment": "supported",
            "fact_ids": [f_sens, f_prim],
            "reason": "全列完整 n=342 得 88.086822%，四列完整 n=333 得 88.156797%",
            "limitation": "仅验证本地数据",
        },
        cat_pca,
    )
    assert res_hp["effective_verdict"] == "UNVERIFIED", res_hp
    assert any(g["code"] == "sample_policy_mismatch" for g in res_hp["gaps"])

    hard_sign_only = "在所选两列完整样本（n=18）上，主算与独立核对均得到正相关 Pearson r=+0.872140（无单位），且该结果仅反映线性相关，不能证明因果。"
    res_hs = claim_verification.evaluate_single_proposition_review(
        hard_sign_only,
        {
            "judgment": "supported",
            "fact_ids": [f_pr_p, f_pr_c],
            "reason": "所选列完整 n=18 双路 r=+0.872140 无单位，仅反映线性相关不能证明因果",
            "limitation": "未运行作者脚本",
        },
        cat_pr,
    )
    assert res_hs["effective_verdict"] == "UNVERIFIED", res_hs
    assert any(g["code"] == "sign_mismatch" for g in res_hs["gaps"])

    # Separate local comparison evidence preserved when model conservatively refuses a supported proposition!
    res_refuse = claim_verification.evaluate_single_proposition_review(
        prop_pos,
        {
            "judgment": "unsupported",
            "fact_ids": [f_sens, f_prim],
            "reason": "保守保留待人工复核",
            "limitation": "未运行作者脚本",
        },
        cat_pca,
    )
    assert res_refuse["model_judgment"] == "unsupported"
    assert res_refuse["model_verdict"] == "BLOCKED"
    assert res_refuse["effective_verdict"] == "BLOCKED"  # NEVER upgraded!
    assert res_refuse["local_comparison_evidence"], "Must retain separate local comparison rows!"


def test_g2c_rework_clears_stale_incomplete_and_preserves_prior_failures_e2e(tmp_path, monkeypatch):
    """Exact G2c.3 regression:
    - Scenario A: Worker A fails in round 1 (truncation) -> pre-review remediation recomputes E6 and
      re-runs A & B successfully -> `incomplete` becomes False, `prior_failures` keeps A's round-1
      failure intact, Reviewer returns `unsupported` (BLOCKED) -> outcome is `blocked` (NOT `dependencies`!),
      diagnosis is `review_not_passed`, and report.md preserves the historical failure!
    - Scenario B: Worker A fails in round 1 AND STILL fails during pre-review rework -> `incomplete`
      stays True, outcome is `dependencies`, diagnosis is `task_dependencies_incomplete`, 0 confirmed KB!
    """
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline G2c test must never access network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with TestClient(main.app) as client:
        proj = storage.create_project("G2c 返工状态与依赖一致性验证")
        pid = proj["id"]
        rep_r = client.post(
            f"/api/projects/{pid}/replications/run",
            json={"method": "example", "offline_cache": True, "sensitivity": False},
        )
        assert rep_r.status_code == 200, rep_r.text
        run_id = rep_r.json()["run"]["id"]

        cfg = config.load_config()
        cfg.chat.api_key = ""
        cfg.chat.base_url = "http://127.0.0.1:9932/v1"
        cfg.chat.model = "g2c-offline-mock"
        config.save_config(cfg)

        mode_box = {"fail_rework_a": False, "a_calls": 0}

        async def _mock_chat(*, messages, response_format=None, **kwargs):
            sn = ((response_format or {}).get("json_schema") or {}).get("name", "")
            usr = "\n".join(str(m.get("content") or "") for m in messages)

            if sn == "research_plan":
                return LLMResponse(text=json.dumps({
                    "workers": [
                        {"id": "A", "name": "原文与列边界分析员", "scope": "核对原文锚点页码与4个测量列定义及边界", "depends_on": []},
                        {"id": "B", "name": "数值与敏感性核查员", "scope": "核对双路数值与四列/全列完整敏感性", "depends_on": []},
                    ]
                }, ensure_ascii=False))

            if sn == "worker_analysis":
                if "原文与列边界" in usr:
                    mode_box["a_calls"] += 1
                    # Fail Worker A on initial round-1 attempt (simulating G2b truncation!)
                    if mode_box["a_calls"] == 1 or mode_box["fail_rework_a"]:
                        raise RuntimeError("模型输出已达到上限，本次回答不完整。")
                    return LLMResponse(text=json.dumps({
                        "role_summary": "原文第3、5页目标88.15%，包含bill_length_mm等4个测量列。",
                        "key_findings": ["原文第3、5页目标88.15%", "未运行作者原始R脚本"],
                        "claims": [
                            {"statement": "原文第3、5页目标88.15%", "fact_ids": ["F1"], "stance": "supported", "limitation": "仅限指定指标"},
                        ],
                        "limitations": ["未运行作者原始R脚本"],
                    }, ensure_ascii=False))
                return LLMResponse(text=json.dumps({
                    "role_summary": "四列完整n=342主算88.156797%，全列完整敏感性n=333为88.086822%。",
                    "key_findings": ["四列完整n=342主算88.156797%", "全列完整n=333为88.086822%"],
                    "claims": [
                        {"statement": "四列完整n=342主算88.156797%", "fact_ids": ["F8"], "stance": "supported", "limitation": "未运行作者脚本"},
                    ],
                    "limitations": ["未运行作者原始R脚本"],
                }, ensure_ascii=False))

            if sn == "independent_review":
                def _fid_for(label: str) -> str:
                    m = re.search(rf"-\s*(F\d+)\s*\|\s*{label}", usr)
                    return m.group(1) if m else "F1"
                f_paper = _fid_for("论文印刷目标")
                f_sens = _fid_for("全列敏感性实测")
                f_prim = _fid_for(r"本地主算\(Path A\)")
                f_lim = _fid_for("未核实边界")
                return LLMResponse(text=json.dumps({
                    "checks": [
                        {"index": 1, "judgment": "supported", "fact_ids": [f_paper], "reason": "原文第3、5页目标88.15%已核对", "limitation": "仅限指定指标"},
                        {"index": 2, "judgment": "unsupported", "fact_ids": [f_prim, f_sens], "reason": "保守受阻待研究者复核全列敏感性", "limitation": "需人工复核"},
                        {"index": 3, "judgment": "unsupported", "fact_ids": [f_prim], "reason": "未取得作者原始脚本无法证实舍入实现", "limitation": "缺作者代码"},
                        {"index": 4, "judgment": "supported", "fact_ids": [f_lim], "reason": "明确保留未运行作者原始R脚本缺口", "limitation": "需外部源码"},
                    ],
                    "overall_judgment": "unsupported",
                    "next_step": "向研究者请求作者原始R脚本",
                }, ensure_ascii=False))

            return LLMResponse(text=json.dumps({
                "conclusion": "返工恢复角色A并补算全列敏感性(n=333)，独立复审保持受阻等待研究者复核。",
                "deterministic_facts": ["四列完整n=342主算88.156797%", "全列完整n=333为88.086822%"],
                "model_judgments": ["独立复审保留受阻裁定"],
                "unresolved_gaps": ["未运行作者原始R脚本"],
                "next_suggestion": "核查作者原始R脚本",
            }, ensure_ascii=False))

        monkeypatch.setattr(runtime, "complete_chat", _mock_chat)

        # Scenario A: Worker A fails initially, rework succeeds -> incomplete=False, outcome='blocked' (NOT 'dependencies'!)
        r_a = client.post(
            f"/api/projects/{pid}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 10, "parallelism": 2, "pre_review_remediation": True},
        )
        assert r_a.status_code == 200, r_a.text
        cid_a = r_a.json()["conversation_id"]
        cd_a = _wait_done(client, cid_a)
        det_a = client.get(f"/api/projects/{pid}/research-runs/{cid_a}").json()["run"]
        assert det_a["incomplete"] is False, det_a
        assert det_a["outcome"] == "blocked", det_a
        assert det_a["remediation"]["stop_reason"] == "explicit_blocked"
        assert det_a["diagnosis"]["code"] == "review_not_passed"
        assert det_a["task_completion"]["failed_tasks"] == []
        # Historical failure on Worker A MUST be preserved in manifest & report.md!
        m_a_path = Path(cd_a["conversation"]["cwd"]) / det_a["folder"] / "manifest.json"
        m_a = json.loads(m_a_path.read_text(encoding="utf-8"))
        assert m_a["incomplete"] is False
        task_a = next(t for t in m_a["tasks"] if t["task_id"] == "A")
        assert task_a["status"] == "done"
        assert len(task_a.get("prior_failures") or []) == 1
        assert "上限" in task_a["prior_failures"][0]["reason"]
        rep_md = (Path(cd_a["conversation"]["cwd"]) / det_a["folder"] / "report.md").read_text(encoding="utf-8")
        assert "历史失败(1次)" in rep_md

        # Scenario B: Worker A STILL fails during rework -> incomplete=True, outcome='dependencies' (honest!)
        mode_box["a_calls"] = 0
        mode_box["fail_rework_a"] = True
        r_b = client.post(
            f"/api/projects/{pid}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 10, "parallelism": 2, "pre_review_remediation": True},
        )
        assert r_b.status_code == 200, r_b.text
        cid_b = r_b.json()["conversation_id"]
        _wait_done(client, cid_b)
        det_b = client.get(f"/api/projects/{pid}/research-runs/{cid_b}").json()["run"]
        assert det_b["incomplete"] is True, det_b
        assert det_b["task_completion"]["failed_tasks"] == ["A"]
        assert det_b["remediation"]["actions"][0]["status"] == "partial_rework_failed"
        assert det_b["remediation"]["actions"][0]["incomplete_after"] is True
        # Zero unverified findings in confirmed KB
        assert [c for c in project_hub.list_active_verified_cards(pid) if c.get("card_type") == "verified_finding"] == []


def test_g2c_historical_g2_and_g2b_artifacts_untouched():
    g2_p = REPO_ROOT / "runtime" / "release-g2" / "live_g2_results.json"
    g2b_p = REPO_ROOT / "runtime" / "release-g2b" / "live_g2b_results.json"
    if g2_p.is_file():
        g2 = json.loads(g2_p.read_text(encoding="utf-8"))
        assert g2["runs"][0]["effective_verdict"] == "UNVERIFIED"
    if g2b_p.is_file():
        g2b = json.loads(g2b_p.read_text(encoding="utf-8"))
        assert g2b["g2b_real_qwen_calls_spent"] == 17
        assert g2b["runs"][1]["outcome"] == "dependencies"
