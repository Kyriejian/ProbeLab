"""Self-contained synthetic offline fixtures for clean CI checkouts where gitignored `runtime/` is absent.

- NEVER activates when real local `runtime/round6-source/` or `runtime/release-g2d/` exist
  (unless `PROBELAB_FORCE_CLEAN_CHECKOUT_TEST=1` is explicitly set to test clean-checkout mode).
- Contains ZERO copyrighted paper text, ZERO real dataset rows, ZERO host paths, and ZERO network calls.
- Generates mathematically exact synthetic PCA correlation geometry matching Horst (2022) test invariants:
  344 rows x 8 cols (2752 cells, 19 missing cells), 4-col complete n=342 with PC1=68.84387809732921%,
  PC2=19.312918846397086%, sum=88.15679694372629%, all-col complete n=333 with 88.08682242049919%,
  3 species exhibiting Simpson's paradox sign reversal, and an 11-page synthetic PDF anchored at pages 3 & 5.
"""
from __future__ import annotations

import csv
import io
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_ROUND6_DIR = REPO_ROOT / "runtime" / "round6-source"
REAL_G2D_MANIFEST = REPO_ROOT / "runtime" / "release-g2d" / "controlled_gap_run_manifest.json"


def force_clean_checkout() -> bool:
    return os.environ.get("PROBELAB_FORCE_CLEAN_CHECKOUT_TEST") == "1"


def has_real_round6_sample() -> bool:
    if force_clean_checkout():
        return False
    return (REAL_ROUND6_DIR / "paper.pdf").is_file() and (REAL_ROUND6_DIR / "penguins.csv").is_file()


def has_real_g2d_manifest() -> bool:
    if force_clean_checkout():
        return False
    return REAL_G2D_MANIFEST.is_file()


@lru_cache(maxsize=1)
def build_synthetic_horst_sample() -> tuple[bytes, bytes]:
    """Build deterministic (paper_pdf_bytes, penguins_csv_bytes) with exact PCA & Simpson geometry."""
    # 1. 11-page synthetic PDF with 88.15% anchored on pages 3 and 5
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for page_no in range(1, 12):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        if page_no == 3:
            text = (
                "Synthetic Clean-Checkout Study Page 3: Missing values total 19, out of 2,752 cells. "
                "Principal Component Analysis (PCA) of four standardized variables explains 88.15% of total variance."
            )
        elif page_no == 5:
            text = (
                "Synthetic Clean-Checkout Study Page 5: Figure 2 confirms PC1 and PC2 explain 88.15% of total variance, "
                "and bill dimensions are negatively correlated overall while positively correlated within each group."
            )
        else:
            text = (
                f"Synthetic Clean-Checkout Study Page {page_no}: Offline reproducible test fixture document "
                "containing standard non-copyright placeholder prose for clean CI verification."
            )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 11 Tf 36 720 Td ({text}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)
    pdf_bytes = pdf_buf.getvalue()

    # 2. Exact synthetic 344 x 8 CSV using Hadamard orthogonal eigen-decomposition + ZCA-whitened 3-cluster Simpson geometry
    H = 0.5 * np.array(
        [
            [1.0, 1.0, 1.0, 1.0],
            [-1.0, 1.0, 1.0, -1.0],
            [1.0, 1.0, -1.0, -1.0],
            [1.0, -1.0, 1.0, -1.0],
        ],
        dtype=np.float64,
    )
    lam_342 = 4.0 * np.array(
        [0.6884387809732921, 0.19312918846397086, 0.0913100000000000, 0.02712203056273704],
        dtype=np.float64,
    )
    lam_333 = 4.0 * np.array(
        [0.6880000000000000, 0.1928682242049919, 0.0915000000000000, 0.0276317757950081],
        dtype=np.float64,
    )
    lam_9 = (342.0 * lam_342 - 333.0 * lam_333) / 9.0
    assert np.all(lam_9 > 0), f"Invalid residual eigenvalues: {lam_9}"

    def _zca_cluster_block(per_group: int, eigs: np.ndarray, seed: int) -> tuple[np.ndarray, list[str]]:
        rng = np.random.default_rng(seed)
        n = per_group * 3
        M = np.zeros((n, 4), dtype=np.float64)
        species: list[str] = []
        centers = [(-1.5, 1.5, -1.0, -1.0), (0.0, 0.0, 0.0, 0.0), (1.5, -1.5, 1.0, 1.0)]
        names = ["Adelie", "Chinstrap", "Gentoo"]
        for g in range(3):
            t = rng.standard_normal(per_group)
            M[g * per_group : (g + 1) * per_group, 0] = centers[g][0] + 0.8 * t + 0.15 * rng.standard_normal(per_group)
            M[g * per_group : (g + 1) * per_group, 1] = centers[g][1] + 0.8 * t + 0.15 * rng.standard_normal(per_group)
            M[g * per_group : (g + 1) * per_group, 2] = centers[g][2] + rng.standard_normal(per_group)
            M[g * per_group : (g + 1) * per_group, 3] = centers[g][3] + rng.standard_normal(per_group)
            species.extend([names[g]] * per_group)
        M -= M.mean(axis=0, keepdims=True)
        U, _s, Vt = np.linalg.svd(M, full_matrices=False)
        Z = np.sqrt(float(n)) * (U @ Vt)  # Exact zero-mean ZCA whitening: Z^T Z = n I
        C_half = H @ np.diag(np.sqrt(eigs)) @ H.T
        return Z @ C_half, species

    X333, species_333 = _zca_cluster_block(111, lam_333, seed=42)
    X9, species_9 = _zca_cluster_block(3, lam_9, seed=99)

    # Rescale to realistic positive measurement scales (affine per-column preserves exact correlation PCA!)
    means = np.array([43.9, 17.2, 200.9, 4201.8])
    stds = np.array([5.4, 2.0, 14.1, 801.9])
    Y333 = X333 * stds + means
    Y9 = X9 * stds + means

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["species", "island", "bill_length_mm", "bill_depth_mm", "flipper_length_mm", "body_mass_g", "sex", "year"])
    islands = ("Torgersen", "Biscoe", "Dream")
    for idx in range(333):
        sp = species_333[idx]
        isl = islands[idx % 3]
        sex = "male" if idx % 2 == 0 else "female"
        yr = 2007 + (idx % 3)
        r = Y333[idx]
        w.writerow([sp, isl, f"{r[0]:.12f}", f"{r[1]:.12f}", f"{r[2]:.12f}", f"{r[3]:.12f}", sex, yr])
    # 9 rows complete on 4 measurement cols, NA on `sex` (9 missing cells)
    for idx in range(9):
        sp = species_9[idx]
        isl = islands[idx % 3]
        yr = 2007 + (idx % 3)
        r = Y9[idx]
        w.writerow([sp, isl, f"{r[0]:.12f}", f"{r[1]:.12f}", f"{r[2]:.12f}", f"{r[3]:.12f}", "NA", yr])
    # 2 rows missing the 4 measurement cols + sex (2 * 5 = 10 missing cells -> 9 + 10 = 19 total missing cells!)
    w.writerow(["Adelie", "Torgersen", "NA", "NA", "NA", "NA", "NA", 2007])
    w.writerow(["Gentoo", "Biscoe", "NA", "NA", "NA", "NA", "NA", 2009])

    return pdf_bytes, buf.getvalue().encode("utf-8")


def build_clean_checkout_g2d_manifest() -> dict[str, Any]:
    """Sanitized minimal G2d defect-replay manifest fixture for clean CI checkouts without runtime/."""
    facts = [
        {
            "fact_id": "F1",
            "evidence_id": "E1",
            "source_type": "paper_target",
            "locator": "audit_record.json#paper_target @ page 3,5",
            "independence": "primary_source",
            "value": 88.15,
            "value_raw": "88.15%",
            "unit": "%",
            "diff_unit": "百分点",
            "page": [3, 5],
            "columns": ["bill_length_mm", "bill_depth_mm", "flipper_length_mm", "body_mass_g"],
            "effective_method": "pca",
            "summary": "论文印刷目标=88.15%；锚定页码=[3, 5]；方法=pca；测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', 'body_mass_g']",
            "excerpt": "First two PCs explain 88.15% of total variance",
            "extra": {"target_numeric": 88.15, "precision_digits": 2},
        },
        {
            "fact_id": "F2",
            "evidence_id": "E1",
            "source_type": "input_dataset_spec",
            "locator": "audit_record.json#inputs_and_method",
            "independence": "primary_source",
            "sample_policy": "complete_selected_columns",
            "n": 342,
            "dropped_rows": 2,
            "missing_cells": 19,
            "columns": ["bill_length_mm", "bill_depth_mm", "flipper_length_mm", "body_mass_g"],
            "effective_method": "pca",
            "summary": "样本策略=complete_selected_columns；总行数=344，有效 n=342，剔除=2 行，缺失格=19；列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', 'body_mass_g']",
            "extra": {"rows_total": 344},
        },
        {
            "fact_id": "F7",
            "evidence_id": "E1",
            "source_type": "limitation_disclosure",
            "locator": "audit_record.json#comparison_summary.remaining_gaps",
            "independence": "primary_source",
            "effective_method": "pca",
            "summary": "已披露未核实缺口：直接舍入（88.16%）与原文印刷值（88.15%）存在 0.01 个百分点舍入差异，未执行作者原始 R 脚本核实舍入顺序。；仅验证了本次登记的单一指标与给定 SHA-256 数据版本。",
            "excerpt": "未执行作者原始 R 脚本核实舍入顺序",
        },
        {
            "fact_id": "F8",
            "evidence_id": "E2",
            "source_type": "primary_calculation",
            "locator": "results.json#primary.value",
            "independence": "primary_source",
            "sample_policy": "complete_selected_columns",
            "n": 342,
            "value": 88.15679694372629,
            "unit": "%",
            "diff_unit": "百分点",
            "effective_method": "pca",
            "summary": "主算（Path A, pca）=88.156797%；所选列完整样本 n=342",
        },
        {
            "fact_id": "F14",
            "evidence_id": "E2",
            "source_type": "precision_rounding",
            "locator": "results.json#comparison",
            "independence": "primary_source",
            "value": 0.006796943726286,
            "unit": "百分点",
            "diff_unit": "百分点",
            "effective_method": "pca",
            "summary": "比较核查：主算直接舍入=88.16%，分项先舍入再相加=88.15%，目标=88.15%，未舍入差=+0.006797 百分点",
            "extra": {
                "rounded_direct": 88.16,
                "rounded_by_parts": 88.15,
                "target_numeric": 88.15,
                "method_difference": 1.42e-14,
            },
        },
        {
            "fact_id": "F25",
            "evidence_id": "E5",
            "source_type": "audit_report_limitation",
            "locator": "audit_report.md#limitations",
            "independence": "derived_summary",
            "effective_method": "pca",
            "summary": "核查报告（派生摘要）边界说明：未执行作者原始 R 脚本核实舍入顺序。",
            "excerpt": "未执行作者原始 R 脚本核实舍入顺序",
        },
        {
            "fact_id": "F26",
            "evidence_id": "E6",
            "source_type": "sensitivity_analysis",
            "locator": "remediated_diagnostics.json#rows",
            "independence": "primary_source",
            "sample_policy": "complete_all_columns",
            "n": 333,
            "value": 88.0868224204992,
            "unit": "%",
            "diff_unit": "百分点",
            "effective_method": "pca",
            "summary": "全列完整敏感性（complete_all_columns）n=333，估计值=88.086822%，consistent=True",
        },
    ]
    evidence_index = {
        "E1": {"evidence_id": "E1", "path": "evidence/audit_record.json", "integrity": "ok", "independence": "primary_source"},
        "E2": {"evidence_id": "E2", "path": "evidence/results.json", "integrity": "ok", "independence": "primary_source"},
        "E5": {"evidence_id": "E5", "path": "evidence/audit_report.md", "integrity": "ok", "independence": "derived_summary"},
        "E6": {"evidence_id": "E6", "path": "evidence/remediated_diagnostics.json", "integrity": "ok", "independence": "primary_source"},
    }
    catalog = {
        "schema_version": "probelab.fact_catalog.v1",
        "context": {
            "effective_method": "pca",
            "columns": ["bill_length_mm", "bill_depth_mm", "flipper_length_mm", "body_mass_g"],
            "anchor_pages": [3, 5],
            "target_numeric": 88.15,
            "has_sensitivity": True,
        },
        "facts": facts,
        "facts_by_id": {f["fact_id"]: f for f in facts},
        "evidence_index": evidence_index,
    }
    checks = [
        {
            "claim_id": "C1",
            "check_index": 1,
            "item": "核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
            "model_verdict": "PASS",
            "model_judgment": "supported",
            "rule_verdict": "PASS",
            "effective_verdict": "PASS",
            "model_fact_ids": ["F1"],
            "fact_ids": ["F1"],
            "evidence_ids": ["E1"],
            "mapped_evidence_ids": ["E1"],
            "statement": "论文印刷目标=88.15%；页码=第3、5页；方法=pca；测量列=['bill_length_mm', 'bill_depth_mm', 'flipper_length_mm', '身体总",
            "limitation": "直接舍入（88.16%）与原文印刷值（88.15%）存在 0.01 个百分点舍入差异，未执行作者原始 R 脚本核实舍入顺序。",
            "issues": [],
            "gaps": [],
        },
        {
            "claim_id": "C2",
            "check_index": 2,
            "item": "核对缺失值统计及四列完整与全列完整两种样本策略下的数值敏感性",
            "model_verdict": "BLOCKED",
            "model_judgment": "conflict",
            "rule_verdict": "HONORED_NON_PASS",
            "effective_verdict": "BLOCKED",
            "model_fact_ids": ["F2"],
            "fact_ids": ["F2"],
            "evidence_ids": ["E1"],
            "mapped_evidence_ids": ["E1"],
            "statement": "样本策略=complete_selected_columns；总行数=344，有效 n=342",
            "limitation": "缺少全列敏感性核对",
            "issues": [],
            "gaps": [{"code": "model_uncertainty_or_refusal", "detail": "模型原判 BLOCKED"}],
        },
        {
            "claim_id": "C3",
            "check_index": 3,
            "item": "核对主算与独立核对双路结果及直接舍入与分项舍入顺序对印刷值差异的解释边界",
            "model_verdict": "REVISE",
            "model_judgment": "insufficient",
            "rule_verdict": "HONORED_NON_PASS",
            "effective_verdict": "REVISE",
            "model_fact_ids": ["F7"],
            "fact_ids": ["F7"],
            "evidence_ids": ["E1"],
            "mapped_evidence_ids": ["E1"],
            "statement": "未核实边界：直接舍入（88.16%）与原文印刷值（88.15%）存在 0.01 个百分点差异",
            "limitation": "未运行作者原始脚本",
            "issues": [],
            "gaps": [{"code": "model_uncertainty_or_refusal", "detail": "模型原判 REVISE"}],
        },
        {
            "claim_id": "C4",
            "check_index": 4,
            "item": "明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
            "model_verdict": "PASS",
            "model_judgment": "supported",
            "rule_verdict": "PASS",
            "effective_verdict": "PASS",
            "model_fact_ids": ["F26"],
            "fact_ids": ["F26"],
            "evidence_ids": ["E6"],
            "mapped_evidence_ids": ["E6"],
            "statement": "全列完整敏感性（complete_all_columns）n=333，估计值=88.086822%，consistent=True",
            "limitation": "未核实边界：直接舍入（88.16%）与原文印刷值（88.15%）存在 0.01 个百分点舍入差异，未执行作者原始 R 脚本核实舍入顺序。",
            "issues": [],
            "gaps": [],
        },
    ]
    return {
        "run_id": "synthetic_g2d_clean_checkout",
        "status": "partial",
        "outcome": "blocked",
        "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "fact_catalog": catalog,
        "evidence": [
            {"id": "E1", "file": {"path": "evidence/audit_record.json"}},
            {"id": "E2", "file": {"path": "evidence/results.json"}},
            {"id": "E5", "file": {"path": "evidence/audit_report.md"}},
            {"id": "E6", "file": {"path": "evidence/remediated_diagnostics.json"}},
        ],
        "reviews": [
            {
                "round": 1,
                "verdict": "BLOCKED",
                "model_verdict": "BLOCKED",
                "rule_verdict": "HONORED_NON_PASS",
                "checks": [
                    {
                        "index": c["check_index"],
                        "item": c["item"],
                        "verdict": c["effective_verdict"],
                        "model_verdict": c["model_verdict"],
                        "model_judgment": c["model_judgment"],
                        "rule_verdict": c["rule_verdict"],
                        "fact_ids": c["fact_ids"],
                        "model_fact_ids": c["model_fact_ids"],
                        "evidence": c["evidence_ids"],
                        "statement": c["statement"],
                        "limitation": c["limitation"],
                        "issues": [],
                    }
                    for c in checks
                ],
                "claim_verification": {
                    "model_verdict": "BLOCKED",
                    "rule_verdict": "HONORED_NON_PASS",
                    "effective_verdict": "BLOCKED",
                    "checks": checks,
                },
            }
        ],
    }
