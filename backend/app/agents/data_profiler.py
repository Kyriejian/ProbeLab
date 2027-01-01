"""Universal scientific tabular dataset profiler (stdlib + numpy only).

Supports robust encoding and delimiter detection, instrument metadata/comment
header stripping, column type inference, physical unit extraction, IQR outlier
detection, SHA-256 data fingerprinting, quality diagnostics, and automatic
analysis task recommendations.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

# Recognized missing / non-numeric sentinel tokens in scientific tables
_STANDARD_MISSING_TOKENS = frozenset(
    {
        "",
        "na",
        "n/a",
        "nan",
        "null",
        "none",
        "nil",
        "missing",
        "-",
        "--",
        "---",
        "#n/a",
        "#na",
    }
)

_DIRTY_SENTINEL_TOKENS = frozenset(
    {
        "n/d",
        "nd",
        "n.d.",
        "<lod",
        "<loq",
        "bdl",
        "blq",
        "below_lod",
        "below lod",
        "#value!",
        "#div/0!",
        "#ref!",
        "err",
        "error",
    }
)

_NON_FINITE_TOKENS = frozenset(
    {
        "nan",
        "+nan",
        "-nan",
        "inf",
        "+inf",
        "-inf",
        "infinity",
        "+infinity",
        "-infinity",
    }
)

_ID_NAME_RE = re.compile(
    r"^(?:id|row_?id|sample_?id|record_?id|subject_?id|patient_?id|case_?id|"
    r"index|idx|uid|uuid|code|编号|序号|样本编号|样品编号|受试者编号)$",
    re.IGNORECASE,
)

_METADATA_PREFIX_RE = re.compile(
    r"^(?:metadata|instrument|operator|analyst|date|time\s*stamp|notes?|comment|"
    r"sample\s*info|experiment|method|units?|header|version|software|device|"
    r"仪器|操作员|日期|备注|元数据|样品信息)\s*[:：]",
    re.IGNORECASE,
)

_SEP_DIRECTIVE_RE = re.compile(r"^sep\s*=\s*([,;\t|])$", re.IGNORECASE)

# Column unit patterns:
# 1) "Time (min)" or "温度（℃）"
_PAREN_UNIT_RE = re.compile(r"^\s*(.+?)\s*[\(（]\s*([^()（）]+?)\s*[\)）]\s*$")
# 2) "2theta [deg]" or "Wavelength 【nm】"
_BRACKET_UNIT_RE = re.compile(r"^\s*(.+?)\s*[\[【]\s*([^\[\]【】]+?)\s*[\]】]\s*$")
# 3) "Conc / mg·L-1" or "Rate / s^-1" (requires spaces around slash to avoid "y_true/y_pred")
_SLASH_UNIT_RE = re.compile(r"^\s*(.+?)\s+/\s+(.+?)\s*$")

_TIME_COL_RE = re.compile(
    r"(?:^|[_\s\-])(?:time|t|elapsed|duration|reaction_?time|min|sec|hour|day|时间)(?:$|[_\s\-])",
    re.IGNORECASE,
)
_KINETICS_Y_RE = re.compile(
    r"(?:conc|concentration|c_?t|c/c0|c0|absorbance|abs|intensity|yield|conversion|degradation|removal|rate|浓度|降解|吸光度|转化率)",
    re.IGNORECASE,
)
_TRUE_LABEL_RE = re.compile(
    r"(?:^|[_\s\-])(?:y_?true|true|actual|target|ground_?truth|observed|measured|gold|label|y_?obs|真实值|实测值|标签)(?:$|[_\s\-])",
    re.IGNORECASE,
)
_PRED_LABEL_RE = re.compile(
    r"(?:^|[_\s\-])(?:y_?pred|pred|predicted|prediction|forecast|estimated|y_?hat|yhat|预测值|预测)(?:$|[_\s\-])",
    re.IGNORECASE,
)

_ENCODINGS_TO_TRY = ("utf-8", "gbk", "gb18030", "latin-1")
MAX_TABULAR_FILE_BYTES = 25 * 1024 * 1024


def compute_file_sha256(file_path: str | Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    path = Path(file_path)
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_encoding(raw_bytes: bytes) -> tuple[str, str]:
    """Decode raw bytes using robust scientific CSV/TSV encoding fallback order.

    Returns (encoding_name, decoded_text).
    """
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", raw_bytes.decode("utf-8-sig")

    for enc in _ENCODINGS_TO_TRY:
        try:
            text = raw_bytes.decode(enc)
            return enc, text
        except UnicodeDecodeError:
            continue

    return "latin-1", raw_bytes.decode("latin-1", errors="replace")


def parse_column_header_unit(raw_header: str) -> dict[str, str]:
    """Extract clean variable name and physical unit from a column header.

    Examples:
        "Time (min)"      -> {"raw": "Time (min)", "name": "Time", "unit": "min"}
        "2theta [deg]"    -> {"raw": "2theta [deg]", "name": "2theta", "unit": "deg"}
        "Conc / mg·L-1"   -> {"raw": "Conc / mg·L-1", "name": "Conc", "unit": "mg·L-1"}
    """
    raw = str(raw_header or "").strip()
    if not raw:
        return {"raw": "", "name": "", "unit": ""}

    for pattern in (_PAREN_UNIT_RE, _BRACKET_UNIT_RE, _SLASH_UNIT_RE):
        m = pattern.match(raw)
        if m:
            name = m.group(1).strip()
            unit = m.group(2).strip()
            if name and unit:
                return {"raw": raw, "name": name, "unit": unit}

    return {"raw": raw, "name": raw, "unit": ""}


def _split_line(line: str, delimiter: str) -> list[str]:
    if delimiter == "whitespace":
        return [tok.strip() for tok in re.split(r"\s+", line.strip()) if tok.strip()]
    reader = csv.reader(io.StringIO(line), delimiter=delimiter)
    try:
        return next(reader)
    except StopIteration:
        return []


def _score_delimiter(sample_lines: list[str], delimiter: str) -> tuple[float, int, float]:
    counts: list[int] = []
    for line in sample_lines:
        row = _split_line(line, delimiter)
        counts.append(len(row))
    if not counts:
        return (0.0, 0, 0.0)
    freq = Counter(counts)
    mode_count, mode_hits = freq.most_common(1)[0]
    if mode_count < 2:
        return (0.0, mode_count, 0.0)
    consistency = mode_hits / len(counts)
    # Prefer consistent multi-column splits where header matches data row width
    header_match = 1.0 if counts[0] == mode_count else 0.5
    score = consistency * 100.0 * header_match + min(mode_count, 20) * 0.5
    return (score, mode_count, consistency)


def _detect_delimiter_from_lines(data_lines: list[str]) -> str:
    sample = [ln for ln in data_lines if ln.strip()][:30]
    if not sample:
        return ","

    # Priority tie-break order: comma > tab > semicolon > pipe > whitespace
    candidates = [",", "\t", ";", "|", "whitespace"]
    best_delim = ","
    best_score = -1.0
    for idx, delim in enumerate(candidates):
        score, mode_cols, consistency = _score_delimiter(sample, delim)
        if mode_cols < 2:
            continue
        # Slight tie-break bonus for standard CSV/TSV delimiters over whitespace
        tie_bonus = (len(candidates) - idx) * 0.05
        if delim == "whitespace":
            # Penalize whitespace slightly when explicit delimiters exist, because
            # column headers like "Time (min)" contain spaces.
            score -= 8.0
        total = score + tie_bonus
        if total > best_score:
            best_score = total
            best_delim = delim

    return best_delim


def detect_comment_lines_and_delimiter(lines: list[str]) -> tuple[list[str], int, str]:
    """Identify leading instrument comments/metadata lines, header index, and delimiter."""
    comment_lines: list[str] = []
    explicit_sep: str | None = None
    idx = 0
    n = len(lines)

    while idx < n:
        stripped = lines[idx].strip()
        if not stripped:
            idx += 1
            continue
        sep_match = _SEP_DIRECTIVE_RE.match(stripped)
        if sep_match:
            explicit_sep = sep_match.group(1)
            comment_lines.append(lines[idx])
            idx += 1
            continue
        if stripped.startswith(("#", "//", "%")):
            comment_lines.append(lines[idx])
            idx += 1
            continue
        if _METADATA_PREFIX_RE.match(stripped):
            comment_lines.append(lines[idx])
            idx += 1
            continue
        break

    remaining = [ln for ln in lines[idx:] if ln.strip()]
    delimiter = explicit_sep or _detect_delimiter_from_lines(remaining)

    # Secondary check: catch extra single-column preamble lines (e.g., "Key: Value")
    # whose column count under the detected delimiter is strictly smaller than the
    # consistent multi-column table below.
    if remaining and idx < n:
        probe = remaining[:20]
        if len(probe) >= 3:
            body_widths = [len(_split_line(ln, delimiter)) for ln in probe[1:]]
            body_mode = Counter(body_widths).most_common(1)[0][0]
            while idx < n:
                stripped = lines[idx].strip()
                if not stripped:
                    idx += 1
                    continue
                row_width = len(_split_line(stripped, delimiter))
                if body_mode >= 2 and row_width == 1 and (":" in stripped or "：" in stripped):
                    comment_lines.append(lines[idx])
                    idx += 1
                    continue
                break

    return comment_lines, idx, delimiter


def _parse_float_strict(value: str) -> tuple[bool, float | None, str]:
    """Classify a single cell string for numeric parsing.

    Returns (is_finite_float, value_or_none, kind) where kind is one of:
    'finite', 'empty', 'missing_token', 'nan', 'inf', 'dirty'.
    """
    s = value.strip()
    if not s:
        return False, None, "empty"
    low = s.lower()
    if low in _NON_FINITE_TOKENS:
        if "nan" in low:
            return False, None, "nan"
        return False, None, "inf"
    if low in _DIRTY_SENTINEL_TOKENS:
        return False, None, "dirty"
    if low in _STANDARD_MISSING_TOKENS:
        return False, None, "missing_token"

    # Reject inequality censored values like "<0.05", ">100" as dirty numeric tokens
    if s[0] in ("<", ">", "~", "≈"):
        return False, None, "dirty"

    try:
        v = float(s)
    except ValueError:
        return False, None, "dirty"

    if math.isnan(v):
        return False, None, "nan"
    if math.isinf(v):
        return False, None, "inf"
    return True, v, "finite"


def _safe_float(val: float | np.floating[Any] | None) -> float | None:
    if val is None:
        return None
    f = float(val)
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def load_clean_table(
    file_path: str | Path,
    *,
    max_file_bytes: int | None = None,
) -> dict[str, Any]:
    """Load a scientific CSV/TSV/delimited file with auto encoding, delimiter, and comment handling."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {path}")

    limit = MAX_TABULAR_FILE_BYTES if max_file_bytes is None else int(max_file_bytes)
    file_size = path.stat().st_size
    if limit > 0 and file_size > limit:
        raise ValueError(
            f"Dataset file size ({file_size} bytes) exceeds limit ({limit} bytes)."
        )

    raw_bytes = path.read_bytes()
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    encoding, text = detect_encoding(raw_bytes)
    lines = text.splitlines()

    comment_lines, header_idx, delimiter = detect_comment_lines_and_delimiter(lines)
    data_lines = [ln for ln in lines[header_idx:] if ln.strip() and not ln.lstrip().startswith("#")]

    if not data_lines:
        return {
            "file_path": str(path.resolve()),
            "file_name": path.name,
            "file_size_bytes": len(raw_bytes),
            "sha256": sha256_hex,
            "encoding": encoding,
            "delimiter": delimiter,
            "comment_lines": comment_lines,
            "header_line_index": header_idx,
            "columns": [],
            "raw_columns": [],
            "column_units": {},
            "rows": [],
            "n_rows": 0,
            "n_cols": 0,
            "ragged_row_count": 0,
        }

    if delimiter == "whitespace":
        parsed_rows = [_split_line(ln, "whitespace") for ln in data_lines]
    else:
        reader = csv.reader(io.StringIO("\n".join(data_lines)), delimiter=delimiter)
        parsed_rows = [row for row in reader if any(cell.strip() for cell in row)]

    if not parsed_rows:
        return {
            "file_path": str(path.resolve()),
            "file_name": path.name,
            "file_size_bytes": len(raw_bytes),
            "sha256": sha256_hex,
            "encoding": encoding,
            "delimiter": delimiter,
            "comment_lines": comment_lines,
            "header_line_index": header_idx,
            "columns": [],
            "raw_columns": [],
            "column_units": {},
            "rows": [],
            "n_rows": 0,
            "n_cols": 0,
            "ragged_row_count": 0,
        }

    raw_headers = [cell.strip() for cell in parsed_rows[0]]
    # Ensure non-empty unique column names while keeping raw_headers intact
    seen_counts: dict[str, int] = {}
    columns: list[str] = []
    for i, h in enumerate(raw_headers):
        base = h if h else f"col_{i + 1}"
        if base in seen_counts:
            seen_counts[base] += 1
            col_name = f"{base}_{seen_counts[base]}"
        else:
            seen_counts[base] = 1
            col_name = base
        columns.append(col_name)

    n_cols = len(columns)
    rows: list[dict[str, str]] = []
    ragged_row_count = 0

    for raw_row in parsed_rows[1:]:
        if len(raw_row) != n_cols:
            ragged_row_count += 1
        row_dict: dict[str, str] = {}
        for i, col in enumerate(columns):
            val = raw_row[i].strip() if i < len(raw_row) else ""
            row_dict[col] = val
        rows.append(row_dict)

    column_units = {col: parse_column_header_unit(col) for col in columns}

    return {
        "file_path": str(path.resolve()),
        "file_name": path.name,
        "file_size_bytes": len(raw_bytes),
        "sha256": sha256_hex,
        "encoding": encoding,
        "delimiter": delimiter,
        "comment_lines": comment_lines,
        "header_line_index": header_idx,
        "columns": columns,
        "raw_columns": raw_headers,
        "column_units": column_units,
        "rows": rows,
        "n_rows": len(rows),
        "n_cols": n_cols,
        "ragged_row_count": ragged_row_count,
    }


def _profile_column(col_name: str, values: list[str], unit_info: dict[str, str]) -> dict[str, Any]:
    n_total = len(values)
    finite_vals: list[float] = []
    finite_indices: list[int] = []
    empty_count = 0
    missing_token_count = 0
    nan_count = 0
    inf_count = 0
    dirty_tokens: list[str] = []
    dirty_indices: list[int] = []
    non_empty_strings: list[str] = []

    for idx, raw in enumerate(values):
        s = raw.strip()
        if s:
            non_empty_strings.append(s)
        ok, num, kind = _parse_float_strict(s)
        if ok and num is not None:
            finite_vals.append(num)
            finite_indices.append(idx)
        elif kind == "empty":
            empty_count += 1
        elif kind == "missing_token":
            missing_token_count += 1
            dirty_tokens.append(s)
            dirty_indices.append(idx)
        elif kind == "nan":
            nan_count += 1
            dirty_tokens.append(s)
            dirty_indices.append(idx)
        elif kind == "inf":
            inf_count += 1
            dirty_tokens.append(s)
            dirty_indices.append(idx)
        else:
            dirty_tokens.append(s)
            dirty_indices.append(idx)

    non_empty_count = len(non_empty_strings)
    missing_count = empty_count + missing_token_count + nan_count
    missing_rate = (missing_count / n_total) if n_total > 0 else 0.0

    # Decide if column is numeric, id_like, categorical, or text
    is_id_name = bool(_ID_NAME_RE.match(unit_info.get("name") or col_name))
    unique_non_empty = len(set(non_empty_strings))
    uniqueness_ratio = (unique_non_empty / non_empty_count) if non_empty_count > 0 else 0.0

    # Count tokens that are strictly non-sentinel arbitrary text
    non_sentinel_dirty = [
        tok for tok in dirty_tokens
        if tok.lower() not in _STANDARD_MISSING_TOKENS
        and tok.lower() not in _DIRTY_SENTINEL_TOKENS
        and tok.lower() not in _NON_FINITE_TOKENS
        and not (tok and tok[0] in ("<", ">", "~", "≈"))
    ]
    numeric_candidate = (
        len(finite_vals) > 0
        and non_empty_count > 0
        and (
            (len(finite_vals) / non_empty_count) >= 0.6
            or (
                (len(finite_vals) / non_empty_count) >= 0.5
                and len(non_sentinel_dirty) == 0
            )
        )
    )

    all_int_like = bool(finite_vals) and all(float(v).is_integer() for v in finite_vals)

    if non_empty_count == 0:
        inferred_type = "text"
    elif is_id_name and unique_non_empty == non_empty_count and non_empty_count >= 2:
        inferred_type = "id_like"
    elif numeric_candidate:
        if is_id_name and all_int_like and uniqueness_ratio >= 0.95:
            inferred_type = "id_like"
        else:
            inferred_type = "numeric"
    else:
        max_len = max((len(s) for s in non_empty_strings), default=0)
        has_spaces = any(" " in s for s in non_empty_strings)
        if (
            (is_id_name and uniqueness_ratio >= 0.9)
            or (
                non_empty_count >= 5
                and uniqueness_ratio >= 0.95
                and max_len <= 32
                and not has_spaces
                and any(ch.isdigit() for s in non_empty_strings for ch in s)
            )
        ):
            inferred_type = "id_like"
        elif unique_non_empty <= 20 or (non_empty_count > 0 and uniqueness_ratio <= 0.35):
            inferred_type = "categorical"
        else:
            inferred_type = "text"

    profile: dict[str, Any] = {
        "column": col_name,
        "name": unit_info.get("name") or col_name,
        "unit": unit_info.get("unit") or "",
        "type": inferred_type,
        "count": n_total,
        "non_empty_count": non_empty_count,
        "missing_count": missing_count,
        "missing_rate": round(missing_rate, 6),
        "nan_count": nan_count,
        "inf_count": inf_count,
        "unique_count": unique_non_empty,
        "is_empty": non_empty_count == 0,
    }

    if inferred_type == "numeric" and finite_vals:
        arr = np.asarray(finite_vals, dtype=np.float64)
        n_valid = int(arr.size)
        q1 = float(np.percentile(arr, 25))
        median = float(np.percentile(arr, 50))
        q3 = float(np.percentile(arr, 75))
        iqr = q3 - q1
        mean_val = float(np.mean(arr))
        std_val = float(np.std(arr, ddof=1)) if n_valid > 1 else 0.0
        min_val = float(np.min(arr))
        max_val = float(np.max(arr))

        outlier_indices: list[int] = []
        outlier_values: list[float] = []
        lower_fence = q1 - 1.5 * iqr
        upper_fence = q3 + 1.5 * iqr
        if n_valid >= 4 and iqr > 0.0:
            for row_idx, val in zip(finite_indices, finite_vals):
                if val < lower_fence or val > upper_fence:
                    outlier_indices.append(row_idx)
                    outlier_values.append(val)

        # In numeric columns, treat dirty strings + missing tokens + inf as unparseable values
        total_missing_for_numeric = n_total - n_valid
        profile.update(
            {
                "valid_numeric_count": n_valid,
                "missing_count": total_missing_for_numeric,
                "missing_rate": round(total_missing_for_numeric / n_total, 6) if n_total > 0 else 0.0,
                "dirty_value_count": len(dirty_indices),
                "dirty_values": sorted(set(dirty_tokens))[:12],
                "dirty_row_indices": dirty_indices[:50],
                "mean": _safe_float(mean_val),
                "std": _safe_float(std_val),
                "median": _safe_float(median),
                "q1": _safe_float(q1),
                "q3": _safe_float(q3),
                "iqr": _safe_float(iqr),
                "min": _safe_float(min_val),
                "max": _safe_float(max_val),
                "iqr_bounds": [_safe_float(lower_fence), _safe_float(upper_fence)],
                "outlier_count": len(outlier_indices),
                "outlier_indices": outlier_indices,
                "outlier_values": outlier_values[:20],
            }
        )
    else:
        top_counts = Counter(non_empty_strings).most_common(10)
        profile.update(
            {
                "top_values": [{"value": v, "count": c} for v, c in top_counts],
                "dirty_value_count": 0,
                "dirty_values": [],
                "dirty_row_indices": [],
                "outlier_count": 0,
                "outlier_indices": [],
            }
        )

    return profile


def _recommend_analyses(
    col_profiles: list[dict[str, Any]],
    rows: list[dict[str, str]],
) -> list[dict[str, Any]]:
    recommendations: list[dict[str, Any]] = []
    numeric_cols = [c for c in col_profiles if c["type"] == "numeric" and (c.get("valid_numeric_count") or 0) >= 2]
    cat_cols = [c for c in col_profiles if c["type"] == "categorical" and 2 <= c["unique_count"] <= 20]
    n_rows = len(rows)

    # 1. Classification vs Regression evaluation pair detection (y_true / y_pred)
    true_candidates = [c for c in col_profiles if _TRUE_LABEL_RE.search(c["name"]) or _TRUE_LABEL_RE.search(c["column"])]
    pred_candidates = [c for c in col_profiles if _PRED_LABEL_RE.search(c["name"]) or _PRED_LABEL_RE.search(c["column"])]
    if true_candidates and pred_candidates:
        t_col = true_candidates[0]
        p_col = pred_candidates[0]
        if t_col["column"] != p_col["column"]:
            both_numeric = t_col["type"] == "numeric" and p_col["type"] == "numeric"
            low_card_discrete = (
                t_col["type"] == "categorical"
                or p_col["type"] == "categorical"
                or (
                    both_numeric
                    and t_col["unique_count"] <= 10
                    and p_col["unique_count"] <= 10
                    and all(
                        float(r[t_col["column"]]).is_integer()
                        for r in rows
                        if _parse_float_strict(r[t_col["column"]])[0]
                    )
                )
            )
            if low_card_discrete:
                recommendations.append(
                    {
                        "task_type": "classification_metrics",
                        "repro_task_type": "classification_eval",
                        "confidence": "high",
                        "reason": f"Detected ground-truth/prediction label pair ({t_col['column']} vs {p_col['column']}).",
                        "suggested_spec": {
                            "task_type": "classification_eval",
                            "y_true_col": t_col["column"],
                            "y_pred_col": p_col["column"],
                        },
                    }
                )
            elif both_numeric:
                recommendations.append(
                    {
                        "task_type": "regression_metrics",
                        "repro_task_type": "regression_eval",
                        "confidence": "high",
                        "reason": f"Detected continuous observed/predicted pair ({t_col['column']} vs {p_col['column']}).",
                        "suggested_spec": {
                            "task_type": "regression_eval",
                            "y_true_col": t_col["column"],
                            "y_pred_col": p_col["column"],
                        },
                    }
                )

    # 2. Kinetics decay / time-series trend detection
    time_cols = [
        c for c in numeric_cols
        if _TIME_COL_RE.search(c["name"]) or _TIME_COL_RE.search(c["column"]) or c.get("unit", "").lower() in {"s", "sec", "min", "h", "hr", "hour", "ms"}
    ]
    if time_cols and len(numeric_cols) >= 2:
        t_col = time_cols[0]
        other_nums = [c for c in numeric_cols if c["column"] != t_col["column"]]
        y_col = next((c for c in other_nums if _KINETICS_Y_RE.search(c["name"]) or _KINETICS_Y_RE.search(c["column"])), other_nums[0])
        recommendations.append(
            {
                "task_type": "kinetics_decay",
                "repro_task_type": "linear_regression",
                "confidence": "high" if _KINETICS_Y_RE.search(y_col["name"]) else "medium",
                "reason": f"Detected time-like column '{t_col['column']}' paired with response '{y_col['column']}'.",
                "suggested_spec": {
                    "task_type": "linear_regression",
                    "x_col": t_col["column"],
                    "y_col": y_col["column"],
                },
            }
        )

    # 3. Group comparison
    if cat_cols and numeric_cols:
        g_col = cat_cols[0]
        v_col = numeric_cols[0]
        recommendations.append(
            {
                "task_type": "group_comparison",
                "repro_task_type": "group_diff",
                "confidence": "high",
                "reason": f"Categorical grouping column '{g_col['column']}' ({g_col['unique_count']} groups) with numeric measurement '{v_col['column']}'.",
                "suggested_spec": {
                    "task_type": "group_diff",
                    "group_col": g_col["column"],
                    "value_col": v_col["column"],
                },
            }
        )

    # 4. Correlation & linear regression
    varying_nums = [c for c in numeric_cols if (c.get("std") or 0.0) > 0.0]
    if len(varying_nums) >= 2:
        x_col, y_col = varying_nums[0], varying_nums[1]
        recommendations.append(
            {
                "task_type": "correlation_regression",
                "repro_task_type": "linear_regression",
                "confidence": "high",
                "reason": f"Multiple continuous numeric variables available ({x_col['column']}, {y_col['column']}).",
                "suggested_spec": {
                    "task_type": "linear_regression",
                    "x_col": x_col["column"],
                    "y_col": y_col["column"],
                },
            }
        )

    # 5. PCA summary
    if len(varying_nums) >= 3 and n_rows >= 3:
        pca_cols = [c["column"] for c in varying_nums[:12]]
        recommendations.append(
            {
                "task_type": "pca_summary",
                "repro_task_type": "pca_variance",
                "confidence": "medium",
                "reason": f"{len(varying_nums)} varying numeric features suitable for dimensionality/variance decomposition.",
                "suggested_spec": {
                    "task_type": "pca_variance",
                    "columns": pca_cols,
                },
            }
        )

    return recommendations


def profile_tabular_file(
    file_path: str | Path,
    max_preview_rows: int = 10,
    *,
    table: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Profile an arbitrary scientific CSV/TSV/delimited file.

    Returns encoding/delimiter metadata, SHA-256 fingerprint, per-column statistics,
    unit extraction, IQR outlier indices, quality warnings, recommended analyses,
    and preview rows.
    """
    table = table if table is not None else load_clean_table(file_path)
    columns: list[str] = table["columns"]
    rows: list[dict[str, str]] = table["rows"]
    n_rows = table["n_rows"]
    column_units: dict[str, dict[str, str]] = table["column_units"]

    # Duplicate row detection
    seen_rows: dict[tuple[str, ...], int] = {}
    duplicate_indices: list[int] = []
    for idx, row in enumerate(rows):
        sig = tuple(row.get(c, "") for c in columns)
        if sig in seen_rows:
            duplicate_indices.append(idx)
        else:
            seen_rows[sig] = idx

    col_profiles: list[dict[str, Any]] = []
    quality_warnings: list[dict[str, Any]] = []

    for col in columns:
        col_values = [r.get(col, "") for r in rows]
        prof = _profile_column(col, col_values, column_units.get(col, {"raw": col, "name": col, "unit": ""}))
        col_profiles.append(prof)

        if prof["is_empty"]:
            quality_warnings.append(
                {
                    "code": "empty_column",
                    "severity": "warning",
                    "column": col,
                    "message": f"Column '{col}' is completely empty (100% missing).",
                    "details": {"missing_count": prof["missing_count"]},
                }
            )
        elif prof["type"] == "numeric":
            if prof["dirty_value_count"] > 0:
                quality_warnings.append(
                    {
                        "code": "dirty_numeric_values",
                        "severity": "warning",
                        "column": col,
                        "message": (
                            f"Numeric column '{col}' contains {prof['dirty_value_count']} non-numeric/dirty "
                            f"value(s): {prof['dirty_values'][:6]}."
                        ),
                        "details": {
                            "dirty_value_count": prof["dirty_value_count"],
                            "dirty_values": prof["dirty_values"],
                            "dirty_row_indices": prof["dirty_row_indices"],
                        },
                    }
                )
            if prof["nan_count"] > 0 or prof["inf_count"] > 0:
                quality_warnings.append(
                    {
                        "code": "non_finite_values",
                        "severity": "warning",
                        "column": col,
                        "message": f"Column '{col}' contains NaN ({prof['nan_count']}) or Inf ({prof['inf_count']}) entries.",
                        "details": {"nan_count": prof["nan_count"], "inf_count": prof["inf_count"]},
                    }
                )
            if prof["outlier_count"] > 0:
                quality_warnings.append(
                    {
                        "code": "iqr_outliers",
                        "severity": "info",
                        "column": col,
                        "message": f"Column '{col}' has {prof['outlier_count']} IQR outlier(s) at rows {prof['outlier_indices'][:10]}.",
                        "details": {
                            "outlier_count": prof["outlier_count"],
                            "outlier_indices": prof["outlier_indices"],
                            "iqr_bounds": prof["iqr_bounds"],
                        },
                    }
                )

        if not prof["is_empty"] and prof["missing_rate"] >= 0.2:
            quality_warnings.append(
                {
                    "code": "high_missing_rate",
                    "severity": "warning",
                    "column": col,
                    "message": f"Column '{col}' has a high missing rate ({prof['missing_rate'] * 100:.1f}%).",
                    "details": {"missing_rate": prof["missing_rate"], "missing_count": prof["missing_count"]},
                }
            )

    if duplicate_indices:
        quality_warnings.append(
            {
                "code": "duplicate_rows",
                "severity": "warning",
                "column": None,
                "message": f"Detected {len(duplicate_indices)} exact duplicate row(s).",
                "details": {
                    "duplicate_count": len(duplicate_indices),
                    "duplicate_row_indices": duplicate_indices[:50],
                },
            }
        )

    if table["ragged_row_count"] > 0:
        quality_warnings.append(
            {
                "code": "ragged_rows",
                "severity": "warning",
                "column": None,
                "message": f"Detected {table['ragged_row_count']} row(s) with mismatched column count.",
                "details": {"ragged_row_count": table["ragged_row_count"]},
            }
        )

    if n_rows < 10:
        quality_warnings.append(
            {
                "code": "small_sample_size",
                "severity": "warning" if n_rows < 5 else "info",
                "column": None,
                "message": f"Small sample size (n={n_rows}); statistical estimates may have wide uncertainty.",
                "details": {"n_rows": n_rows},
            }
        )

    recommended_analyses = _recommend_analyses(col_profiles, rows)
    safe_preview = max(0, int(max_preview_rows))

    return {
        "file_path": table["file_path"],
        "file_name": table["file_name"],
        "file_size_bytes": table["file_size_bytes"],
        "sha256": table["sha256"],
        "encoding": table["encoding"],
        "delimiter": table["delimiter"],
        "comment_lines": table["comment_lines"],
        "header_line_index": table["header_line_index"],
        "n_rows": n_rows,
        "n_cols": table["n_cols"],
        "column_names": columns,
        "columns": col_profiles,
        "duplicate_row_count": len(duplicate_indices),
        "duplicate_row_indices": duplicate_indices,
        "quality_warnings": quality_warnings,
        "recommended_analyses": recommended_analyses,
        "preview_rows": rows[:safe_preview],
    }
