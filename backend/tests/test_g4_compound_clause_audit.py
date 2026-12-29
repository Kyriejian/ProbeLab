"""Batch G4 offline regression tests for compound-clause coverage auditing, targeted remediation, and read-only historical re-audit.

Strictly offline, zero LLM calls, zero network, zero mutation of historical artifacts.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.agents import (
    claim_verification,
    compound_clause_audit,
    discovery,
    evidence_remediation,
    parallel,
    research_diagnostics,
)
from app.agents.tools import ToolExecutor
from app.sse.bus import ActiveRunState
from _clean_checkout_fixtures import build_clean_checkout_g2d_manifest, has_real_g2d_manifest
from tests.test_g1_claim_verification import _pca_fixture_files, _pearson_fixture_files

REPO_ROOT = Path(__file__).resolve().parents[2]
G2D_MANIFEST = REPO_ROOT / "runtime" / "release-g2d" / "controlled_gap_run_manifest.json"


def _load_g2d_manifest() -> tuple[dict[str, Any], str | None]:
    """Load real G2d manifest read-only when available; fall back to clean-checkout fixture otherwise."""
    if has_real_g2d_manifest():
        return json.loads(G2D_MANIFEST.read_text(encoding="utf-8")), _sha256_file(G2D_MANIFEST)
    return build_clean_checkout_g2d_manifest(), None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_catalog_from_files(tmp_path: Path, files: dict[str, str], *, project_id: str = "p_g4") -> tuple[ActiveRunState, ToolExecutor, dict[str, Any]]:
    ev_dir = tmp_path / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for fname, txt in files.items():
        raw = txt.encode("utf-8")
        (ev_dir / fname).write_bytes(raw)
        hashes[fname] = hashlib.sha256(raw).hexdigest()
    ex = ToolExecutor(tmp_path)
    st = ActiveRunState(conversation_id="c_g4", run_id="r_g4", assistant_message_id="m_g4")
    st.progress = {"round": 1, "project_id": project_id, "grounded_evidence_hashes": hashes}
    for idx, fname in enumerate(files.keys(), 1):
        eid = f"E{idx}"
        rel = f"evidence/{fname}"
        st.parts.append(
            {
                "type": "tool",
                "id": f"t_{eid}",
                "name": "profile_table" if fname.endswith(".csv") else "read_file",
                "status": "done",
                "evidence_id": eid,
                "round": 1,
                "project_id": project_id,
                "input": {"path": rel},
                "file": discovery.file_stamp(ex, rel),
                "output": files[fname][:4000],
            }
        )
    cat = claim_verification.extract_evidence_facts(st, ex)
    return st, ex, cat


def _custom_biomed_files() -> dict[str, str]:
    """Non-sample 3-column biomedical PCA fixture to verify zero sample-specific hardcoding."""
    audit_rec = {
        "paper_target": {
            "paper_identifier": "doi:10.9999/biomed-pk-2025",
            "anchor_pages": [12],
            "target_value": "74.20",
            "unit": "%",
            "excerpt": "Table 2 (p.12) reports 74.20% variance explained across three PK variables.",
        },
        "inputs_and_method": {
            "effective_method": "pca",
            "metric_definition": "pk_pca_var_pct",
            "columns": ["dose_mg", "clearance_l_h", "auc_ng_h_ml"],
            "missing_policy": "complete_selected_columns",
            "rows_total": 120,
            "used_rows": 116,
            "dropped_rows": 4,
            "missing_cells": 7,
            "input_sha256": "aa" * 32,
        },
        "comparison_summary": {
            "remaining_gaps": [
                "直接舍入（74.21%）与原文印刷值（74.20%）存在 0.01 个百分点舍入差异，未取得作者原始 Python 脚本核实舍入步骤。",
                "仅验证 Table 2 登记指标，未验证临床因果效应。",
            ]
        },
    }
    results = {
        "primary": {"value": 74.206312, "used": 116, "dropped": 4, "components": [51.102, 23.104312, 25.793688]},
        "check": {"value": 74.206312, "used": 116},
        "comparison": {
            "target": 74.20,
            "rounded": "74.21",
            "separate_rounding": "74.20",
            "matches_printed": False,
            "methods_agree": True,
            "method_difference": 1.1e-14,
        },
    }
    diag = {
        "rows": {"n": 110, "value": 73.981234, "consistent": True},
        "precision": {"direct": ["74.21"], "by_parts": ["74.20"], "parts_match": True},
    }
    return {
        "audit_record.json": json.dumps(audit_rec, ensure_ascii=False),
        "results.json": json.dumps(results, ensure_ascii=False),
        "diagnostics.json": json.dumps(diag, ensure_ascii=False),
    }


def _find_fid(cat: dict[str, Any], source_type: str, locator_contains: str = "") -> str:
    for f in cat["facts"]:
        if f.get("source_type") == source_type and (not locator_contains or locator_contains in str(f.get("locator") or "")):
            return str(f["fact_id"])
    raise AssertionError(f"Fact not found: {source_type} / {locator_contains}")


# === 1. Real G2d False-PASS Defect Replay (Read-Only, Unmodified Original!) ===

def test_g2d_real_manifest_false_pass_replay_catches_clause_1_and_4():
    manifest, sha_before = _load_g2d_manifest()
    cat = manifest["fact_catalog"]
    rev = manifest["reviews"][-1]
    cv_checks = rev["claim_verification"]["checks"]

    # Replay Clause 1 (truncated 4th column '身体总, only F1 cited)
    c1 = cv_checks[0]
    assert c1["effective_verdict"] == "PASS"  # Historical saved verdict was false-PASS!
    res1 = claim_verification.verify_claim_against_facts(
        {
            "claim_id": c1["claim_id"],
            "statement": c1["statement"],
            "limitation": c1["limitation"],
            "fact_ids": c1["model_fact_ids"],
            "verdict": c1["model_verdict"],
            "judgment": c1["model_judgment"],
        },
        cat,
        clause_text=c1["item"],
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res1["effective_verdict"] == "UNVERIFIED"
    assert res1["rule_verdict"] == "REJECTED"
    codes1 = {g["code"] for g in res1["gaps"]}
    assert "truncated_column_name" in codes1
    assert "missing_column_coverage" in codes1
    assert "missing_column_spec_fact" in codes1
    assert "unverified_limitation_claim" in codes1
    # Verified parts MUST still preserve verified pages 3, 5 & 88.15%!
    v1_text = " ".join(v["detail"] for v in res1["verified_parts"])
    assert "3" in v1_text and "5" in v1_text and "88.15" in v1_text
    # Missing parts MUST explicitly name body_mass_g!
    m1_text = " ".join(m["detail"] for m in res1["missing_parts"])
    assert "body_mass_g" in m1_text

    # Replay Clause 4 (sensitivity-only F26 answering boundary + rounding/script in limitation)
    c4 = cv_checks[3]
    assert c4["effective_verdict"] == "PASS"  # Historical saved verdict was false-PASS!
    res4 = claim_verification.verify_claim_against_facts(
        {
            "claim_id": c4["claim_id"],
            "statement": c4["statement"],
            "limitation": c4["limitation"],
            "fact_ids": c4["model_fact_ids"],
            "verdict": c4["model_verdict"],
            "judgment": c4["model_judgment"],
        },
        cat,
        clause_text=c4["item"],
        check_index=4,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res4["effective_verdict"] == "UNVERIFIED"
    assert res4["rule_verdict"] == "REJECTED"
    codes4 = {g["code"] for g in res4["gaps"]}
    assert "missing_boundary_disclosure_fact" in codes4
    assert "statement_off_topic_for_boundary" in codes4
    assert "missing_rounding_evidence" in codes4
    assert "unverified_limitation_claim" in codes4
    # Verified parts still preserve F26's n=333 & 88.086822% cleanly!
    v4_text = " ".join(v["detail"] for v in res4["verified_parts"])
    assert "333" in v4_text and "88.086822" in v4_text
    # Independent numeric check remains strictly separated from clause support!
    indep4 = claim_verification.compute_independent_numeric_check(c4["statement"], cat)
    assert indep4["overall_status"] == "consistent"

    # Clauses 2 & 3 preserve original non-PASS verdicts!
    for idx_np, expected_v in ((2, "BLOCKED"), (3, "REVISE")):
        cn = cv_checks[idx_np - 1]
        rn = claim_verification.verify_claim_against_facts(
            {
                "claim_id": cn["claim_id"],
                "statement": cn["statement"],
                "limitation": cn["limitation"],
                "fact_ids": cn["model_fact_ids"],
                "verdict": cn["model_verdict"],
                "judgment": cn["model_judgment"],
            },
            cat,
            clause_text=cn["item"],
            check_index=idx_np,
            require_primary_source=True,
            require_fact_ids=True,
        )
        assert rn["effective_verdict"] == expected_v
        assert rn["rule_verdict"] == "HONORED_NON_PASS"

    # Original manifest file MUST remain byte-for-byte untouched!
    if sha_before is not None:
        assert _sha256_file(G2D_MANIFEST) == sha_before


# === 2. Positive Counterparts (Including Reordered Columns & Clauses!) ===

def test_positive_counterparts_clause_1_and_4_including_reordering():
    manifest, _ = _load_g2d_manifest()
    cat = manifest["fact_catalog"]
    f_paper = _find_fid(cat, "paper_target")
    f_spec = _find_fid(cat, "input_dataset_spec")
    f_lim = _find_fid(cat, "limitation_disclosure")
    f_cmp = _find_fid(cat, "precision_rounding", "#comparison")

    # Positive Clause 1 (default column order)
    res1_ok = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_paper, f_spec, f_lim],
            "judgment": "相符",
            "statement": (
                "论文第3、5页印刷目标值=88.15%，适用4个测量列为 "
                "['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', 'body_mass_g']，有效样本 n=342。"
            ),
            "limitation": "仅验证本次登记指标与数据版本，未运行作者原始 R 脚本。",
        },
        cat,
        clause_text="核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res1_ok["effective_verdict"] == "PASS", res1_ok["issues"]
    assert res1_ok["rule_verdict"] == "PASS"

    # Positive Clause 1 with REORDERED columns & synonymous clause phrasing at index 4!
    res1_reordered = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_spec, f_paper, f_lim],
            "judgment": "相符",
            "statement": (
                "原文页码锚点在第3、5页，发表指标为 88.15%，全部变量列定义包括 "
                "body_mass_g、flipper_length_mm、bill_depth_mm、bill_length_mm（n=342）。"
            ),
            "limitation": "未核实论文其他图表与作者原始脚本。",
        },
        cat,
        clause_text="核查文献出处页码、发表目标值与全部变量列定义及未验证范围",
        check_index=4,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res1_reordered["effective_verdict"] == "PASS", res1_reordered["issues"]

    # Positive Clause 4 (cites remaining_gaps + comparison, distinguishes unrounded vs display rounding diff!)
    res4_ok = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_lim, f_cmp],
            "judgment": "相符",
            "statement": (
                "已核对核验记录明示的未核实缺口：未执行作者原始 R 脚本，无法确认作者原始舍入顺序；"
                "主算与原文印刷值（88.15%）的未舍入差值约 +0.006797 个百分点，"
                "直接舍入（88.16%）与印刷值显示舍入差异为 0.01 个百分点，分项舍入（88.15%）仅作算术可能解释。"
            ),
            "limitation": "仅核对已有核验记录明示的未核实边界，不推断作者原始代码实现。",
        },
        cat,
        clause_text="明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
        check_index=1,  # Reordered index!
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res4_ok["effective_verdict"] == "PASS", res4_ok["issues"]


# === 3. Column-List Edge Cases & Ordinary Question Negative Control ===

@pytest.mark.parametrize(
    "case_name,statement,expected_gap",
    [
        (
            "wrong_fourth_col",
            "论文第3、5页印刷值 88.15%，测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', 'body_mass_kg']",
            "wrong_column_name",
        ),
        (
            "missing_one_col",
            "论文第3、5页印刷值 88.15%，测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm']",
            "missing_column_coverage",
        ),
        (
            "duplicate_col",
            "论文第3、5页印刷值 88.15%，测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', 'flipper_length_mm']",
            "duplicate_column_name",
        ),
        (
            "truncated_prefix_col",
            "论文第3、5页印刷值 88.15%，测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', 'body_mass...']",
            "truncated_column_name",
        ),
    ],
)
def test_column_list_negative_variants(case_name: str, statement: str, expected_gap: str):
    manifest, _ = _load_g2d_manifest()
    cat = manifest["fact_catalog"]
    f_paper = _find_fid(cat, "paper_target")
    f_spec = _find_fid(cat, "input_dataset_spec")
    f_lim = _find_fid(cat, "limitation_disclosure")

    res = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_paper, f_spec, f_lim],
            "judgment": "相符",
            "statement": statement,
            "limitation": "仅验证本次登记指标，未运行作者原始脚本。",
        },
        cat,
        clause_text="核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res["effective_verdict"] != "PASS", f"{case_name} should fail!"
    assert expected_gap in {g["code"] for g in res["gaps"]}, f"{case_name} gaps={res['gaps']}"


def test_ordinary_question_not_requesting_all_columns_still_passes():
    manifest, _ = _load_g2d_manifest()
    cat = manifest["fact_catalog"]
    f_prim = _find_fid(cat, "primary_calculation")

    res = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_prim],
            "judgment": "相符",
            "statement": "主算累计方差为 88.156797%，所选列完整样本量 n=342。",
            "limitation": "仅核对本地主算数值与样本量。",
        },
        cat,
        clause_text="核对主算累计方差数值与有效样本量 n",
        check_index=2,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert res["effective_verdict"] == "PASS", res["issues"]


# === 4. Non-Sample Datasets (Pearson & Custom 3-Column Biomedical PCA) ===

def test_non_sample_datasets_pearson_and_biomed_generalization(tmp_path: Path):
    # A. Pearson catalyst dataset (temp_c, yield_score)
    _st_p, _ex_p, cat_p = _build_catalog_from_files(tmp_path / "pearson", _pearson_fixture_files())
    fp_spec = _find_fid(cat_p, "input_dataset_spec")
    fp_prim = _find_fid(cat_p, "primary_calculation")
    fp_lim = _find_fid(cat_p, "limitation_disclosure")

    ok_p = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [fp_spec, fp_prim, fp_lim],
            "judgment": "相符",
            "statement": "双变量测量列为 yield_score 与 temp_c，有效样本 n=18，主算 Pearson r=-0.872140。",
            "limitation": "仅反映线性相关，不能证明因果关系。",
        },
        cat_p,
        clause_text="核对双变量测量列定义与相关系数主算结果",
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert ok_p["effective_verdict"] == "PASS", ok_p["issues"]

    bad_p = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [fp_spec, fp_prim, fp_lim],
            "judgment": "相符",
            "statement": "双变量测量列为 ['temp_c', 'yield_rate']，有效样本 n=18，主算 Pearson r=-0.872140。",
            "limitation": "仅反映线性相关，不能证明因果关系。",
        },
        cat_p,
        clause_text="核对双变量测量列定义与相关系数主算结果",
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert bad_p["effective_verdict"] != "PASS"
    assert "wrong_column_name" in {g["code"] for g in bad_p["gaps"]}

    # B. Custom 3-column biomedical dataset (dose_mg, clearance_l_h, auc_ng_h_ml)
    _st_b, _ex_b, cat_b = _build_catalog_from_files(tmp_path / "biomed", _custom_biomed_files())
    fb_paper = _find_fid(cat_b, "paper_target")
    fb_spec = _find_fid(cat_b, "input_dataset_spec")
    fb_lim = _find_fid(cat_b, "limitation_disclosure")

    ok_b = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [fb_paper, fb_spec, fb_lim],
            "judgment": "相符",
            "statement": "第12页印刷目标值=74.20%，3个分析列为 ['auc_ng_h_ml', 'dose_mg', 'clearance_l_h']（n=116）。",
            "limitation": "未取得作者原始 Python 脚本，仅核对 Table 2 指标。",
        },
        cat_b,
        clause_text="核对第12页印刷目标与3个分析列定义及未核实边界",
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert ok_b["effective_verdict"] == "PASS", ok_b["issues"]

    trunc_b = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [fb_paper, fb_spec],
            "judgment": "相符",
            "statement": "第12页印刷目标值=74.20%，分析列=['dose_mg', 'clearance_l_h', 'auc_ng",
            "limitation": "仅核对公开指标。",
        },
        cat_b,
        clause_text="核对第12页印刷目标与3个分析列定义",
        check_index=1,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert trunc_b["effective_verdict"] != "PASS"
    assert "truncated_column_name" in {g["code"] for g in trunc_b["gaps"]}
    assert "auc_ng_h_ml" in " ".join(m["detail"] for m in trunc_b["missing_parts"])


# === 5. Limitation Verification, Rounding Distinction & Absence-Inference Guard ===

def test_limitation_numeric_error_rounding_conflation_and_absence_inference():
    manifest, _ = _load_g2d_manifest()
    cat = manifest["fact_catalog"]
    f_lim = _find_fid(cat, "limitation_disclosure")
    f_cmp = _find_fid(cat, "precision_rounding", "#comparison")

    # 5a. Fabricated number stuffed into limitation -> REJECTED!
    bad_lim_num = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_lim, f_cmp],
            "judgment": "相符",
            "statement": "已核对核验记录披露的未核实边界：未执行作者原始 R 脚本，仅作算术可能解释。",
            "limitation": "附加说明：直接舍入 92.40% 与印刷值相差 0.05 个百分点。",
        },
        cat,
        clause_text="明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
        check_index=4,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert bad_lim_num["effective_verdict"] != "PASS"
    assert "unverified_limitation_claim" in {g["code"] for g in bad_lim_num["gaps"]}

    # 5b. Conflating unrounded diff (0.006797) with display rounding diff (0.01) -> REJECTED!
    bad_round = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_lim, f_cmp],
            "judgment": "相符",
            "statement": "主算与印刷值未舍入差值为 0.01 个百分点，未执行作者原始 R 脚本。",
            "limitation": "仅核对记录边界。",
        },
        cat,
        clause_text="明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
        check_index=4,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert bad_round["effective_verdict"] != "PASS"
    assert "rounding_diff_mismatch" in {g["code"] for g in bad_round["gaps"]}

    # 5c. Inferring author behavior from file/script absence -> hard BLOCKED!
    bad_infer = claim_verification.verify_claim_against_facts(
        {
            "fact_ids": [f_lim, f_cmp],
            "judgment": "相符",
            "statement": "缺少作者原始脚本说明作者采用了分项舍入方法。",
            "limitation": "保留缺口记录。",
        },
        cat,
        clause_text="明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
        check_index=4,
        require_primary_source=True,
        require_fact_ids=True,
    )
    assert bad_infer["effective_verdict"] == "BLOCKED"
    assert "unverified_author_intent" in {g["code"] for g in bad_infer["gaps"]}


# === 6. Gap-Driven Targeted Remediation (Same-Round Relocation vs Raw Recompute + BLOCKED Guard) ===

def test_targeted_same_round_fact_relocation_and_explicit_blocked_no_retry(tmp_path: Path):
    st, ex, cat = _build_catalog_from_files(tmp_path / "rem", _pca_fixture_files())
    st.progress.update(
        {
            "round": 1,
            "max_rounds": 2,
            "max_calls": 10,
            "calls": 4,
            "checklist": [
                "核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
                "明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
            ],
            "graph": [
                {"task_id": "A", "name": "原文与列边界分析员", "scope": "核查论文页码、测量列与边界", "depends_on": []},
                {"task_id": "B", "name": "数值与敏感性核查员", "scope": "核查主算与全列敏感性", "depends_on": []},
            ],
        }
    )
    # Seed round-1 done workers A & B
    for tid, name in (("A", "原文与列边界分析员"), ("B", "数值与敏感性核查员")):
        st.parts.append(
            {
                "type": "parallel_task",
                "id": f"worker_1_{tid}",
                "round": 1,
                "task_id": tid,
                "name": name,
                "depends_on": [],
                "status": "done",
                "result": f"Worker {tid} summary [E1]",
            }
        )

    f_paper = _find_fid(cat, "paper_target")
    f_sens = _find_fid(cat, "sensitivity_analysis")

    # Case 1: Non-BLOCKED review with compound-clause gaps -> triggers same_round_fact_relocation & partial rework!
    rev_reworkable = {
        "round": 1,
        "verdict": "UNVERIFIED",
        "model_verdict": "PASS",
        "rule_verdict": "REJECTED",
        "checks": [
            {
                "check_index": 1,
                "model_verdict": "PASS",
                "verdict": "UNVERIFIED",
                "fact_ids": [f_paper],
                "gaps": [{"code": "truncated_column_name"}, {"code": "missing_column_spec_fact"}],
            },
            {
                "check_index": 2,
                "model_verdict": "PASS",
                "verdict": "UNVERIFIED",
                "fact_ids": [f_sens],
                "gaps": [{"code": "missing_boundary_disclosure_fact"}, {"code": "missing_rounding_evidence"}],
            },
        ],
        "gaps": [
            {"code": "truncated_column_name", "check_index": 1},
            {"code": "missing_column_spec_fact", "check_index": 1},
            {"code": "missing_boundary_disclosure_fact", "check_index": 2},
            {"code": "missing_rounding_evidence", "check_index": 2},
        ],
    }
    rev_reworkable["claim_verification"] = {"checks": rev_reworkable["checks"], "gaps": rev_reworkable["gaps"]}

    dec = asyncio.run(evidence_remediation.handle_post_review_remediation(st, ex, rev_reworkable))
    assert dec["should_rework"] is True
    assert dec["next_round"] == 2
    rem_actions = st.progress["remediation"]["actions"]
    assert len(rem_actions) == 1
    act = rem_actions[0]
    assert act["action_type"] == "relocate_same_round_facts"
    assert act["remediation_kind"] == "same_round_fact_relocation"  # Distinct from raw_input_recomputation!
    assert act["affected_checks"] == [1, 2]
    assert len(act["relocated_facts"]) >= 2
    # Targeted context saved for Round 2 review without auto-filling model fact_ids
    assert st.progress["targeted_remediation_context"]["remediation_kind"] == "same_round_fact_relocation"

    # Case 2: Explicit BLOCKED on ANY single clause -> MUST STOP, NO RETRY, NEVER erase refusal!
    st2, ex2, _cat2 = _build_catalog_from_files(tmp_path / "rem_blocked", _pca_fixture_files())
    st2.progress.update(
        {
            "round": 1,
            "max_rounds": 2,
            "max_calls": 10,
            "calls": 4,
            "checklist": ["核对测量列", "核对敏感性"],
            "graph": [{"task_id": "A", "name": "分析员A", "scope": "核查测量列", "depends_on": []}],
        }
    )
    rev_with_clause_blocked = {
        "round": 1,
        "verdict": "UNVERIFIED",
        "model_verdict": "PASS",
        "rule_verdict": "REJECTED",
        "checks": [
            {"check_index": 1, "model_verdict": "PASS", "verdict": "UNVERIFIED", "fact_ids": [f_paper], "gaps": [{"code": "truncated_column_name"}]},
            {"check_index": 2, "model_verdict": "BLOCKED", "verdict": "BLOCKED", "fact_ids": [f_sens], "gaps": [{"code": "model_uncertainty_or_refusal"}]},
        ],
        "gaps": [{"code": "truncated_column_name", "check_index": 1}, {"code": "model_uncertainty_or_refusal", "check_index": 2}],
    }
    dec2 = asyncio.run(evidence_remediation.handle_post_review_remediation(st2, ex2, rev_with_clause_blocked))
    assert dec2["should_rework"] is False
    assert dec2["stop_reason"] == "explicit_blocked"
    assert dec2["outcome"] == "blocked"


# === 7. Read-Only Historical Manifest Re-Audit (With & Without Fact Catalog) ===

def test_read_only_historical_reaudit_with_and_without_catalog():
    manifest, _ = _load_g2d_manifest()
    rev = manifest["reviews"][-1]
    cat = manifest["fact_catalog"]

    # With catalog: catches BOTH false-PASS clauses without mutating saved review!
    ra = compound_clause_audit.reaudit_historical_review(rev, cat)
    assert ra["is_historical_replay"] is True
    assert ra["changed_clause_count"] == 2
    assert ra["per_check"][1]["historical_verdict"] == "PASS"
    assert ra["per_check"][1]["reaudit_verdict"] == "UNVERIFIED"
    assert ra["per_check"][1]["reaudit_status"] == "reaudited_changed"
    assert ra["per_check"][4]["historical_verdict"] == "PASS"
    assert ra["per_check"][4]["reaudit_verdict"] == "UNVERIFIED"
    assert ra["per_check"][4]["reaudit_status"] == "reaudited_changed"
    assert rev["checks"][0]["verdict"] == "PASS"  # Original untouched!

    # Without catalog: marks legacy_unaudited so UI NEVER renders unconditional green PASS!
    ra_legacy = compound_clause_audit.reaudit_historical_review(rev, None)
    assert ra_legacy["is_historical_replay"] is True
    assert ra_legacy["unaudited_clause_count"] == 4
    assert ra_legacy["per_check"][1]["reaudit_status"] == "legacy_unaudited"
    assert ra_legacy["per_check"][1]["reaudit_verdict"] == "UNAUDITED"
