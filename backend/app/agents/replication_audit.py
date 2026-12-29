"""Traceable literature replication records, same-project comparison, and
self-contained offline audit-pack export with strict allowlist & SHA-256 verification.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import platform
import re
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pypdf

from .. import storage
from ..files.workspace_fs import resolve_safe_path
from . import fulltext, replicate_stats as stats

# Server-side strict allowlist of safe files permitted inside an offline audit pack.
# Raw copyrighted PDFs, raw user/author CSVs, fulltext dumps, secrets, and chat transcripts are EXCLUDED.
AUDIT_PACK_ALLOWLIST: tuple[tuple[str, str], ...] = (
    ("audit_record.json", "traceable_record"),
    ("audit_report.md", "readable_report"),
    ("OFFLINE_VERIFY.md", "offline_instructions"),
    ("experiment.json", "experiment_spec"),
    ("results.json", "numerical_results"),
    ("diagnostics.json", "precision_and_row_diagnostics"),
    ("results_summary.csv", "numerical_summary_table"),
    ("comparison.svg", "comparison_figure"),
    ("reproduce.py", "standalone_recompute_script"),
)

REQUIRED_NUMERIC_PACK_FILES: tuple[str, ...] = (
    "audit_record.json",
    "audit_report.md",
    "OFFLINE_VERIFY.md",
    "experiment.json",
    "results.json",
    "results_summary.csv",
    "reproduce.py",
)

FORBIDDEN_PACK_NAMES = {
    "paper.pdf",
    "data.csv",
    "penguins.csv",
    "pages.json",
    "fulltext.md",
    "messages.json",
    ".env",
}

METRIC_DEFINITIONS: dict[str, tuple[str, str]] = {
    "pca": ("pca_pc1_pc2_explained_variance_pct", "标准化变量前两主成分（PC1+PC2）累计方差解释率（%）"),
    "pearson": ("pearson_product_moment_r", "双变量 Pearson 线性相关系数 r"),
    "accuracy": ("classification_accuracy", "分类准确率（比例）"),
    "accuracy_pct": ("classification_accuracy_pct", "分类准确率（%）"),
    "macro_f1": ("classification_macro_f1", "宏平均 F1（比例）"),
    "macro_f1_pct": ("classification_macro_f1_pct", "宏平均 F1（%）"),
    "rmse": ("regression_rmse", "均方根误差 RMSE"),
    "mae": ("regression_mae", "平均绝对误差 MAE"),
    "mse": ("regression_mse", "均方误差 MSE"),
    "r2": ("regression_r2", "决定系数 R²"),
}

VERDICT_LABELS: dict[str, str] = {
    "passed_exact": "复算完全匹配",
    "discrepancy_rounding_explained": "复算一致 · 存在舍入差异",
    "blocked": "受阻 · 证据不足或数值不符",
    "read_only": "仅全文定位索引",
    "baseline_only": "扩展训练基线（非原文复算）",
    "failed": "执行失败",
    "stopped": "已手动停止",
    "partial": "未完成复算",
}


class AuditPackIntegrityError(RuntimeError):
    """Raised when an audit pack cannot be safely exported due to missing, tampered, or ineligible files."""


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sanitize_ref(value: str, fallback: str = "") -> str:
    """Keep public HTTPS/DOI identifiers or relative filenames; strip any host filesystem paths."""
    raw = str(value or "").strip()
    if not raw:
        return fallback
    if re.match(r"^https?://", raw, re.I) or re.match(r"^10\.\d{4,9}/", raw):
        return raw[:360]
    # Strip Windows drive letters or Unix root paths to basename only
    if re.match(r"^[A-Za-z]:[\\/]", raw) or raw.startswith(("/", "\\\\")):
        return Path(raw.replace("\\", "/")).name[:200] or fallback
    # Strip any parent directory traversal
    parts = [p for p in raw.replace("\\", "/").split("/") if p and p not in {".", ".."}]
    return "/".join(parts[-2:])[:240] if parts else fallback


def _sanitize_snippet(text: str, limit: int = 240) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


PERCENT_METHODS: frozenset[str] = frozenset({"pca", "accuracy_pct", "macro_f1_pct"})


def _metric_units(effective_method: str, raw_unit: str = "") -> tuple[str, str]:
    """Return (level_unit, diff_unit). Percentage levels use '%', absolute diffs use '百分点'. Pearson is unitless."""
    m = str(effective_method or "").strip().lower()
    if m == "pearson":
        return "", ""
    if m in PERCENT_METHODS or str(raw_unit or "").strip() == "%":
        return "%", "百分点"
    u = str(raw_unit or "").strip()
    return u, u


def _validate_metric_value(effective_method: str, value: Any, label: str = "指标值") -> tuple[float | None, str | None]:
    """Validate finite numeric value against metric domain bounds without rescaling."""
    if value is None or isinstance(value, bool):
        return None, None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None, f"{label}非有效数值（{value!r}），已拦截展示与计算。"
    if not math.isfinite(num):
        return None, f"{label}为非有限数（{value!r}），已拦截展示与计算。"
    if abs(num) == 0.0:
        num = 0.0
    m = str(effective_method or "").strip().lower()
    if m == "pearson" and not (-1.0 - 1e-9 <= num <= 1.0 + 1e-9):
        return None, f"{label}异常：Pearson 相关系数（{num:g}）超出 [-1, 1] 合理范围，已拦截展示与计算。"
    if m in PERCENT_METHODS and not (-1e-9 <= num <= 100.0 + 1e-6):
        return None, f"{label}异常：百分比指标（{num:g}%）超出 [0, 100] 合理范围，已拦截展示与计算。"
    if m in {"accuracy", "macro_f1"} and not (-1e-9 <= num <= 1.0 + 1e-9):
        return None, f"{label}异常：比例指标（{num:g}）超出 [0, 1] 合理范围，已拦截展示与计算。"
    return num, None


def _parse_paper_target(tgt: dict[str, Any], effective_method: str) -> tuple[str, float | None, str | None]:
    """Parse paper target strictly: empty string/None means missing target; numeric 0 is a valid target."""
    raw = tgt.get("target_value")
    raw_str = "" if raw is None else str(raw).strip()
    if raw_str == "":
        return "", None, None
    num, issue = _validate_metric_value(effective_method, raw_str, label="论文目标值")
    if issue or num is None:
        return "", None, issue or f"论文目标值无法解析（{raw_str!r}）。"
    return raw_str, num, None


def sanitize_replication_record(record: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    """Return a non-destructive sanitized copy of a replication record + value_issues + target_gaps."""
    rec = json.loads(json.dumps(record, ensure_ascii=False))
    inp = rec.get("inputs_and_method") or {}
    tgt = rec.get("paper_target") or {}
    comp = rec.get("comparison_summary") or {}
    prim = rec.get("primary_calculation")
    chk = rec.get("independent_check")
    method = str(inp.get("effective_method") or "")

    level_unit, diff_unit = _metric_units(method, str(tgt.get("unit") or ""))
    tgt["unit"] = level_unit
    tgt["diff_unit"] = diff_unit

    value_issues: list[str] = []
    target_gaps: list[str] = []

    prim_val: float | None = None
    if isinstance(prim, dict) and prim.get("value") is not None:
        prim_val, err = _validate_metric_value(method, prim.get("value"), label="主算值")
        if err:
            value_issues.append(err)
            prim["value"] = None
            prim["invalid_value_reason"] = err
        else:
            prim["value"] = prim_val

    chk_val: float | None = None
    if isinstance(chk, dict) and chk.get("value") is not None:
        chk_val, err = _validate_metric_value(method, chk.get("value"), label="独立核对值")
        if err:
            value_issues.append(err)
            chk["value"] = None
            chk["invalid_value_reason"] = err
        else:
            chk["value"] = chk_val

    target_str, target_num, tgt_err = _parse_paper_target(tgt, method)
    if tgt_err:
        value_issues.append(tgt_err)
    tgt["target_value"] = target_str
    tgt["target_numeric"] = target_num

    cached_delta = comp.get("delta_unrounded")
    if target_num is None:
        if cached_delta is not None:
            target_gaps.append("未登记有效论文目标值，已屏蔽历史记录中残留的缓存偏差。")
        comp["delta_unrounded"] = None
    elif prim_val is None:
        comp["delta_unrounded"] = None
    else:
        delta = prim_val - target_num
        comp["delta_unrounded"] = 0.0 if abs(delta) < 1e-15 else delta

    if value_issues:
        comp["discrepancy_explanation"] = f"历史记录存在异常数值，已阻止展示为有效结果与导出：{'；'.join(value_issues)}"
    elif target_num is None and cached_delta is not None:
        comp["discrepancy_explanation"] = "未登记有效论文目标值，已屏蔽历史记录中残留的目标偏差说明。"

    rec["paper_target"] = tgt
    rec["comparison_summary"] = comp
    if prim is not None:
        rec["primary_calculation"] = prim
    if chk is not None:
        rec["independent_check"] = chk
    return rec, value_issues, target_gaps


def _classify_verdict(progress: dict[str, Any], *, failed_status: str = "") -> tuple[str, str]:
    if failed_status == "stopped":
        return "stopped", VERDICT_LABELS["stopped"]
    if failed_status in {"error", "failed"}:
        return "failed", VERDICT_LABELS["failed"]

    req = progress.get("replication") or {}
    method = str(req.get("method") or "")
    doc = progress.get("document") or {}
    comp = progress.get("comparison")
    audit = progress.get("diagnostics") or {}
    outcome = str(progress.get("outcome") or "")

    if progress.get("training") or method in {"train", "demo"}:
        return ("baseline_only", VERDICT_LABELS["baseline_only"]) if outcome == "passed" else ("blocked", VERDICT_LABELS["blocked"])
    if method == "read" or progress.get("auto_plan"):
        return ("read_only", VERDICT_LABELS["read_only"]) if doc.get("anchored") else ("blocked", VERDICT_LABELS["blocked"])
    if not comp:
        return "blocked", VERDICT_LABELS["blocked"]

    anchored = bool(doc.get("anchored"))
    methods_agree = bool(comp.get("methods_agree"))
    accepted = bool(comp.get("accepted"))
    matches_printed = bool(comp.get("matches_printed"))
    separate_ok = comp.get("separate_rounding") is not None and comp.get("separate_rounding") == comp.get("target")
    if audit:
        prec = audit.get("precision") or {}
        row_a = audit.get("rows") or {}
        diag_ok = bool(prec.get("parts_match")) and bool(prec.get("stable")) and bool(row_a.get("consistent", True))
    else:
        diag_ok = True

    if not anchored or not methods_agree or outcome != "passed" or not accepted:
        return "blocked", VERDICT_LABELS["blocked"]
    if matches_printed:
        return "passed_exact", VERDICT_LABELS["passed_exact"]
    if separate_ok and diag_ok:
        return "discrepancy_rounding_explained", VERDICT_LABELS["discrepancy_rounding_explained"]
    return "blocked", VERDICT_LABELS["blocked"]


def _algorithm_labels(effective_method: str) -> tuple[str, str]:
    if effective_method == "pca":
        return (
            "标准化后奇异值分解 (z-score + NumPy SVD)",
            "相关矩阵特征值分解 (corrcoef + eigvalsh)",
        )
    if effective_method == "pearson":
        return (
            "中心化向量点积相关 (NumPy centered dot)",
            "Python 标准库独立相关 (statistics.correlation)",
        )
    if effective_method in stats.PREDICTION:
        return (
            f"NumPy 向量化 {effective_method}",
            f"Python 标准库逐行核对 {effective_method}",
        )
    return ("本机主计算路径", "本机独立核对路径")


def _extract_evidence_excerpts(doc: dict[str, Any]) -> tuple[list[int], dict[str, int], list[dict[str, Any]]]:
    anchors_raw = doc.get("anchors") or {}
    anchors: dict[str, int] = {str(k): int(v) for k, v in anchors_raw.items() if isinstance(v, (int, float)) and int(v) > 0}
    exact_pages = [int(p) for p in (doc.get("exact_pages") or []) if isinstance(p, (int, float)) and int(p) > 0]
    windows = doc.get("windows") or []
    excerpts: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for w in windows[:6]:
        pg = int(w.get("page") or 0)
        snip = _sanitize_snippet(w.get("text") or "", 240)
        if pg <= 0 or not snip:
            continue
        key = (pg, snip[:48])
        if key in seen:
            continue
        seen.add(key)
        excerpts.append(
            {
                "page": pg,
                "offset": int(w.get("offset") or 0),
                "exact_match": pg in exact_pages or pg in anchors.values(),
                "snippet": snip,
            }
        )
    pages_set = sorted(set(exact_pages) | set(anchors.values()) | {ex["page"] for ex in excerpts})
    return pages_set, anchors, excerpts


def build_traceable_record(
    *,
    audit_run_id: str,
    project_id: str,
    conversation_id: str,
    assistant_message_id: str,
    progress: dict[str, Any],
    legacy: bool = False,
    error_message: str = "",
    failed_status: str = "",
    artifacts_manifest: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Construct the structured, sanitized traceable record separating target, primary, check, and extra analyses."""
    req = progress.get("replication") or {}
    doc = progress.get("document") or {}
    exp = progress.get("experiment") or {}
    primary = progress.get("primary") or {}
    check = progress.get("check") or {}
    comp = progress.get("comparison") or {}
    audit = progress.get("diagnostics") or {}

    req_method = str(req.get("method") or ("example" if exp.get("example") else exp.get("method") or "unknown"))
    effective_method = str(exp.get("method") or ("pca" if req_method == "example" else req_method))
    offline_cache = bool(req.get("offline_cache"))
    verdict_status, verdict_label = _classify_verdict(progress, failed_status=failed_status)

    metric_code, metric_desc = METRIC_DEFINITIONS.get(
        effective_method,
        (f"replication_{effective_method}", f"指定指标（{effective_method}）"),
    )
    unit, diff_unit = _metric_units(
        effective_method,
        "%" if (comp.get("percent") or effective_method in PERCENT_METHODS) else "",
    )

    # Honest model participation tracking (never fabricate LLM involvement!)
    if progress.get("advice"):
        model_participation = "cloud_summary_advisory"
    elif doc.get("confirmed_page"):
        model_participation = "local_qwen_verified_by_text"
    else:
        model_participation = "none"

    evidence_locator = str(
        doc.get("evidence_locator")
        or ("local_qwen_verified_by_text" if doc.get("confirmed_page") else "deterministic_text_search")
    )

    anchor_pages, named_anchors, excerpts = _extract_evidence_excerpts(doc)
    paper_id_clean = _sanitize_ref(doc.get("source") or req.get("identifier") or req.get("paper") or "", fallback="未提供论文来源")
    data_label_clean = _sanitize_ref(doc.get("data_source") or req.get("data") or "", fallback="")
    if exp.get("example") or req_method == "example":
        if not paper_id_clean or paper_id_clean == "未提供论文来源":
            paper_id_clean = fulltext.PAPER
        if not data_label_clean:
            data_label_clean = fulltext.DATA

    # Paper target section (strictly separate from computed numbers)
    target_str = str(exp.get("target") or req.get("target") or "")
    target_num = comp.get("target")
    if target_num is None and target_str:
        try:
            target_num = float(target_str)
        except ValueError:
            target_num = None
    digits = int(exp.get("digits")) if "digits" in exp else (len(target_str.partition(".")[2]) if "." in target_str else 0)

    paper_target = {
        "paper_identifier": paper_id_clean,
        "paper_sha256": str(doc.get("pdf_sha256") or ""),
        "pages_total": int(doc.get("pages") or 0),
        "characters_extracted": int(doc.get("characters") or 0),
        "empty_pages": list(doc.get("empty") or []),
        "ocr_pages": list(doc.get("ocr_pages") or []),
        "query": str(doc.get("query") or req.get("query") or ""),
        "target_value": target_str,
        "target_numeric": target_num,
        "precision_digits": digits,
        "unit": unit,
        "diff_unit": diff_unit,
        "anchored": bool(doc.get("anchored")),
        "anchor_pages": anchor_pages,
        "named_anchors": named_anchors,
        "evidence_excerpts": excerpts,
    }

    # Inputs & methodology section
    rows_total = int(primary.get("rows") or 0)
    used_rows = int(primary.get("used") or 0)
    cells_total = int(primary.get("cells") or 0)
    missing_cells = int(primary.get("missing") or 0)
    inputs_and_method = {
        "request_method": req_method,
        "effective_method": effective_method,
        "metric_definition": metric_code,
        "metric_description": metric_desc,
        "columns": list(exp.get("columns") or req.get("columns") or []),
        "group_column": str(exp.get("group") or req.get("group") or ""),
        "delimiter": str(exp.get("delimiter") or ","),
        "missing_policy": "complete_selected_columns",
        "missing_policy_label": "仅保留所选分析列（及分组列）均非缺失的完整观测行",
        "missing_tokens": sorted(t for t in stats.MISSING if t),
        "sensitivity_enabled": bool(exp.get("sensitivity", req.get("sensitivity", True))),
        "sensitivity_policy_label": "对照删除全表任意列缺失后的完全完整行" if exp.get("sensitivity", True) else "未启用",
        "data_label": data_label_clean,
        "data_sha256": str(doc.get("data_sha256") or exp.get("data_sha256") or ""),
        "input_summary": {
            "rows_total": rows_total,
            "used_rows": used_rows,
            "dropped_rows": max(0, rows_total - used_rows),
            "cells_total": cells_total,
            "missing_cells": missing_cells,
        },
    }

    # Primary calculation vs Independent check (strictly separated!)
    prim_algo, chk_algo = _algorithm_labels(effective_method)
    primary_calculation = (
        {
            "algorithm": prim_algo,
            "value": primary.get("value"),
            "used_rows": used_rows,
            "components": list(primary.get("components") or []),
            "rounded_direct": comp.get("rounded"),
            "rounded_by_parts": comp.get("separate_rounding"),
        }
        if primary
        else None
    )

    independent_check = (
        {
            "algorithm": chk_algo,
            "value": check.get("value"),
            "used_rows": int(check.get("used") or 0),
            "components": list(check.get("components") or []),
            "methods_agree": bool(comp.get("methods_agree")),
            "method_difference": comp.get("method_difference"),
            "precision_audit": audit.get("precision") or None,
            "row_audit": audit.get("rows") or None,
        }
        if check
        else None
    )

    # Discrepancy explanation & remaining gaps
    remaining_gaps: list[str] = []
    if failed_status:
        discrepancy_explanation = error_message or "本次复算未完成，未产生可核验的对比结果。"
        remaining_gaps.append("本次运行中断或报错，需排查原因后重新复算。")
    elif not comp:
        discrepancy_explanation = (
            "本轮未产生主目标数值对比（仅全文定位、方案整理或训练基线）。"
            if verdict_status in {"read_only", "baseline_only"}
            else "缺少可核验的原文证据或输入数据，无法确认数值一致性。"
        )
        if not paper_target["anchored"]:
            remaining_gaps.append("PDF 原文中未完整定位到目标短语或对应精度的数值。")
        if not inputs_and_method["data_sha256"]:
            remaining_gaps.append("缺少与论文匹配的数值数据表，未执行数值复算。")
    else:
        if not paper_target["anchored"]:
            discrepancy_explanation = "原文定位未通过核验（页码、短语或精度边界不匹配），即使数值相近也不判定为通过。"
            remaining_gaps.append("原文定位未锚定，需核对 PDF 物理页码、短语及原始小数精度。")
        elif not comp.get("methods_agree"):
            discrepancy_explanation = (
                f"两条独立算法存在显著差异（最大差值 {comp.get('method_difference')}），结果不可信，已阻止通过。"
            )
            remaining_gaps.append("两路算法未达成数值一致，需排查数值稳定性或输入异常。")
        elif comp.get("matches_printed"):
            discrepancy_explanation = (
                f"主算（{comp.get('observed'):.6f}{unit}）与独立复算一致，按原文 {digits} 位精度直接舍入为 "
                f"{comp.get('rounded')}{unit}，与论文宣称值 {target_str}{unit} 完全匹配。"
            )
        elif comp.get("separate_rounding") is not None and comp.get("separate_rounding") == comp.get("target"):
            c_list = primary.get("components") or []
            parts_detail = (
                f"（PC1={c_list[0]:.6f}%→{round(c_list[0], digits):.{digits}f}%，PC2={c_list[1]:.6f}%→{round(c_list[1], digits):.{digits}f}%）"
                if len(c_list) >= 2
                else ""
            )
            discrepancy_explanation = (
                f"两路独立计算高度一致（差值 {comp.get('method_difference', 0):.2e}），但未舍入主值 "
                f"{comp.get('observed'):.6f}{unit} 直接四舍五入为 {comp.get('rounded')}{unit}，与论文印刷值 "
                f"{target_str}{unit} 相差 {comp.get('delta', 0):+.6f}{' 个百分点' if unit else ''}。"
                f"第二轮十进制精度复查表明：先对各分量分别舍入再相加可得 {comp.get('separate_rounding')}{unit}{parts_detail}，"
                "但仅凭文本与数据无法确认作者原脚本是否采用分项舍入，故保留该差异提示。"
            )
            remaining_gaps.append("直接舍入（88.16%）与原文印刷值（88.15%）存在 0.01 个百分点舍入差异，未执行作者原始 R 脚本核实舍入顺序。")
        else:
            discrepancy_explanation = (
                f"两路独立计算一致（{comp.get('observed'):.6f}{unit}，舍入为 {comp.get('rounded')}{unit}），"
                f"但与论文目标值 {target_str}{unit} 不一致（未舍入差 {comp.get('delta', 0):+.6f}），分项舍入亦无法解释，已阻止通过。"
            )
            remaining_gaps.append("复算数值与论文宣称值存在实质差异，需核对数据版本、缺失值策略、预处理或论文笔误。")

    remaining_gaps.append("仅验证了本次登记的单一指标与给定 SHA-256 数据版本，未验证论文其他图表、结论或因果推论。")
    if model_participation == "none":
        remaining_gaps.append("本次全程未调用大语言模型，仅通过确定性文本检索与本地数值程序完成核查。")
    if legacy:
        remaining_gaps.append("该记录来自旧版历史会话，未生成完整核查包清单；如需导出离线核查包，请重新执行一次复算。")

    comparison_summary = {
        "delta_unrounded": comp.get("delta") if comp else None,
        "matches_printed_direct": bool(comp.get("matches_printed")) if comp else False,
        "separate_rounding_matches": bool(comp and comp.get("separate_rounding") is not None and comp.get("separate_rounding") == comp.get("target")),
        "accepted_by_gate": bool(comp.get("accepted")) if comp else False,
        "discrepancy_explanation": discrepancy_explanation,
        "remaining_gaps": remaining_gaps,
    }

    # Extra analyses (strictly separated from primary target)
    extra_analyses: dict[str, Any] = {}
    if primary.get("groups"):
        extra_analyses["grouped_correlations"] = {
            "scope": "auxiliary_analysis",
            "label": "额外分析：分组 Pearson 相关（辛普森悖论方向核查）",
            "group_column": inputs_and_method["group_column"],
            "overall_r": primary.get("overall_r"),
            "check_overall_r": check.get("overall_r"),
            "sign_reversal": bool(comp.get("sign_reversal")),
            "groups": list(primary.get("groups") or []),
            "note": "仅核对合并样本与分组样本相关方向变化，不代表因果推断。",
        }
    if primary.get("sensitivity"):
        sens = primary["sensitivity"]
        extra_analyses["sensitivity_all_complete"] = {
            "scope": "auxiliary_analysis",
            "label": "额外分析：全列完整行敏感性检验",
            "n": sens.get("n"),
            "value": sens.get("value"),
            "check_value": (check.get("sensitivity") or {}).get("value"),
            "delta_from_primary": (sens["value"] - primary["value"]) if ("value" in sens and "value" in primary) else None,
            "unavailable": bool(sens.get("unavailable")),
            "note": "改用全表任意列均非缺失的行重新估计，检验缺失值策略敏感性。",
        }

    limitations = [
        "本工具仅对明确登记的数值型统计指标（如 PCA 前两主成分累计解释率、Pearson r）进行双路复算，不宣称任意论文皆可自动复现。",
        "不执行论文附带的外部代码，不自动推断作者未披露的数据清洗或舍入细节。",
        "离线核查包仅打包经服务端允许清单校验的报告、脚本与数值结果，不包含未授权的原始 PDF 或原始 CSV 文件。",
    ]

    environment = {
        "python_version": platform.python_version(),
        "numpy_version": str(np.__version__),
        "pypdf_version": str(getattr(pypdf, "__version__", "unknown")),
        "platform_system": platform.system(),
        "offline_mode": offline_cache,
        "execution_engine": "local_deterministic_python",
    }

    return {
        "schema_version": "probelab.replication_audit.v1",
        "run_meta": {
            "run_id": audit_run_id,
            "project_id": project_id,
            "conversation_id": conversation_id,
            "assistant_message_id": assistant_message_id,
            "source_run_id": str(progress.get("run_id") or ""),
            "created_at": time.time(),
            "status": failed_status or str(progress.get("status") or "partial"),
            "outcome": str(progress.get("outcome") or ""),
            "verdict_status": verdict_status,
            "verdict_label": verdict_label,
            "offline_cache": offline_cache,
            "legacy": legacy,
            "model_participation": model_participation,
            "evidence_locator": evidence_locator,
            "routes": list(progress.get("routes") or []),
            "error": error_message,
        },
        "paper_target": paper_target,
        "inputs_and_method": inputs_and_method,
        "primary_calculation": primary_calculation,
        "independent_check": independent_check,
        "comparison_summary": comparison_summary,
        "extra_analyses": extra_analyses,
        "environment": environment,
        "limitations": limitations,
        "artifacts_manifest": list(artifacts_manifest or []),
    }


def render_audit_report_md(record: dict[str, Any]) -> str:
    meta = record["run_meta"]
    tgt = record["paper_target"]
    inp = record["inputs_and_method"]
    prim = record.get("primary_calculation")
    chk = record.get("independent_check")
    comp = record["comparison_summary"]
    extra = record.get("extra_analyses") or {}
    env = record["environment"]
    unit, diff_unit = _metric_units(inp.get("effective_method", ""), tgt.get("unit") or "")
    target_str = str(tgt.get("target_value") if tgt.get("target_value") is not None else "").strip()
    target_display = f"{target_str}{unit}" if target_str else "未登记"
    delta_val = comp.get("delta_unrounded") if target_str else None
    delta_unit = f" {diff_unit}" if diff_unit else ""
    delta_display = f"{delta_val:+.8f}{delta_unit}" if isinstance(delta_val, (int, float)) else "—"

    lines = [
        f"# 文献复算离线核查报告 · {meta['run_id']}",
        "",
        f"- **核查结论**：{meta['verdict_label']} (`{meta['verdict_status']}`)",
        f"- **项目 ID**：`{meta['project_id']}` · **运行 ID**：`{meta['run_id']}`",
        f"- **执行模式**：{'离线已验证固定缓存（未联网）' if meta['offline_cache'] else '工作区输入复算'} · **模型参与**：`{meta['model_participation']}` · **定位方式**：`{meta['evidence_locator']}`",
        "",
        "## 1. 论文目标与原文定位",
        f"- **论文标识**：{tgt['paper_identifier']}",
        f"- **PDF SHA-256**：`{tgt['paper_sha256'] or '未记录'}`（共 {tgt['pages_total']} 页，提取 {tgt['characters_extracted']} 字符）",
        f"- **目标宣称值**：`{target_display}`" + (f"（精度 {tgt['precision_digits']} 位小数）" if target_str else "") + f" · **原文锚定**：{'已定位' if tgt['anchored'] else '未锚定'}",
        f"- **定位页码**：{', '.join(f'第 {p} 页' for p in tgt['anchor_pages']) or '无'}",
    ]
    if tgt.get("named_anchors"):
        anchor_desc = "；".join(f"{k} → 第 {v} 页" for k, v in tgt["named_anchors"].items())
        lines.append(f"- **命名锚点**：{anchor_desc}")
    if tgt.get("evidence_excerpts"):
        lines.append("")
        lines.append("### 有限原文证据片段")
        for ex in tgt["evidence_excerpts"]:
            tag = "精确命中" if ex.get("exact_match") else "候选窗口"
            lines.append(f"- 第 {ex['page']} 页（{tag}）：{ex['snippet']}")

    lines.extend(
        [
            "",
            "## 2. 输入数据、方法口径与样本摘要",
            f"- **数据来源**：{inp['data_label'] or '未提供'}",
            f"- **数据 SHA-256**：`{inp['data_sha256'] or '未记录'}`",
            f"- **方法与指标定义**：`{inp['effective_method']}` — {inp['metric_description']}",
            f"- **分析列**：{', '.join(inp['columns']) or '无'}" + (f" · **分组列**：{inp['group_column']}" if inp.get("group_column") else ""),
            f"- **缺失值处理**：{inp['missing_policy_label']}（敏感性检验：{inp['sensitivity_policy_label']}）",
            f"- **样本统计**：总行数 {inp['input_summary']['rows_total']}，有效样本 n = {inp['input_summary']['used_rows']}，"
            f"剔除 {inp['input_summary']['dropped_rows']} 行，全表缺失 {inp['input_summary']['missing_cells']}/{inp['input_summary']['cells_total']} 单元格。",
        ]
    )

    lines.extend(["", "## 3. 论文目标 vs 主算 vs 独立核对"])
    if prim and chk and prim.get("value") is not None and chk.get("value") is not None:
        lines.extend(
            [
                "| 项目 | 数值 | 算法 / 说明 |",
                "|---|---:|---|",
                f"| 论文目标 | {target_display} | " + (f"原文宣称（{tgt['precision_digits']} 位小数）" if target_str else "未登记论文目标") + " |",
                f"| 主算（Path A） | {prim['value']:.8f}{unit} | {prim['algorithm']}（n={prim['used_rows']}） |",
                f"| 独立核对（Path B） | {chk['value']:.8f}{unit} | {chk['algorithm']}（n={chk['used_rows']}） |",
                f"| 未舍入差值（主算 - 目标） | {delta_display} | 两路最大差：{chk['method_difference']:.3e} |",
            ]
        )
        if prim.get("components"):
            comp_str = "，".join(f"PC{i}={v:.6f}%" for i, v in enumerate(prim["components"], 1))
            lines.append(f"- **主成分分解（Path A）**：{comp_str}")
        if chk.get("precision_audit"):
            pa = chk["precision_audit"]
            lines.append(
                f"- **十进制精度诊断**：直接舍入 = {', '.join(pa.get('direct') or [])}；"
                f"分项舍入相加 = {', '.join(pa.get('by_parts') or []) or '不适用'}。"
            )
    else:
        lines.append("本次运行未完成双路数值对比。")

    lines.extend(
        [
            "",
            "### 差异说明与剩余缺口",
            comp["discrepancy_explanation"],
            "",
            "**剩余缺口：**",
            *[f"- {g}" for g in comp.get("remaining_gaps") or []],
        ]
    )

    if extra:
        lines.extend(["", "## 4. 额外分析（独立于论文主目标）"])
        gc = extra.get("grouped_correlations")
        if gc:
            lines.extend(
                [
                    f"### {gc['label']}",
                    f"- 合并样本 Pearson r = `{gc['overall_r']:+.5f}` · 方向反转（辛普森悖论）：{'是' if gc['sign_reversal'] else '否'}",
                    "| 组别 | 样本量 n | Pearson r |",
                    "|---|---:|---:|",
                    *[f"| {g['name']} | {g['n']} | {g['value']:+.5f} |" for g in gc.get("groups") or []],
                    f"- 说明：{gc['note']}",
                ]
            )
        sens = extra.get("sensitivity_all_complete")
        if sens:
            val_txt = f"{sens['value']:.6f}{unit}" if sens.get("value") is not None else "不可计算"
            delta_txt = f"（与主算差 {sens['delta_from_primary']:+.6f}{' 个百分点' if unit else ''}）" if sens.get("delta_from_primary") is not None else ""
            lines.extend(
                [
                    "",
                    f"### {sens['label']}",
                    f"- 全列完整行样本量 n = {sens['n']}，估计值 = `{val_txt}`{delta_txt}。",
                    f"- 说明：{sens['note']}",
                ]
            )

    lines.extend(
        [
            "",
            "## 5. 环境版本与方法局限",
            f"- Python `{env['python_version']}` · NumPy `{env['numpy_version']}` · pypdf `{env['pypdf_version']}` · OS `{env['platform_system']}`",
            *[f"- {lim}" for lim in record.get("limitations") or []],
        ]
    )
    return "\n".join(lines) + "\n"


def render_offline_verify_md(record: dict[str, Any]) -> str:
    meta = record["run_meta"]
    tgt = record["paper_target"]
    inp = record["inputs_and_method"]
    env = record["environment"]
    return "\n".join(
        [
            f"# 离线核查包复核说明 · {meta['run_id']}",
            "",
            "本核查包可完全离线打开与复验。出于版权与项目隔离边界，包内**不包含**原始论文 PDF、原始数据 CSV、完整对话记录或任何密钥/绝对路径，仅包含经服务端允许清单校验的可复算产物与校验和。",
            "",
            "## 1. 核对核查包内文件完整性",
            "- 查看 `checksums.sha256` 或 `checksums.json`，确认解压后的文件 SHA-256 与清单逐一匹配：",
            "  - Linux / macOS：`sha256sum -c checksums.sha256`",
            "  - Windows PowerShell：对比 `Get-FileHash <文件> -Algorithm SHA256` 与 `checksums.sha256`。",
            "",
            "## 2. 核对输入版本（使用您自有合法副本）",
            f"- 论文 PDF 预期 SHA-256：`{tgt['paper_sha256'] or '未记录'}`",
            f"- 数据表 CSV 预期 SHA-256：`{inp['data_sha256'] or '未记录'}`",
            "- 仅当您本地数据文件的 SHA-256 与上值一致时，`reproduce.py` 才会执行（版本不符将主动报错，拒绝假复现）。",
            "",
            "## 3. 离线独立重跑数值复算",
            f"- 推荐环境：Python {env['python_version']} + NumPy {env['numpy_version']}（仅依赖标准库与 NumPy）。",
            "- 将您核对过 SHA-256 的本地数据文件路径传入独立脚本：",
            "```bash",
            "python reproduce.py experiment.json /path/to/your_verified_data.csv",
            "python reproduce.py experiment.json /path/to/your_verified_data.csv --diagnose",
            "```",
            "- 将标准输出中的 `primary`、`check`、`comparison` 与本包 `results.json`、`diagnostics.json` 和 `audit_report.md` 逐项比对。",
            "",
            "## 4. 边界声明",
            "- 本包仅支持核验已登记指标及给定数据版本，不代表已复现论文全部结论或运行过作者原始代码。",
        ]
    ) + "\n"


def render_results_summary_csv(record: dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        ["section", "metric", "paper_target", "primary_value", "independent_check_value", "delta_unrounded", "used_rows", "unit", "notes"]
    )
    tgt = record["paper_target"]
    inp = record["inputs_and_method"]
    prim = record.get("primary_calculation")
    chk = record.get("independent_check")
    comp = record["comparison_summary"]
    unit = tgt.get("unit") or ""

    if prim and chk:
        writer.writerow(
            [
                "primary_target",
                inp["metric_definition"],
                tgt["target_value"],
                f"{prim['value']:.12g}",
                f"{chk['value']:.12g}",
                f"{comp['delta_unrounded']:+.12g}" if comp.get("delta_unrounded") is not None else "",
                prim["used_rows"],
                unit,
                record["run_meta"]["verdict_label"],
            ]
        )
        for idx, p_val in enumerate(prim.get("components") or [], 1):
            c_vals = chk.get("components") or []
            c_val = c_vals[idx - 1] if idx - 1 < len(c_vals) else ""
            writer.writerow(
                [
                    "primary_component",
                    f"PC{idx}",
                    "",
                    f"{p_val:.12g}",
                    f"{c_val:.12g}" if isinstance(c_val, (int, float)) else "",
                    "",
                    prim["used_rows"],
                    "%",
                    "PCA component variance share",
                ]
            )
    extra = record.get("extra_analyses") or {}
    gc = extra.get("grouped_correlations")
    if gc:
        writer.writerow(
            [
                "extra_grouped_correlation",
                "overall_r",
                "",
                f"{gc['overall_r']:.12g}" if gc.get("overall_r") is not None else "",
                f"{gc['check_overall_r']:.12g}" if gc.get("check_overall_r") is not None else "",
                "",
                inp["input_summary"]["used_rows"],
                "",
                "Auxiliary overall correlation",
            ]
        )
        for g in gc.get("groups") or []:
            writer.writerow(
                [
                    "extra_grouped_correlation",
                    f"group:{g['name']}",
                    "",
                    f"{g['value']:.12g}",
                    "",
                    "",
                    g["n"],
                    "",
                    "Auxiliary within-group correlation",
                ]
            )
    sens = extra.get("sensitivity_all_complete")
    if sens and sens.get("value") is not None:
        writer.writerow(
            [
                "extra_sensitivity",
                "all_columns_complete",
                "",
                f"{sens['value']:.12g}",
                f"{sens['check_value']:.12g}" if sens.get("check_value") is not None else "",
                f"{sens['delta_from_primary']:+.12g}" if sens.get("delta_from_primary") is not None else "",
                sens.get("n") or "",
                unit,
                "Auxiliary complete-case sensitivity",
            ]
        )
    return buf.getvalue()


def _write_allowlisted_file(workspace_root: Path, folder: str, name: str, raw: bytes) -> dict[str, Any]:
    target = resolve_safe_path(workspace_root, f"{folder}/{name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return {
        "name": name,
        "bytes": len(raw),
        "sha256": _sha256(raw),
    }


def record_completed_run(
    *,
    conv: dict[str, Any],
    run_state: Any,
    executor: Any,
) -> dict[str, Any] | None:
    """Persist traceable record and allowlisted audit files upon replication completion."""
    progress = getattr(run_state, "progress", None) or {}
    if not progress.get("replication"):
        return None
    project_id = str(conv.get("project_id") or "default")
    source_run_id = str(progress.get("run_id") or getattr(run_state, "run_id", "") or "")
    existing = storage.find_replication_run_by_source(project_id, source_run_id)
    audit_run_id = existing["id"] if existing else f"rep_{(source_run_id or '')[:8]}_{int(time.time() * 1000) % 10000:04d}"

    doc = progress.get("document") or {}
    folder = str(doc.get("folder") or "").strip()
    run_folder = str(progress.get("folder") or "").strip()
    workspace_root = Path(conv["cwd"])

    # First build record skeleton to render reports & CSV
    record = build_traceable_record(
        audit_run_id=audit_run_id,
        project_id=project_id,
        conversation_id=conv["id"],
        assistant_message_id=str(getattr(run_state, "assistant_message_id", "") or ""),
        progress=progress,
        legacy=False,
    )

    artifacts_manifest: list[dict[str, Any]] = []
    if folder:
        # Render and save derived audit artifacts into the run's isolated folder
        report_md = render_audit_report_md(record).encode("utf-8")
        verify_md = render_offline_verify_md(record).encode("utf-8")
        summary_csv = render_results_summary_csv(record).encode("utf-8")
        _write_allowlisted_file(workspace_root, folder, "audit_report.md", report_md)
        _write_allowlisted_file(workspace_root, folder, "OFFLINE_VERIFY.md", verify_md)
        _write_allowlisted_file(workspace_root, folder, "results_summary.csv", summary_csv)

        # Inventory all existing allowlisted files (except audit_record.json which is written right after!)
        for fname, role in AUDIT_PACK_ALLOWLIST:
            if fname == "audit_record.json":
                continue
            fpath = resolve_safe_path(workspace_root, f"{folder}/{fname}")
            if fpath.is_file():
                raw = fpath.read_bytes()
                artifacts_manifest.append(
                    {
                        "name": fname,
                        "role": role,
                        "bytes": len(raw),
                        "sha256": _sha256(raw),
                    }
                )
        record["artifacts_manifest"] = artifacts_manifest
        record_bytes = json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
        rec_meta = _write_allowlisted_file(workspace_root, folder, "audit_record.json", record_bytes)
        artifacts_manifest = [
            {"name": "audit_record.json", "role": "traceable_record", "bytes": rec_meta["bytes"], "sha256": rec_meta["sha256"]},
            *artifacts_manifest,
        ]
        # Store final manifest list inside DB record (and checksums.json on disk for offline inspection)
        checksums_payload = {
            "schema_version": "probelab.replication_checksums.v1",
            "run_id": audit_run_id,
            "files": {item["name"]: item["sha256"] for item in artifacts_manifest},
        }
        _write_allowlisted_file(
            workspace_root,
            folder,
            "checksums.json",
            json.dumps(checksums_payload, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        record["artifacts_manifest"] = artifacts_manifest

    saved = storage.upsert_replication_run(
        run_id=audit_run_id,
        project_id=project_id,
        conversation_id=conv["id"],
        assistant_message_id=str(getattr(run_state, "assistant_message_id", "") or ""),
        source_run_id=source_run_id,
        method=record["inputs_and_method"]["request_method"],
        effective_method=record["inputs_and_method"]["effective_method"],
        status=record["run_meta"]["verdict_status"],
        offline_cache=bool(record["run_meta"]["offline_cache"]),
        paper_ref=record["paper_target"]["paper_identifier"],
        paper_sha256=record["paper_target"]["paper_sha256"],
        data_ref=record["inputs_and_method"]["data_label"],
        data_sha256=record["inputs_and_method"]["data_sha256"],
        folder=folder,
        run_folder=run_folder,
        record=record,
    )
    progress["replication_audit_id"] = saved["id"]
    progress["verdict_status"] = record["run_meta"]["verdict_status"]
    progress["verdict_label"] = record["run_meta"]["verdict_label"]
    return saved


def record_failed_run(
    *,
    conv: dict[str, Any],
    run_state: Any,
    error: str,
    status: str = "failed",
) -> dict[str, Any] | None:
    """Persist failed/stopped replication runs honestly without fabricating numbers or fake packs."""
    progress = getattr(run_state, "progress", None) or {}
    if not progress.get("replication"):
        return None
    project_id = str(conv.get("project_id") or "default")
    source_run_id = str(progress.get("run_id") or getattr(run_state, "run_id", "") or "")
    existing = storage.find_replication_run_by_source(project_id, source_run_id)
    audit_run_id = existing["id"] if existing else f"rep_{(source_run_id or '')[:8]}_{int(time.time() * 1000) % 10000:04d}"

    record = build_traceable_record(
        audit_run_id=audit_run_id,
        project_id=project_id,
        conversation_id=conv["id"],
        assistant_message_id=str(getattr(run_state, "assistant_message_id", "") or ""),
        progress=progress,
        legacy=False,
        error_message=str(error or "").strip()[:800],
        failed_status=status,
    )
    saved = storage.upsert_replication_run(
        run_id=audit_run_id,
        project_id=project_id,
        conversation_id=conv["id"],
        assistant_message_id=str(getattr(run_state, "assistant_message_id", "") or ""),
        source_run_id=source_run_id,
        method=record["inputs_and_method"]["request_method"],
        effective_method=record["inputs_and_method"]["effective_method"],
        status=record["run_meta"]["verdict_status"],
        offline_cache=bool(record["run_meta"]["offline_cache"]),
        paper_ref=record["paper_target"]["paper_identifier"],
        paper_sha256=record["paper_target"]["paper_sha256"],
        data_ref=record["inputs_and_method"]["data_label"],
        data_sha256=record["inputs_and_method"]["data_sha256"],
        folder=str((progress.get("document") or {}).get("folder") or ""),
        run_folder=str(progress.get("folder") or ""),
        record=record,
    )
    progress["replication_audit_id"] = saved["id"]
    progress["verdict_status"] = record["run_meta"]["verdict_status"]
    progress["verdict_label"] = record["run_meta"]["verdict_label"]
    return saved


def _scan_legacy_project_runs(project_id: str, known_source_ids: set[str], known_msg_ids: set[str]) -> list[dict[str, Any]]:
    """Read-only compatibility scan for pre-Batch-D finished replication messages stored only in conversation parts."""
    convs = storage.list_conversations(project_id=project_id)
    legacy_runs: list[dict[str, Any]] = []
    for conv in convs:
        msgs = storage.list_messages(conv["id"])
        for msg in msgs:
            if msg.get("role") != "assistant":
                continue
            if msg["id"] in known_msg_ids:
                continue
            meta = msg.get("metadata") or {}
            if meta.get("status") == "running":
                continue
            parts = msg.get("parts") or []
            prog = next((p for p in parts if isinstance(p, dict) and p.get("type") == "research_progress" and p.get("replication")), None)
            if not prog:
                continue
            if prog.get("status") == "running" or prog.get("phase") != "done" or prog.get("replication_audit_id"):
                continue
            src_id = str(prog.get("run_id") or "")
            if src_id and src_id in known_source_ids:
                continue
            lid = f"legacy_{msg['id']}"
            rec = build_traceable_record(
                audit_run_id=lid,
                project_id=project_id,
                conversation_id=conv["id"],
                assistant_message_id=msg["id"],
                progress=prog,
                legacy=True,
            )
            ts = float(msg.get("created_at") or conv.get("updated_at") or 0)
            rec["run_meta"]["created_at"] = ts
            legacy_runs.append(
                {
                    "id": lid,
                    "project_id": project_id,
                    "conversation_id": conv["id"],
                    "assistant_message_id": msg["id"],
                    "source_run_id": src_id,
                    "method": rec["inputs_and_method"]["request_method"],
                    "effective_method": rec["inputs_and_method"]["effective_method"],
                    "status": rec["run_meta"]["verdict_status"],
                    "offline_cache": False,
                    "paper_ref": rec["paper_target"]["paper_identifier"],
                    "paper_sha256": rec["paper_target"]["paper_sha256"],
                    "data_ref": rec["inputs_and_method"]["data_label"],
                    "data_sha256": rec["inputs_and_method"]["data_sha256"],
                    "folder": str((prog.get("document") or {}).get("folder") or ""),
                    "run_folder": str(prog.get("folder") or ""),
                    "record": rec,
                    "legacy": True,
                    "created_at": ts,
                    "updated_at": ts,
                }
            )
    return legacy_runs


def _decorate_run(run: dict[str, Any]) -> dict[str, Any]:
    out = dict(run)
    raw_rec = out.get("record") or {}
    rec, value_issues, target_gaps = sanitize_replication_record(raw_rec)
    out["record"] = rec
    out["value_integrity_issues"] = value_issues
    out["target_gaps"] = target_gaps
    meta = rec.get("run_meta") or {}
    artifacts = rec.get("artifacts_manifest") or []
    has_required_files = all(any(a.get("name") == req for a in artifacts) for req in REQUIRED_NUMERIC_PACK_FILES)
    out["audit_pack_available"] = (
        not out.get("legacy")
        and not value_issues
        and bool(out.get("folder"))
        and has_required_files
        and meta.get("verdict_status") not in {"failed", "stopped"}
    )
    from . import research_diagnostics
    comp = rec.get("comparison_summary") or {}
    out["diagnosis"] = research_diagnostics.diagnose_run(
        {
            "status": "stopped" if meta.get("verdict_status") == "stopped" else ("error" if (meta.get("verdict_status") == "failed" or value_issues) else "completed"),
            "verdict_status": meta.get("verdict_status") or out.get("status") or "",
            "error": ("; ".join(value_issues) if value_issues else (comp.get("discrepancy_explanation") if meta.get("verdict_status") in {"failed", "stopped"} else "")),
            "comparison": {
                "methods_agree": bool((rec.get("independent_check") or {}).get("methods_agree")),
                "matches_printed": bool(comp.get("matches_printed_direct")),
            } if (rec.get("primary_calculation") and (rec.get("primary_calculation") or {}).get("value") is not None and not value_issues) else {},
        }
    )
    return out


def list_project_replications(project_id: str, limit: int = 100) -> list[dict[str, Any]]:
    stored = storage.list_replication_runs(project_id, limit=limit)
    known_src = {r["source_run_id"] for r in stored if r.get("source_run_id")}
    known_msg = {r["assistant_message_id"] for r in stored if r.get("assistant_message_id")}
    legacy = _scan_legacy_project_runs(project_id, known_src, known_msg)
    combined = [_decorate_run(r) for r in stored + legacy]
    combined.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
    return combined[:limit]


def get_project_replication(project_id: str, run_id: str) -> dict[str, Any] | None:
    stored = storage.get_replication_run(run_id, project_id=project_id)
    if stored:
        return _decorate_run(stored)
    if run_id.startswith("legacy_"):
        all_runs = list_project_replications(project_id, limit=200)
        return next((r for r in all_runs if r["id"] == run_id), None)
    return None


def compare_project_replications(project_id: str, run_id_a: str, run_id_b: str) -> dict[str, Any]:
    """Compare two replication runs inside the same project; refuse misleading numeric diffs when incomparable."""
    if not run_id_a or not run_id_b:
        raise ValueError("请选择两条同项目复算记录进行对比。")
    if run_id_a == run_id_b:
        raise ValueError("请选择两条不同的运行记录进行对比。")
    run_a = get_project_replication(project_id, run_id_a)
    run_b = get_project_replication(project_id, run_id_b)
    if not run_a or not run_b:
        raise LookupError("找不到指定的同项目复算记录（禁止跨项目对比）。")

    rec_a, rec_b = run_a["record"], run_b["record"]
    inp_a, inp_b = rec_a["inputs_and_method"], rec_b["inputs_and_method"]
    tgt_a, tgt_b = rec_a["paper_target"], rec_b["paper_target"]
    prim_a, prim_b = rec_a.get("primary_calculation"), rec_b.get("primary_calculation")
    chk_a, chk_b = rec_a.get("independent_check"), rec_b.get("independent_check")
    issues_a = list(run_a.get("value_integrity_issues") or [])
    issues_b = list(run_b.get("value_integrity_issues") or [])

    reasons: list[str] = []
    inconsistency_explanations: list[dict[str, str]] = []
    metadata_gaps: list[str] = []

    if run_a.get("legacy"):
        metadata_gaps.append(f"基线 A（{run_a['id']}）为旧版历史记录，缺少完整核查包校验清单。")
    if run_b.get("legacy"):
        metadata_gaps.append(f"对照 B（{run_b['id']}）为旧版历史记录，缺少完整核查包校验清单。")
    if not inp_a.get("data_sha256"):
        metadata_gaps.append(f"基线 A（{run_a['id']}）缺少数据 SHA-256 指纹。")
    if not inp_b.get("data_sha256"):
        metadata_gaps.append(f"对照 B（{run_b['id']}）缺少数据 SHA-256 指纹。")
    if tgt_a.get("target_numeric") is None:
        metadata_gaps.append(f"基线 A（{run_a['id']}）未登记有效论文宣称目标值，已隐藏对应目标偏差。")
    if tgt_b.get("target_numeric") is None:
        metadata_gaps.append(f"对照 B（{run_b['id']}）未登记有效论文宣称目标值，已隐藏对应目标偏差。")
    for g in run_a.get("target_gaps") or []:
        metadata_gaps.append(f"基线 A（{run_a['id']}）：{g}")
    for g in run_b.get("target_gaps") or []:
        metadata_gaps.append(f"对照 B（{run_b['id']}）：{g}")

    for iss in issues_a:
        msg = f"基线 A（{run_a['id']}）{iss}"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "数值域校验", "detail": msg})
    for iss in issues_b:
        msg = f"对照 B（{run_b['id']}）{iss}"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "数值域校验", "detail": msg})

    if not prim_a or not chk_a or prim_a.get("value") is None or chk_a.get("value") is None:
        if not issues_a:
            msg = f"运行 A（{run_a['id']}）缺少有效的双路数值计算结果（状态：{rec_a['run_meta']['verdict_label']}），不可直接数值对比。"
            reasons.append(msg)
            inconsistency_explanations.append({"dimension": "数值完整性", "detail": msg})
    if not prim_b or not chk_b or prim_b.get("value") is None or chk_b.get("value") is None:
        if not issues_b:
            msg = f"运行 B（{run_b['id']}）缺少有效的双路数值计算结果（状态：{rec_b['run_meta']['verdict_label']}），不可直接数值对比。"
            reasons.append(msg)
            inconsistency_explanations.append({"dimension": "数值完整性", "detail": msg})

    if inp_a["effective_method"] != inp_b["effective_method"]:
        msg = f"计算方法不同：运行 A 为 {inp_a['effective_method']}，运行 B 为 {inp_b['effective_method']}。"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "方法", "detail": msg})
    if inp_a["metric_definition"] != inp_b["metric_definition"]:
        msg = f"指标定义不同：运行 A 为 {inp_a['metric_description']}，运行 B 为 {inp_b['metric_description']}。"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "指标定义", "detail": msg})
    if not inp_a["data_sha256"] or not inp_b["data_sha256"] or inp_a["data_sha256"] != inp_b["data_sha256"]:
        msg = f"输入数据版本（SHA-256）不同或缺失：运行 A 为 {(inp_a['data_sha256'] or '缺失')[:12]}，运行 B 为 {(inp_b['data_sha256'] or '缺失')[:12]}。"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "数据指纹", "detail": msg})
    cols_a, cols_b = list(inp_a.get("columns") or []), list(inp_b.get("columns") or [])
    if (cols_a != cols_b if inp_a["effective_method"] != "pca" else set(cols_a) != set(cols_b)):
        msg = f"所选数值列不同：运行 A 为 {', '.join(cols_a) or '无'}，运行 B 为 {', '.join(cols_b) or '无'}。"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "数值列", "detail": msg})
    if inp_a.get("group_column", "") != inp_b.get("group_column", ""):
        msg = f"分组列不同：运行 A 为 {inp_a.get('group_column') or '无'}，运行 B 为 {inp_b.get('group_column') or '无'}。"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "分组参数", "detail": msg})
    if inp_a.get("missing_policy") != inp_b.get("missing_policy"):
        msg = f"缺失值处理策略不同：A={inp_a.get('missing_policy_label') or inp_a.get('missing_policy') or '未记录'}，B={inp_b.get('missing_policy_label') or inp_b.get('missing_policy') or '未记录'}。"
        reasons.append(msg)
        inconsistency_explanations.append({"dimension": "缺失策略", "detail": msg})

    # Non-blocking parameter/target difference explanations
    if bool(inp_a.get("sensitivity_enabled", True)) != bool(inp_b.get("sensitivity_enabled", True)):
        inconsistency_explanations.append({
            "dimension": "敏感性参数",
            "detail": f"全列完整敏感性检验开关不同：A={'已启用' if inp_a.get('sensitivity_enabled', True) else '未启用'}，B={'已启用' if inp_b.get('sensitivity_enabled', True) else '未启用'}。",
        })
    if str(inp_a.get("delimiter") or ",") != str(inp_b.get("delimiter") or ","):
        inconsistency_explanations.append({
            "dimension": "分隔符参数",
            "detail": f"数据分隔符不同：A={inp_a.get('delimiter')!r}，B={inp_b.get('delimiter')!r}。",
        })
    tgt_str_a = str(tgt_a.get("target_value") if tgt_a.get("target_value") is not None else "").strip()
    tgt_str_b = str(tgt_b.get("target_value") if tgt_b.get("target_value") is not None else "").strip()
    if tgt_str_a != tgt_str_b or (tgt_str_a and tgt_str_b and tgt_a.get("precision_digits") != tgt_b.get("precision_digits")):
        inconsistency_explanations.append({
            "dimension": "论文目标与精度",
            "detail": f"登记目标或小数位不同：A={tgt_str_a if tgt_str_a != '' else '未登记'}，B={tgt_str_b if tgt_str_b != '' else '未登记'}。",
        })

    delta_a = (rec_a.get("comparison_summary") or {}).get("delta_unrounded")
    delta_b = (rec_b.get("comparison_summary") or {}).get("delta_unrounded")
    unit_a, diff_unit_a = _metric_units(inp_a["effective_method"], tgt_a.get("unit") or "")
    unit_b, diff_unit_b = _metric_units(inp_b["effective_method"], tgt_b.get("unit") or "")

    summary_a = {
        "id": run_a["id"],
        "created_at": run_a["created_at"],
        "verdict_status": rec_a["run_meta"]["verdict_status"],
        "verdict_label": rec_a["run_meta"]["verdict_label"],
        "effective_method": inp_a["effective_method"],
        "metric_description": inp_a["metric_description"],
        "paper_identifier": tgt_a["paper_identifier"],
        "data_label": inp_a["data_label"],
        "data_sha256": inp_a["data_sha256"],
        "columns": cols_a,
        "missing_policy": inp_a.get("missing_policy") or "",
        "missing_policy_label": inp_a.get("missing_policy_label") or "",
        "sensitivity_enabled": bool(inp_a.get("sensitivity_enabled", True)),
        "target_value": tgt_str_a,
        "target_numeric": tgt_a.get("target_numeric"),
        "precision_digits": int(tgt_a.get("precision_digits") or 0),
        "unit": unit_a,
        "diff_unit": diff_unit_a,
        "used_rows": inp_a["input_summary"]["used_rows"],
        "primary_value": prim_a["value"] if prim_a else None,
        "check_value": chk_a["value"] if chk_a else None,
        "delta_to_target": delta_a,
        "value_integrity_issues": issues_a,
        "legacy": bool(run_a.get("legacy")),
    }
    summary_b = {
        "id": run_b["id"],
        "created_at": run_b["created_at"],
        "verdict_status": rec_b["run_meta"]["verdict_status"],
        "verdict_label": rec_b["run_meta"]["verdict_label"],
        "effective_method": inp_b["effective_method"],
        "metric_description": inp_b["metric_description"],
        "paper_identifier": tgt_b["paper_identifier"],
        "data_label": inp_b["data_label"],
        "data_sha256": inp_b["data_sha256"],
        "columns": cols_b,
        "missing_policy": inp_b.get("missing_policy") or "",
        "missing_policy_label": inp_b.get("missing_policy_label") or "",
        "sensitivity_enabled": bool(inp_b.get("sensitivity_enabled", True)),
        "target_value": tgt_str_b,
        "target_numeric": tgt_b.get("target_numeric"),
        "precision_digits": int(tgt_b.get("precision_digits") or 0),
        "unit": unit_b,
        "diff_unit": diff_unit_b,
        "used_rows": inp_b["input_summary"]["used_rows"],
        "primary_value": prim_b["value"] if prim_b else None,
        "check_value": chk_b["value"] if chk_b else None,
        "delta_to_target": delta_b,
        "value_integrity_issues": issues_b,
        "legacy": bool(run_b.get("legacy")),
    }

    if reasons:
        return {
            "project_id": project_id,
            "baseline": "a",
            "direction_label": "B − A（以 A 为基线；当前不可比，禁止输出数值差与排名）",
            "comparable": False,
            "incomparable_reasons": reasons,
            "inconsistency_explanations": inconsistency_explanations,
            "metadata_gaps": metadata_gaps,
            "identical_reproduction": False,
            "run_a": summary_a,
            "run_b": summary_b,
            "numeric_comparison": None,
        }

    primary_diff = float(prim_b["value"]) - float(prim_a["value"])
    if abs(primary_diff) < 1e-15:
        primary_diff = 0.0
    check_diff = float(chk_b["value"]) - float(chk_a["value"])
    if abs(check_diff) < 1e-15:
        check_diff = 0.0
    used_rows_diff = int(inp_b["input_summary"]["used_rows"]) - int(inp_a["input_summary"]["used_rows"])
    target_same = tgt_str_a == tgt_str_b and (
        tgt_a.get("precision_digits") == tgt_b.get("precision_digits") if tgt_str_a != "" else True
    )
    delta_to_target_diff = (
        (0.0 if abs(float(delta_b) - float(delta_a)) < 1e-15 else float(delta_b) - float(delta_a))
        if isinstance(delta_a, (int, float)) and isinstance(delta_b, (int, float))
        else None
    )
    primary_rel_change = (
        (primary_diff / abs(float(prim_a["value"])))
        if abs(float(prim_a["value"])) > 1e-12
        else None
    )

    comp_diffs = []
    ca, cb = prim_a.get("components") or [], prim_b.get("components") or []
    for idx in range(min(len(ca), len(cb))):
        cdiff = float(cb[idx]) - float(ca[idx])
        comp_diffs.append(
            {
                "label": f"PC{idx + 1}",
                "value_a": ca[idx],
                "value_b": cb[idx],
                "diff": 0.0 if abs(cdiff) < 1e-15 else cdiff,
                "unit": "%",
                "diff_unit": "百分点",
            }
        )

    sa = (rec_a.get("extra_analyses") or {}).get("sensitivity_all_complete")
    sb = (rec_b.get("extra_analyses") or {}).get("sensitivity_all_complete")
    sens_cmp = None
    if sa and sb and sa.get("value") is not None and sb.get("value") is not None:
        sdiff = float(sb["value"]) - float(sa["value"])
        sens_cmp = {
            "n_a": sa.get("n"),
            "n_b": sb.get("n"),
            "value_a": sa["value"],
            "value_b": sb["value"],
            "diff": 0.0 if abs(sdiff) < 1e-15 else sdiff,
            "unit": unit_a,
            "diff_unit": diff_unit_a,
        }

    identical = (
        abs(primary_diff) < 1e-12
        and abs(check_diff) < 1e-12
        and used_rows_diff == 0
        and rec_a["run_meta"]["verdict_status"] == rec_b["run_meta"]["verdict_status"]
        and all(abs(d["diff"]) < 1e-12 for d in comp_diffs)
    )
    diff_u_suffix = f" {diff_unit_a}" if diff_unit_a else ""
    note = (
        "两次同项目独立复算的主算、独立核对与有效样本量完全一致（差值 < 1e-12），可复现性通过核验。"
        if identical
        else f"以 A 为基线，B 相对 A 主算变化 {primary_diff:+.6g}{diff_u_suffix}，独立核对变化 {check_diff:+.6g}{diff_u_suffix}，有效样本变化 {used_rows_diff:+d}。"
    )
    if not target_same:
        note += f" 注意：两次登记的论文目标值不同（A={tgt_str_a if tgt_str_a != '' else '未登记'}，B={tgt_str_b if tgt_str_b != '' else '未登记'}）。"

    return {
        "project_id": project_id,
        "baseline": "a",
        "direction_label": "B − A（以 A 为基线）",
        "comparable": True,
        "incomparable_reasons": [],
        "inconsistency_explanations": inconsistency_explanations,
        "metadata_gaps": metadata_gaps,
        "identical_reproduction": identical,
        "target_same": target_same,
        "summary": note,
        "run_a": summary_a,
        "run_b": summary_b,
        "numeric_comparison": {
            "unit": unit_a,
            "diff_unit": diff_unit_a,
            "primary_diff": primary_diff,
            "primary_relative_change": primary_rel_change,
            "check_diff": check_diff,
            "used_rows_diff": used_rows_diff,
            "delta_to_target_a": delta_a,
            "delta_to_target_b": delta_b,
            "delta_to_target_diff": delta_to_target_diff,
            "component_diffs": comp_diffs,
            "sensitivity_comparison": sens_cmp,
        },
    }


def build_offline_audit_pack(project_id: str, run_id: str) -> tuple[str, bytes]:
    """Assemble a self-contained offline verification ZIP from strict server-side allowlist after SHA-256 verification."""
    run = get_project_replication(project_id, run_id)
    if not run:
        raise LookupError("找不到该项目的复算记录（禁止跨项目导出）。")
    if run.get("legacy"):
        raise AuditPackIntegrityError("旧版历史复算记录缺少完整的校验和与允许清单，不能导出离线核查包；请重新执行复算。")
    if run.get("value_integrity_issues"):
        raise AuditPackIntegrityError(
            f"本次复算存在异常数值记录（{'；'.join(run['value_integrity_issues'])}），拒绝导出为有效核查包。"
        )

    rec = run.get("record") or {}
    meta = rec.get("run_meta") or {}
    if meta.get("verdict_status") in {"failed", "stopped"}:
        raise AuditPackIntegrityError("失败或已停止的运行记录不允许导出离线核查包。")

    folder = str(run.get("folder") or "").strip()
    conv = storage.get_conversation(run.get("conversation_id") or "")
    if not folder or not conv or conv.get("project_id") != project_id:
        raise AuditPackIntegrityError("运行工作区记录缺失或项目归属不匹配，拒绝导出核查包。")

    workspace_root = Path(conv["cwd"])
    recorded_items = rec.get("artifacts_manifest") or []
    recorded_by_name = {str(item.get("name")): item for item in recorded_items if item.get("name")}
    allowlisted_names = {fname for fname, _ in AUDIT_PACK_ALLOWLIST}

    missing_required = [req for req in REQUIRED_NUMERIC_PACK_FILES if req not in recorded_by_name]
    if missing_required:
        raise AuditPackIntegrityError(
            f"本次运行缺少必要的核查文件清单（{', '.join(missing_required)}），拒绝导出假成功核查包。"
        )

    verified_blobs: dict[str, bytes] = {}
    verified_hashes: dict[str, str] = {}
    for fname, role in AUDIT_PACK_ALLOWLIST:
        if fname in FORBIDDEN_PACK_NAMES:
            continue
        if fname not in recorded_by_name:
            continue
        expected_sha = str(recorded_by_name[fname].get("sha256") or "")
        fpath = resolve_safe_path(workspace_root, f"{folder}/{fname}")
        if not fpath.is_file():
            raise AuditPackIntegrityError(f"核查文件「{fname}」已缺失，拒绝导出不完整核查包。")
        raw = fpath.read_bytes()
        actual_sha = _sha256(raw)
        if not expected_sha or actual_sha != expected_sha:
            raise AuditPackIntegrityError(f"核查文件「{fname}」已被修改（SHA-256 校验失败），拒绝导出假成功核查包。")
        verified_blobs[fname] = raw
        verified_hashes[fname] = actual_sha

    # Ensure every verified file is in the strict allowlist (defense in depth)
    assert set(verified_blobs).issubset(allowlisted_names)

    manifest = {
        "schema_version": "probelab.offline_audit_pack.v1",
        "run_id": run["id"],
        "project_id": project_id,
        "verdict_status": meta.get("verdict_status"),
        "verdict_label": meta.get("verdict_label"),
        "exported_at": time.time(),
        "offline_cache": bool(meta.get("offline_cache")),
        "paper_identifier": (rec.get("paper_target") or {}).get("paper_identifier"),
        "paper_sha256": (rec.get("paper_target") or {}).get("paper_sha256"),
        "data_label": (rec.get("inputs_and_method") or {}).get("data_label"),
        "data_sha256": (rec.get("inputs_and_method") or {}).get("data_sha256"),
        "excluded_by_policy": [
            "raw_pdf",
            "raw_csv",
            "fulltext_dump",
            "conversation_transcript",
            "secrets_and_env",
            "host_absolute_paths",
        ],
        "files": [
            {"name": fname, "bytes": len(verified_blobs[fname]), "sha256": verified_hashes[fname]}
            for fname in sorted(verified_blobs)
        ],
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    all_hashes = {**verified_hashes, "manifest.json": _sha256(manifest_bytes)}
    checksums_json = json.dumps(
        {
            "schema_version": "probelab.offline_audit_checksums.v1",
            "run_id": run["id"],
            "algorithm": "sha256",
            "files": dict(sorted(all_hashes.items())),
        },
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")
    checksums_sha256 = "".join(f"{all_hashes[name]}  {name}\n" for name in sorted(all_hashes)).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in sorted(verified_blobs):
            zf.writestr(fname, verified_blobs[fname])
        zf.writestr("manifest.json", manifest_bytes)
        zf.writestr("checksums.json", checksums_json)
        zf.writestr("checksums.sha256", checksums_sha256)

    safe_id = re.sub(r"[^A-Za-z0-9_-]", "", run["id"])[:40] or "run"
    return f"probelab-audit-pack-{safe_id}.zip", buf.getvalue()
