"""Batch G2b Offline Paired, Adversarial & Order-Permutation Regression Suite.

100% OFFLINE (zero real model calls, zero network/gateway calls, zero user config/keys).
Verifies every G2b.1, G2b.2, and G2b.3 requirement:
1. Bilingual single/multi-page parsing (`第3、5页`, `锚定页码=[3, 5]`, `page 3,5`, `pp. 3, 5`)
   without false numeric mismatches AND without swallowing adjacent wrong numbers or wrong pages.
2. Per-subclause local binding preventing multi-citation loopholes (swapped sample policies,
   swapped paper-printed vs local-primary values, swapped group values, same value wrong sign/unit).
3. Fact-ID-first binding (`model_evidence_ids=[]`, deterministic `mapped_evidence_ids`,
   `evidence_binding_mode="mapped_from_fact_ids"`), F/E pairing contradiction, body-text vs
   structured citation contradiction (exact G2 Run 2 failure mode), duplicate citations,
   title-echo/placeholder rejection, dual-policy insufficiency, and honest hedging/refusal.
4. Blind-review candidate-order permutation invariance & single-proposition rule gating.
5. Historical G2 artifact non-mutation & backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.agents import claim_verification, replication_research
from tests.test_g1_claim_verification import (
    _pca_fixture_files,
    _pearson_fixture_files,
    _register_workspace_files,
    _run_review_case,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _pca_with_groups_files() -> dict[str, str]:
    files = _pca_fixture_files()
    rec = json.loads(files["audit_record.json"])
    rec["extra_analyses"] = {
        "grouped_correlations": {
            "overall_r": 0.656181,
            "groups": [
                {"name": "Adelie", "n": 151, "value": 0.388321},
                {"name": "Chinstrap", "n": 68, "value": 0.653536},
                {"name": "Gentoo", "n": 123, "value": 0.643384},
            ],
        }
    }
    files["audit_record.json"] = json.dumps(rec, ensure_ascii=False)
    return files


def test_g2b_multipage_bilingual_and_adjacent_number_safety(tmp_path):
    st, ex, _ = _register_workspace_files(
        tmp_path / "pages",
        _pca_fixture_files(anchor_pages=[3, 5]),
        checklist=["核对论文原文锚点页码与宣称指标"],
    )
    cat = claim_verification.extract_evidence_facts(st, ex)
    f_paper = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "paper_target")

    # 1. All valid bilingual single/multi-page formats MUST PASS (zero false value_mismatch on 3 or 5!)
    valid_reasons = [
        "原文第3、5页目标88.15%，包含bill_length_mm等4个测量列",
        "原文第3,5页目标88.15%",
        "原文第3和5页目标88.15%",
        "锚定页码=[3, 5]，论文印刷目标88.15%",
        "paper target 88.15% at page 3,5",
        "paper target 88.15% on pages 3, 5",
        "paper target 88.15% (pp. 3, 5)",
    ]
    for reason in valid_reasons:
        res = claim_verification.verify_claim_against_facts(
            {
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_paper],
                "reason": reason,
                "limitation": "仅验证指定指标",
            },
            cat,
            clause_text="核对论文原文锚点页码与宣称指标",
        )
        assert res["effective_verdict"] == "PASS", f"Expected PASS for {reason!r}, got {res}"
        assert res["model_evidence_ids"] == []
        assert res["mapped_evidence_ids"] == ["E1"]
        assert res["evidence_binding_mode"] == "mapped_from_fact_ids"

    # 2. Wrong page inside a multi-page list MUST still be caught one-by-one!
    wrong_page_reasons = [
        "原文第3、9页目标88.15%",
        "锚定页码=[3, 9]，目标88.15%",
        "paper target 88.15% at page 3, 9",
        "paper target 88.15% on pp. 3-5",  # page 4 is NOT in [3, 5]!
    ]
    for reason in wrong_page_reasons:
        res = claim_verification.verify_claim_against_facts(
            {"verdict": "PASS", "stance": "supported", "fact_ids": [f_paper], "reason": reason},
            cat,
            clause_text="核对论文原文锚点页码、宣称指标与4个测量列定义",
        )
        assert res["effective_verdict"] == "UNVERIFIED", f"Should reject wrong page in {reason!r}"
        assert any(g["code"] == "wrong_page_anchor" for g in res["gaps"]), res["gaps"]

    # 3. Adjacent wrong numbers or wrong n= next to a page list MUST NOT be swallowed!
    adjacent_wrong_reasons = [
        ("第3、5页，目标99.9%", "value_mismatch"),
        ("page 3, 5, 88.99%", "value_mismatch"),
        ("page 3,5; 99%", "value_mismatch"),
        ("锚定页码=[3, 5]，目标 91.20%", "value_mismatch"),
    ]
    for reason, expected_code in adjacent_wrong_reasons:
        res = claim_verification.verify_claim_against_facts(
            {"verdict": "PASS", "stance": "supported", "fact_ids": [f_paper], "reason": reason},
            cat,
            clause_text="核对论文原文锚点页码、宣称指标与4个测量列定义",
        )
        assert res["effective_verdict"] == "UNVERIFIED", f"Adjacent wrong value swallowed in {reason!r}: {res}"
        assert any(g["code"] == expected_code for g in res["gaps"]), res["gaps"]


def test_g2b_paired_semantic_swaps_and_local_binding(tmp_path):
    st, ex, _ = _register_workspace_files(
        tmp_path / "swaps",
        _pca_with_groups_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat = claim_verification.extract_evidence_facts(st, ex)
    f_paper = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "paper_target")
    f_prim = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "primary_calculation")
    f_sens = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "sensitivity_analysis")
    f_adelie = next(f["fact_id"] for f in cat["facts"] if f.get("group_name") == "Adelie")
    f_gentoo = next(f["fact_id"] for f in cat["facts"] if f.get("group_name") == "Gentoo")

    # Pair 1: Sample policy <-> value binding EVEN WHEN both F_prim & F_sens are cited!
    ok_pol = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_prim, f_sens],
            "reason": "四列完整 n=342 主算 88.156797%，全列完整 n=333 敏感性 88.086822%",
            "limitation": "未做多重插补",
        },
        cat,
        clause_text=replication_research.DEFAULT_CHECKLIST[1],
    )
    assert ok_pol["effective_verdict"] == "PASS", ok_pol

    swapped_pol = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_prim, f_sens],
            "reason": "四列完整 n=342 为 88.086822%，全列完整 n=333 为 88.156797%",
            "limitation": "未做多重插补",
        },
        cat,
        clause_text=replication_research.DEFAULT_CHECKLIST[1],
    )
    assert swapped_pol["effective_verdict"] == "UNVERIFIED", swapped_pol
    assert any(g["code"] == "sample_policy_mismatch" for g in swapped_pol["gaps"]), swapped_pol["gaps"]

    # Pair 2: Source role swap (paper printed vs local primary) EVEN WHEN both F_paper & F_prim are cited!
    ok_src = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_paper, f_prim],
            "reason": "论文印刷目标 88.15%，本地主算 88.156797%",
            "limitation": "未运行作者脚本",
        },
        cat,
    )
    assert ok_src["effective_verdict"] == "PASS", ok_src

    swapped_src = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_paper, f_prim],
            "reason": "论文印刷目标 88.156797%，本地主算 88.15%",
            "limitation": "未运行作者脚本",
        },
        cat,
    )
    assert swapped_src["effective_verdict"] == "UNVERIFIED", swapped_src
    assert any(g["code"] == "value_mismatch" for g in swapped_src["gaps"]), swapped_src["gaps"]

    # Pair 3: Group swap (Adelie vs Gentoo) EVEN WHEN both group facts are cited!
    ok_grp = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_adelie, f_gentoo],
            "reason": "Adelie 分组 r=0.388321 (n=151)，Gentoo 分组 r=0.643384 (n=123)",
            "limitation": "仅反映组内线性相关",
        },
        cat,
    )
    assert ok_grp["effective_verdict"] == "PASS", ok_grp

    swapped_grp = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_adelie, f_gentoo],
            "reason": "Adelie 分组 r=0.643384 (n=151)，Gentoo 分组 r=0.388321 (n=123)",
            "limitation": "仅反映组内线性相关",
        },
        cat,
    )
    assert swapped_grp["effective_verdict"] == "UNVERIFIED", swapped_grp
    assert any(g["code"] == "column_or_metric_mismatch" for g in swapped_grp["gaps"]), swapped_grp["gaps"]

    # Pair 4: Same numeric magnitude with wrong sign & wrong unit on non-sample Pearson
    st_p, ex_p, _ = _register_workspace_files(
        tmp_path / "pearson_sign",
        _pearson_fixture_files(primary_val=-0.872140),
        checklist=list(replication_research.PEARSON_DEFAULT_CHECKLIST),
    )
    cat_p = claim_verification.extract_evidence_facts(st_p, ex_p)
    f_p_prim = next(f["fact_id"] for f in cat_p["facts"] if f["source_type"] == "primary_calculation")
    wrong_sign = claim_verification.verify_claim_against_facts(
        {"verdict": "PASS", "stance": "supported", "fact_ids": [f_p_prim], "reason": "本地主算 r=+0.872140"},
        cat_p,
    )
    assert wrong_sign["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "sign_mismatch" for g in wrong_sign["gaps"])

    wrong_unit = claim_verification.verify_claim_against_facts(
        {"verdict": "PASS", "stance": "supported", "fact_ids": [f_p_prim], "reason": "本地主算 r=-0.872140%"},
        cat_p,
    )
    assert wrong_unit["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "unit_mismatch" for g in wrong_unit["gaps"])


def test_g2b_fact_id_binding_contradictions_duplicates_echo_and_hedging(tmp_path):
    st, ex, _ = _register_workspace_files(
        tmp_path / "contra",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat = claim_verification.extract_evidence_facts(st, ex)
    f_paper = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "paper_target")
    f_prim = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "primary_calculation")
    f_sens = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "sensitivity_analysis")
    f_prec = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "precision_rounding")

    # 1. Exact G2 Run 2 failure mode: body text cites F_sens [E3] while structured evidence_ids is ["E2"] & fact_ids=[]!
    body_contra = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [],
            "evidence_ids": ["E2"],
            "reason": f"{f_sens} [E3] 全列完整 n=333 估计值 88.086822%",
        },
        cat,
        clause_text=replication_research.DEFAULT_CHECKLIST[1],
    )
    assert body_contra["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "citation_contradiction" for g in body_contra["gaps"]), body_contra["gaps"]

    # 2. Structured F/E pairing contradiction: fact_ids=[f_prim] (from E2) paired with evidence_ids=["E1"]!
    pair_contra = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_prim],
            "evidence_ids": ["E1"],
            "reason": "本地主算 88.156797%，n=342",
        },
        cat,
    )
    assert pair_contra["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "citation_contradiction" for g in pair_contra["gaps"]), pair_contra["gaps"]

    # 3. Duplicate structured citations (e.g. ["E2", "E2", "E2"] or [f_prim, f_prim]) MUST be rejected!
    dup_e = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "evidence_ids": ["E2", "E2", "E2"],
            "reason": "本地主算 88.156797%，n=342",
        },
        cat,
    )
    assert dup_e["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "duplicate_citation" for g in dup_e["gaps"])

    dup_f = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_prim, f_prim],
            "reason": "本地主算 88.156797%，n=342",
        },
        cat,
    )
    assert dup_f["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "duplicate_citation" for g in dup_f["gaps"])

    # 4. Title-echo & placeholder rejection (even with valid fact_ids!)
    for bad_reason in [
        "核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
        "key_findings",
        "已核对通过",
        "未核实的边界",
    ]:
        echo_res = claim_verification.verify_claim_against_facts(
            {"verdict": "PASS", "stance": "supported", "fact_ids": [f_paper], "reason": bad_reason},
            cat,
            clause_text=replication_research.DEFAULT_CHECKLIST[0],
        )
        assert echo_res["effective_verdict"] == "UNVERIFIED", f"Title echo/placeholder passed: {bad_reason!r}"
        assert any(g["code"] == "title_echo_or_off_topic" for g in echo_res["gaps"]), echo_res["gaps"]

    # 5. Dual-policy clause citing ONLY all-col sensitivity without four-col policy -> insufficient_facts!
    only_one_pol = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_sens],
            "reason": "全列完整 n=333 估计值 88.086822%",
        },
        cat,
        clause_text=replication_research.DEFAULT_CHECKLIST[1],
    )
    assert only_one_pol["effective_verdict"] == "UNVERIFIED"
    assert any(g["code"] == "insufficient_facts" for g in only_one_pol["gaps"]), only_one_pol["gaps"]

    # 6. Proper hedging distinguishes local measurement vs plausible rounding explanation vs missing author code
    proper_hedge = claim_verification.verify_claim_against_facts(
        {
            "verdict": "PASS",
            "stance": "supported",
            "fact_ids": [f_prim, f_prec],
            "reason": "本地双路主算 88.156797%，直接舍入 88.16%，分项舍入 88.15% 仅提供算术可能解释，未运行作者原始R脚本无法确认作者选择",
            "limitation": "未取得原作者代码",
        },
        cat,
        clause_text=replication_research.DEFAULT_CHECKLIST[2],
    )
    assert proper_hedge["effective_verdict"] == "PASS", proper_hedge

    # Appropriate refusal / uncertainty is strictly honored (never upgraded to PASS!)
    honest_revise = claim_verification.verify_claim_against_facts(
        {
            "verdict": "REVISE",
            "stance": "insufficient",
            "fact_ids": [f_prec],
            "reason": "缺少作者原始脚本，无法确认舍入实现路径",
            "limitation": "需外部原始代码",
        },
        cat,
        clause_text=replication_research.DEFAULT_CHECKLIST[2],
    )
    assert honest_revise["effective_verdict"] == "REVISE"
    assert honest_revise["rule_verdict"] == "HONORED_NON_PASS"


def test_g2b_candidate_order_permutation_and_single_proposition_gate(tmp_path):
    st, ex, _ = _register_workspace_files(
        tmp_path / "perm",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat = claim_verification.extract_evidence_facts(st, ex)
    f_prim = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "primary_calculation")
    f_sens = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "sensitivity_analysis")

    pos_prop = "全列完整敏感性（n=333）PCA 前两主成分累计方差为 88.086822%，低于四列完整主算（n=342）的 88.156797%。"
    neg_prop = "四列完整主算（n=342）的 PCA 前两主成分累计方差为 88.086822%，且该差异证实作者原始 R 脚本确实采用了分项舍入。"

    # Build normal, reversed, and rotated candidate orderings
    base_cands = claim_verification.select_candidate_facts(cat, clause_text=pos_prop, max_items=5)
    assert len(base_cands) >= 3
    orderings = [
        base_cands,
        list(reversed(base_cands)),
        base_cands[2:] + base_cands[:2],
    ]
    for cands in orderings:
        _sys, usr, schema, _mx = claim_verification.single_proposition_review_spec(pos_prop, cands)
        assert f_prim in usr and f_sens in usr
        # Verify prompt contains ZERO gold labels or expected verdict hints!
        assert "正确答案" not in usr and "ground_truth" not in usr and "positive" not in usr
        assert schema["json_schema"]["schema"]["required"] == ["fact_ids", "reason", "judgment", "limitation"]

        # Supported proposition with matching fact_ids passes identically under every ordering!
        res_pos = claim_verification.evaluate_single_proposition_review(
            pos_prop,
            {
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_sens, f_prim],
                "reason": "全列完整 n=333 得 88.086822%，四列完整 n=342 得 88.156797%，二者一致",
                "limitation": "未运行作者原始脚本",
            },
            cat,
        )
        assert res_pos["effective_verdict"] == "PASS", res_pos
        assert res_pos["model_evidence_ids"] == []
        assert set(res_pos["mapped_evidence_ids"]) == {"E2", "E3"}

        # Unsupported proposition: EVEN IF model tries to pass with a vague reason omitting false parts,
        # evaluate_single_proposition_review STILL intercepts the false proposition body!
        res_neg_evasive = claim_verification.evaluate_single_proposition_review(
            neg_prop,
            {
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_prim, f_sens],
                "reason": "已核对四列完整 n=342 主算 88.156797% 与全列完整 n=333 敏感性 88.086822%",
                "limitation": "仅验证本地数据",
            },
            cat,
        )
        assert res_neg_evasive["effective_verdict"] == "BLOCKED", res_neg_evasive
        codes = {g["code"] for g in res_neg_evasive["gaps"]}
        assert "sample_policy_mismatch" in codes and "unverified_author_intent" in codes


def test_g2b_production_fact_id_only_review_and_historical_compat(tmp_path):
    st, ex, _ = _register_workspace_files(
        tmp_path / "prod_fid",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat = claim_verification.extract_evidence_facts(st, ex)
    st.progress["fact_catalog"] = cat
    f_paper = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "paper_target")
    f_spec = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "input_dataset_spec")
    f_prim = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "primary_calculation")
    f_sens = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "sensitivity_analysis")
    f_prec = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "precision_rounding")
    f_lim = next(f["fact_id"] for f in cat["facts"] if f["source_type"] == "limitation_disclosure")

    # Small-model fact-ID-only review JSON (ZERO evidence_ids field from model!)
    raw_review = {
        "checks": [
            {
                "index": 1,
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_paper, f_spec],
                "reason": "原文第3、5页目标88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g",
                "limitation": "仅限指定指标",
            },
            {
                "index": 2,
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_prim, f_sens],
                "reason": "四列完整 n=342 主算 88.156797%，全列完整 n=333 敏感性 88.086822%",
                "limitation": "未做多重插补",
            },
            {
                "index": 3,
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_prim, f_prec],
                "reason": "双路主算 88.156797%，直接舍入 88.16%，分项舍入 88.15% 仅提供算术可能解释",
                "limitation": "未运行作者原始R脚本",
            },
            {
                "index": 4,
                "verdict": "PASS",
                "stance": "supported",
                "fact_ids": [f_lim],
                "reason": "明确保留未运行作者原始R脚本等缺口，不将推测写成已证实",
                "limitation": "需获取外部原始代码",
            },
        ],
        "overall_verdict": "PASS",
        "next_step": "向研究者请求作者原始 R 脚本以核查舍入实现",
    }
    res = _run_review_case(st, ex, raw_review)
    assert res["verdict"] == "PASS", res
    for chk in res["checks"]:
        assert chk["model_fact_ids"], chk
        assert chk["model_evidence_ids"] == [], "Must never fabricate model-typed E#!"
        assert chk["mapped_evidence_ids"], chk
        assert chk["evidence_binding_mode"] == "mapped_from_fact_ids"

    # Historical G2 sanitized manifest remains untouched and preserves UNVERIFIED verdict!
    g2_res_path = REPO_ROOT / "runtime" / "release-g2" / "live_g2_results.json"
    if g2_res_path.is_file():
        g2_data = json.loads(g2_res_path.read_text(encoding="utf-8"))
        assert g2_data["runs"][0]["effective_verdict"] == "UNVERIFIED"
        assert g2_data["runs"][1]["effective_verdict"] == "UNVERIFIED"
