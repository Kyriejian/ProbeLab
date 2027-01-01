"""Self-Healing Autonomous Scientific Computation & Dual-Algorithm Verification Engine.

Generates standalone, zero-hardcoded reproduction scripts (stdlib + numpy only),
executes them in an isolated sandbox with bounded deterministic self-healing
(plus optional controlled LLM repair hook), cross-verifies every metric via a
mathematically independent second algorithm, and writes verified empirical
evidence back to ProbeLab research hypothesis cards.
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .data_profiler import (
    compute_file_sha256,
    load_clean_table,
    parse_column_header_unit,
    profile_tabular_file,
)

BUILTIN_TASK_TYPES = frozenset(
    {
        "summary_stats",
        "group_diff",
        "correlation",
        "linear_regression",
        "classification_eval",
        "regression_eval",
        "pca_variance",
    }
)

SUPPORTED_TASK_TYPES = BUILTIN_TASK_TYPES | frozenset({"custom_script"})

_TASK_ALIASES = {
    "summary": "summary_stats",
    "descriptive": "summary_stats",
    "group_comparison": "group_diff",
    "correlation_regression": "linear_regression",
    "kinetics_decay": "linear_regression",
    "classification_metrics": "classification_eval",
    "regression_metrics": "regression_eval",
    "pca_summary": "pca_variance",
    "pca": "pca_variance",
    "custom": "custom_script",
}

_MODULE_NOT_FOUND_RE = re.compile(
    r"(?:ModuleNotFoundError|ImportError):\s*No module named ['\"]([^'\"]+)['\"]"
)
_KEY_ERROR_RE = re.compile(r"KeyError:\s*(['\"])(.*?)\1")
_COL_NOT_FOUND_RE = re.compile(
    r"(?:Column|column)\s+['\"]([^'\"]+)['\"]\s+(?:not found|missing|does not exist)"
)
_FLOAT_CONV_RE = re.compile(
    r"ValueError:\s*(?:could not convert string to float|invalid literal for int\(\)|non-finite numeric value):\s*(.*)"
)


def _normalize_task_type(
    task_spec: dict[str, Any],
    *,
    allow_custom_script: bool = False,
) -> str:
    raw = str(
        task_spec.get("task_type")
        or task_spec.get("task")
        or task_spec.get("analysis_type")
        or "summary_stats"
    ).strip().lower()
    canonical = _TASK_ALIASES.get(raw, raw)
    if canonical == "custom_script" and not allow_custom_script:
        raise ValueError(
            "Task type 'custom_script' is disabled for security. "
            f"Allowed deterministic task types: {sorted(BUILTIN_TASK_TYPES)}"
        )
    allowed = SUPPORTED_TASK_TYPES if allow_custom_script else BUILTIN_TASK_TYPES
    if canonical not in allowed:
        raise ValueError(
            f"Unsupported task_type '{raw}'. Supported: {sorted(allowed)}"
        )
    return canonical


def _resolve_python_executable() -> str:
    from .. import config as app_config

    resolved = app_config.resolve_external_python()
    if resolved:
        return resolved
    if getattr(app_config, "IS_FROZEN", False):
        raise RuntimeError(
            "当前桌面打包环境未检测到外部 Python 解释器，请在系统安装 Python 3.10+ 或设置 PROBELAB_PYTHON 后重试"
        )
    return sys.executable


def _norm_ident(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(text or "").strip().lower())


def _fuzzy_match_column(
    missing_col: str, available_columns: list[str]
) -> tuple[str | None, str]:
    """Locate the true column name when casing, whitespace, or physical units differ."""
    if not missing_col or not available_columns:
        return None, "none"
    if missing_col in available_columns:
        return missing_col, "exact"

    target_stripped = missing_col.strip().lower()
    # 1. Case-insensitive + stripped exact match
    for col in available_columns:
        if col.strip().lower() == target_stripped:
            return col, "case_whitespace"

    # 2. Match against unit-stripped header names (e.g. "time" -> "Time (min)")
    target_parsed = parse_column_header_unit(missing_col)["name"].strip().lower()
    for col in available_columns:
        col_base = parse_column_header_unit(col)["name"].strip().lower()
        if col_base == target_stripped or col_base == target_parsed:
            return col, "unit_stripped"

    # 3. Alphanumeric-normalized match on full header or unit-stripped name
    target_norm = _norm_ident(target_parsed or missing_col)
    if target_norm:
        for col in available_columns:
            if _norm_ident(col) == target_norm or _norm_ident(
                parse_column_header_unit(col)["name"]
            ) == target_norm:
                return col, "normalized"

    # 4. Unique prefix match on unit-stripped normalized names
    if len(target_norm) >= 3:
        prefix_hits = [
            col
            for col in available_columns
            if _norm_ident(parse_column_header_unit(col)["name"]).startswith(target_norm)
            or target_norm.startswith(_norm_ident(parse_column_header_unit(col)["name"]))
            and len(_norm_ident(parse_column_header_unit(col)["name"])) >= 3
        ]
        if len(prefix_hits) == 1:
            return prefix_hits[0], "unique_prefix"

    # 5. Difflib fuzzy similarity on normalized base names and full headers
    norm_to_col: dict[str, str] = {}
    for col in available_columns:
        base_norm = _norm_ident(parse_column_header_unit(col)["name"])
        if base_norm and base_norm not in norm_to_col:
            norm_to_col[base_norm] = col
        full_norm = _norm_ident(col)
        if full_norm and full_norm not in norm_to_col:
            norm_to_col[full_norm] = col

    matches = difflib.get_close_matches(target_norm, list(norm_to_col.keys()), n=1, cutoff=0.72)
    if matches:
        return norm_to_col[matches[0]], "difflib"

    return None, "none"


def _default_numeric_columns(profile: dict[str, Any]) -> list[str]:
    return [
        c["column"]
        for c in profile.get("columns", [])
        if c.get("type") == "numeric" and (c.get("valid_numeric_count") or 0) >= 1
    ]


def _default_categorical_columns(profile: dict[str, Any]) -> list[str]:
    return [
        c["column"]
        for c in profile.get("columns", [])
        if c.get("type") == "categorical"
    ]


# ---------------------------------------------------------------------------
# 1. Universal Standalone Reproduction Script Generator
# ---------------------------------------------------------------------------

_SCRIPT_HEADER_TEMPLATE = '''#!/usr/bin/env python3
"""Standalone scientific computation & replication script (stdlib + numpy only)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np

DEFAULT_DATASET_PATH = {dataset_path_repr}
ENCODING = {encoding_repr}
DELIMITER = {delimiter_repr}
STRICT_NUMERIC = {strict_numeric_repr}
TASK_TYPE = {task_type_repr}
{task_constants}

_METADATA_PREFIX_RE = re.compile(
    r"^(?:metadata|instrument|operator|analyst|date|time\\s*stamp|notes?|comment|"
    r"sample\\s*info|experiment|method|units?|header|version|software|device|"
    r"仪器|操作员|日期|备注|元数据|样品信息)\\s*[:：]",
    re.IGNORECASE,
)
_SEP_DIRECTIVE_RE = re.compile(r"^sep\\s*=\\s*([,;\\t|])$", re.IGNORECASE)


def load_table(path: Path) -> tuple[str, list[str], list[dict[str, str]]]:
    raw_bytes = path.read_bytes()
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode(ENCODING)
    lines = text.splitlines()

    idx = 0
    delim = DELIMITER
    while idx < len(lines):
        s = lines[idx].strip()
        if not s:
            idx += 1
            continue
        sep_m = _SEP_DIRECTIVE_RE.match(s)
        if sep_m:
            delim = sep_m.group(1)
            idx += 1
            continue
        if s.startswith(("#", "//", "%")) or _METADATA_PREFIX_RE.match(s):
            idx += 1
            continue
        break

    data_lines = [ln for ln in lines[idx:] if ln.strip() and not ln.lstrip().startswith("#")]
    if not data_lines:
        raise ValueError("Dataset contains no data lines after stripping comments.")

    if delim == "whitespace":
        parsed = [[tok.strip() for tok in re.split(r"\\s+", ln.strip()) if tok.strip()] for ln in data_lines]
    else:
        parsed = [row for row in csv.reader(io.StringIO("\\n".join(data_lines)), delimiter=delim) if any(c.strip() for c in row)]

    raw_headers = [c.strip() for c in parsed[0]]
    seen: dict[str, int] = {{}}
    headers: list[str] = []
    for i, h in enumerate(raw_headers):
        base = h if h else f"col_{{i + 1}}"
        if base in seen:
            seen[base] += 1
            headers.append(f"{{base}}_{{seen[base]}}")
        else:
            seen[base] = 1
            headers.append(base)

    rows: list[dict[str, str]] = []
    for raw_row in parsed[1:]:
        row_dict: dict[str, str] = {{}}
        for i, col in enumerate(headers):
            row_dict[col] = raw_row[i].strip() if i < len(raw_row) else ""
        rows.append(row_dict)
    return sha256_hex, headers, rows


def parse_float(raw_value: str, col_name: str, row_idx: int) -> float | None:
    s = str(raw_value or "").strip()
    if STRICT_NUMERIC:
        val = float(s)
        if math.isnan(val) or math.isinf(val):
            raise ValueError(f"non-finite numeric value: {{s!r}} in column {{col_name!r}} row {{row_idx}}")
        return val
    if not s:
        return None
    try:
        val = float(s)
    except ValueError:
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def ensure_columns(headers: list[str], required: list[str]) -> None:
    header_set = set(headers)
    for col in required:
        if col not in header_set:
            raise KeyError(col)
'''

_TASK_BODIES: dict[str, str] = {
    "summary_stats": '''
def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    target_cols = list(COLUMNS)
    ensure_columns(headers, target_cols)
    metrics: dict[str, float] = {}
    per_column: dict[str, dict] = {}
    dropped_indices_all: set[int] = set()

    for col in target_cols:
        vals: list[float] = []
        col_dropped: list[int] = []
        for idx, r in enumerate(rows):
            v = parse_float(r[col], col, idx)
            if v is None:
                col_dropped.append(idx)
                dropped_indices_all.add(idx)
            else:
                vals.append(v)
        if not vals:
            raise ValueError(f"Column {col!r} has zero valid numeric rows.")
        arr = np.asarray(vals, dtype=np.float64)
        mean_v = float(np.mean(arr))
        std_v = float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0
        med_v = float(np.median(arr))
        q1_v = float(np.percentile(arr, 25))
        q3_v = float(np.percentile(arr, 75))
        min_v = float(np.min(arr))
        max_v = float(np.max(arr))
        per_column[col] = {
            "n": int(arr.size),
            "dropped_rows": len(col_dropped),
            "mean": mean_v,
            "std": std_v,
            "median": med_v,
            "q1": q1_v,
            "q3": q3_v,
            "iqr": q3_v - q1_v,
            "min": min_v,
            "max": max_v,
        }
        metrics[f"{col}.mean"] = mean_v
        metrics[f"{col}.std"] = std_v
        metrics[f"{col}.median"] = med_v
        metrics[f"{col}.min"] = min_v
        metrics[f"{col}.max"] = max_v

    return {
        "n_rows_total": len(rows),
        "n_rows_used": len(rows) - len(dropped_indices_all),
        "dropped_rows": len(dropped_indices_all),
        "dropped_row_indices": sorted(dropped_indices_all),
        "resolved_columns": {"columns": target_cols},
        "metrics": metrics,
        "details": {"per_column": per_column},
    }
''',
    "group_diff": '''
def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    ensure_columns(headers, [GROUP_COL, VALUE_COL])
    groups: dict[str, list[float]] = {}
    dropped: list[int] = []
    for idx, r in enumerate(rows):
        g = r[GROUP_COL].strip()
        v = parse_float(r[VALUE_COL], VALUE_COL, idx)
        if not g or v is None:
            dropped.append(idx)
            continue
        groups.setdefault(g, []).append(v)

    ordered_names = sorted(groups.keys())
    if len(ordered_names) < 2:
        raise ValueError(f"group_diff requires at least 2 valid groups, found {len(ordered_names)}.")

    group_stats: dict[str, dict] = {}
    arrays: list[np.ndarray] = []
    metrics: dict[str, float] = {}
    for g in ordered_names:
        arr = np.asarray(groups[g], dtype=np.float64)
        arrays.append(arr)
        m = float(np.mean(arr))
        s = float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0
        group_stats[g] = {"n": int(arr.size), "mean": m, "std": s, "median": float(np.median(arr))}
        metrics[f"group.{g}.mean"] = m
        metrics[f"group.{g}.std"] = s

    all_vals = np.concatenate(arrays)
    grand_mean = float(np.mean(all_vals))
    ss_between = float(sum(arr.size * (float(np.mean(arr)) - grand_mean) ** 2 for arr in arrays))
    ss_within = float(sum(float(np.sum((arr - float(np.mean(arr))) ** 2)) for arr in arrays))
    df_between = len(arrays) - 1
    df_within = int(all_vals.size) - len(arrays)
    if df_within <= 0 or ss_within == 0.0:
        raise ZeroDivisionError("Cannot compute ANOVA F-statistic with zero within-group variance or df<=0.")
    f_stat = (ss_between / df_between) / (ss_within / df_within)
    metrics["anova_f"] = float(f_stat)

    if len(arrays) == 2:
        a, b = arrays[0], arrays[1]
        ma, mb = float(np.mean(a)), float(np.mean(b))
        va = float(np.var(a, ddof=1)) if a.size > 1 else 0.0
        vb = float(np.var(b, ddof=1)) if b.size > 1 else 0.0
        se = math.sqrt(va / a.size + vb / b.size)
        if se == 0.0:
            raise ZeroDivisionError("Zero standard error between groups.")
        welch_t = (ma - mb) / se
        pooled_var = (((a.size - 1) * va) + ((b.size - 1) * vb)) / max(1, (a.size + b.size - 2))
        cohen_d = (ma - mb) / math.sqrt(pooled_var) if pooled_var > 0 else 0.0
        metrics["mean_diff"] = float(ma - mb)
        metrics["welch_t"] = float(welch_t)
        metrics["cohen_d"] = float(cohen_d)

    return {
        "n_rows_total": len(rows),
        "n_rows_used": int(all_vals.size),
        "dropped_rows": len(dropped),
        "dropped_row_indices": dropped,
        "resolved_columns": {"group_col": GROUP_COL, "value_col": VALUE_COL},
        "metrics": metrics,
        "details": {"groups": group_stats, "group_order": ordered_names},
    }
''',
    "correlation": '''
def _average_ranks_pure(values: list[float]) -> list[float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def _pearson_direct_cov(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0.0 or syy == 0.0:
        raise ZeroDivisionError("Zero variance encountered in correlation calculation.")
    return sxy / math.sqrt(sxx * syy)


def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    ensure_columns(headers, [X_COL, Y_COL])
    xs: list[float] = []
    ys: list[float] = []
    dropped: list[int] = []
    for idx, r in enumerate(rows):
        vx = parse_float(r[X_COL], X_COL, idx)
        vy = parse_float(r[Y_COL], Y_COL, idx)
        if vx is None or vy is None:
            dropped.append(idx)
            continue
        xs.append(vx)
        ys.append(vy)
    if len(xs) < 2:
        raise ValueError(f"Correlation requires at least 2 valid pairs, got {len(xs)}.")

    pearson_r = _pearson_direct_cov(xs, ys)
    rx = _average_ranks_pure(xs)
    ry = _average_ranks_pure(ys)
    spearman_rho = _pearson_direct_cov(rx, ry)

    return {
        "n_rows_total": len(rows),
        "n_rows_used": len(xs),
        "dropped_rows": len(dropped),
        "dropped_row_indices": dropped,
        "resolved_columns": {"x_col": X_COL, "y_col": Y_COL},
        "metrics": {
            "pearson_r": float(pearson_r),
            "spearman_rho": float(spearman_rho),
        },
        "details": {"n": len(xs)},
    }
''',
    "linear_regression": '''
def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    ensure_columns(headers, [X_COL, Y_COL])
    xs: list[float] = []
    ys: list[float] = []
    dropped: list[int] = []
    for idx, r in enumerate(rows):
        vx = parse_float(r[X_COL], X_COL, idx)
        vy = parse_float(r[Y_COL], Y_COL, idx)
        if vx is None or vy is None:
            dropped.append(idx)
            continue
        xs.append(vx)
        ys.append(vy)
    n = len(xs)
    if n < 2:
        raise ValueError(f"Linear regression requires at least 2 valid pairs, got {n}.")

    # Algorithm A: centered analytical OLS formulas
    x_bar = sum(xs) / n
    y_bar = sum(ys) / n
    sxx = sum((x - x_bar) ** 2 for x in xs)
    sxy = sum((x - x_bar) * (y - y_bar) for x, y in zip(xs, ys))
    syy = sum((y - y_bar) ** 2 for y in ys)
    if sxx == 0.0:
        raise ZeroDivisionError("Zero variance in predictor x_col; slope is undefined.")

    slope = sxy / sxx
    intercept = y_bar - slope * x_bar
    residuals = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
    ss_res = sum(e * e for e in residuals)
    rmse = math.sqrt(ss_res / n)
    mae = sum(abs(e) for e in residuals) / n
    r2 = 1.0 - (ss_res / syy) if syy > 0.0 else 0.0
    pearson_r = (sxy / math.sqrt(sxx * syy)) if syy > 0.0 else 0.0

    return {
        "n_rows_total": len(rows),
        "n_rows_used": n,
        "dropped_rows": len(dropped),
        "dropped_row_indices": dropped,
        "resolved_columns": {"x_col": X_COL, "y_col": Y_COL},
        "metrics": {
            "slope": float(slope),
            "intercept": float(intercept),
            "r2": float(r2),
            "rmse": float(rmse),
            "mae": float(mae),
            "pearson_r": float(pearson_r),
        },
        "details": {"n": n, "x_mean": x_bar, "y_mean": y_bar},
    }
''',
    "classification_eval": '''
def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    ensure_columns(headers, [Y_TRUE_COL, Y_PRED_COL])
    y_true: list[str] = []
    y_pred: list[str] = []
    dropped: list[int] = []
    for idx, r in enumerate(rows):
        t = r[Y_TRUE_COL].strip()
        p = r[Y_PRED_COL].strip()
        if not t or not p:
            dropped.append(idx)
            continue
        y_true.append(t)
        y_pred.append(p)
    n = len(y_true)
    if n == 0:
        raise ValueError("classification_eval has zero valid label pairs.")

    # Algorithm A: explicit confusion-matrix per-class accumulation
    classes = sorted(set(y_true) | set(y_pred))
    cm: dict[str, dict[str, int]] = {c: {c2: 0 for c2 in classes} for c in classes}
    correct = 0
    for t, p in zip(y_true, y_pred):
        cm[t][p] += 1
        if t == p:
            correct += 1

    accuracy = correct / n
    per_class_f1: dict[str, float] = {}
    for c in classes:
        tp = cm[c][c]
        fp = sum(cm[other][c] for other in classes if other != c)
        fn = sum(cm[c][other] for other in classes if other != c)
        denom = 2 * tp + fp + fn
        per_class_f1[c] = (2.0 * tp / denom) if denom > 0 else 0.0
    macro_f1 = sum(per_class_f1.values()) / len(classes)

    return {
        "n_rows_total": len(rows),
        "n_rows_used": n,
        "dropped_rows": len(dropped),
        "dropped_row_indices": dropped,
        "resolved_columns": {"y_true_col": Y_TRUE_COL, "y_pred_col": Y_PRED_COL},
        "metrics": {
            "accuracy": float(accuracy),
            "macro_f1": float(macro_f1),
        },
        "details": {"n": n, "classes": classes, "per_class_f1": per_class_f1, "confusion_matrix": cm},
    }
''',
    "regression_eval": '''
def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    ensure_columns(headers, [Y_TRUE_COL, Y_PRED_COL])
    y_true: list[float] = []
    y_pred: list[float] = []
    dropped: list[int] = []
    for idx, r in enumerate(rows):
        vt = parse_float(r[Y_TRUE_COL], Y_TRUE_COL, idx)
        vp = parse_float(r[Y_PRED_COL], Y_PRED_COL, idx)
        if vt is None or vp is None:
            dropped.append(idx)
            continue
        y_true.append(vt)
        y_pred.append(vp)
    n = len(y_true)
    if n == 0:
        raise ValueError("regression_eval has zero valid numeric pairs.")

    # Algorithm A: explicit residual loop
    ss_res = 0.0
    sum_abs = 0.0
    mean_t = sum(y_true) / n
    ss_tot = 0.0
    for t, p in zip(y_true, y_pred):
        err = t - p
        ss_res += err * err
        sum_abs += abs(err)
        ss_tot += (t - mean_t) ** 2

    mse = ss_res / n
    rmse = math.sqrt(mse)
    mae = sum_abs / n
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0.0 else 0.0

    return {
        "n_rows_total": len(rows),
        "n_rows_used": n,
        "dropped_rows": len(dropped),
        "dropped_row_indices": dropped,
        "resolved_columns": {"y_true_col": Y_TRUE_COL, "y_pred_col": Y_PRED_COL},
        "metrics": {
            "rmse": float(rmse),
            "mae": float(mae),
            "mse": float(mse),
            "r2": float(r2),
        },
        "details": {"n": n},
    }
''',
    "pca_variance": '''
def run_analysis(headers: list[str], rows: list[dict[str, str]]) -> dict:
    target_cols = list(COLUMNS)
    ensure_columns(headers, target_cols)
    matrix_rows: list[list[float]] = []
    dropped: list[int] = []
    for idx, r in enumerate(rows):
        parsed_row: list[float] = []
        valid = True
        for col in target_cols:
            v = parse_float(r[col], col, idx)
            if v is None:
                valid = False
                break
            parsed_row.append(v)
        if not valid:
            dropped.append(idx)
            continue
        matrix_rows.append(parsed_row)

    X = np.asarray(matrix_rows, dtype=np.float64)
    n_samples, n_features = X.shape
    if n_samples < 2 or n_features < 2:
        raise ValueError(f"PCA requires >=2 samples and >=2 features, got shape {X.shape}.")

    X_centered = X - np.mean(X, axis=0)
    if STANDARDIZE:
        stds = np.std(X_centered, axis=0, ddof=1)
        if np.any(stds == 0.0):
            raise ZeroDivisionError("Zero-variance feature encountered during PCA standardization.")
        X_centered = X_centered / stds

    # Algorithm A: covariance matrix eigendecomposition (eigh)
    cov_matrix = (X_centered.T @ X_centered) / float(n_samples - 1)
    eigvals, _ = np.linalg.eigh(cov_matrix)
    order = np.argsort(eigvals)[::-1]
    eigvals = np.maximum(eigvals[order], 0.0)
    n_comp = min(n_samples, n_features)
    eigvals = eigvals[:n_comp]
    total_var = float(np.sum(eigvals))
    if total_var <= 0.0:
        raise ZeroDivisionError("Total variance is zero; PCA is undefined.")
    ratios = eigvals / total_var
    cum_ratios = np.cumsum(ratios)

    metrics: dict[str, float] = {}
    for i in range(n_comp):
        metrics[f"pc{i + 1}_explained_variance"] = float(eigvals[i])
        metrics[f"pc{i + 1}_explained_variance_ratio"] = float(ratios[i])
    metrics["pc1_ratio"] = float(ratios[0])
    metrics["cumulative_top2_ratio"] = float(cum_ratios[min(1, n_comp - 1)])

    return {
        "n_rows_total": len(rows),
        "n_rows_used": int(n_samples),
        "dropped_rows": len(dropped),
        "dropped_row_indices": dropped,
        "resolved_columns": {"columns": target_cols},
        "metrics": metrics,
        "details": {
            "n_samples": int(n_samples),
            "n_features": int(n_features),
            "standardize": bool(STANDARDIZE),
            "explained_variance": [float(v) for v in eigvals],
            "explained_variance_ratio": [float(v) for v in ratios],
            "cumulative_variance_ratio": [float(v) for v in cum_ratios],
        },
    }
''',
}

_SCRIPT_MAIN_FOOTER = '''

def main() -> None:
    dataset_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ.get("PROBELAB_DATASET_PATH", DEFAULT_DATASET_PATH))
    results_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(os.environ.get("PROBELAB_RESULTS_PATH", "results.json"))
    sha256_hex, headers, rows = load_table(dataset_path)
    output = run_analysis(headers, rows)
    payload = {
        "task_type": TASK_TYPE,
        "dataset_path": str(dataset_path.resolve()),
        "dataset_sha256": sha256_hex,
        **output,
    }
    results_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
'''


def generate_reproduce_script(
    dataset_path: str | Path,
    task_spec: dict[str, Any],
    *,
    allow_custom_script: bool = False,
    profile: dict[str, Any] | None = None,
) -> str:
    """Generate a standalone, readable, zero-hardcoded reproduce.py for any tabular dataset."""
    path = Path(dataset_path).resolve()
    task_type = _normalize_task_type(task_spec, allow_custom_script=allow_custom_script)

    if task_type == "custom_script":
        script = str(task_spec.get("script") or task_spec.get("code") or "")
        if not script.strip():
            raise ValueError("custom_script task requires non-empty 'script' or 'code'.")
        if "{DATASET_PATH}" in script:
            script = script.replace("{DATASET_PATH}", repr(str(path)))
        return script

    profile = profile if profile is not None else profile_tabular_file(path, max_preview_rows=5)
    numeric_cols = _default_numeric_columns(profile)
    cat_cols = _default_categorical_columns(profile)
    strict_numeric = bool(task_spec.get("strict_numeric", True))

    constants_lines: list[str] = []
    if task_type == "summary_stats":
        cols = list(task_spec.get("columns") or numeric_cols)
        if not cols:
            raise ValueError("No numeric columns available for summary_stats.")
        constants_lines.append(f"COLUMNS = {cols!r}")
    elif task_type == "group_diff":
        group_col = task_spec.get("group_col") or (cat_cols[0] if cat_cols else "")
        value_col = task_spec.get("value_col") or (numeric_cols[0] if numeric_cols else "")
        if not group_col or not value_col:
            raise ValueError("group_diff requires group_col and value_col.")
        constants_lines.append(f"GROUP_COL = {group_col!r}")
        constants_lines.append(f"VALUE_COL = {value_col!r}")
    elif task_type in {"correlation", "linear_regression"}:
        x_col = task_spec.get("x_col") or (numeric_cols[0] if len(numeric_cols) >= 1 else "")
        y_col = task_spec.get("y_col") or (numeric_cols[1] if len(numeric_cols) >= 2 else "")
        if not x_col or not y_col:
            raise ValueError(f"{task_type} requires x_col and y_col.")
        constants_lines.append(f"X_COL = {x_col!r}")
        constants_lines.append(f"Y_COL = {y_col!r}")
    elif task_type in {"classification_eval", "regression_eval"}:
        y_true_col = task_spec.get("y_true_col") or ""
        y_pred_col = task_spec.get("y_pred_col") or ""
        if not y_true_col or not y_pred_col:
            raise ValueError(f"{task_type} requires y_true_col and y_pred_col.")
        constants_lines.append(f"Y_TRUE_COL = {y_true_col!r}")
        constants_lines.append(f"Y_PRED_COL = {y_pred_col!r}")
    elif task_type == "pca_variance":
        cols = list(task_spec.get("columns") or numeric_cols)
        if len(cols) < 2:
            raise ValueError("pca_variance requires at least 2 numeric columns.")
        standardize = bool(task_spec.get("standardize", False))
        constants_lines.append(f"COLUMNS = {cols!r}")
        constants_lines.append(f"STANDARDIZE = {standardize!r}")

    header = _SCRIPT_HEADER_TEMPLATE.format(
        dataset_path_repr=repr(str(path)),
        encoding_repr=repr(profile["encoding"]),
        delimiter_repr=repr(profile["delimiter"]),
        strict_numeric_repr=repr(strict_numeric),
        task_type_repr=repr(task_type),
        task_constants="\n".join(constants_lines),
    )
    return header + _TASK_BODIES[task_type] + _SCRIPT_MAIN_FOOTER


# ---------------------------------------------------------------------------
# 2. Deterministic Error Classifier & Self-Healing Patchers
# ---------------------------------------------------------------------------

def classify_execution_error(
    stderr: str,
    stdout: str,
    returncode: int,
    dataset_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically classify script execution failures into actionable categories."""
    combined = f"{stderr or ''}\n{stdout or ''}"
    available_cols = list((dataset_profile or {}).get("column_names") or [])

    # 1. Timeout
    if returncode == -9 or "TimeoutExpired" in combined or "execution timed out" in combined.lower():
        return {
            "error_class": "timeout_error",
            "root_cause": "Script execution exceeded the configured timeout limit.",
            "details": {"returncode": returncode},
            "repairable": False,
        }

    # 2. Missing optional third-party package
    mod_match = _MODULE_NOT_FOUND_RE.search(combined)
    if mod_match:
        missing_mod = mod_match.group(1)
        root_pkg = missing_mod.split(".")[0].lower()
        supported_shims = {"scipy", "pandas", "sklearn"}
        return {
            "error_class": "missing_optional_package",
            "root_cause": f"Script imported unavailable optional package '{missing_mod}'.",
            "details": {
                "missing_module": missing_mod,
                "root_package": root_pkg,
                "shim_available": root_pkg in supported_shims,
            },
            "repairable": root_pkg in supported_shims,
        }

    # 3. Explicit encoding or CSV delimiter error
    if any(tok in combined for tok in ("UnicodeDecodeError", "UnicodeError", "_csv.Error", "csv.Error")):
        return {
            "error_class": "encoding_delimiter_error",
            "root_cause": "Dataset encoding or delimiter mismatch during file decoding/parsing.",
            "details": {
                "detected_encoding": (dataset_profile or {}).get("encoding"),
                "detected_delimiter": (dataset_profile or {}).get("delimiter"),
            },
            "repairable": True,
        }

    # 4. Column mismatch vs hidden delimiter/comment parsing error
    key_match = _KEY_ERROR_RE.search(combined) or _COL_NOT_FOUND_RE.search(combined)
    if key_match:
        missing_col = key_match.group(2) if key_match.lastindex and key_match.lastindex >= 2 else key_match.group(1)
        if missing_col in available_cols:
            return {
                "error_class": "encoding_delimiter_error",
                "root_cause": (
                    f"Column '{missing_col}' exists in profiled dataset but was not parsed by script "
                    f"(likely delimiter '{(dataset_profile or {}).get('delimiter')}' or leading comments)."
                ),
                "details": {
                    "missing_column": missing_col,
                    "detected_encoding": (dataset_profile or {}).get("encoding"),
                    "detected_delimiter": (dataset_profile or {}).get("delimiter"),
                },
                "repairable": True,
            }
        matched, strategy = _fuzzy_match_column(missing_col, available_cols)
        return {
            "error_class": "column_name_mismatch",
            "root_cause": (
                f"Requested column '{missing_col}' not found in dataset headers"
                + (f"; fuzzy-matched to '{matched}' ({strategy})." if matched else ".")
            ),
            "details": {
                "missing_column": missing_col,
                "matched_column": matched,
                "match_strategy": strategy,
                "available_columns": available_cols,
            },
            "repairable": matched is not None,
        }

    # 5. NaN / Inf / dirty numeric string conversion error
    float_match = _FLOAT_CONV_RE.search(combined)
    if float_match or (
        "ValueError" in combined
        and any(k in combined.lower() for k in ("float", "nan", "inf", "non-numeric", "dirty"))
    ):
        dirty_token = float_match.group(1).strip() if float_match else ""
        return {
            "error_class": "nan_inf_or_dirty_numeric",
            "root_cause": f"Numeric parsing failed on dirty/missing/non-finite value ({dirty_token or 'see stderr'}).",
            "details": {"dirty_token": dirty_token},
            "repairable": True,
        }

    # 6. Zero division / singular matrix
    if any(
        tok in combined
        for tok in ("ZeroDivisionError", "LinAlgError", "Singular matrix", "FloatingPointError")
    ):
        return {
            "error_class": "zero_division_or_singular",
            "root_cause": "Degenerate mathematical input (zero variance, division by zero, or singular matrix).",
            "details": {"returncode": returncode},
            "repairable": False,
        }

    # 7. Generic syntax or runtime error
    return {
        "error_class": "syntax_or_runtime_error",
        "root_cause": (stderr.strip().splitlines()[-1] if stderr.strip() else f"Non-zero exit code {returncode}."),
        "details": {"returncode": returncode},
        "repairable": False,
    }


def _build_optional_package_shim(root_package: str) -> str | None:
    """Return a pure stdlib+numpy compatibility shim for unavailable scipy/pandas/sklearn."""
    if root_package == "scipy":
        return '''# --- [Self-Healing Compatibility Shim: pure numpy/stdlib replacement for scipy] ---
import math as _pl_math
import sys as _pl_sys
import types as _pl_types
from collections import namedtuple as _pl_nt
import numpy as _pl_np


def _pl_rankdata(a):
    arr = _pl_np.asarray(a, dtype=_pl_np.float64)
    n = arr.size
    order = _pl_np.argsort(arr, kind="mergesort")
    sorted_arr = arr[order]
    ranks = _pl_np.empty(n, dtype=_pl_np.float64)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sorted_arr[j + 1] == sorted_arr[i]:
            j += 1
        avg_r = 0.5 * (i + j) + 1.0
        ranks[order[i : j + 1]] = avg_r
        i = j + 1
    return ranks


def _pl_norm_sf_two_sided(z):
    return _pl_math.erfc(abs(float(z)) / _pl_math.sqrt(2.0))


_PearsonRResult = _pl_nt("PearsonRResult", ["statistic", "pvalue"])
_SpearmanRResult = _pl_nt("SpearmanRResult", ["statistic", "pvalue"])
_LinregressResult = _pl_nt("LinregressResult", ["slope", "intercept", "rvalue", "pvalue", "stderr"])
_TtestResult = _pl_nt("TtestResult", ["statistic", "pvalue"])
_FOneWayResult = _pl_nt("FOneWayResult", ["statistic", "pvalue"])


def _pl_pearsonr(x, y):
    xa = _pl_np.asarray(x, dtype=_pl_np.float64)
    ya = _pl_np.asarray(y, dtype=_pl_np.float64)
    dx = xa - _pl_np.mean(xa)
    dy = ya - _pl_np.mean(ya)
    denom = float(_pl_np.sqrt(_pl_np.sum(dx * dx) * _pl_np.sum(dy * dy)))
    if denom == 0.0:
        raise ZeroDivisionError("Zero variance in pearsonr")
    r = float(_pl_np.sum(dx * dy) / denom)
    r = max(-1.0, min(1.0, r))
    n = xa.size
    if n > 2 and abs(r) < 1.0:
        t_val = r * _pl_math.sqrt((n - 2) / max(1e-15, 1.0 - r * r))
        p_val = _pl_norm_sf_two_sided(t_val)
    else:
        p_val = 0.0 if abs(r) >= 1.0 else 1.0
    return _PearsonRResult(r, p_val)


def _pl_spearmanr(x, y):
    rx = _pl_rankdata(x)
    ry = _pl_rankdata(y)
    res = _pl_pearsonr(rx, ry)
    return _SpearmanRResult(res.statistic, res.pvalue)


def _pl_linregress(x, y):
    xa = _pl_np.asarray(x, dtype=_pl_np.float64)
    ya = _pl_np.asarray(y, dtype=_pl_np.float64)
    n = xa.size
    xm = float(_pl_np.mean(xa))
    ym = float(_pl_np.mean(ya))
    dx = xa - xm
    dy = ya - ym
    sxx = float(_pl_np.sum(dx * dx))
    sxy = float(_pl_np.sum(dx * dy))
    syy = float(_pl_np.sum(dy * dy))
    if sxx == 0.0:
        raise ZeroDivisionError("Zero variance in x for linregress")
    slope = sxy / sxx
    intercept = ym - slope * xm
    rvalue = sxy / _pl_math.sqrt(sxx * syy) if syy > 0.0 else 0.0
    resid = ya - (slope * xa + intercept)
    ss_res = float(_pl_np.sum(resid * resid))
    stderr = _pl_math.sqrt(ss_res / max(1, n - 2) / sxx) if n > 2 else 0.0
    t_val = slope / stderr if stderr > 0.0 else 0.0
    pvalue = _pl_norm_sf_two_sided(t_val) if stderr > 0.0 else 0.0
    return _LinregressResult(float(slope), float(intercept), float(rvalue), float(pvalue), float(stderr))


def _pl_ttest_ind(a, b, equal_var=True):
    aa = _pl_np.asarray(a, dtype=_pl_np.float64)
    bb = _pl_np.asarray(b, dtype=_pl_np.float64)
    va = float(_pl_np.var(aa, ddof=1))
    vb = float(_pl_np.var(bb, ddof=1))
    if equal_var:
        sp2 = ((aa.size - 1) * va + (bb.size - 1) * vb) / max(1, aa.size + bb.size - 2)
        se = _pl_math.sqrt(sp2 * (1.0 / aa.size + 1.0 / bb.size))
    else:
        se = _pl_math.sqrt(va / aa.size + vb / bb.size)
    if se == 0.0:
        raise ZeroDivisionError("Zero standard error in ttest_ind")
    t_stat = float((_pl_np.mean(aa) - _pl_np.mean(bb)) / se)
    return _TtestResult(t_stat, _pl_norm_sf_two_sided(t_stat))


def _pl_f_oneway(*groups):
    arrs = [_pl_np.asarray(g, dtype=_pl_np.float64) for g in groups]
    all_v = _pl_np.concatenate(arrs)
    gm = float(_pl_np.mean(all_v))
    ss_b = float(sum(a.size * (float(_pl_np.mean(a)) - gm) ** 2 for a in arrs))
    ss_w = float(sum(float(_pl_np.sum((a - float(_pl_np.mean(a))) ** 2)) for a in arrs))
    f_stat = (ss_b / (len(arrs) - 1)) / (ss_w / (all_v.size - len(arrs)))
    return _FOneWayResult(float(f_stat), float("nan"))


def _pl_zscore(a):
    arr = _pl_np.asarray(a, dtype=_pl_np.float64)
    return (arr - _pl_np.mean(arr)) / _pl_np.std(arr)


_pl_scipy = _pl_types.ModuleType("scipy")
_pl_scipy_stats = _pl_types.ModuleType("scipy.stats")
_pl_scipy_stats.pearsonr = _pl_pearsonr
_pl_scipy_stats.spearmanr = _pl_spearmanr
_pl_scipy_stats.linregress = _pl_linregress
_pl_scipy_stats.ttest_ind = _pl_ttest_ind
_pl_scipy_stats.f_oneway = _pl_f_oneway
_pl_scipy_stats.rankdata = _pl_rankdata
_pl_scipy_stats.zscore = _pl_zscore
_pl_scipy.stats = _pl_scipy_stats
_pl_sys.modules["scipy"] = _pl_scipy
_pl_sys.modules["scipy.stats"] = _pl_scipy_stats
# --- [End Self-Healing Compatibility Shim] ---
'''

    if root_package == "pandas":
        return '''# --- [Self-Healing Compatibility Shim: pure stdlib+numpy replacement for pandas] ---
import csv as _pl_csv
import io as _pl_io
import sys as _pl_sys
import types as _pl_types
import numpy as _pl_np


class _PLSeries:
    def __init__(self, values, name=""):
        self._values = list(values)
        self.name = name

    def __len__(self):
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def __getitem__(self, idx):
        return self._values[idx]

    def to_numpy(self, dtype=None):
        return _pl_np.asarray(self._values, dtype=dtype) if dtype else _pl_np.asarray(self._values)

    @property
    def values(self):
        return self.to_numpy()

    def astype(self, typ):
        return _PLSeries([typ(v) for v in self._values], name=self.name)

    def dropna(self):
        out = []
        for v in self._values:
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            if isinstance(v, float) and _pl_np.isnan(v):
                continue
            out.append(v)
        return _PLSeries(out, name=self.name)

    def mean(self):
        return float(_pl_np.mean(_pl_np.asarray(self._values, dtype=_pl_np.float64)))

    def std(self, ddof=1):
        return float(_pl_np.std(_pl_np.asarray(self._values, dtype=_pl_np.float64), ddof=ddof))

    def median(self):
        return float(_pl_np.median(_pl_np.asarray(self._values, dtype=_pl_np.float64)))


class _PLDataFrame:
    def __init__(self, columns, rows):
        self.columns = list(columns)
        self._rows = list(rows)

    def __len__(self):
        return len(self._rows)

    def __getitem__(self, key):
        if isinstance(key, list):
            return _PLDataFrame(key, [{k: r[k] for k in key} for r in self._rows])
        if key not in self.columns:
            raise KeyError(key)
        vals = [r[key] for r in self._rows]
        parsed = []
        all_num = True
        for v in vals:
            try:
                parsed.append(float(v))
            except (TypeError, ValueError):
                all_num = False
                break
        return _PLSeries(parsed if all_num else vals, name=key)

    def dropna(self, subset=None):
        cols = list(subset) if subset else self.columns
        kept = [r for r in self._rows if all(str(r.get(c, "")).strip() != "" for c in cols)]
        return _PLDataFrame(self.columns, kept)


def _pl_read_csv(filepath, sep=",", encoding="utf-8", comment=None, **kwargs):
    with open(filepath, "r", encoding=encoding) as f:
        lines = f.readlines()
    if comment:
        lines = [ln for ln in lines if not ln.lstrip().startswith(comment)]
    reader = _pl_csv.DictReader(_pl_io.StringIO("".join(lines)), delimiter=sep)
    rows = [dict(r) for r in reader]
    return _PLDataFrame(reader.fieldnames or [], rows)


_pl_pd = _pl_types.ModuleType("pandas")
_pl_pd.DataFrame = _PLDataFrame
_pl_pd.Series = _PLSeries
_pl_pd.read_csv = _pl_read_csv
_pl_sys.modules["pandas"] = _pl_pd
# --- [End Self-Healing Compatibility Shim] ---
'''

    if root_package == "sklearn":
        return '''# --- [Self-Healing Compatibility Shim: pure numpy replacement for sklearn] ---
import sys as _pl_sys
import types as _pl_types
import numpy as _pl_np


def _pl_accuracy_score(y_true, y_pred):
    yt = _pl_np.asarray(y_true)
    yp = _pl_np.asarray(y_pred)
    return float(_pl_np.mean(yt == yp))


def _pl_f1_score(y_true, y_pred, average="macro"):
    yt = _pl_np.asarray(y_true)
    yp = _pl_np.asarray(y_pred)
    classes = _pl_np.unique(_pl_np.concatenate([yt, yp]))
    f1s = []
    for c in classes:
        tp = int(_pl_np.sum((yt == c) & (yp == c)))
        fp = int(_pl_np.sum((yt != c) & (yp == c)))
        fn = int(_pl_np.sum((yt == c) & (yp != c)))
        denom = 2 * tp + fp + fn
        f1s.append((2.0 * tp / denom) if denom > 0 else 0.0)
    return float(_pl_np.mean(f1s)) if average == "macro" else float(f1s[0])


def _pl_mean_squared_error(y_true, y_pred):
    yt = _pl_np.asarray(y_true, dtype=_pl_np.float64)
    yp = _pl_np.asarray(y_pred, dtype=_pl_np.float64)
    return float(_pl_np.mean((yt - yp) ** 2))


def _pl_mean_absolute_error(y_true, y_pred):
    yt = _pl_np.asarray(y_true, dtype=_pl_np.float64)
    yp = _pl_np.asarray(y_pred, dtype=_pl_np.float64)
    return float(_pl_np.mean(_pl_np.abs(yt - yp)))


def _pl_r2_score(y_true, y_pred):
    yt = _pl_np.asarray(y_true, dtype=_pl_np.float64)
    yp = _pl_np.asarray(y_pred, dtype=_pl_np.float64)
    ss_res = float(_pl_np.sum((yt - yp) ** 2))
    ss_tot = float(_pl_np.sum((yt - _pl_np.mean(yt)) ** 2))
    return float(1.0 - ss_res / ss_tot) if ss_tot > 0.0 else 0.0


class _PLPCA:
    def __init__(self, n_components=None):
        self.n_components = n_components
        self.explained_variance_ = None
        self.explained_variance_ratio_ = None

    def fit(self, X):
        arr = _pl_np.asarray(X, dtype=_pl_np.float64)
        xc = arr - _pl_np.mean(arr, axis=0)
        _, s, _ = _pl_np.linalg.svd(xc, full_matrices=False)
        ev = (s ** 2) / max(1, arr.shape[0] - 1)
        total = float(_pl_np.sum(ev))
        k = self.n_components or ev.size
        self.explained_variance_ = ev[:k]
        self.explained_variance_ratio_ = ev[:k] / total
        return self


_pl_sk = _pl_types.ModuleType("sklearn")
_pl_sk_m = _pl_types.ModuleType("sklearn.metrics")
_pl_sk_m.accuracy_score = _pl_accuracy_score
_pl_sk_m.f1_score = _pl_f1_score
_pl_sk_m.mean_squared_error = _pl_mean_squared_error
_pl_sk_m.mean_absolute_error = _pl_mean_absolute_error
_pl_sk_m.r2_score = _pl_r2_score
_pl_sk_d = _pl_types.ModuleType("sklearn.decomposition")
_pl_sk_d.PCA = _PLPCA
_pl_sk.metrics = _pl_sk_m
_pl_sk.decomposition = _pl_sk_d
_pl_sys.modules["sklearn"] = _pl_sk
_pl_sys.modules["sklearn.metrics"] = _pl_sk_m
_pl_sys.modules["sklearn.decomposition"] = _pl_sk_d
# --- [End Self-Healing Compatibility Shim] ---
'''
    return None


def _inject_code_after_future_imports(script: str, block: str) -> str:
    """Insert a Python code block after shebang, docstring, and __future__ imports."""
    lines = script.splitlines(keepends=True)
    insert_idx = 0
    if lines and lines[0].startswith("#!"):
        insert_idx = 1

    # Skip leading module docstring if present
    idx = insert_idx
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and lines[idx].lstrip().startswith(('"""', "'''")):
        quote = lines[idx].lstrip()[:3]
        if lines[idx].lstrip().count(quote) >= 2:
            idx += 1
        else:
            idx += 1
            while idx < len(lines) and quote not in lines[idx]:
                idx += 1
            if idx < len(lines):
                idx += 1
        insert_idx = idx

    # Advance past any from __future__ import statements
    while insert_idx < len(lines):
        stripped = lines[insert_idx].strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("from __future__ import"):
            insert_idx += 1
            continue
        break

    prefix = "".join(lines[:insert_idx])
    suffix = "".join(lines[insert_idx:])
    return f"{prefix}\n{block}\n{suffix}"


def _deterministic_repair_script(
    script: str,
    classification: dict[str, Any],
    dataset_profile: dict[str, Any],
) -> tuple[str | None, str]:
    """Apply a transparent, mathematically honest deterministic patch for known error classes.

    Returns (patched_script_or_none, patch_summary).
    """
    err_class = classification["error_class"]
    details = classification.get("details") or {}
    available_cols = list(dataset_profile.get("column_names") or [])

    if err_class == "column_name_mismatch":
        missing_col = details.get("missing_column")
        matched_col = details.get("matched_column")
        if not missing_col or not matched_col:
            return None, "Could not fuzzy-match missing column to any dataset header."

        patched = script
        replacements: list[str] = []

        # Replace the specific mismatched column literal
        for q in ("'", '"'):
            old_lit = f"{q}{missing_col}{q}"
            new_lit = f"{q}{matched_col}{q}"
            if old_lit in patched:
                patched = patched.replace(old_lit, new_lit)
                replacements.append(f"{missing_col!r} -> {matched_col!r}")

        # Proactively check all *_COL = '...' and COLUMNS = [...] declarations in the script
        col_assign_re = re.compile(r"^([A-Z0-9_]*COL)\s*=\s*(['\"])(.*?)\2\s*$", re.MULTILINE)
        for m in list(col_assign_re.finditer(patched)):
            declared = m.group(3)
            if declared not in available_cols:
                alt, _ = _fuzzy_match_column(declared, available_cols)
                if alt:
                    old_line = m.group(0)
                    new_line = f"{m.group(1)} = {alt!r}"
                    patched = patched.replace(old_line, new_line, 1)
                    replacements.append(f"{declared!r} -> {alt!r}")

        cols_list_re = re.compile(r"^COLUMNS\s*=\s*(\[.*?\])\s*$", re.MULTILINE)
        m_list = cols_list_re.search(patched)
        if m_list:
            try:
                raw_list = ast.literal_eval(m_list.group(1))
                if isinstance(raw_list, list):
                    fixed_list = []
                    changed = False
                    for item in raw_list:
                        if item not in available_cols:
                            alt, _ = _fuzzy_match_column(str(item), available_cols)
                            if alt:
                                fixed_list.append(alt)
                                replacements.append(f"{item!r} -> {alt!r}")
                                changed = True
                                continue
                        fixed_list.append(item)
                    if changed:
                        patched = patched.replace(m_list.group(0), f"COLUMNS = {fixed_list!r}", 1)
            except Exception:
                pass

        if patched != script:
            dedup_rep = list(dict.fromkeys(replacements))
            return patched, f"Remapped mismatched column header(s): {', '.join(dedup_rep)}."
        return None, f"Matched '{missing_col}' -> '{matched_col}', but literal was not found in script."

    if err_class == "nan_inf_or_dirty_numeric":
        if "STRICT_NUMERIC = True" in script:
            patched = script.replace("STRICT_NUMERIC = True", "STRICT_NUMERIC = False", 1)
            return (
                patched,
                "Switched STRICT_NUMERIC from True to False so dirty/non-finite numeric cells "
                "are explicitly filtered and counted in dropped_rows without altering raw observations.",
            )
        # Fallback for custom scripts with raw float(...) calls inside a row loop
        if "float(" in script and "_probelab_safe_float" not in script:
            helper = '''# --- [Self-Healing Patch: explicit dirty-numeric filtering with dropped_rows tracking] ---
_PROBELAB_DROPPED_ROWS = 0


def _probelab_safe_float(val):
    global _PROBELAB_DROPPED_ROWS
    try:
        v = float(str(val).strip())
        if v != v or v in (float("inf"), float("-inf")):
            _PROBELAB_DROPPED_ROWS += 1
            return None
        return v
    except (TypeError, ValueError):
        _PROBELAB_DROPPED_ROWS += 1
        return None
# --- [End Self-Healing Patch] ---
'''
            # Wrap simple `for ... in ...:` blocks that call `float(` with try/except ValueError
            lines = script.splitlines()
            new_lines: list[str] = []
            wrapped = False
            i = 0
            while i < len(lines):
                ln = lines[i]
                if not wrapped and re.match(r"^(\s*)for\s+.+:\s*$", ln):
                    indent = re.match(r"^(\s*)", ln).group(1)  # type: ignore[union-attr]
                    body_indent = indent + "    "
                    j = i + 1
                    body_lines: list[str] = []
                    while j < len(lines) and (not lines[j].strip() or lines[j].startswith(body_indent)):
                        body_lines.append(lines[j])
                        j += 1
                    if any("float(" in b for b in body_lines) and not any("except" in b for b in body_lines):
                        new_lines.append(f"{indent}_probelab_dropped_rows = 0")
                        new_lines.append(ln)
                        new_lines.append(f"{body_indent}try:")
                        for b in body_lines:
                            new_lines.append(f"    {b}" if b.strip() else b)
                        new_lines.append(f"{body_indent}except (ValueError, TypeError):")
                        new_lines.append(f"{body_indent}    _probelab_dropped_rows += 1")
                        new_lines.append(f"{body_indent}    continue")
                        wrapped = True
                        i = j
                        continue
                new_lines.append(ln)
                i += 1
            if wrapped:
                patched = _inject_code_after_future_imports("\n".join(new_lines), helper)
                return (
                    patched,
                    "Wrapped float() row-parsing loop with explicit ValueError filtering and dropped_rows counter.",
                )
        return None, "Could not locate a safe deterministic dirty-numeric patch point."

    if err_class == "missing_optional_package":
        root_pkg = str(details.get("root_package") or "")
        shim = _build_optional_package_shim(root_pkg)
        if not shim:
            return None, f"No pure-numpy/stdlib compatibility shim available for '{root_pkg}'."
        marker = f"replacement for {root_pkg}]"
        if marker in script:
            return None, f"Compatibility shim for '{root_pkg}' was already applied."
        patched = _inject_code_after_future_imports(script, shim)
        return (
            patched,
            f"Injected pure stdlib+numpy compatibility shim for unavailable package '{root_pkg}'.",
        )

    if err_class == "encoding_delimiter_error":
        enc = dataset_profile.get("encoding", "utf-8")
        delim = dataset_profile.get("delimiter", ",")
        patched = script
        patched = re.sub(r"^ENCODING\s*=\s*['\"].*?['\"]", f"ENCODING = {enc!r}", patched, flags=re.MULTILINE)
        patched = re.sub(r"^DELIMITER\s*=\s*['\"].*?['\"]", f"DELIMITER = {delim!r}", patched, flags=re.MULTILINE)
        # Also patch common custom script open(..., encoding=...) and csv.DictReader(f)
        if patched == script:
            patched = re.sub(
                r"open\(([^,\)]+),\s*(['\"]r['\"])(?:,\s*encoding=['\"][^'\"]+['\"])?\)",
                f"open(\\1, \\2, encoding={enc!r})",
                patched,
            )
            if delim != "," and "delimiter=" not in patched and "csv.DictReader(" in patched:
                patched = re.sub(
                    r"csv\.DictReader\(([^,\)]+)\)",
                    f"csv.DictReader((ln for ln in \\1 if ln.strip() and not ln.lstrip().startswith('#')), delimiter={delim!r})",
                    patched,
                )
        if patched != script:
            return (
                patched,
                f"Patched dataset reader to use detected encoding={enc!r} and delimiter={delim!r}.",
            )
        return None, "Could not patch encoding/delimiter automatically."

    return None, f"No deterministic repair rule for error_class='{err_class}'."


def _unified_diff(before: str, after: str, attempt: int) -> str:
    diff_lines = list(
        difflib.unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile=f"reproduce_attempt_{attempt}.py",
            tofile=f"reproduce_attempt_{attempt + 1}.py",
            lineterm="",
            n=2,
        )
    )
    return "\n".join(diff_lines[:120])


def _sandbox_env(dataset_path: Path, results_path: Path, exec_dir: Path | None = None) -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC"):
        if key in os.environ:
            env[key] = os.environ[key]
    base_dir = exec_dir.resolve() if exec_dir is not None else results_path.resolve().parent
    sandbox_home = base_dir / ".sandbox_home"
    sandbox_tmp = base_dir / ".sandbox_tmp"
    sandbox_home.mkdir(parents=True, exist_ok=True)
    sandbox_tmp.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(sandbox_home)
    env["USERPROFILE"] = str(sandbox_home)
    env["TEMP"] = str(sandbox_tmp)
    env["TMP"] = str(sandbox_tmp)
    env["TMPDIR"] = str(sandbox_tmp)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PROBELAB_SANDBOX"] = "1"
    env["PROBELAB_DATASET_PATH"] = str(dataset_path.resolve())
    env["PROBELAB_RESULTS_PATH"] = str(results_path.resolve())
    # Block accidental outbound HTTP(S) traffic via loopback null proxy
    env["HTTP_PROXY"] = "http://127.0.0.1:0"
    env["HTTPS_PROXY"] = "http://127.0.0.1:0"
    env["NO_PROXY"] = ""
    return env


def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _execute_in_sandbox(
    script_code: str,
    exec_dir: Path,
    dataset_path: Path,
    timeout_sec: float,
) -> dict[str, Any]:
    script_path = exec_dir / "reproduce.py"
    results_path = exec_dir / "results.json"
    if results_path.exists():
        results_path.unlink()
    script_path.write_text(script_code, encoding="utf-8")

    py_exe = _resolve_python_executable()
    env = _sandbox_env(dataset_path, results_path, exec_dir=exec_dir)
    popen_kwargs: dict[str, Any] = {
        "cwd": str(exec_dir),
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        )
    else:
        popen_kwargs["start_new_session"] = True

    t0 = time.perf_counter()
    proc = subprocess.Popen(
        [py_exe, str(script_path), str(dataset_path.resolve()), str(results_path.resolve())],
        **popen_kwargs,
    )
    try:
        stdout, stderr = proc.communicate(timeout=float(timeout_sec))
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        _terminate_process_tree(proc)
        try:
            stdout, stderr = proc.communicate(timeout=5.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            stdout, stderr = "", ""
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        returncode = -9
        stdout = stdout or ""
        stderr = ((stderr or "") + f"\nTimeoutExpired: execution timed out after {timeout_sec}s").strip()

    parsed_results: dict[str, Any] | None = None
    if returncode == 0:
        if results_path.is_file():
            try:
                parsed_results = json.loads(results_path.read_text(encoding="utf-8"))
            except Exception as exc:
                returncode = 1
                stderr = f"{stderr}\nValueError: Invalid results.json produced: {exc}".strip()
        elif stdout.strip():
            # Allow custom scripts that print JSON to stdout instead of writing results.json
            for line in reversed(stdout.strip().splitlines()):
                s = line.strip()
                if s.startswith("{") and s.endswith("}"):
                    try:
                        obj = json.loads(s)
                        if isinstance(obj, dict):
                            parsed_results = obj
                            results_path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
                            break
                    except Exception:
                        continue

    return {
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": duration_ms,
        "results": parsed_results,
        "script_path": str(script_path),
        "results_path": str(results_path) if results_path.is_file() else "",
    }


def run_self_healing_repro(
    dataset_path: str | Path,
    task_spec: dict[str, Any],
    *,
    max_repairs: int = 3,
    timeout_sec: float = 30.0,
    work_dir: str | Path | None = None,
    llm_repair_fn: Callable[[str, dict[str, Any], dict[str, Any]], str | None] | None = None,
    allow_custom_script: bool = False,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a generated or custom reproduction script with bounded self-healing.

    Never fabricates numeric values or alters raw observations. Returns:
      - status: "passed" | "repaired_and_passed" | "failed"
      - repair_log: complete audit trail of every failed attempt and patch applied
      - results: structured JSON output from the executed script (if passed)
    """
    ds_path = Path(dataset_path).resolve()
    if not ds_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {ds_path}")

    task_type = _normalize_task_type(task_spec, allow_custom_script=allow_custom_script)
    profile = profile if profile is not None else profile_tabular_file(ds_path, max_preview_rows=5)
    current_script = generate_reproduce_script(
        ds_path,
        task_spec,
        allow_custom_script=allow_custom_script,
        profile=profile,
    )
    safe_max_repairs = max(0, int(max_repairs))

    temp_ctx: tempfile.TemporaryDirectory[str] | None = None
    if work_dir is not None:
        exec_dir = Path(work_dir).resolve()
        exec_dir.mkdir(parents=True, exist_ok=True)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="probelab_repro_")
        exec_dir = Path(temp_ctx.name).resolve()

    repair_log: list[dict[str, Any]] = []
    last_exec: dict[str, Any] = {}
    last_class: dict[str, Any] | None = None
    status = "failed"
    stop_reason = ""
    repair_attempts = 0

    try:
        for attempt in range(safe_max_repairs + 1):
            last_exec = _execute_in_sandbox(current_script, exec_dir, ds_path, timeout_sec)
            if last_exec["returncode"] == 0 and last_exec["results"] is not None:
                status = "passed" if attempt == 0 else "repaired_and_passed"
                stop_reason = "succeeded"
                break

            # Handle zero-exit script that produced no structured results at all
            if last_exec["returncode"] == 0 and last_exec["results"] is None:
                last_exec["returncode"] = 1
                last_exec["stderr"] = (
                    last_exec["stderr"]
                    + "\nRuntimeError: Script exited 0 but did not write results.json or output JSON."
                ).strip()

            classification = classify_execution_error(
                last_exec["stderr"],
                last_exec["stdout"],
                last_exec["returncode"],
                profile,
            )
            last_class = classification

            if attempt >= safe_max_repairs:
                repair_log.append(
                    {
                        "attempt": attempt + 1,
                        "error_class": classification["error_class"],
                        "root_cause": classification["root_cause"],
                        "patch_summary": "Maximum repair budget reached; halting honestly without fabricating results.",
                        "code_diff": "",
                        "returncode": last_exec["returncode"],
                        "duration_ms": last_exec["duration_ms"],
                        "stderr_tail": last_exec["stderr"][-1000:],
                        "stdout_tail": last_exec["stdout"][-500:],
                    }
                )
                stop_reason = "max_repairs_exceeded"
                break

            patched_script, patch_summary = _deterministic_repair_script(
                current_script, classification, profile
            )
            repair_source = "deterministic"

            if patched_script is None and llm_repair_fn is not None:
                try:
                    candidate = llm_repair_fn(current_script, classification, profile)
                    if isinstance(candidate, str) and candidate.strip() and candidate != current_script:
                        patched_script = candidate
                        patch_summary = f"Applied controlled llm_repair_fn patch for {classification['error_class']}."
                        repair_source = "llm_repair_fn"
                except Exception as exc:
                    patch_summary = f"llm_repair_fn raised error: {exc}"

            if patched_script is None or patched_script == current_script:
                repair_log.append(
                    {
                        "attempt": attempt + 1,
                        "error_class": classification["error_class"],
                        "root_cause": classification["root_cause"],
                        "patch_summary": patch_summary or "No safe repair patch available; stopped honestly.",
                        "repair_source": "none",
                        "code_diff": "",
                        "returncode": last_exec["returncode"],
                        "duration_ms": last_exec["duration_ms"],
                        "stderr_tail": last_exec["stderr"][-1000:],
                        "stdout_tail": last_exec["stdout"][-500:],
                    }
                )
                stop_reason = "unrepairable_error"
                break

            diff_text = _unified_diff(current_script, patched_script, attempt + 1)
            repair_attempts += 1
            repair_log.append(
                {
                    "attempt": attempt + 1,
                    "error_class": classification["error_class"],
                    "root_cause": classification["root_cause"],
                    "patch_summary": patch_summary,
                    "repair_source": repair_source,
                    "code_diff": diff_text,
                    "returncode": last_exec["returncode"],
                    "duration_ms": last_exec["duration_ms"],
                    "stderr_tail": last_exec["stderr"][-1000:],
                    "stdout_tail": last_exec["stdout"][-500:],
                }
            )
            current_script = patched_script

        report: dict[str, Any] = {
            "status": status,
            "passed": status in {"passed", "repaired_and_passed"},
            "task_type": task_type,
            "dataset_path": str(ds_path),
            "dataset_sha256": profile["sha256"],
            "repair_attempts": repair_attempts,
            "max_repairs": safe_max_repairs,
            "stop_reason": stop_reason,
            "repair_log": repair_log,
            "results": last_exec.get("results") if status in {"passed", "repaired_and_passed"} else None,
            "metrics": (last_exec.get("results") or {}).get("metrics", {}) if status in {"passed", "repaired_and_passed"} else {},
            "final_script": current_script,
            "work_dir": str(exec_dir) if work_dir is not None else "",
            "script_path": last_exec.get("script_path", "") if work_dir is not None else "",
            "results_path": last_exec.get("results_path", "") if work_dir is not None else "",
            "final_returncode": last_exec.get("returncode"),
            "final_duration_ms": last_exec.get("duration_ms"),
            "diagnostics": (
                None
                if status in {"passed", "repaired_and_passed"}
                else {
                    "error_class": (last_class or {}).get("error_class", "syntax_or_runtime_error"),
                    "root_cause": (last_class or {}).get("root_cause", "Execution failed."),
                    "stderr_tail": str(last_exec.get("stderr") or "")[-1500:],
                    "actionable_hint": (
                        "Inspect repair_log and dataset_profile. ProbeLab will not fabricate passing metrics."
                    ),
                }
            ),
        }
        return report
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


# ---------------------------------------------------------------------------
# 3. Independent Dual-Algorithm Cross-Verification
# ---------------------------------------------------------------------------

def _welford_mean_std(values: list[float]) -> tuple[float, float]:
    """Welford's online algorithm for mean and sample standard deviation (ddof=1)."""
    n = 0
    mean = 0.0
    m2 = 0.0
    for x in values:
        n += 1
        delta = x - mean
        mean += delta / n
        delta2 = x - mean
        m2 += delta * delta2
    if n <= 1:
        return mean, 0.0
    return mean, math.sqrt(m2 / (n - 1))


def _pure_percentile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolation quantile in pure Python (matches numpy default linear method)."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = (q / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _parse_finite_optional(raw: str) -> float | None:
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def _resolve_col_for_verify(
    requested: str | None,
    resolved_map: dict[str, Any],
    map_key: str,
    available_cols: list[str],
) -> str:
    cand = str(resolved_map.get(map_key) or requested or "").strip()
    if cand in available_cols:
        return cand
    matched, _ = _fuzzy_match_column(cand, available_cols)
    if matched:
        return matched
    raise KeyError(f"Column '{cand}' not found in dataset headers: {available_cols}")


def _resolve_col_list_for_verify(
    requested: list[str] | None,
    resolved_map: dict[str, Any],
    available_cols: list[str],
    profile: dict[str, Any],
) -> list[str]:
    raw_list = resolved_map.get("columns") or requested or _default_numeric_columns(profile)
    out: list[str] = []
    for c in raw_list:
        if c in available_cols:
            out.append(c)
        else:
            m, _ = _fuzzy_match_column(str(c), available_cols)
            if not m:
                raise KeyError(f"Column '{c}' not found in dataset headers.")
            out.append(m)
    return out


def _secondary_summary_stats(
    rows: list[dict[str, str]], cols: list[str]
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: Welford online mean/std + pure-Python sorted quantiles."""
    metrics: dict[str, float] = {}
    for col in cols:
        vals = [v for r in rows if (v := _parse_finite_optional(r.get(col, ""))) is not None]
        if not vals:
            continue
        mean_v, std_v = _welford_mean_std(vals)
        svals = sorted(vals)
        med_v = _pure_percentile(svals, 50.0)
        metrics[f"{col}.mean"] = float(mean_v)
        metrics[f"{col}.std"] = float(std_v)
        metrics[f"{col}.median"] = float(med_v)
        metrics[f"{col}.min"] = float(svals[0])
        metrics[f"{col}.max"] = float(svals[-1])
    return "welford_online_and_pure_quantiles", metrics


def _secondary_group_diff(
    rows: list[dict[str, str]], group_col: str, value_col: str
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: Welford per-group online accumulation + pure-Python ANOVA/Welch."""
    groups: dict[str, list[float]] = {}
    for r in rows:
        g = r.get(group_col, "").strip()
        v = _parse_finite_optional(r.get(value_col, ""))
        if g and v is not None:
            groups.setdefault(g, []).append(v)

    ordered = sorted(groups.keys())
    metrics: dict[str, float] = {}
    all_vals: list[float] = []
    g_means: dict[str, float] = {}
    g_vars: dict[str, float] = {}
    for g in ordered:
        vals = groups[g]
        all_vals.extend(vals)
        m, s = _welford_mean_std(vals)
        g_means[g] = m
        g_vars[g] = s * s
        metrics[f"group.{g}.mean"] = float(m)
        metrics[f"group.{g}.std"] = float(s)

    grand_mean, _ = _welford_mean_std(all_vals)
    ss_b = sum(len(groups[g]) * (g_means[g] - grand_mean) ** 2 for g in ordered)
    ss_w = sum(sum((x - g_means[g]) ** 2 for x in groups[g]) for g in ordered)
    df_b = len(ordered) - 1
    df_w = len(all_vals) - len(ordered)
    if df_b > 0 and df_w > 0 and ss_w > 0.0:
        metrics["anova_f"] = float((ss_b / df_b) / (ss_w / df_w))

    if len(ordered) == 2:
        g0, g1 = ordered[0], ordered[1]
        n0, n1 = len(groups[g0]), len(groups[g1])
        m0, m1 = g_means[g0], g_means[g1]
        v0, v1 = g_vars[g0], g_vars[g1]
        se = math.sqrt(v0 / n0 + v1 / n1)
        metrics["mean_diff"] = float(m0 - m1)
        metrics["welch_t"] = float((m0 - m1) / se)
        pooled = (((n0 - 1) * v0) + ((n1 - 1) * v1)) / max(1, n0 + n1 - 2)
        metrics["cohen_d"] = float((m0 - m1) / math.sqrt(pooled)) if pooled > 0.0 else 0.0

    return "welford_online_group_anova_welch", metrics


def _secondary_linear_regression(
    rows: list[dict[str, str]], x_col: str, y_col: str
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: SVD-based OLS via numpy.linalg.lstsq."""
    xs: list[float] = []
    ys: list[float] = []
    for r in rows:
        vx = _parse_finite_optional(r.get(x_col, ""))
        vy = _parse_finite_optional(r.get(y_col, ""))
        if vx is not None and vy is not None:
            xs.append(vx)
            ys.append(vy)
    x_arr = np.asarray(xs, dtype=np.float64)
    y_arr = np.asarray(ys, dtype=np.float64)
    design = np.column_stack([x_arr, np.ones_like(x_arr)])
    beta, _, _, _ = np.linalg.lstsq(design, y_arr, rcond=None)
    slope = float(beta[0])
    intercept = float(beta[1])
    y_hat = design @ beta
    resid = y_arr - y_hat
    rmse = float(np.sqrt(np.mean(resid ** 2)))
    mae = float(np.mean(np.abs(resid)))
    ss_res = float(np.sum(resid ** 2))
    ss_tot = float(np.sum((y_arr - np.mean(y_arr)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0.0 else 0.0
    pearson_r = float(np.corrcoef(x_arr, y_arr)[0, 1]) if ss_tot > 0.0 else 0.0
    return "numpy_linalg_lstsq_svd", {
        "slope": slope,
        "intercept": intercept,
        "r2": r2,
        "rmse": rmse,
        "mae": mae,
        "pearson_r": pearson_r,
    }


def _numpy_average_ranks(arr: np.ndarray) -> np.ndarray:
    """Compute average tie ranks via numpy unique/inverse/counts (distinct from pure loop)."""
    uniq, inverse, counts = np.unique(arr, return_inverse=True, return_counts=True)
    cum = np.cumsum(counts)
    starts = cum - counts + 1
    avg_rank_per_unique = 0.5 * (starts + cum)
    return avg_rank_per_unique[inverse].astype(np.float64)


def _standardized_dot_corr(a: np.ndarray, b: np.ndarray) -> float:
    sa = float(np.std(a, ddof=0))
    sb = float(np.std(b, ddof=0))
    if sa == 0.0 or sb == 0.0:
        raise ZeroDivisionError("Zero variance in standardized dot-product correlation.")
    za = (a - float(np.mean(a))) / sa
    zb = (b - float(np.mean(b))) / sb
    return float(np.dot(za, zb) / a.size)


def _secondary_correlation(
    rows: list[dict[str, str]], x_col: str, y_col: str
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: standardized dot product (Pearson) + numpy unique-rank (Spearman)."""
    xs: list[float] = []
    ys: list[float] = []
    for r in rows:
        vx = _parse_finite_optional(r.get(x_col, ""))
        vy = _parse_finite_optional(r.get(y_col, ""))
        if vx is not None and vy is not None:
            xs.append(vx)
            ys.append(vy)
    x_arr = np.asarray(xs, dtype=np.float64)
    y_arr = np.asarray(ys, dtype=np.float64)
    pearson_r = _standardized_dot_corr(x_arr, y_arr)
    rx = _numpy_average_ranks(x_arr)
    ry = _numpy_average_ranks(y_arr)
    spearman_rho = _standardized_dot_corr(rx, ry)
    return "standardized_dot_and_numpy_unique_ranks", {
        "pearson_r": float(pearson_r),
        "spearman_rho": float(spearman_rho),
    }


def _secondary_classification_eval(
    rows: list[dict[str, str]], y_true_col: str, y_pred_col: str
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: numpy vectorized boolean mask evaluation."""
    yt_list: list[str] = []
    yp_list: list[str] = []
    for r in rows:
        t = r.get(y_true_col, "").strip()
        p = r.get(y_pred_col, "").strip()
        if t and p:
            yt_list.append(t)
            yp_list.append(p)
    yt = np.asarray(yt_list, dtype=object)
    yp = np.asarray(yp_list, dtype=object)
    accuracy = float(np.mean(yt == yp))
    classes = np.unique(np.concatenate([yt, yp]))
    f1s: list[float] = []
    for c in classes:
        tp = int(np.sum((yt == c) & (yp == c)))
        fp = int(np.sum((yt != c) & (yp == c)))
        fn = int(np.sum((yt == c) & (yp != c)))
        denom = 2 * tp + fp + fn
        f1s.append((2.0 * tp / denom) if denom > 0 else 0.0)
    macro_f1 = float(np.mean(f1s)) if f1s else 0.0
    return "numpy_vectorized_boolean_masks", {
        "accuracy": accuracy,
        "macro_f1": macro_f1,
    }


def _secondary_regression_eval(
    rows: list[dict[str, str]], y_true_col: str, y_pred_col: str
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: numpy vectorized array residual metrics."""
    yt_list: list[float] = []
    yp_list: list[float] = []
    for r in rows:
        vt = _parse_finite_optional(r.get(y_true_col, ""))
        vp = _parse_finite_optional(r.get(y_pred_col, ""))
        if vt is not None and vp is not None:
            yt_list.append(vt)
            yp_list.append(vp)
    yt = np.asarray(yt_list, dtype=np.float64)
    yp = np.asarray(yp_list, dtype=np.float64)
    diff = yt - yp
    mse = float(np.mean(diff ** 2))
    rmse = float(np.sqrt(mse))
    mae = float(np.mean(np.abs(diff)))
    ss_res = float(np.sum(diff ** 2))
    ss_tot = float(np.sum((yt - np.mean(yt)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0.0 else 0.0
    return "numpy_vectorized_residuals", {
        "rmse": rmse,
        "mae": mae,
        "mse": mse,
        "r2": r2,
    }


def _secondary_pca_variance(
    rows: list[dict[str, str]], cols: list[str], standardize: bool = False
) -> tuple[str, dict[str, float]]:
    """Independent Algorithm B: centered matrix SVD (numpy.linalg.svd)."""
    mat: list[list[float]] = []
    for r in rows:
        parsed_row: list[float] = []
        valid = True
        for col in cols:
            v = _parse_finite_optional(r.get(col, ""))
            if v is None:
                valid = False
                break
            parsed_row.append(v)
        if valid:
            mat.append(parsed_row)
    X = np.asarray(mat, dtype=np.float64)
    n_samples, n_features = X.shape
    Xc = X - np.mean(X, axis=0)
    if standardize:
        Xc = Xc / np.std(Xc, axis=0, ddof=1)
    _, singular_values, _ = np.linalg.svd(Xc, full_matrices=False)
    eigvals = (singular_values ** 2) / float(n_samples - 1)
    total_var = float(np.sum(eigvals))
    ratios = eigvals / total_var
    cum = np.cumsum(ratios)
    metrics: dict[str, float] = {}
    for i in range(eigvals.size):
        metrics[f"pc{i + 1}_explained_variance"] = float(eigvals[i])
        metrics[f"pc{i + 1}_explained_variance_ratio"] = float(ratios[i])
    metrics["pc1_ratio"] = float(ratios[0])
    metrics["cumulative_top2_ratio"] = float(cum[min(1, eigvals.size - 1)])
    return "centered_matrix_svd", metrics


def _extract_primary_payload(primary_results: dict[str, Any]) -> tuple[dict[str, float], dict[str, Any], str]:
    """Normalize primary_results whether passed as repro_report, results.json, or flat metrics."""
    if not isinstance(primary_results, dict):
        return {}, {}, ""
    inner = primary_results.get("results") if isinstance(primary_results.get("results"), dict) else primary_results
    metrics_raw = inner.get("metrics") if isinstance(inner.get("metrics"), dict) else inner
    metrics: dict[str, float] = {}
    for k, v in metrics_raw.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            metrics[str(k)] = float(v)
    resolved_cols = inner.get("resolved_columns") if isinstance(inner.get("resolved_columns"), dict) else {}
    reported_sha = str(inner.get("dataset_sha256") or primary_results.get("dataset_sha256") or "")
    return metrics, resolved_cols, reported_sha


def dual_algorithm_verify(
    dataset_path: str | Path,
    task_spec: dict[str, Any],
    primary_results: dict[str, Any],
    *,
    strict_tol: float = 1e-8,
    minor_tol: float = 1e-4,
    table: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recompute core metrics using a mathematically independent second algorithm and compare."""
    ds_path = Path(dataset_path).resolve()
    task_type = _normalize_task_type(task_spec, allow_custom_script=False)
    table = table if table is not None else load_clean_table(ds_path)
    profile = profile if profile is not None else profile_tabular_file(ds_path, max_preview_rows=0, table=table)
    actual_sha256 = table["sha256"]
    available_cols = table["columns"]
    rows = table["rows"]

    primary_metrics, resolved_cols, reported_sha = _extract_primary_payload(primary_results)
    sha256_matched = (not reported_sha) or (reported_sha == actual_sha256)

    primary_algo_map = {
        "summary_stats": "numpy_mean_std_percentile",
        "group_diff": "numpy_group_anova_welch",
        "linear_regression": "centered_analytical_ols",
        "correlation": "direct_covariance_and_pure_average_ranks",
        "classification_eval": "confusion_matrix_loop_accumulation",
        "regression_eval": "explicit_python_residual_loop",
        "pca_variance": "covariance_matrix_eigh",
    }

    if task_type == "summary_stats":
        cols = _resolve_col_list_for_verify(task_spec.get("columns"), resolved_cols, available_cols, profile)
        sec_algo, sec_metrics = _secondary_summary_stats(rows, cols)
    elif task_type == "group_diff":
        g_col = _resolve_col_for_verify(task_spec.get("group_col"), resolved_cols, "group_col", available_cols)
        v_col = _resolve_col_for_verify(task_spec.get("value_col"), resolved_cols, "value_col", available_cols)
        sec_algo, sec_metrics = _secondary_group_diff(rows, g_col, v_col)
    elif task_type == "linear_regression":
        x_col = _resolve_col_for_verify(task_spec.get("x_col"), resolved_cols, "x_col", available_cols)
        y_col = _resolve_col_for_verify(task_spec.get("y_col"), resolved_cols, "y_col", available_cols)
        sec_algo, sec_metrics = _secondary_linear_regression(rows, x_col, y_col)
    elif task_type == "correlation":
        x_col = _resolve_col_for_verify(task_spec.get("x_col"), resolved_cols, "x_col", available_cols)
        y_col = _resolve_col_for_verify(task_spec.get("y_col"), resolved_cols, "y_col", available_cols)
        sec_algo, sec_metrics = _secondary_correlation(rows, x_col, y_col)
    elif task_type == "classification_eval":
        t_col = _resolve_col_for_verify(task_spec.get("y_true_col"), resolved_cols, "y_true_col", available_cols)
        p_col = _resolve_col_for_verify(task_spec.get("y_pred_col"), resolved_cols, "y_pred_col", available_cols)
        sec_algo, sec_metrics = _secondary_classification_eval(rows, t_col, p_col)
    elif task_type == "regression_eval":
        t_col = _resolve_col_for_verify(task_spec.get("y_true_col"), resolved_cols, "y_true_col", available_cols)
        p_col = _resolve_col_for_verify(task_spec.get("y_pred_col"), resolved_cols, "y_pred_col", available_cols)
        sec_algo, sec_metrics = _secondary_regression_eval(rows, t_col, p_col)
    elif task_type == "pca_variance":
        cols = _resolve_col_list_for_verify(task_spec.get("columns"), resolved_cols, available_cols, profile)
        sec_algo, sec_metrics = _secondary_pca_variance(
            rows, cols, standardize=bool(task_spec.get("standardize", False))
        )
    else:
        raise ValueError(f"Dual-algorithm verification requires a standard analytical task_type, not '{task_type}'.")

    comparison: list[dict[str, Any]] = []
    max_abs_diff = 0.0
    max_rel_diff = 0.0
    statuses: list[str] = []

    for metric_name, sec_val in sec_metrics.items():
        if metric_name not in primary_metrics:
            comparison.append(
                {
                    "metric": metric_name,
                    "primary": None,
                    "secondary": sec_val,
                    "abs_diff": None,
                    "rel_diff": None,
                    "status": "mismatch",
                    "note": "Missing from primary_results",
                }
            )
            statuses.append("mismatch")
            continue

        prim_val = primary_metrics[metric_name]
        if math.isnan(prim_val) or math.isinf(prim_val) or math.isnan(sec_val) or math.isinf(sec_val):
            comparison.append(
                {
                    "metric": metric_name,
                    "primary": None if (math.isnan(prim_val) or math.isinf(prim_val)) else prim_val,
                    "secondary": None if (math.isnan(sec_val) or math.isinf(sec_val)) else sec_val,
                    "abs_diff": None,
                    "rel_diff": None,
                    "status": "mismatch",
                    "note": "Non-finite metric value",
                }
            )
            statuses.append("mismatch")
            continue

        abs_diff = abs(prim_val - sec_val)
        denom = max(abs(prim_val), abs(sec_val), 1e-15)
        rel_diff = abs_diff / denom
        max_abs_diff = max(max_abs_diff, abs_diff)
        max_rel_diff = max(max_rel_diff, rel_diff)

        if abs_diff < strict_tol or rel_diff < strict_tol:
            m_status = "verified_match"
        elif abs_diff < minor_tol or rel_diff < minor_tol:
            m_status = "minor_drift"
        else:
            m_status = "mismatch"
        statuses.append(m_status)
        comparison.append(
            {
                "metric": metric_name,
                "primary": prim_val,
                "secondary": sec_val,
                "abs_diff": abs_diff,
                "rel_diff": rel_diff,
                "status": m_status,
            }
        )

    if not sha256_matched or not comparison or "mismatch" in statuses:
        verdict = "mismatch"
    elif "minor_drift" in statuses:
        verdict = "minor_drift"
    else:
        verdict = "verified_match"

    return {
        "task_type": task_type,
        "verdict": verdict,
        "primary_algorithm": primary_algo_map.get(task_type, "primary"),
        "secondary_algorithm": sec_algo,
        "dataset_sha256": actual_sha256,
        "sha256_matched": sha256_matched,
        "strict_tolerance": strict_tol,
        "max_abs_diff": max_abs_diff,
        "max_rel_diff": max_rel_diff,
        "metrics_comparison": comparison,
        "secondary_metrics": sec_metrics,
    }


def run_and_verify_repro(
    dataset_path: str | Path,
    task_spec: dict[str, Any],
    *,
    max_repairs: int = 3,
    timeout_sec: float = 30.0,
    work_dir: str | Path | None = None,
    llm_repair_fn: Callable[[str, dict[str, Any], dict[str, Any]], str | None] | None = None,
    allow_custom_script: bool = False,
    profile: dict[str, Any] | None = None,
    table: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience end-to-end runner: profile + self-healing execution + dual-algorithm verification."""
    ds_path = Path(dataset_path).resolve()
    if not ds_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {ds_path}")
    _normalize_task_type(task_spec, allow_custom_script=allow_custom_script)
    loaded_table = table if table is not None else load_clean_table(ds_path)
    resolved_profile = (
        profile
        if profile is not None
        else profile_tabular_file(ds_path, max_preview_rows=10, table=loaded_table)
    )
    report = run_self_healing_repro(
        ds_path,
        task_spec,
        max_repairs=max_repairs,
        timeout_sec=timeout_sec,
        work_dir=work_dir,
        llm_repair_fn=llm_repair_fn,
        allow_custom_script=allow_custom_script,
        profile=resolved_profile,
    )
    report["profile"] = resolved_profile
    task_type = report["task_type"]
    if report["passed"] and task_type != "custom_script":
        report["dual_verification"] = dual_algorithm_verify(
            ds_path,
            task_spec,
            report,
            table=loaded_table,
            profile=resolved_profile,
        )
    else:
        report["dual_verification"] = None
    return report


# ---------------------------------------------------------------------------
# 4. Hypothesis Evidence Writeback Closure
# ---------------------------------------------------------------------------

def _lookup_metric(metrics: dict[str, Any], metric_key: str) -> float | None:
    if metric_key in metrics:
        val = metrics[metric_key]
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
            return float(val)
    # Dotted nested lookup fallback
    cur: Any = metrics
    for part in metric_key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    if isinstance(cur, (int, float)) and not isinstance(cur, bool) and math.isfinite(float(cur)):
        return float(cur)
    return None


def _evaluate_single_rule(metrics: dict[str, Any], rule: dict[str, Any]) -> dict[str, Any]:
    metric_key = str(rule.get("metric") or "").strip()
    if not metric_key:
        return {"metric": "", "passed": None, "reason": "Rule missing 'metric' key."}

    observed = _lookup_metric(metrics, metric_key)
    if observed is None:
        return {
            "metric": metric_key,
            "observed": None,
            "passed": None,
            "reason": f"Metric '{metric_key}' not found or non-finite in reproduction results.",
        }

    op = str(rule.get("op") or "").strip().lower()
    if not op:
        if "tol" in rule or "tolerance" in rule:
            op = "abs_diff_le"
        elif "min" in rule:
            op = ">="
        elif "max" in rule:
            op = "<="
        else:
            op = ">="

    target = rule.get("target")
    if target is None:
        target = rule.get("min", rule.get("max", rule.get("value")))
    if target is None:
        return {
            "metric": metric_key,
            "observed": observed,
            "passed": None,
            "reason": f"Rule for '{metric_key}' missing numeric target.",
        }
    target_f = float(target)

    if op in {">=", "gte"}:
        ok = observed >= target_f
        expr = f"{metric_key}={observed:.6g} >= {target_f:.6g}"
    elif op in {">", "gt"}:
        ok = observed > target_f
        expr = f"{metric_key}={observed:.6g} > {target_f:.6g}"
    elif op in {"<=", "lte"}:
        ok = observed <= target_f
        expr = f"{metric_key}={observed:.6g} <= {target_f:.6g}"
    elif op in {"<", "lt"}:
        ok = observed < target_f
        expr = f"{metric_key}={observed:.6g} < {target_f:.6g}"
    elif op in {"==", "eq"}:
        tol = float(rule.get("tol", rule.get("tolerance", 1e-9)))
        ok = abs(observed - target_f) <= tol
        expr = f"|{metric_key}({observed:.6g}) - {target_f:.6g}| <= {tol:.6g}"
    elif op in {"abs_diff_le", "approx"}:
        tol = float(rule.get("tol", rule.get("tolerance", 1e-6)))
        ok = abs(observed - target_f) <= tol
        expr = f"|{metric_key}({observed:.6g}) - {target_f:.6g}| <= {tol:.6g}"
    else:
        return {
            "metric": metric_key,
            "observed": observed,
            "passed": None,
            "reason": f"Unsupported threshold operator '{op}'.",
        }

    return {
        "metric": metric_key,
        "op": op,
        "target": target_f,
        "observed": observed,
        "passed": ok,
        "expression": expr,
    }


def writeback_repro_to_hypothesis(
    project_id: str,
    hypothesis_id: str,
    repro_report: dict[str, Any],
    *,
    threshold_rule: dict[str, Any] | list[dict[str, Any]] | None = None,
    storage_mod: Any = None,
) -> dict[str, Any]:
    """Evaluate quantitative falsification thresholds and persist empirical evidence to a hypothesis card.

    Safety invariants:
    - If replication failed (status not in {'passed', 'repaired_and_passed'}) OR
      dual-algorithm verification verdict is 'mismatch', the hypothesis is NEVER
      marked 'validated'; it is strictly downgraded to 'inconclusive' with explicit warnings.
    - Persists via storage.update_research_hypothesis using the Round 4
      `empirical_evidence` schema in both `review_history` and `falsification_test.evidence_records`.
    """
    if storage_mod is None:
        from .. import storage as default_storage

        st = default_storage
    else:
        st = storage_mod

    existing = st.get_research_hypothesis(project_id, hypothesis_id)
    if not existing:
        raise ValueError(f"Hypothesis '{hypothesis_id}' not found in project '{project_id}'.")

    repro_status = str(repro_report.get("status") or "failed").strip().lower()
    repro_passed = repro_status in {"passed", "repaired_and_passed"}

    dual_verify = repro_report.get("dual_verification") or repro_report.get("dual_verify") or {}
    dual_verdict = str(dual_verify.get("verdict") or "not_run").strip().lower()
    dataset_sha256 = str(
        repro_report.get("dataset_sha256")
        or dual_verify.get("dataset_sha256")
        or (repro_report.get("results") or {}).get("dataset_sha256")
        or ""
    )
    repair_attempts = int(repro_report.get("repair_attempts") or 0)

    raw_metrics = (
        repro_report.get("metrics")
        or (repro_report.get("results") or {}).get("metrics")
        or {}
    )
    metrics = dict(raw_metrics) if isinstance(raw_metrics, dict) else {}

    warnings: list[str] = []
    forced_downgrade = False
    threshold_eval: list[dict[str, Any]] = []

    # Normalize rules list
    rules_list: list[dict[str, Any]] = []
    if isinstance(threshold_rule, list):
        rules_list = [r for r in threshold_rule if isinstance(r, dict)]
    elif isinstance(threshold_rule, dict):
        if isinstance(threshold_rule.get("rules"), list):
            rules_list = [r for r in threshold_rule["rules"] if isinstance(r, dict)]
        elif threshold_rule.get("metric"):
            rules_list = [threshold_rule]

    if not repro_passed:
        verdict = "inconclusive"
        forced_downgrade = True
        warnings.append(
            f"Replication execution failed (status='{repro_status}'); "
            "hypothesis cannot be marked 'validated' and is set to 'inconclusive'."
        )
    elif dual_verdict == "mismatch":
        verdict = "inconclusive"
        forced_downgrade = True
        warnings.append(
            "Dual-algorithm cross-verification detected 'mismatch'; "
            "hypothesis cannot be marked 'validated' and is downgraded to 'inconclusive'."
        )
    elif not rules_list:
        verdict = "inconclusive"
        warnings.append("No quantitative falsification threshold_rule supplied; marked 'inconclusive'.")
    else:
        for rule in rules_list:
            threshold_eval.append(_evaluate_single_rule(metrics, rule))
        if any(item.get("passed") is None for item in threshold_eval):
            verdict = "inconclusive"
            warnings.append("One or more threshold metrics were missing or non-finite; marked 'inconclusive'.")
        elif all(item.get("passed") is True for item in threshold_eval):
            verdict = "validated"
        else:
            verdict = "falsified"

    if dual_verdict == "minor_drift":
        warnings.append("Dual-algorithm verification showed minor numerical drift (<1e-4).")

    # Build concise auditable summary
    summary_parts = [
        f"Self-healing replication ({repro_report.get('task_type', 'unknown')}): status={repro_status}",
        f"repair_attempts={repair_attempts}",
        f"dual_verify={dual_verdict}",
    ]
    if dataset_sha256:
        summary_parts.append(f"sha256={dataset_sha256[:12]}")
    if threshold_eval:
        exprs = [e.get("expression") or e.get("reason") or "" for e in threshold_eval]
        summary_parts.append("thresholds=[" + "; ".join(x for x in exprs if x) + "]")
    if warnings:
        summary_parts.append("warnings=" + " | ".join(warnings))
    summary = "; ".join(summary_parts)[:2000]

    record: dict[str, Any] = {
        "kind": "empirical_evidence",
        "verdict": verdict,
        "summary": summary,
        "metrics": metrics,
        "dataset_sha256": dataset_sha256,
        "dual_verify_verdict": dual_verdict,
        "repair_attempts": repair_attempts,
        "repro_status": repro_status,
        "threshold_evaluation": threshold_eval,
        "warnings": warnings,
        "recorded_at": time.time(),
    }

    history = list(existing.get("review_history") or [])
    history.append(record)
    ftest = dict(existing.get("falsification_test") or {})
    ev_records = list(ftest.get("evidence_records") or [])
    ev_records.append(record)
    ftest["evidence_records"] = ev_records
    ftest["latest_verdict"] = verdict
    ftest["latest_dataset_sha256"] = dataset_sha256
    ftest["latest_dual_verify_verdict"] = dual_verdict

    updated = st.update_research_hypothesis(
        project_id,
        hypothesis_id,
        status=verdict,
        review_history=history,
        falsification_test=ftest,
    )

    return {
        "ok": True,
        "project_id": project_id,
        "hypothesis_id": hypothesis_id,
        "verdict": verdict,
        "forced_downgrade": forced_downgrade,
        "warnings": warnings,
        "threshold_evaluation": threshold_eval,
        "recorded_evidence": record,
        "hypothesis": updated,
    }
