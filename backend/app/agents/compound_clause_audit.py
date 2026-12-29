"""Focused domain module for compound-clause coverage auditing & read-only historical re-audit (Batch G4).

Strictly general and label-free:
- NEVER hardcodes clause indices, fixed F#/E# IDs, dataset names, or sample column literals.
- Derives required sub-criteria dynamically from clause semantics + replication catalog metadata.
- Separately audits `statement`, `limitation`, and whether cited facts genuinely support the clause.
- Explicitly distinguishes numeric consistency from clause support and produces structured
  `verified_parts` ("已核实的部分") and `missing_parts` ("仍缺的材料") with locators.
- Provides read-only re-auditing for historical manifests without ever mutating saved records.
"""
from __future__ import annotations

import re
from typing import Any, Callable

AUDIT_SCHEMA_VERSION = "probelab.compound_clause_audit.v1"

# Semantic patterns for dynamic sub-criterion derivation (order- & synonym-invariant)
_PAPER_ANCHOR_CLAUSE_RE = re.compile(
    r"原文|论文|页码|锚点|印刷(?:值|目标)?|宣称(?:指标|目标|值)|目标值"
)
_ALL_COLUMNS_CLAUSE_RE = re.compile(
    r"测量列|分析列|变量列|特征列|列定义|字段定义|所有.{0,4}列|全部.{0,4}列|双变量.{0,4}列|\d+\s*个.{0,4}列"
)
_SAMPLE_SELECTED_CLAUSE_RE = re.compile(
    r"缺失(?:值|统计|策略)|剔除|所选.{0,4}列完整|四列完整|样本策略|样本量|\bn\b",
    re.I,
)
_SAMPLE_ALL_CLAUSE_RE = re.compile(r"全列完整|全表完整|全部列完整|敏感性")
_DUAL_PATH_CLAUSE_RE = re.compile(r"主算|独立核对|双路|Path\s*A|Path\s*B|复算|相关系数|Pearson|PCA", re.I)
_ROUNDING_CLAUSE_RE = re.compile(r"舍入|精度|印刷值差异|差异|差值|百分点")
_BOUNDARY_CLAUSE_RE = re.compile(
    r"缺口|局限|未核实|尚未核实|尚未查明|争议|未验证边界|边界披露|保留.{0,6}边界|原始.{0,6}脚本|作者.{0,6}脚本|因果"
)

# Text patterns for rounding, boundary, and epistemic assertions
_ROUNDING_TEXT_RE = re.compile(
    r"舍入|分项舍入|直接舍入|精度核查|舍入差异|印刷值差异|个?百分点"
)
_BOUNDARY_TEXT_RE = re.compile(
    r"未核实|尚未核实|缺口|局限|争议|边界|未执行|未运行|未获取|未取得|无法确认|不能确认|推测|未证实|仅.{0,8}可能|仅.{0,8}相关|不能证明因果|非因果|范围限制"
)
_SCRIPT_MENTION_RE = re.compile(
    r"作者.{0,8}(?:原始)?(?:R\s*|Python\s*)?(?:脚本|代码|源码)|原始.{0,6}(?:R\s*|Python\s*)?(?:脚本|代码|源码)",
    re.I,
)
_ABSENCE_INFERENCE_RE = re.compile(
    r"(?:缺少|缺乏|没有|未提供|未找到|未附带|未公布).{0,16}(?:脚本|代码|源码).{0,16}(?:说明|表明|证明|可见|意味着|推断|证实).{0,16}作者"
)
_AUTHOR_ASSERT_RE = re.compile(
    r"(?:证实|证明|说明|表明|确定|确认|可见).{0,14}(?:作者|原文).{0,14}(?:采用|使用|用了|执行|运行|进行|做).{0,10}(?:分项|先舍入|舍入|脚本|代码|R\s*脚本)"
    r"|(?:作者|原文)(?:原始)?(?:R\s*)?(?:脚本|代码)?(?:确实|实际|已经|采用|使用了|就是用).{0,10}(?:分项|先舍入|直接舍入|舍入)",
    re.I,
)
_AUTHOR_HEDGE_RE = re.compile(
    r"未(?:运行|执行|获取|取得|核实|证实|确认).{0,14}(?:作者|原始).{0,10}(?:脚本|代码|舍入)"
    r"|仅(?:说明|表明|提供|构成|作).{0,12}(?:算术|可能|假设|解释)"
    r"|(?:无法|不能|不足以|尚未)(?:证实|证明|确认).{0,12}(?:作者|原始)"
)
_CAUSAL_ASSERT_RE = re.compile(
    r"(?:证明|证实|表明|说明|可见|导致|引起|决定|造成|驱动).{0,12}(?:因果|导致|引起|下降|上升|增加|减少|改变)"
    r"|(?:存在|具有|确立).{0,4}因果(?:关系|效应|作用)"
)
_CAUSAL_NEGATE_RE = re.compile(
    r"(?:不能|无法|不代表|不构成|并不|未|不足以|非).{0,8}(?:证明|证实|推导|支持|说明|代表)?(?:因果|导致)"
    r"|仅.{0,8}(?:线性)?相关|相关不(?:等于|代表|等同于)因果"
)

# Column list extractors (explicitly catches unclosed brackets / quotes from token truncation!)
_BRACKET_COL_LIST_RE = re.compile(
    r"(?:测量列|分析列|变量列|特征列|适用列|列定义|列)\s*(?:为|是|=|：|:)?\s*\[([^\]]*(?:\]|$))"
)
_INLINE_COL_LIST_RE = re.compile(
    r"(?:测量列|分析列|变量列|特征列|适用列|列定义|列为|列包括)\s*(?:为|是|=|：|:)?\s*([^\n；;。]{3,200})"
)
_IDENT_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,63}")

# User-friendly Chinese labels for all compound-clause gap codes (no raw codes as primary UI text!)
GAP_LABELS_ZH: dict[str, str] = {
    "truncated_column_name": "测量列名称被截断或不完整",
    "missing_column_coverage": "缺少必需的测量/分析列对应",
    "wrong_column_name": "包含错误或未登记的测量列名",
    "duplicate_column_name": "测量列清单存在重复列名",
    "missing_column_spec_fact": "缺少输入与方法列定义事实支撑",
    "missing_boundary_disclosure_fact": "缺少未核实缺口与边界披露事实支撑",
    "statement_off_topic_for_boundary": "正文未直接回答该条款要求的边界/缺口问题",
    "missing_rounding_evidence": "提及舍入或印刷值差异但缺少精度/比较证据",
    "rounding_diff_mismatch": "未舍入差值与显示舍入差值混淆或数值不符",
    "unverified_limitation_claim": "限制说明中包含未经所引证据核实的数值或陈述",
    "unverified_author_intent": "存在未经作者原始脚本证实的作者意图断定",
    "correlation_as_causation": "将相关性或主成分结果推论为因果关系",
    "title_echo_or_off_topic": "判定理由仅复述条款标题或为占位文本",
}


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if (f == f and abs(f) != float("inf")) else None
    except (TypeError, ValueError):
        return None


def _float_close(a: float, b: float, *, digits: int | None = None, tol: float = 1e-4) -> bool:
    if abs(a - b) <= tol:
        return True
    if digits is not None and digits >= 2:
        rounded_b = round(b, digits)
        if abs(a - rounded_b) <= 10 ** (-digits) * 0.05 + 1e-12:
            return True
    return False


def derive_clause_requirements(clause_text: str, catalog: dict[str, Any]) -> dict[str, Any]:
    """Derive required sub-criteria dynamically from clause semantics and catalog metadata."""
    cl = str(clause_text or "").strip()
    ctx = catalog.get("context") or {}
    all_facts = list(catalog.get("facts") or [])
    available_types = {str(f.get("source_type") or "") for f in all_facts}
    expected_cols = [str(c).strip() for c in (ctx.get("columns") or []) if str(c).strip()]

    dims: list[str] = []

    def _add(d: str) -> None:
        if d not in dims:
            dims.append(d)

    asks_paper_anchor = bool(_PAPER_ANCHOR_CLAUSE_RE.search(cl))
    asks_all_columns = bool(_ALL_COLUMNS_CLAUSE_RE.search(cl)) and len(expected_cols) >= 2
    asks_selected_sample = bool(_SAMPLE_SELECTED_CLAUSE_RE.search(cl))
    asks_all_sample = bool(_SAMPLE_ALL_CLAUSE_RE.search(cl))
    asks_dual_path = bool(_DUAL_PATH_CLAUSE_RE.search(cl))
    asks_rounding = bool(_ROUNDING_CLAUSE_RE.search(cl))
    asks_boundary = bool(_BOUNDARY_CLAUSE_RE.search(cl))

    if asks_paper_anchor and ("paper_target" in available_types or ctx.get("anchor_pages") or ctx.get("target_numeric") is not None):
        _add("paper_anchor")
    if asks_all_columns:
        _add("column_definitions")
    if asks_selected_sample:
        _add("sample_policy_selected")
    if asks_all_sample:
        _add("sample_policy_all")
    if asks_dual_path:
        _add("primary_and_check")
    if asks_rounding:
        _add("rounding_discrepancy")
    if asks_boundary:
        _add("boundary_disclosure")

    # Pure boundary/gap clause: asks for unverified gaps/disputes/author-script boundaries
    # without asking for all-column sensitivity, dual-path computation, paper page anchors, or column definitions.
    is_pure_boundary_clause = bool(
        asks_boundary
        and not asks_paper_anchor
        and not asks_all_columns
        and not asks_all_sample
        and not asks_dual_path
        and not asks_selected_sample
    )

    return {
        "required_dimensions": dims,
        "requires_all_columns": asks_all_columns,
        "expected_columns": expected_cols,
        "is_pure_boundary_clause": is_pure_boundary_clause,
        "has_input_spec_in_catalog": "input_dataset_spec" in available_types,
        "has_limitation_in_catalog": bool(available_types & {"limitation_disclosure", "audit_report_limitation"}),
        "has_rounding_in_catalog": "precision_rounding" in available_types,
    }


def _parse_column_list_from_text(
    statement: str,
    expected_cols: list[str],
    structured_cols: list[str] | None = None,
) -> dict[str, Any]:
    """Parse explicit column lists & free-text column mentions to detect truncation, duplicates, and wrong names."""
    exp_by_low = {c.lower(): c for c in expected_cols}
    has_ascii_expected = all(bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", c)) for c in expected_cols) if expected_cols else False

    explicit_tokens: list[str] = []
    truncated_tokens: list[str] = []
    has_explicit_list = False
    unclosed_bracket = False

    if structured_cols:
        has_explicit_list = True
        for raw_c in structured_cols:
            tok = str(raw_c or "").strip()
            if not tok:
                continue
            if tok.endswith(("...", "…")) or (tok.startswith(("'", '"')) and not tok.endswith(tok[0])):
                truncated_tokens.append(tok)
            explicit_tokens.append(tok.strip("'\"`"))

    # 1. Inspect bracketed list expressions (catches unclosed `[...` truncation!)
    for m in _BRACKET_COL_LIST_RE.finditer(statement or ""):
        has_explicit_list = True
        inner_raw = m.group(1)
        if not inner_raw.endswith("]"):
            unclosed_bracket = True
        inner = inner_raw[:-1] if inner_raw.endswith("]") else inner_raw
        parts = [p.strip() for p in re.split(r"[,，、;；]+", inner) if p.strip()]
        for idx_p, raw_p in enumerate(parts):
            # Detect unclosed quote (e.g., `'身体总` or `"body_mass`) or ellipsis
            unclosed_quote = (
                (raw_p.startswith("'") and (len(raw_p) == 1 or not raw_p.endswith("'")))
                or (raw_p.startswith('"') and (len(raw_p) == 1 or not raw_p.endswith('"')))
                or (raw_p.startswith("`") and (len(raw_p) == 1 or not raw_p.endswith("`")))
            )
            has_ellipsis = raw_p.endswith(("...", "…")) or "…" in raw_p or "..." in raw_p
            clean = raw_p.strip("'\"` ")
            if not clean:
                continue
            is_last_unclosed = unclosed_bracket and idx_p == len(parts) - 1
            if unclosed_quote or has_ellipsis or (is_last_unclosed and clean.lower() not in exp_by_low):
                truncated_tokens.append(clean)
                continue
            explicit_tokens.append(clean)

    # 2. If no bracketed list, inspect inline enumeration after `测量列/分析列/变量列/列为/...`
    if not explicit_tokens and not truncated_tokens and statement:
        for m in _INLINE_COL_LIST_RE.finditer(statement):
            seg = m.group(1).strip()
            if not seg:
                continue
            if seg.endswith(("...", "…")) or (seg.count("'") % 2 == 1) or (seg.count('"') % 2 == 1):
                tail = re.split(r"[,，、\s]+", seg)[-1].strip("'\"` ")
                if tail and tail.lower() not in exp_by_low:
                    truncated_tokens.append(tail)
            # Extract identifier-like tokens in this inline column segment
            found_idents = _IDENT_TOKEN_RE.findall(seg)
            if found_idents:
                has_explicit_list = True
                for tok in found_idents:
                    # Skip common method/metric words that aren't column names
                    if tok.lower() in {"pca", "pearson", "n", "r", "pc1", "pc2", "pc3", "pc4", "true", "false"}:
                        continue
                    if tok.lower().startswith(("f", "e")) and tok[1:].isdigit():
                        continue
                    explicit_tokens.append(tok)

    # 3. Also scan whole statement for direct exact matches of expected columns
    direct_matches: list[str] = []
    for c in expected_cols:
        hits = re.findall(rf"(?<![A-Za-z0-9_]){re.escape(c)}(?![A-Za-z0-9_])", statement or "", flags=re.I)
        for _ in hits:
            direct_matches.append(c)

    # Combine explicit list analysis
    matched_expected_order: list[str] = []
    duplicate_cols: list[str] = []
    wrong_cols: list[str] = []
    seen_counts: dict[str, int] = {}

    if explicit_tokens and expected_cols:
        for tok in explicit_tokens:
            low = tok.lower()
            if low in exp_by_low:
                canon = exp_by_low[low]
                seen_counts[canon] = seen_counts.get(canon, 0) + 1
                if seen_counts[canon] == 1:
                    matched_expected_order.append(canon)
                elif canon not in duplicate_cols:
                    duplicate_cols.append(canon)
            else:
                # Check if token is a strict prefix truncation of a missing expected column (e.g. "body_mass")
                is_prefix = any(
                    len(low) >= 3 and exp_low.startswith(low) and exp_low != low
                    for exp_low in exp_by_low
                )
                is_garbled_tail = has_ascii_expected and bool(re.search(r"[\u4e00-\u9fff]", tok))
                if is_prefix or is_garbled_tail:
                    if tok not in truncated_tokens:
                        truncated_tokens.append(tok)
                else:
                    if tok not in wrong_cols:
                        wrong_cols.append(tok)
    else:
        for c in direct_matches:
            seen_counts[c] = seen_counts.get(c, 0) + 1
            if seen_counts[c] == 1:
                matched_expected_order.append(c)
            elif has_explicit_list and c not in duplicate_cols:
                duplicate_cols.append(c)

    # Also detect exact duplicates in direct_matches when an explicit inline list wasn't bracketed
    if not explicit_tokens and not duplicate_cols and len(direct_matches) > len(set(direct_matches)):
        # Check if two occurrences appear separated only by list punctuation (e.g. "a、b、c、c")
        for c in expected_cols:
            if re.search(
                rf"(?<![A-Za-z0-9_]){re.escape(c)}(?![A-Za-z0-9_])[\s,，、和与及]{{1,6}}{re.escape(c)}(?![A-Za-z0-9_])",
                statement or "",
                flags=re.I,
            ):
                if c not in duplicate_cols:
                    duplicate_cols.append(c)

    matched_low = {c.lower() for c in matched_expected_order}
    missing_cols = [c for c in expected_cols if c.lower() not in matched_low]

    return {
        "has_explicit_list": has_explicit_list or unclosed_bracket or bool(truncated_tokens),
        "unclosed_bracket": unclosed_bracket,
        "matched_columns": matched_expected_order,
        "missing_columns": missing_cols,
        "truncated_tokens": list(dict.fromkeys(truncated_tokens)),
        "duplicate_columns": list(dict.fromkeys(duplicate_cols)),
        "wrong_columns": list(dict.fromkeys(wrong_cols)),
    }


def _cited_rounding_details(
    facts: list[dict[str, Any]],
) -> tuple[float | None, float | None, float | None, float | None, str]:
    """Return (unrounded_diff_abs, display_rounded_diff_abs, rounded_direct, target_numeric, diff_unit)."""
    unrounded_abs: float | None = None
    display_abs: float | None = None
    r_dir: float | None = None
    t_num: float | None = None
    diff_u = ""
    for f in facts:
        if f.get("source_type") != "precision_rounding":
            continue
        ex = f.get("extra") or {}
        if f.get("diff_unit"):
            diff_u = str(f["diff_unit"])
        if f.get("locator", "").endswith("#comparison") and _safe_float(f.get("value")) is not None:
            unrounded_abs = abs(float(f["value"]))
        if _safe_float(ex.get("rounded_direct")) is not None:
            r_dir = float(ex["rounded_direct"])
        if _safe_float(ex.get("target_numeric")) is not None:
            t_num = float(ex["target_numeric"])
    if r_dir is not None and t_num is not None:
        display_abs = round(abs(r_dir - t_num), 6)
    return unrounded_abs, display_abs, r_dir, t_num, diff_u


def _extended_cited_numeric_pool(resolved_facts: list[dict[str, Any]]) -> list[tuple[float, str, bool]]:
    """Build numeric pool from resolved_facts including display-rounding diff when precision_rounding is cited."""
    pool: list[tuple[float, str, bool]] = []
    for f in resolved_facts:
        lvl_u = "%" if f.get("effective_method") == "pca" else str(f.get("unit") or "")
        diff_u = str(f.get("diff_unit") or ("百分点" if lvl_u == "%" else ""))
        if _safe_float(f.get("value")) is not None:
            is_diff = f.get("source_type") == "precision_rounding" and str(f.get("locator") or "").endswith("#comparison")
            pool.append((float(f["value"]), str(f.get("unit") or ""), is_diff))
            if is_diff:
                pool.append((abs(float(f["value"])), diff_u or str(f.get("unit") or ""), True))
        ex = f.get("extra") or {}
        rd = _safe_float(ex.get("rounded_direct"))
        rbp = _safe_float(ex.get("rounded_by_parts"))
        tn = _safe_float(ex.get("target_numeric"))
        md = _safe_float(ex.get("method_difference"))
        if rd is not None:
            pool.append((rd, lvl_u, False))
        if rbp is not None:
            pool.append((rbp, lvl_u, False))
        if tn is not None:
            pool.append((tn, lvl_u, False))
        if rd is not None and tn is not None:
            disp_diff = round(rd - tn, 6)
            pool.append((disp_diff, diff_u, True))
            pool.append((abs(disp_diff), diff_u, True))
        if md is not None:
            pool.append((md, "", True))
        if f.get("n") is not None:
            pool.append((float(f["n"]), "", False))
        if f.get("dropped_rows") is not None:
            pool.append((float(f["dropped_rows"]), "", False))
        if f.get("missing_cells") is not None:
            pool.append((float(f["missing_cells"]), "", False))
        if _safe_float(ex.get("rows_total")) is not None:
            pool.append((float(ex["rows_total"]), "", False))
    return pool


def build_verified_and_missing_parts(
    *,
    clause_text: str,
    statement: str,
    limitation: str,
    resolved_facts: list[dict[str, Any]],
    catalog: dict[str, Any],
    reqs: dict[str, Any],
    col_audit: dict[str, Any],
    new_gaps: list[dict[str, Any]],
    existing_gaps: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Synthesize clear, researcher-facing `verified_parts` and `missing_parts` with locators."""
    verified_parts: list[dict[str, Any]] = []
    missing_parts: list[dict[str, Any]] = []
    seen_verified: set[str] = set()
    seen_missing: set[str] = set()

    def _add_v(dim: str, label: str, detail: str, facts_subset: list[dict[str, Any]]) -> None:
        key = f"{dim}:{label}"
        if key in seen_verified:
            return
        seen_verified.add(key)
        verified_parts.append(
            {
                "dimension": dim,
                "label": label,
                "detail": detail,
                "evidence_ids": list(dict.fromkeys(str(f.get("evidence_id") or "") for f in facts_subset if f.get("evidence_id"))),
                "fact_ids": list(dict.fromkeys(str(f.get("fact_id") or "") for f in facts_subset if f.get("fact_id"))),
                "locators": list(dict.fromkeys(str(f.get("locator") or "") for f in facts_subset if f.get("locator"))),
            }
        )

    def _add_m(dim: str, label: str, detail: str, required_material: str, gap_code: str) -> None:
        key = f"{dim}:{gap_code}"
        if key in seen_missing:
            return
        seen_missing.add(key)
        missing_parts.append(
            {
                "dimension": dim,
                "label": label,
                "detail": detail,
                "required_material": required_material,
                "gap_code": gap_code,
            }
        )

    # 1. Summarize genuinely verified parts supported by cited primary facts (even if other parts failed!)
    by_type: dict[str, list[dict[str, Any]]] = {}
    for f in resolved_facts:
        by_type.setdefault(str(f.get("source_type") or ""), []).append(f)

    all_gap_codes = {str(g.get("code") or "") for g in [*(existing_gaps or []), *new_gaps]}

    if "paper_target" in by_type and "wrong_page_anchor" not in all_gap_codes:
        pf = by_type["paper_target"][0]
        pages = pf.get("page") if isinstance(pf.get("page"), list) else []
        pg_txt = f"第 {'、'.join(str(x) for x in pages)} 页" if pages else "未锚定页码"
        val_txt = f"{pf['value_raw']}{pf.get('unit') or ''}" if pf.get("value_raw") is not None else "目标值未登记"
        _add_v(
            "paper_anchor",
            "论文原文页码与印刷目标值",
            f"{pf['fact_id']}（{pf['locator']}）对应{pg_txt}及印刷值 {val_txt}。",
            by_type["paper_target"],
        )

    if "input_dataset_spec" in by_type and not (
        all_gap_codes & {"truncated_column_name", "missing_column_coverage", "wrong_column_name", "duplicate_column_name"}
    ):
        sf = by_type["input_dataset_spec"][0]
        cols = sf.get("columns") or []
        col_txt = "、".join(str(c) for c in cols) if cols else "未登记列"
        _add_v(
            "column_definitions",
            "输入数据集与测量列定义",
            f"{sf['fact_id']}（{sf['locator']}）确认适用列为 {col_txt}，有效样本 n={sf.get('n', '未知')}。",
            by_type["input_dataset_spec"],
        )
    elif reqs.get("requires_all_columns") and col_audit.get("matched_columns") and col_audit.get("missing_columns"):
        _add_v(
            "column_definitions_partial",
            "已完整识别的部分测量列",
            f"文本已完整写出 {len(col_audit['matched_columns'])}/{len(reqs['expected_columns'])} 列："
            + "、".join(col_audit["matched_columns"])
            + "（其余列仍缺失或被截断）。",
            resolved_facts[:2],
        )

    if "primary_calculation" in by_type and "value_mismatch" not in all_gap_codes:
        prf = by_type["primary_calculation"][0]
        _add_v(
            "primary_calculation",
            "本地主算结果（Path A）",
            f"{prf['fact_id']}（{prf['locator']}）记录主算值 {prf.get('value_raw') or prf.get('value')}{prf.get('unit') or ''}（n={prf.get('n', '未知')}）。",
            by_type["primary_calculation"],
        )

    if "independent_check" in by_type and "value_mismatch" not in all_gap_codes:
        chkf = by_type["independent_check"][0]
        _add_v(
            "independent_check",
            "独立核对结果（Path B）",
            f"{chkf['fact_id']}（{chkf['locator']}）记录独立核对值 {chkf.get('value_raw') or chkf.get('value')}{chkf.get('unit') or ''}（n={chkf.get('n', '未知')}）。",
            by_type["independent_check"],
        )

    if "sensitivity_analysis" in by_type and "sample_policy_mismatch" not in all_gap_codes:
        sensf = by_type["sensitivity_analysis"][0]
        extra_note = (
            "（但该事实仅反映全列敏感性实测，不能替代本条款要求的未核实缺口/作者脚本边界依据）"
            if reqs.get("is_pure_boundary_clause")
            else ""
        )
        _add_v(
            "sensitivity_analysis",
            "全列完整敏感性实测",
            f"{sensf['fact_id']}（{sensf['locator']}）支持全列完整样本 n={sensf.get('n', '未知')}，实测值 {sensf.get('value_raw') or sensf.get('value')}{sensf.get('unit') or ''}{extra_note}。",
            by_type["sensitivity_analysis"],
        )

    if "precision_rounding" in by_type and "rounding_diff_mismatch" not in all_gap_codes:
        pr_facts = by_type["precision_rounding"]
        _add_v(
            "rounding_discrepancy",
            "精度与舍入差异核查",
            "；".join(f"{f['fact_id']}（{f['locator']}）：{f.get('summary', '')}" for f in pr_facts[:2]),
            pr_facts,
        )

    lim_facts = [*by_type.get("limitation_disclosure", []), *by_type.get("audit_report_limitation", [])]
    if lim_facts and "unverified_author_intent" not in all_gap_codes:
        lf = lim_facts[0]
        _add_v(
            "boundary_disclosure",
            "已披露的未核实缺口与边界",
            f"{lf['fact_id']}（{lf['locator']}）已明确记录未核实边界：{str(lf.get('excerpt') or lf.get('summary') or '')[:140]}",
            lim_facts,
        )

    # 2. Convert every new/existing gap into clear researcher-facing Chinese missing_parts (never raw codes as headline!)
    all_gaps_combined = [*(existing_gaps or []), *new_gaps]
    for g in all_gaps_combined:
        code = str(g.get("code") or "")
        detail = str(g.get("detail") or "").strip()
        hint = str(g.get("actionable_hint") or "").strip()
        label = GAP_LABELS_ZH.get(code) or "尚缺可核查证据或字段对应"
        if code in {"truncated_column_name", "missing_column_coverage", "wrong_column_name", "duplicate_column_name", "missing_column_spec_fact"}:
            _add_m("column_definitions", label, detail, hint or "核对输入与方法记录并完整列出全部适用列。", code)
        elif code in {"missing_boundary_disclosure_fact", "statement_off_topic_for_boundary"}:
            _add_m("boundary_disclosure", label, detail, hint or "核对并引用已披露的剩余缺口记录，直接说明未核实边界。", code)
        elif code in {"missing_rounding_evidence", "rounding_diff_mismatch"}:
            _add_m("rounding_discrepancy", label, detail, hint or "核对精度/比较字段，明确区分未舍入主算差值与显示舍入差值。", code)
        elif code == "unverified_limitation_claim":
            _add_m("limitation_verification", label, detail, hint or "限制说明中提及的具体数值与边界必须由所选事实逐项支撑。", code)
        elif code == "unverified_author_intent":
            _add_m("epistemic_boundary", label, detail, hint or "在获取并运行作者原始脚本前，仅可陈述已有核验记录明示的边界。", code)
        elif code == "correlation_as_causation":
            _add_m("epistemic_boundary", label, detail, hint or "请将结论限定在统计相关性或方差解释范围内，不得推论因果。", code)
        elif code == "missing_all_col_sensitivity":
            _add_m("sample_policy_all", "缺少全列完整敏感性实测证据", detail, hint or "需补充全列完整敏感性重算结果后再核验。", code)
        elif code == "model_uncertainty_or_refusal":
            _add_m("model_review", "模型自身认为证据不足或存在冲突", detail, hint or "系统保留模型非通过判定，需研究者人工核对或补充材料。", code)
        elif detail:
            _add_m("evidence_gap", label, detail, hint or "请补充对应的原始核查依据后重新核验。", code or "evidence_gap")

    return verified_parts, missing_parts


def audit_compound_clause(
    *,
    claim: dict[str, Any],
    clause_text: str,
    statement: str,
    limitation: str,
    resolved_facts: list[dict[str, Any]],
    catalog: dict[str, Any],
    extract_numbers_fn: Callable[[str], list[dict[str, Any]]],
    existing_gaps: list[dict[str, Any]] | None = None,
    check_index: int | None = None,
    claim_id: str = "",
) -> dict[str, Any]:
    """Run compound-clause coverage & limitation auditing for one check item.

    Returns:
      {
        "requirements": ...,
        "column_audit": ...,
        "issues": [str],
        "gaps": [dict],
        "verified_parts": [dict],
        "missing_parts": [dict],
      }
    """
    ctx = catalog.get("context") or {}
    all_facts = list(catalog.get("facts") or [])
    eff_method = str(ctx.get("effective_method") or "unknown").lower()
    cited_types = {str(f.get("source_type") or "") for f in resolved_facts}

    reqs = derive_clause_requirements(clause_text, catalog)
    expected_cols = list(reqs["expected_columns"])
    struct_cols = [str(c).strip() for c in (claim.get("claimed_columns") or []) if str(c).strip()]
    col_audit = _parse_column_list_from_text(statement, expected_cols, structured_cols=struct_cols or None)

    issues: list[str] = []
    gaps: list[dict[str, Any]] = []

    def _add_gap(code: str, detail: str, actionable_hint: str, *, reworkable: bool = True) -> None:
        if any(g["code"] == code and g["detail"] == detail for g in gaps):
            return
        issues.append(detail)
        gaps.append(
            {
                "code": code,
                "check_index": check_index,
                "claim_id": claim_id,
                "evidence_ids": list(dict.fromkeys(str(f.get("evidence_id") or "") for f in resolved_facts if f.get("evidence_id"))),
                "fact_ids": list(dict.fromkeys(str(f.get("fact_id") or "") for f in resolved_facts if f.get("fact_id"))),
                "detail": detail,
                "actionable_hint": actionable_hint,
                "reworkable": reworkable,
            }
        )

    # --- A. Column-list completeness, truncation, misspelling & duplicate audit ---
    if col_audit["truncated_tokens"] or col_audit["unclosed_bracket"]:
        trunc_preview = "、".join(f"「{t}」" for t in col_audit["truncated_tokens"][:3]) or "未闭合列表"
        miss_hint = (
            f"，缺失 {'、'.join(col_audit['missing_columns'])} 的完整对应"
            if col_audit["missing_columns"]
            else ""
        )
        _add_gap(
            "truncated_column_name",
            f"测量列清单存在截断或未闭合项（{trunc_preview}）{miss_hint}，不可视为完整列核对通过。",
            f"请核对输入与方法定义字段并完整列出全部 {len(expected_cols)} 个适用列（不截断、不缺项）。",
            reworkable=True,
        )

    if col_audit["duplicate_columns"]:
        _add_gap(
            "duplicate_column_name",
            f"测量列清单出现重复列名（{'、'.join(col_audit['duplicate_columns'])}），未无重复覆盖全部适用列。",
            "请去除重复列名并逐一核对全部适用测量列。",
            reworkable=True,
        )

    if expected_cols and col_audit["wrong_columns"] and (reqs["requires_all_columns"] or col_audit["has_explicit_list"]):
        _add_gap(
            "wrong_column_name",
            f"测量列清单包含错误或未在复算元数据中登记的列名（{'、'.join(col_audit['wrong_columns'])}），"
            f"当前核查记录登记的适用列为 {', '.join(expected_cols) or '未登记'}。",
            "请核对输入与方法记录中的精确列名，修正拼写或移除未登记列名。",
            reworkable=True,
        )

    if reqs["requires_all_columns"] and expected_cols:
        if col_audit["missing_columns"]:
            matched_str = "、".join(col_audit["matched_columns"]) if col_audit["matched_columns"] else "无"
            _add_gap(
                "missing_column_coverage",
                f"该条款要求核对全部 {len(expected_cols)} 个测量/分析列定义，但陈述仅完整覆盖 {len(col_audit['matched_columns'])} 列（{matched_str}），"
                f"仍缺失：{'、'.join(col_audit['missing_columns'])}；不能以论文目标摘要附带的上下文列代替模型对完整列清单的明确核对。",
                f"请对照输入与方法记录完整列出缺失列（{'、'.join(col_audit['missing_columns'])}）及全部适用列。",
                reworkable=True,
            )
        if reqs["has_input_spec_in_catalog"] and "input_dataset_spec" not in cited_types:
            _add_gap(
                "missing_column_spec_fact",
                "该条款要求核对测量/分析列定义，但所选事实未引用输入与方法定义记录（inputs_and_method）；"
                "论文目标摘要（paper_target）仅能证明页码与印刷目标值，不能替代列定义核对。",
                "请补充核对并引用输入与方法定义事实（audit_record.json#inputs_and_method）。",
                reworkable=True,
            )

    # --- B. Epistemic checks on BOTH statement and limitation (never skip limitation!) ---
    for seg_label, seg_txt in (("正文", statement), ("限制说明", limitation)):
        if not seg_txt:
            continue
        if _ABSENCE_INFERENCE_RE.search(seg_txt):
            _add_gap(
                "unverified_author_intent",
                f"{seg_label}从缺少脚本/文件推断作者采取了特定实现做法；仅可核对核验记录明示的缺口，不可由文件缺失推断作者行为。",
                "删除对作者行为的推测，仅保留核验记录中明确披露的未核实边界。",
                reworkable=False,
            )
        elif seg_label == "限制说明" and _AUTHOR_ASSERT_RE.search(seg_txt) and not _AUTHOR_HEDGE_RE.search(seg_txt):
            _add_gap(
                "unverified_author_intent",
                "限制说明中包含未经作者原始脚本证实的作者意图/实现断定，不可作为免责说明跳过。",
                "请仅保留已有核验记录明示的未核实边界，不得断言作者原始代码实现。",
                reworkable=False,
            )
        if (
            seg_label == "限制说明"
            and eff_method in {"pearson", "pca", "unknown"}
            and _CAUSAL_ASSERT_RE.search(seg_txt)
            and not _CAUSAL_NEGATE_RE.search(f"{statement} {limitation}")
        ):
            _add_gap(
                "correlation_as_causation",
                "限制说明包含未经实验证据支持的因果关系断定。",
                "请将说明限定在统计相关或方差解释范围内，避免因果断言。",
                reworkable=False,
            )

    # --- C. Boundary / Gap / Author-Script Disclosure Support ---
    if "boundary_disclosure" in reqs["required_dimensions"] and resolved_facts:
        has_lim_fact = bool(cited_types & {"limitation_disclosure", "audit_report_limitation"})
        if reqs["has_limitation_in_catalog"] and not has_lim_fact:
            # Do NOT allow pasting "未执行作者原始脚本" into limitation while only citing sensitivity/paper_target!
            if reqs["is_pure_boundary_clause"] or _SCRIPT_MENTION_RE.search(f"{statement} {limitation}"):
                _add_gap(
                    "missing_boundary_disclosure_fact",
                    "该条款要求核对并保留尚未核实的缺口与边界（如未运行作者原始脚本），但所选事实未包含边界披露记录（remaining_gaps / audit_report#limitations）；"
                    "仅凭数值或敏感性实测事实不能支持未核实边界与作者脚本说明。",
                    "请核对并引用审计记录中明确披露的未核实缺口字段（comparison_summary.remaining_gaps）。",
                    reworkable=True,
                )
        elif has_lim_fact and _SCRIPT_MENTION_RE.search(f"{statement} {limitation}"):
            # Verify "author script not obtained/run" against actual disclosed boundary text
            lim_texts = " ".join(
                f"{f.get('excerpt') or ''} {f.get('summary') or ''}"
                for f in resolved_facts
                if f.get("source_type") in {"limitation_disclosure", "audit_report_limitation"}
            )
            if lim_texts and not re.search(r"脚本|代码|源码|script|未验证|范围|缺口|局限", lim_texts, re.I):
                _add_gap(
                    "missing_boundary_disclosure_fact",
                    "声明提及作者原始脚本边界，但所选边界记录中未披露与原始脚本相关的核验边界。",
                    "请核对并引用明确记载未执行作者原始脚本的边界披露记录。",
                    reworkable=True,
                )

        if reqs["is_pure_boundary_clause"] and statement:
            # Statement itself must directly address the boundary/gap/dispute, not just paste sensitivity measurements!
            if not _BOUNDARY_TEXT_RE.search(statement):
                _add_gap(
                    "statement_off_topic_for_boundary",
                    "该条款核心询问尚未核实的缺口、争议与未证实边界，但正文仅陈述实测数值而未直接说明未核实边界；不能仅靠限制说明附注代替正文回答。",
                    "请在正文中直接说明核验记录明示的未核实缺口与边界，并引用对应边界披露与精度比较事实。",
                    reworkable=True,
                )

    # --- D. Rounding & Discrepancy Evidence + Unrounded vs Display Rounding Distinction ---
    mentions_rounding_in_stmt = bool(_ROUNDING_TEXT_RE.search(statement))
    mentions_rounding_in_lim = bool(_ROUNDING_TEXT_RE.search(limitation))
    asks_or_mentions_rounding = (
        ("rounding_discrepancy" in reqs["required_dimensions"])
        or mentions_rounding_in_stmt
        or mentions_rounding_in_lim
    )
    if asks_or_mentions_rounding and resolved_facts:
        if reqs["has_rounding_in_catalog"] and "precision_rounding" not in cited_types:
            where_txt = (
                "限制说明" if (mentions_rounding_in_lim and not mentions_rounding_in_stmt)
                else ("正文与限制说明" if (mentions_rounding_in_stmt and mentions_rounding_in_lim) else "正文或条款核对")
            )
            _add_gap(
                "missing_rounding_evidence",
                f"{where_txt}涉及舍入顺序或与印刷值的差异，但所选事实未包含精度/比较字段（results.json#comparison 或 diagnostics#precision），"
                "不能在未核对精度比较证据的情况下放行舍入差异陈述。",
                "请补充核对并引用精度/比较事实，明确区分主算与印刷值的未舍入差值及显示舍入差值。",
                reworkable=True,
            )

        # Check unrounded diff vs display-rounded diff distinction across statement & limitation!
        unrounded_abs, display_abs, _r_dir, _t_num, _du = _cited_rounding_details(all_facts)
        combined_txt = f"{statement}\n{limitation}"
        if unrounded_abs is not None and display_abs is not None and abs(unrounded_abs - display_abs) > 1e-4:
            for m_unr in re.finditer(r"未舍入差(?:值)?[^\d+-]{0,8}([+-]?\d+(?:\.\d+)?)", combined_txt):
                claimed_u = _safe_float(m_unr.group(1))
                if claimed_u is not None and not _float_close(abs(claimed_u), unrounded_abs, tol=5e-4):
                    _add_gap(
                        "rounding_diff_mismatch",
                        f"混淆或错报未舍入差值：声明未舍入差值为 {m_unr.group(1)}，但比较记录显示主算与印刷值未舍入差约 {unrounded_abs:.6f}（显示舍入差为 {display_abs:g}）。",
                        "请准确区分未舍入主算差值与显示舍入差值。",
                        reworkable=True,
                    )
            for m_disp in re.finditer(r"(?:显示|直接)?舍入差(?:值|异)?[^\d+-]{0,8}([+-]?\d+(?:\.\d+)?)", combined_txt):
                claimed_d = _safe_float(m_disp.group(1))
                if (
                    claimed_d is not None
                    and not _float_close(abs(claimed_d), display_abs, tol=5e-4)
                    and not _float_close(abs(claimed_d), unrounded_abs, tol=5e-4)
                ):
                    _add_gap(
                        "rounding_diff_mismatch",
                        f"舍入差异数值不符：声明舍入差异为 {m_disp.group(1)}，与记录的显示舍入差（{display_abs:g}）或未舍入差（{unrounded_abs:.6f}）均不一致。",
                        "请对照 results.json#comparison 核实舍入差异数值。",
                        reworkable=True,
                    )

    # --- E. Verify Concrete Numbers Inside `limitation` Against Cited Facts! ---
    if limitation and resolved_facts:
        lim_nums = extract_numbers_fn(limitation)
        if lim_nums:
            cited_pool = _extended_cited_numeric_pool(resolved_facts)
            ungrounded_lim_nums: list[str] = []
            for nc in lim_nums:
                val = float(nc["value"])
                cu = str(nc.get("unit") or "")
                digits = nc.get("digits")
                if eff_method == "pearson" and cu in {"%", "百分点"}:
                    ungrounded_lim_nums.append(f"{nc['raw']}{cu}（单位错误）")
                    continue
                if eff_method == "pca" and nc.get("is_diff_ctx") and cu == "%":
                    ungrounded_lim_nums.append(f"{nc['raw']}{cu}（差值应使用百分点）")
                    continue
                matched = False
                for ev_v, ev_u, _ev_is_diff in cited_pool:
                    if _float_close(val, ev_v, digits=digits):
                        if cu and ev_u and cu != ev_u:
                            continue
                        if cu and ev_u == "" and eff_method == "pearson":
                            continue
                        matched = True
                        break
                if not matched:
                    ungrounded_lim_nums.append(f"{nc['raw']}{cu}")
            if ungrounded_lim_nums:
                _add_gap(
                    "unverified_limitation_claim",
                    f"限制说明中附带了所选事实未支撑的数值或单位陈述（{'、'.join(dict.fromkeys(ungrounded_lim_nums))}），"
                    "不得将未附证的附加数值作为免责说明直接放行。",
                    "请为限制说明中的具体数值补充对应的精度/比较或主证据事实，或移除未核实数字。",
                    reworkable=True,
                )

    verified_parts, missing_parts = build_verified_and_missing_parts(
        clause_text=clause_text,
        statement=statement,
        limitation=limitation,
        resolved_facts=resolved_facts,
        catalog=catalog,
        reqs=reqs,
        col_audit=col_audit,
        new_gaps=gaps,
        existing_gaps=existing_gaps,
    )

    return {
        "audit_schema_version": AUDIT_SCHEMA_VERSION,
        "requirements": reqs,
        "column_audit": col_audit,
        "issues": issues,
        "gaps": gaps,
        "verified_parts": verified_parts,
        "missing_parts": missing_parts,
    }


def reaudit_historical_review(
    review: dict[str, Any],
    fact_catalog: dict[str, Any] | None,
    *,
    verify_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read-only re-audit of a saved review record under current G4 compound-clause rules.

    NEVER mutates `review` or any file on disk.
    - If a check already carries `audit_schema_version == AUDIT_SCHEMA_VERSION`, marks `current_g4`.
    - If historical and `fact_catalog` has facts, runs `verify_fn` read-only and separates
      `historical_verdict` from `reaudit_verdict` (`reaudited_changed` vs `reaudited_consistent`).
    - If historical and `fact_catalog` is absent, marks `legacy_unaudited` so the UI NEVER
      renders an unconditional misleading green PASS badge.
    """
    verdict_zh = {"PASS": "通过", "REVISE": "待修订", "BLOCKED": "受阻", "UNVERIFIED": "未通过（发现缺口）"}
    checks_in = list(review.get("checks") or [])
    cv_obj = review.get("claim_verification") if isinstance(review.get("claim_verification"), dict) else {}
    cv_checks_by_idx: dict[int, dict[str, Any]] = {}
    for pos, cc in enumerate(cv_obj.get("checks") or [], 1):
        if isinstance(cc, dict):
            cv_checks_by_idx[int(cc.get("check_index") or pos)] = cc

    has_catalog = isinstance(fact_catalog, dict) and bool(fact_catalog.get("facts"))
    if has_catalog and "facts_by_id" not in fact_catalog:
        fact_catalog = {**fact_catalog, "facts_by_id": {f["fact_id"]: f for f in fact_catalog["facts"] if isinstance(f, dict) and f.get("fact_id")}}

    if verify_fn is None and has_catalog:
        from . import claim_verification
        verify_fn = claim_verification.verify_claim_against_facts

    per_check: dict[int, dict[str, Any]] = {}
    changed_count = 0
    unaudited_count = 0
    is_historical_replay = False

    for idx, chk in enumerate(checks_in, 1):
        if not isinstance(chk, dict):
            continue
        cv_c = cv_checks_by_idx.get(idx) or {}
        saved_v = str(chk.get("verdict") or "UNVERIFIED").upper()
        schema_ver = str(chk.get("audit_schema_version") or cv_c.get("audit_schema_version") or "")

        if schema_ver == AUDIT_SCHEMA_VERSION:
            per_check[idx] = {
                "audit_schema_version": AUDIT_SCHEMA_VERSION,
                "reaudit_status": "current_g4",
                "historical_verdict": saved_v,
                "historical_verdict_label": verdict_zh.get(saved_v, saved_v),
                "reaudit_verdict": saved_v,
                "reaudit_verdict_label": verdict_zh.get(saved_v, saved_v),
                "reaudit_issues": list(chk.get("issues") or cv_c.get("issues") or []),
                "verified_parts": list(chk.get("verified_parts") or cv_c.get("verified_parts") or []),
                "missing_parts": list(chk.get("missing_parts") or cv_c.get("missing_parts") or []),
            }
            continue

        is_historical_replay = True
        if has_catalog and verify_fn is not None:
            stmt = str(chk.get("statement") or cv_c.get("statement") or "").strip()
            lim = str(chk.get("limitation") or cv_c.get("limitation") or "").strip()
            fids = list(chk.get("model_fact_ids") or cv_c.get("model_fact_ids") or chk.get("fact_ids") or [])
            eids = list(chk.get("model_evidence_ids") or cv_c.get("model_evidence_ids") or [])
            if not fids and not eids:
                eids = list(chk.get("evidence") or [])
            syn_claim = {
                "claim_id": str(cv_c.get("claim_id") or f"CHECK_{idx}"),
                "statement": stmt,
                "limitation": lim,
                "fact_ids": fids,
                "evidence_ids": eids,
                "verdict": str(chk.get("model_verdict") or cv_c.get("model_verdict") or saved_v),
                "judgment": str(chk.get("model_judgment") or cv_c.get("model_judgment") or ""),
                "stance": str(chk.get("model_stance") or cv_c.get("model_stance") or ""),
            }
            re_res = verify_fn(
                syn_claim,
                fact_catalog,
                clause_text=str(chk.get("item") or ""),
                check_index=idx,
                require_primary_source=True,
                require_fact_ids=bool(fids),
            )
            re_v = str(re_res.get("effective_verdict") or "UNVERIFIED").upper()
            changed = re_v != saved_v
            if changed:
                changed_count += 1
            per_check[idx] = {
                "audit_schema_version": AUDIT_SCHEMA_VERSION,
                "reaudit_status": "reaudited_changed" if changed else "reaudited_consistent",
                "historical_verdict": saved_v,
                "historical_verdict_label": verdict_zh.get(saved_v, saved_v),
                "reaudit_verdict": re_v,
                "reaudit_verdict_label": verdict_zh.get(re_v, re_v),
                "reaudit_issues": list(re_res.get("issues") or []),
                "verified_parts": list(re_res.get("verified_parts") or []),
                "missing_parts": list(re_res.get("missing_parts") or []),
                "reaudit_gaps": list(re_res.get("gaps") or []),
            }
        else:
            unaudited_count += 1
            per_check[idx] = {
                "audit_schema_version": "",
                "reaudit_status": "legacy_unaudited",
                "historical_verdict": saved_v,
                "historical_verdict_label": verdict_zh.get(saved_v, saved_v),
                "reaudit_verdict": "UNAUDITED",
                "reaudit_verdict_label": "历史记录 · 未经新版复核",
                "reaudit_issues": ["该历史记录缺少结构化事实目录，无法按当前复合条款规则重新核验。"],
                "verified_parts": [],
                "missing_parts": [
                    {
                        "dimension": "legacy_catalog",
                        "label": "历史记录未经新版复核",
                        "detail": "原记录保存于旧版规则下且未附带结构化事实目录，系统保留历史判定并提醒人工复查。",
                        "required_material": "如需按新版复合条款规则自动复核，请重新发起本轮多角色研究。",
                        "gap_code": "legacy_unaudited",
                    }
                ],
            }

    return {
        "is_historical_replay": is_historical_replay,
        "changed_clause_count": changed_count,
        "unaudited_clause_count": unaudited_count,
        "per_check": per_check,
    }
