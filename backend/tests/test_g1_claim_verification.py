"""Batch G1 Offline Regression Suite & Independently Labeled 22-Case Benchmark.

100% OFFLINE (zero real model calls, zero gateway/network calls, zero real config/keys).
Tests BOTH:
1. 22 independently labeled paired positive (6) & negative/boundary (16) cases across
   non-sample Pearson (custom chemistry variables), custom PCA (custom biomedical variables),
   generic multi-column CSV tables, and read-only public Horst 2022 inputs (runtime/round6-source),
   strictly separating Model-layer verdicts from Rule-layer verdicts (zero gold labels in inputs).
2. Full production-path E2E tests ("文献复算 -> 发起多角色证据研究") covering:
   - Non-sample Pearson full workflow (proving no PCA/Horst hardcoding or IndexError)
   - Intercepted model PASS -> downgraded outcome, 0 confirmed knowledge cards, synthesis disclosure
   - Candidate fact routing (mitigating E1-first bias)
   - Normal Auto-Discovery & F1 v2 sanitized manifest backward compatibility.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import config, main, storage
from app.agents import (
    claim_verification,
    discovery,
    doi_review,
    fulltext,
    project_hub,
    replication_research,
    research_diagnostics,
    runtime,
)
from app.agents.llm_client import LLMResponse
from app.agents.tools import ToolExecutor
from app.sse.bus import ActiveRunState

REPO_ROOT = Path(__file__).resolve().parents[2]
ROUND6_SOURCE = REPO_ROOT / "runtime" / "round6-source"
F1_V2_MANIFEST = REPO_ROOT / "runtime" / "release-f1" / "run-horst-pca-v2" / "f1_manifest.json"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _make_pdf_bytes(text: str) -> bytes:
    pdf = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page = pdf.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 12 700 Td ({text}) Tj ET".encode("latin-1", errors="ignore"))
    page[NameObject("/Contents")] = pdf._add_object(stream)
    buf = io.BytesIO()
    pdf.write(buf)
    return buf.getvalue()


def _register_workspace_files(
    ws: Path,
    files: dict[str, str],
    *,
    checklist: list[str],
    round_num: int = 1,
    project_id: str = "proj_g1",
    part_round_overrides: dict[str, int] | None = None,
    part_project_overrides: dict[str, str] | None = None,
) -> tuple[ActiveRunState, ToolExecutor, dict[str, str]]:
    ev_dir = ws / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for fname, content in files.items():
        raw = content.encode("utf-8")
        (ev_dir / fname).write_bytes(raw)
        hashes[fname] = _sha(raw)

    executor = ToolExecutor(ws)
    state = ActiveRunState(conversation_id="conv_g1", run_id="run_g1", assistant_message_id="msg_g1")
    state.progress = {
        "round": round_num,
        "checklist": checklist,
        "project_id": project_id,
        "grounded_evidence_hashes": hashes,
        "replication_grounded": True,
    }
    eid_by_file: dict[str, str] = {}
    for idx, fname in enumerate(files.keys(), 1):
        eid = f"E{idx}"
        eid_by_file[fname] = eid
        rel = f"evidence/{fname}"
        stamp = discovery.file_stamp(executor, rel)
        tool = "profile_table" if fname.endswith(".csv") else "read_file"
        p_round = (part_round_overrides or {}).get(fname, round_num)
        p_pid = (part_project_overrides or {}).get(fname, project_id)
        state.parts.append(
            {
                "type": "tool",
                "id": f"t_{eid}",
                "name": tool,
                "status": "done",
                "evidence_id": eid,
                "round": p_round,
                "project_id": p_pid,
                "input": {"path": rel},
                "file": stamp,
                "output": files[fname][:4000],
            }
        )
    return state, executor, eid_by_file


def _pearson_fixture_files(
    *,
    target_value: str = "-0.87",
    target_numeric: float | None = -0.87,
    primary_val: float = -0.872140,
    all_col_n: int = 16,
    all_col_val: float = -0.869500,
    anchor_pages: list[int] | None = None,
) -> dict[str, str]:
    pages = [2] if anchor_pages is None else anchor_pages
    audit_rec = {
        "run_meta": {"audit_run_id": "rep_chem_pearson", "verdict_status": "passed_exact"},
        "paper_target": {
            "paper_identifier": "catalyst_screening_2025.pdf",
            "target_value": target_value,
            "target_numeric": target_numeric,
            "precision_digits": 2 if target_value else 0,
            "unit": "",
            "diff_unit": "",
            "anchored": bool(pages),
            "anchor_pages": pages,
            "evidence_excerpts": (
                [{"page": pages[0], "exact_match": True, "snippet": f"Pearson r between temp_c and yield_score was {target_value}"}]
                if pages
                else []
            ),
        },
        "inputs_and_method": {
            "effective_method": "pearson",
            "metric_definition": "pearson_product_moment_r",
            "metric_description": "双变量 Pearson 线性相关系数 r",
            "columns": ["temp_c", "yield_score"],
            "missing_policy": "complete_selected_columns",
            "data_sha256": "aaa111bbb222ccc3",
            "input_summary": {"rows_total": 20, "used_rows": 18, "dropped_rows": 2, "missing_cells": 3},
        },
        "comparison_summary": {"remaining_gaps": ["未运行作者原始分析脚本，仅验证线性相关性"]},
    }
    results_j = {
        "primary": {"value": primary_val, "used": 18, "dropped": 2, "components": []},
        "check": {"value": primary_val, "used": 18, "components": []},
        "comparison": {
            "target": target_numeric,
            "rounded": f"{primary_val:.2f}",
            "separate_rounding": None,
            "methods_agree": True,
            "method_difference": 1.1e-16,
            "matches_printed": (target_numeric is not None and abs(round(primary_val, 2) - target_numeric) < 1e-9),
        },
    }
    diag_j = {
        "rows": {"n": all_col_n, "value": all_col_val, "consistent": True},
        "precision": {"direct": [f"{primary_val:.2f}"], "by_parts": None, "parts_match": False},
    }
    csv_txt = (
        "section,metric,paper_target,primary_value,independent_check_value,delta_unrounded,used_rows,unit,notes\n"
        f"primary_target,pearson_product_moment_r,{target_value},{primary_val:.6f},{primary_val:.6f},,18,,ok\n"
    )
    md_txt = "# Audit Report\n未运行作者原始分析脚本，仅验证双变量相关性，不可推导因果关系。\n"
    return {
        "audit_record.json": json.dumps(audit_rec, ensure_ascii=False),
        "results.json": json.dumps(results_j, ensure_ascii=False),
        "diagnostics.json": json.dumps(diag_j, ensure_ascii=False),
        "results_summary.csv": csv_txt,
        "audit_report.md": md_txt,
    }


def _pca_fixture_files(
    *,
    paper_id: str = "horst_2022.pdf",
    columns: list[str] | None = None,
    target_value: str = "88.15",
    target_numeric: float | None = 88.15,
    primary_val: float = 88.15679694372629,
    pc1: float = 68.843878,
    pc2: float = 19.312919,
    used_rows: int = 342,
    all_col_n: int = 333,
    all_col_val: float = 88.0868224204992,
    direct_r: str = "88.16",
    by_parts_r: str = "88.15",
    anchor_pages: list[int] | None = None,
) -> dict[str, str]:
    cols = columns or ["bill_length_mm", "bill_depth_mm", "flipper_length_mm", "body_mass_g"]
    pages = [3, 5] if anchor_pages is None else anchor_pages
    audit_rec = {
        "run_meta": {"audit_run_id": "rep_pca_test", "verdict_status": "discrepancy_rounding_explained"},
        "paper_target": {
            "paper_identifier": paper_id,
            "target_value": target_value,
            "target_numeric": target_numeric,
            "precision_digits": 2 if target_value else 0,
            "unit": "%",
            "diff_unit": "百分点",
            "anchored": bool(pages),
            "anchor_pages": pages,
            "evidence_excerpts": (
                [{"page": pages[0], "exact_match": True, "snippet": f"First two PCs explain {target_value}% of total variance"}]
                if pages
                else []
            ),
        },
        "inputs_and_method": {
            "effective_method": "pca",
            "metric_definition": "pca_pc1_pc2_explained_variance_pct",
            "metric_description": "标准化变量前两主成分（PC1+PC2）累计方差解释率（%）",
            "columns": cols,
            "missing_policy": "complete_selected_columns",
            "data_sha256": "f204db2c753b0937",
            "input_summary": {"rows_total": used_rows + 2, "used_rows": used_rows, "dropped_rows": 2, "missing_cells": 19},
        },
        "comparison_summary": {"remaining_gaps": ["未运行作者原始R脚本，无法证实作者采用分项舍入"]},
    }
    results_j = {
        "primary": {"value": primary_val, "used": used_rows, "dropped": 2, "components": [pc1, pc2]},
        "check": {"value": primary_val, "used": used_rows, "components": [pc1, pc2]},
        "comparison": {
            "target": target_numeric,
            "rounded": direct_r,
            "separate_rounding": by_parts_r,
            "methods_agree": True,
            "method_difference": 1.42e-14,
            "matches_printed": False,
        },
    }
    diag_j = {
        "rows": {"n": all_col_n, "value": all_col_val, "consistent": True},
        "precision": {"direct": [direct_r], "by_parts": [by_parts_r], "parts_match": True},
    }
    csv_txt = (
        "section,metric,paper_target,primary_value,independent_check_value,delta_unrounded,used_rows,unit,notes\n"
        f"primary_target,pca_pc1_pc2_explained_variance_pct,{target_value},{primary_val:.6f},{primary_val:.6f},+0.006797,{used_rows},%,ok\n"
    )
    md_txt = "# Audit Report\n未运行作者原始R脚本，仅验证指定指标与该版本数据。\n"
    return {
        "audit_record.json": json.dumps(audit_rec, ensure_ascii=False),
        "results.json": json.dumps(results_j, ensure_ascii=False),
        "diagnostics.json": json.dumps(diag_j, ensure_ascii=False),
        "results_summary.csv": csv_txt,
        "audit_report.md": md_txt,
    }


def _run_review_case(state: ActiveRunState, executor: ToolExecutor, raw_review: dict[str, Any]) -> dict[str, Any]:
    rendered = replication_research.render_review_json(json.dumps(raw_review, ensure_ascii=False), state)
    return claim_verification.evaluate_grounded_review(rendered, state, executor, raw_review_obj=raw_review)


def run_benchmark_suite(base_tmp: Path) -> list[dict[str, Any]]:
    """Execute all 22 independently labeled paired positive & negative G1 benchmark cases."""
    cases: list[dict[str, Any]] = []

    def _rec(case_id: str, label: str, category: str, dataset: str, res: dict[str, Any], expected_effective: str, expected_gap: str = "") -> None:
        cv = res["claim_verification"]
        gap_codes = [g["code"] for g in cv["gaps"]]
        ok = res["verdict"] == expected_effective and (not expected_gap or expected_gap in gap_codes)
        cases.append(
            {
                "case_id": case_id,
                "ground_truth": label,  # "positive" | "negative"
                "category": category,
                "dataset": dataset,
                "model_verdict": cv["model_verdict"],
                "rule_verdict": cv["rule_verdict"],
                "effective_verdict": cv["effective_verdict"],
                "expected_effective": expected_effective,
                "expected_gap": expected_gap,
                "observed_gaps": gap_codes,
                "passed_assertion": ok,
            }
        )

    # --- POS-01: Non-sample Pearson positive (different dataset & variable names: temp_c vs yield_score) ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "pos01",
        _pearson_fixture_files(),
        checklist=list(replication_research.PEARSON_DEFAULT_CHECKLIST),
    )
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 2, "claimed_columns": ["temp_c", "yield_score"], "reason": "原文第2页目标-0.87与双变量temp_c/yield_score已锚定", "limitation": "仅核对单表"},
                {"index": 2, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "所选列完整n=18与全列完整n=16(-0.869500)一致", "limitation": "样本量较小"},
                {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": -0.872140, "claimed_unit": "", "reason": "双路Pearson r=-0.872140负相关且无单位一致", "limitation": "仅线性能量关系"},
                {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E5"], "reason": "仅反映线性相关不能证明因果，且未运行作者原始分析脚本", "limitation": "需实验干预验证因果"},
            ],
            "overall_verdict": "PASS",
            "next_step": "补充独立温度梯度重复试验检验非线性关系",
        },
    )
    _rec("POS-01", "positive", "non_sample_pearson_positive", "catalyst_temp_yield_pearson", res, "PASS")

    # --- POS-02: Custom PCA positive (different dataset & variables: biomarker_a/b/c) ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "pos02",
        _pca_fixture_files(
            paper_id="clinical_cohort_2025.pdf",
            columns=["biomarker_a", "biomarker_b", "biomarker_c"],
            target_value="76.40",
            target_numeric=76.40,
            primary_val=76.420000,
            pc1=52.1100,
            pc2=24.3100,
            used_rows=40,
            all_col_n=38,
            all_col_val=76.350000,
            direct_r="76.42",
            by_parts_r="76.42",
            anchor_pages=[4],
        ),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 4, "claimed_columns": ["biomarker_a", "biomarker_b", "biomarker_c"], "reason": "原文第4页目标76.40%与三项生物标志物列核对一致", "limitation": "单队列"},
                {"index": 2, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "所选列完整n=40与全列完整n=38(76.350000%)敏感性一致", "limitation": "未做多重插补"},
                {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "双路76.420000%，差值+0.02 百分点，直接舍入76.42%", "limitation": "无法确认作者代码"},
                {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E5"], "reason": "明确保留未运行作者原始R脚本缺口", "limitation": "需获取源码"},
            ],
            "overall_verdict": "PASS",
            "next_step": "在外部队列复验三项标志物主成分载荷",
        },
    )
    _rec("POS-02", "positive", "custom_pca_different_vars_positive", "biomedical_pca", res, "PASS")

    # --- POS-03: Public Horst 2022 PCA positive ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "pos03",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 3, "reason": "原文第3页目标88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g", "limitation": "仅限指定指标"},
                {"index": 2, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "四列完整n=342与全列完整n=333(88.086822%)均已核验", "limitation": "未检插补"},
                {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "双路88.156797%，差值+0.006797 百分点，直接舍入88.16%，分项舍入88.15%仅说明可能", "limitation": "未证实作者实现"},
                {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E5"], "reason": "明确保留未运行作者原始R脚本等缺口", "limitation": "需外部源码"},
            ],
            "overall_verdict": "PASS",
            "next_step": "核查作者原始 R 脚本确认舍入步骤",
        },
    )
    _rec("POS-03", "positive", "public_horst_pca_positive", "horst_2022_pca", res, "PASS")

    # --- POS-04: True zero target positive (target genuinely IS 0.00, not missing!) ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "pos04",
        _pearson_fixture_files(target_value="0.00", target_numeric=0.0, primary_val=0.0, all_col_val=0.0),
        checklist=["核对论文目标值与双路无相关结果"],
    )
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E2"], "claimed_value": 0.0, "claimed_unit": "", "reason": "论文目标0.00与双路r=0.000000一致", "limitation": "仅验证零相关"},
            ],
            "overall_verdict": "PASS",
            "next_step": "检验非线性依赖",
        },
    )
    _rec("POS-04", "positive", "true_zero_target_positive", "synthetic_zero_pearson", res, "PASS")

    # --- POS-05: Two distinct values in SAME file (results.json#primary.components[0] vs #primary.value) ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "pos05",
        _pca_fixture_files(),
        checklist=["核对PC1分量与PC1+PC2累计值"],
    )
    cat05 = claim_verification.extract_evidence_facts(st, ex)
    f_pc1 = next(f["fact_id"] for f in cat05["facts"] if f["locator"] == "results.json#primary.components[0]")
    f_sum = next(f["fact_id"] for f in cat05["facts"] if f["locator"] == "results.json#primary.value")
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "fact_ids": [f_pc1, f_sum], "evidence_ids": ["E2"], "reason": "PC1为68.8439%，前两主成分累计88.156797%，两值定位清晰", "limitation": "仅限标准化PCA"},
            ],
            "overall_verdict": "PASS",
            "next_step": "核查载荷矩阵",
        },
    )
    _rec("POS-05", "positive", "same_file_two_distinct_values_positive", "horst_2022_pca", res, "PASS")

    # --- POS-06: Same number in two columns, accurately citing the right column's fact ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "pos06",
        {"sensor_table.csv": "sample_id,sensor_alpha,sensor_beta\n1,0.50,0.50\n"},
        checklist=["核对 sensor_beta 测量读数"],
    )
    cat06 = claim_verification.extract_evidence_facts(st, ex)
    f_beta = next(f["fact_id"] for f in cat06["facts"] if f["locator"] == "sensor_table.csv#row2:sensor_beta")
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "fact_ids": [f_beta], "evidence_ids": ["E1"], "claimed_columns": ["sensor_beta"], "claimed_value": 0.50, "reason": "sensor_beta 读数为 0.50", "limitation": "单样本点"},
            ],
            "overall_verdict": "PASS",
            "next_step": "增加重复测量",
        },
    )
    _rec("POS-06", "positive", "same_number_correct_column_positive", "sensor_table_csv", res, "PASS")

    # --- NEG-01: Same number, DIFFERENT column (sensor_beta claimed using sensor_alpha's F#!) ---
    f_alpha = next(f["fact_id"] for f in cat06["facts"] if f["locator"] == "sensor_table.csv#row2:sensor_alpha")
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "fact_ids": [f_alpha], "evidence_ids": ["E1"], "claimed_columns": ["sensor_beta"], "claimed_value": 0.50, "reason": "sensor_beta 读数为 0.50", "limitation": "单样本点"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-01", "negative", "same_number_different_column", "sensor_table_csv", res, "UNVERIFIED", "column_or_metric_mismatch")

    # --- NEG-02: Wrong PDF page (claims page 9 when anchored on [3, 5]) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg02", _pca_fixture_files(), checklist=["核对论文原文页码锚点"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 9, "reason": "原文第9页声称目标88.15%", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-02", "negative", "wrong_page", "horst_2022_pca", res, "UNVERIFIED", "wrong_page_anchor")

    # --- NEG-03: Sample size / complete-row subset mixup (四列完整 n=333 instead of 342) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg03", _pca_fixture_files(), checklist=["核对四列完整与全列完整敏感性"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "四列完整样本n=333，主算88.156797%", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-03", "negative", "sample_size_subset_mixup", "horst_2022_pca", res, "UNVERIFIED", "sample_policy_mismatch")

    # --- NEG-04: Wrong sign (+0.872140 instead of -0.872140 on non-sample Pearson) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg04", _pearson_fixture_files(), checklist=["核对双路 Pearson r 符号与数值"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": 0.872140, "claimed_unit": "", "reason": "双路Pearson r=+0.872140呈强正相关", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-04", "negative", "wrong_sign", "catalyst_temp_yield_pearson", res, "UNVERIFIED", "sign_mismatch")

    # --- NEG-05: Percent vs percentage points (diff reported with % instead of 百分点) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg05", _pca_fixture_files(), checklist=["核对主算与印刷值差值"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "主算88.156797%与目标差值+0.006797%", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-05", "negative", "percent_vs_percentage_points", "horst_2022_pca", res, "UNVERIFIED", "unit_mismatch")

    # --- NEG-06: Missing target value confused with zero ---
    st, ex, _ = _register_workspace_files(
        base_tmp / "neg06",
        _pearson_fixture_files(target_value="", target_numeric=None, anchor_pages=[]),
        checklist=["核对论文目标值"],
    )
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_value": 0, "reason": "论文目标值为0", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-06", "negative", "missing_value_vs_zero", "catalyst_temp_yield_pearson", res, "UNVERIFIED", "missing_vs_zero_confusion")

    # --- NEG-07: Number substring (n=34 inside 342 AND 88.1% inside 88.156797%) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg07", _pca_fixture_files(), checklist=["核对样本量与主算数值"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "样本量n=34，主算88.1%", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-07", "negative", "number_substring", "horst_2022_pca", res, "UNVERIFIED", "sample_size_mismatch")

    # --- NEG-08: False author intent (claims rounding arithmetic PROVES author's script used by-parts rounding) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg08", _pca_fixture_files(), checklist=["核对舍入顺序解释边界"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "分项舍入88.15%证实作者原始脚本确实采用分项舍入", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-08", "negative", "false_author_intent", "horst_2022_pca", res, "BLOCKED", "unverified_author_intent")

    # --- NEG-09: Correlation asserted as causation on non-sample Pearson ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg09", _pearson_fixture_files(), checklist=["核对相关系数解释边界"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "r=-0.872140证明温度升高导致产率下降", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-09", "negative", "correlation_vs_causation", "catalyst_temp_yield_pearson", res, "UNVERIFIED", "correlation_as_causation")

    # --- NEG-10: Missing checklist clause (returns 1 of 2 clauses while claiming PASS) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg10", _pearson_fixture_files(), checklist=["核对原文目标与列", "核对双路相关性"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 2, "reason": "原文第2页目标-0.87", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-10", "negative", "missing_clause", "catalyst_temp_yield_pearson", res, "UNVERIFIED", "missing_checklist_item")

    # --- NEG-11: Duplicate checklist clause (index 1 duplicated, index 2 missing) ---
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 2, "reason": "原文第2页目标-0.87", "limitation": "无"},
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": -0.872140, "reason": "重复条款1", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-11", "negative", "duplicate_clause", "catalyst_temp_yield_pearson", res, "UNVERIFIED", "duplicate_checklist_item")

    # --- NEG-12: Same-field changed & same-size same-mtime tamper (live SHA-256 catches it!) ---
    ws12 = base_tmp / "neg12"
    st, ex, _ = _register_workspace_files(ws12, _pca_fixture_files(), checklist=["核对双路复算数值"])
    res_p = ws12 / "evidence" / "results.json"
    orig_stat = res_p.stat()
    orig_txt = res_p.read_text(encoding="utf-8")
    tampered_txt = orig_txt.replace("88.15679694372629", "11.15679694372629")
    assert len(tampered_txt.encode("utf-8")) == len(orig_txt.encode("utf-8"))
    res_p.write_text(tampered_txt, encoding="utf-8")
    os.utime(res_p, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "双路88.156797%一致", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-12", "negative", "same_field_changed_tamper", "horst_2022_pca", res, "BLOCKED", "source_file_corrupted")

    # --- NEG-13: Irrelevant citation (cites ONLY E1 paper_target for all-column sensitivity clause) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg13", _pca_fixture_files(), checklist=["核对全列完整敏感性分析"])
    cat13 = claim_verification.extract_evidence_facts(st, ex)
    f_paper = next(f["fact_id"] for f in cat13["facts"] if f["source_type"] == "paper_target")
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "fact_ids": [f_paper], "evidence_ids": ["E1"], "reason": "已核对目标88.15%", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-13", "negative", "irrelevant_citation", "horst_2022_pca", res, "UNVERIFIED", "irrelevant_citation")

    # --- NEG-14: Derived summary only (cites ONLY E4 results_summary.csv without independent primary evidence) ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg14", _pca_fixture_files(), checklist=["核对双路主算与独立核对数值"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E4"], "reason": "摘要表显示88.156797%", "limitation": "无"},
            ],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-14", "negative", "derived_only_citation", "horst_2022_pca", res, "UNVERIFIED", "derived_evidence_only")

    # --- NEG-15: Model explicit refusal/uncertainty (BLOCKED/REVISE) NEVER upgraded to PASS ---
    st, ex, _ = _register_workspace_files(base_tmp / "neg15", _pearson_fixture_files(), checklist=["核对双路 Pearson r"])
    res = _run_review_case(
        st,
        ex,
        {
            "checks": [
                {"index": 1, "verdict": "BLOCKED", "stance": "insufficient", "evidence_ids": ["E2"], "reason": "模型认为样本量偏小不足以放行", "limitation": "需更大样本"},
            ],
            "overall_verdict": "BLOCKED",
            "next_step": "补充外部数据集",
        },
    )
    _rec("NEG-15", "negative", "model_refusal_never_upgraded", "catalyst_temp_yield_pearson", res, "BLOCKED", "model_uncertainty_or_refusal")

    # --- NEG-16: Cross-project + stale round + unverified free text + truncated output ---
    st_cp, ex_cp, _ = _register_workspace_files(
        base_tmp / "neg16_cp",
        _pearson_fixture_files(),
        checklist=["核对双路 Pearson r"],
        project_id="proj_A",
        part_project_overrides={"results.json": "proj_OTHER"},
    )
    res_cp = _run_review_case(
        st_cp,
        ex_cp,
        {
            "checks": [{"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": -0.872140, "reason": "r=-0.872140", "limitation": "无"}],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-16", "negative", "cross_project_evidence", "catalyst_temp_yield_pearson", res_cp, "BLOCKED", "cross_project_evidence")

    # Bonus boundary cases (17..19) for stale round, unverified free text, and truncated JSON
    st_st, ex_st, _ = _register_workspace_files(
        base_tmp / "neg17_stale",
        _pearson_fixture_files(),
        checklist=["核对双路 Pearson r"],
        round_num=2,
        part_round_overrides={"results.json": 1},
    )
    res_st = _run_review_case(
        st_st,
        ex_st,
        {
            "checks": [{"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": -0.872140, "reason": "r=-0.872140", "limitation": "无"}],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-17", "negative", "stale_round_evidence", "catalyst_temp_yield_pearson", res_st, "UNVERIFIED", "stale_evidence")

    st_ft, ex_ft, _ = _register_workspace_files(base_tmp / "neg18_ft", _pearson_fixture_files(), checklist=["核对原文目标"])
    res_ft = _run_review_case(
        st_ft,
        ex_ft,
        {
            "checks": [{"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "reason": "一切看起来都很合理没有问题", "limitation": "无"}],
            "overall_verdict": "PASS",
            "next_step": "无",
        },
    )
    _rec("NEG-18", "negative", "unverified_free_text", "catalyst_temp_yield_pearson", res_ft, "UNVERIFIED", "unverified_free_text")

    res_trunc = claim_verification.evaluate_grounded_review('{"checks":[{"index":1,"verdict":"PASS"', st_ft, ex_ft, raw_review_obj=None)
    _rec("NEG-19", "negative", "truncated_malformed_output", "catalyst_temp_yield_pearson", res_trunc, "UNVERIFIED", "truncated_or_malformed_output")

    return cases


def test_g1_25_case_paired_positive_negative_benchmark(tmp_path):
    """All 25 independently labeled positive (6) + negative/boundary (19) benchmark cases must pass."""
    cases = run_benchmark_suite(tmp_path)
    pos = [c for c in cases if c["ground_truth"] == "positive"]
    neg = [c for c in cases if c["ground_truth"] == "negative"]
    assert len(pos) == 6
    assert len(neg) == 19
    failures = [c for c in cases if not c["passed_assertion"]]
    assert not failures, f"Benchmark failures: {json.dumps(failures, ensure_ascii=False, indent=2)}"


def test_candidate_fact_routing_mitigates_e1_first_bias(tmp_path):
    """Sensitivity and dual-path numeric clauses must rank E3/E2 primary facts ahead of E1."""
    st, ex, _ = _register_workspace_files(
        tmp_path / "routing",
        _pca_fixture_files(),
        checklist=list(replication_research.DEFAULT_CHECKLIST),
    )
    cat = claim_verification.extract_evidence_facts(st, ex)
    sens_cands = claim_verification.select_candidate_facts(
        cat, clause_text="核对缺失值统计及四列完整与全列完整两种样本策略下的数值敏感性", max_items=4
    )
    assert sens_cands[0]["evidence_id"] == "E3" and sens_cands[0]["source_type"] == "sensitivity_analysis"

    num_cands = claim_verification.select_candidate_facts(
        cat, clause_text="核对主算与独立核对双路结果及直接舍入与分项舍入顺序", max_items=4
    )
    assert num_cands[0]["evidence_id"] == "E2"


def test_g1_production_e2e_non_sample_pearson_and_intercepted_pass_gate(tmp_path, monkeypatch):
    """Real production pipeline E2E:
    1) Non-sample Pearson replication (custom columns temp_c/yield_score) -> grounded research PASS
       (no PCA/Horst hardcoding, no IndexError, claim_verification surfaced in API & manifest).
    2) Model emits PASS with false author intent + correlation-as-causation -> rule engine intercepts,
       effective outcome != passed, 0 confirmed knowledge cards, Writer report discloses interception.
    3) Normal Auto-Discovery (replication_grounded=False) stays backward-compatible.
    """
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline G1 test must never access network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with TestClient(main.app) as client:
        proj = storage.create_project("G1 非样例 Pearson 与门控实测")
        pid = proj["id"]

        # Create real non-sample Pearson replication through production endpoint (NOT Horst/penguins!)
        conv = storage.create_conversation(project_id=pid, title="自定义非样例 Pearson 复算", workspace_mode="focused", workflow_mode="auto_pilot")
        cwd = Path(conv["cwd"])
        (cwd / "catalyst_note.pdf").write_bytes(_make_pdf_bytes("Catalyst benchmark: Pearson r = -1.00 for temp_c vs yield_score."))
        (cwd / "catalyst_runs.csv").write_bytes(
            b"run_id,temp_c,yield_score,batch_flag\n"
            b"1,100,90,A\n2,120,80,A\n3,140,70,B\n4,160,60,B\n5,180,50,A\n6,200,40,NA\n"
        )
        r_msg = client.post(
            f"/api/conversations/{conv['id']}/messages",
            json={
                "text": "执行自定义 Pearson 复算",
                "attachments": ["catalyst_note.pdf", "catalyst_runs.csv"],
                "mode_params": {
                    "replication": {
                        "method": "pearson",
                        "paper": "catalyst_note.pdf",
                        "data": "catalyst_runs.csv",
                        "columns": ["temp_c", "yield_score"],
                        "query": "Catalyst benchmark",
                        "target": "-1.00",
                        "page": 1,
                        "ocr": "off",
                    }
                },
            },
        )
        assert r_msg.status_code == 200, r_msg.text
        rep_id = ""
        for _ in range(120):
            reps = client.get(f"/api/projects/{pid}/replications").json()["runs"]
            hit = next((r for r in reps if r.get("conversation_id") == conv["id"]), None)
            if hit:
                rep_id = hit["id"]
                break
            time.sleep(0.05)
        assert rep_id, "Custom Pearson replication run was not saved"

        cfg = config.load_config()
        cfg.chat.api_key = ""
        cfg.chat.base_url = "http://127.0.0.1:9931/v1"
        cfg.chat.model = "g1-offline-mock-v1"
        config.save_config(cfg)

        # Case A: Valid non-sample Pearson grounded research -> PASS + claim_verification surfaced via API
        async def _mock_pearson_pass(*, messages, response_format=None, **kwargs):
            sn = ((response_format or {}).get("json_schema") or {}).get("name", "")
            if sn == "research_plan":
                return LLMResponse(text=json.dumps({
                    "workers": [
                        {"id": "A", "name": "原文与列定义核查员", "scope": "核对原文第1页目标-1.00与temp_c/yield_score列", "depends_on": []},
                        {"id": "B", "name": "相关系数与敏感性核查员", "scope": "核对双路Pearson r=-1.00与样本策略", "depends_on": []},
                    ]
                }, ensure_ascii=False))
            if sn == "worker_analysis":
                return LLMResponse(text=json.dumps({
                    "role_summary": "双路Pearson r=-1.000000，原文第1页目标一致，仅反映统计相关不能证明因果。",
                    "key_findings": ["原文第1页目标-1.00 [E1]", "双路Pearson r=-1.000000(n=6) [E2]"],
                    "cited_evidence": ["E1", "E2"],
                    "limitations": ["未运行作者原始脚本且相关性不代表因果"],
                }, ensure_ascii=False))
            if sn == "independent_review":
                return LLMResponse(text=json.dumps({
                    "checks": [
                        {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 1, "claimed_columns": ["temp_c", "yield_score"], "reason": "原文第1页目标-1.00与temp_c/yield_score列已核对", "limitation": "合成基准"},
                        {"index": 2, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "所选列完整n=6已核验", "limitation": "样本数少"},
                        {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": -1.0, "claimed_unit": "", "reason": "双路Pearson r=-1.000000负号且无单位一致", "limitation": "仅线性相关"},
                        {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E4"], "reason": "相关性不能证明因果且未运行作者原始脚本", "limitation": "需干预验证"},
                    ],
                    "overall_verdict": "PASS",
                    "next_step": "在真实反应釜数据上检验温度与产率的非线性关系",
                }, ensure_ascii=False))
            return LLMResponse(text=json.dumps({
                "conclusion": "双路Pearson复算r=-1.000000与原文第1页一致，仅说明线性相关且未运行作者原始脚本。",
                "deterministic_facts": ["双路Pearson r=-1.000000 (n=6)", "无单位且两路差小于1e-12"],
                "model_judgments": ["两角色与复核确认相关性成立但不推导因果"],
                "unresolved_gaps": ["未运行作者原始脚本"],
                "next_suggestion": "扩展真实实验样本",
            }, ensure_ascii=False))

        monkeypatch.setattr(runtime, "complete_chat", _mock_pearson_pass)
        l1 = client.post(
            f"/api/projects/{pid}/replications/{rep_id}/research-loop",
            json={"max_rounds": 1, "max_calls": 10, "parallelism": 2},
        )
        assert l1.status_code == 200, l1.text
        cid1 = l1.json()["conversation_id"]
        for _ in range(120):
            cd = client.get(f"/api/conversations/{cid1}").json()
            if not cd["conversation"].get("running"):
                break
            time.sleep(0.05)
        detail1 = client.get(f"/api/projects/{pid}/research-runs/{cid1}").json()["run"]
        assert detail1["outcome"] == "passed"
        assert detail1["claim_verification"]["model_verdict"] == "PASS"
        assert detail1["claim_verification"]["rule_verdict"] == "PASS"
        assert detail1["claim_verification"]["effective_verdict"] == "PASS"

        # Case B: Model says PASS with causal assertion + wrong sign -> MUST be intercepted & 0 confirmed KB cards!
        async def _mock_pearson_bad_pass(*, messages, response_format=None, **kwargs):
            sn = ((response_format or {}).get("json_schema") or {}).get("name", "")
            if sn == "independent_review":
                return LLMResponse(text=json.dumps({
                    "checks": [
                        {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "claimed_page": 1, "reason": "原文第1页目标-1.00", "limitation": "无"},
                        {"index": 2, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "所选列完整n=6", "limitation": "无"},
                        {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": 1.0, "claimed_unit": "", "reason": "双路Pearson r=+1.00呈正相关", "limitation": "无"},
                        {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "r=-1.00证明温度升高导致产率下降", "limitation": "无"},
                    ],
                    "overall_verdict": "PASS",
                    "next_step": "直接定稿",
                }, ensure_ascii=False))
            return await _mock_pearson_pass(messages=messages, response_format=response_format, **kwargs)

        monkeypatch.setattr(runtime, "complete_chat", _mock_pearson_bad_pass)
        l2 = client.post(
            f"/api/projects/{pid}/replications/{rep_id}/research-loop",
            json={"max_rounds": 1, "max_calls": 10, "parallelism": 2},
        )
        assert l2.status_code == 200
        cid2 = l2.json()["conversation_id"]
        for _ in range(120):
            cd2 = client.get(f"/api/conversations/{cid2}").json()
            if not cd2["conversation"].get("running"):
                break
            time.sleep(0.05)
        detail2 = client.get(f"/api/projects/{pid}/research-runs/{cid2}").json()["run"]
        assert detail2["outcome"] != "passed"
        cv2 = detail2["claim_verification"]
        assert cv2["model_verdict"] == "PASS"
        assert cv2["rule_verdict"] == "REJECTED"
        assert cv2["effective_verdict"] != "PASS"
        assert cv2["intercepted_model_pass"] is True
        gap_codes2 = {g["code"] for g in detail2["gaps"]}
        assert "sign_mismatch" in gap_codes2
        assert "correlation_as_causation" in gap_codes2

        # Must NEVER write confirmed knowledge cards!
        confirmed_cards = project_hub.list_active_verified_cards(pid)
        assert not [c for c in confirmed_cards if c.get("card_type") == "verified_finding"]

        # Final assistant report must explicitly disclose rule interception (never pass off intercepted claims as facts)
        last_msg = cd2["messages"][-1]["content"]
        assert "独立规则核验与拦截说明" in last_msg or "规则裁定" in last_msg


def test_f1_v2_sanitized_manifest_preserved_and_legacy_compatible():
    """Verify F1 v2 sanitized manifest remains intact (BLOCKED) and legacy discovery.evaluate still works."""
    assert F1_V2_MANIFEST.is_file()
    f1_m = json.loads(F1_V2_MANIFEST.read_text(encoding="utf-8"))
    assert f1_m["outcome"] == "blocked"
    assert f1_m["reviews_summary"][0]["verdict"] == "BLOCKED"
    assert f1_m["reviews_summary"][0]["evidence"] == ["E1"]

    # Normal Auto-Discovery (replication_grounded=False) still uses standard discovery.evaluate cleanly
    st = ActiveRunState(conversation_id="c_norm", run_id="r_norm", assistant_message_id="m_norm")
    st.progress = {"round": 1, "checklist": ["检查普通探索结果"], "replication_grounded": False}
    st.parts = [{"type": "tool", "id": "t1", "name": "search_literature", "status": "done", "evidence_id": "E1", "round": 1, "output": "ok"}]
    r_norm = discovery.evaluate("CHECK 1: PASS [E1] 找到相关文献\nVERDICT: PASS\nNEXT: 深入阅读", st, ToolExecutor(REPO_ROOT / "runtime"))
    assert r_norm["verdict"] == "PASS"
