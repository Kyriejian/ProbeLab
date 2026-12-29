"""Structured claim-to-evidence verification for grounded multi-role research (Batch G1).

Reusable domain module wired into ProbeLab's real "文献复算 -> 发起多角色证据研究" workflow:
- Extracts atomic, locator-tagged verifiable facts strictly from real read-only tool
  observations (audit_record.json, results.json, diagnostics.json, results_summary.csv,
  audit_report.md, plus generic numeric JSON/CSV evidence tables) with live SHA-256,
  round-freshness, allowlist-path, and same-project integrity checks.
- Distinguishes independent primary evidence from derived summary artifacts and separates
  distinct values/columns/components inside the same file.
- Routes concise role-/clause-relevant candidate facts to mitigate small-model first-item bias.
- Deterministically verifies structured claims & review checks (locator, value, sign, unit
  [% vs 百分点 vs unitless], precision, missing-vs-zero, sample size n & missing-data strategy,
  column/metric attribution, page anchors, epistemic boundaries [paper printed vs computed vs
  sensitivity vs author intent vs causation], completeness, and tamper/staleness).
- Enforces a strict one-way gate: keeps model judgment and rule judgment strictly separate,
  never fabricates signatures or upgrades REVISE/BLOCKED/UNVERIFIED to PASS, never silently
  accepts unverified free text, and emits machine-readable actionable gaps for G2 rework.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from pathlib import Path
from typing import Any

from ..files.workspace_fs import resolve_safe_path
from ..sse.bus import ActiveRunState
from . import compound_clause_audit, discovery

ALLOWED_EVIDENCE_PREFIX = "evidence/"
PRIMARY_EVIDENCE_FILES = frozenset({"audit_record.json", "results.json", "diagnostics.json", "remediated_diagnostics.json"})
DERIVED_EVIDENCE_FILES = frozenset({"results_summary.csv", "audit_report.md"})

# Strict numeric token regex that refuses partial-number substrings (e.g. "34" inside "342")
_NUM_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:\s*(%|百分点|个百分点|pp))?(?![A-Za-z0-9_.])"
)
# Safe single/multi-page patterns (Chinese & English) that NEVER swallow adjacent decimals, units, or n=
_PG_INT = r"\d+(?!\.\d)(?!\s*(?:%|百分点|个百分点|pp(?![A-Za-z])))"
_PAGE_LABELED_ZH_RE = re.compile(
    rf"(?:锚定)?页码\s*(?:为|是|=|:|：)\s*\[?\s*({_PG_INT}(?:\s*(?:,|，|、|和|与|-|–|~|至|到)\s*{_PG_INT})*)\s*\]?"
)
_PAGE_DI_ZH_RE = re.compile(
    rf"第\s*({_PG_INT}(?:\s*(?:,|，|、|和|与|-|–|~|至|到)\s*{_PG_INT})*)\s*页"
)
_PAGE_EN_RE = re.compile(
    rf"(?<![A-Za-z0-9_])(?:pages?|pp\.|p\.)\s*(?:=|:)?\s*\[?\s*({_PG_INT}(?:\s*(?:,|and|&|-|–)\s*{_PG_INT})*)\s*\]?(?![A-Za-z0-9_.%])",
    re.I,
)
_N_RE = re.compile(r"(?:(?<![A-Za-z0-9_])n\s*=\s*(\d+)(?![A-Za-z0-9_])|样本(?:量|数)?\s*(?:为|是|=|n=)?\s*(\d+)(?![A-Za-z0-9_.]))", re.I)
_PC_RE = re.compile(r"(?<![A-Za-z0-9_])(PC[1-9]\d*)(?!\s*\+\s*PC)(?![A-Za-z0-9_])", re.I)
_EID_RE = re.compile(r"(?<![A-Za-z0-9_])E[1-9]\d*(?![A-Za-z0-9_])")
_FID_RE = re.compile(r"(?<![A-Za-z0-9_])F[1-9]\d*(?![A-Za-z0-9_])")

_SOURCE_PAPER_RE = re.compile(r"论文印刷|论文宣称|论文目标|原文目标|原文宣称|印刷值|printed\s+(?:target|value)|paper\s+target", re.I)
_SOURCE_PRIMARY_RE = re.compile(r"(?:本地|本机)?主算|Path\s*A|主计算", re.I)
_SOURCE_CHECK_RE = re.compile(r"独立核对|Path\s*B|核对路", re.I)
_SOURCE_SENS_RE = re.compile(r"(?:全列)?敏感性", re.I)
_PLACEHOLDER_REASON_RE = re.compile(
    r"^(?:key_?findings|未核实的边界|未核实边界|核查完成|已核对|已核验|已确认|通过|符合要求|一致|无问题|ok|pass|done|verified|none|无)\.?$",
    re.I,
)


def _expand_page_token_list(raw_list: str) -> list[int]:
    """Expand a matched page list string like '3, 5' or '3、5' or '3-5' into individual page numbers."""
    pages: list[int] = []
    # Split by non-range separators first
    parts = re.split(r"\s*(?:,|，|、|和|与|and|&)\s*", raw_list.strip(), flags=re.I)
    for part in parts:
        part = part.strip()
        if not part:
            continue
        m_rng = re.fullmatch(r"(\d+)\s*(?:-|–|~|至|到)\s*(\d+)", part)
        if m_rng:
            a, b = int(m_rng.group(1)), int(m_rng.group(2))
            if 0 < b - a <= 10:
                pages.extend(range(a, b + 1))
            else:
                if a > 0:
                    pages.append(a)
                if b > 0:
                    pages.append(b)
        elif part.isdigit():
            val = int(part)
            if val > 0:
                pages.append(val)
    return pages


def extract_page_mentions(text: str) -> tuple[list[int], list[tuple[int, int]]]:
    """Extract all single/multi-page numbers and their exact character spans without swallowing adjacent values."""
    spans: list[tuple[int, int, list[int]]] = []
    for pat in (_PAGE_LABELED_ZH_RE, _PAGE_DI_ZH_RE, _PAGE_EN_RE):
        for m in pat.finditer(text or ""):
            pgs = _expand_page_token_list(m.group(1))
            if pgs:
                spans.append((m.start(), m.end(), pgs))
    spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    merged_spans: list[tuple[int, int]] = []
    pages: list[int] = []
    last_end = -1
    for s, e, pgs in spans:
        if s < last_end:
            continue
        merged_spans.append((s, e))
        pages.extend(pgs)
        last_end = e
    return pages, merged_spans


def _mask_page_mentions(text: str) -> str:
    """Replace matched page spans with spaces so page integers are verified as pages, never as metric observations."""
    _pages, spans = extract_page_mentions(text)
    if not spans:
        return text
    out: list[str] = []
    pos = 0
    for s, e in spans:
        out.append(text[pos:s])
        out.append(" " * (e - s))
        pos = e
    out.append(text[pos:])
    return "".join(out)

_AUTHOR_INTENT_ASSERT_RE = re.compile(
    r"(?:证实|证明|确证|表明|确认)[^。；\n]{0,18}(?:作者|原作者|原始\s*R?\s*脚本)[^。；\n]{0,18}(?:确实|一定|必然|采用|使用)[^。；\n]{0,16}(?:分项舍入|先舍入|舍入方式)"
    r"|(?:作者|原作者)[^。；\n]{0,12}(?:确实|一定|必然)(?:采用|使用)了?(?:分项舍入|先舍入)"
    r"|\bproves?\s+the\s+authors?\s+used\b",
    re.I,
)
_AUTHOR_INTENT_HEDGE_RE = re.compile(
    r"未运行|无法确认|无法证实|不能证实|不能证明|尚不能确认|仅可解释|可能由|不等于作者|未获取.*脚本|cannot confirm|not confirmed",
    re.I,
)
_CAUSAL_ASSERT_RE = re.compile(
    r"(?:证明|证实|表明|说明|显示)[^。；\n]{0,20}(?:导致|引起|造成|驱动|决定着|引发|诱发)"
    r"|(?:增加|升高|增大|减少|下降|变化)[^。；\n]{0,10}(?:导致|引起|造成|引发|驱动)"
    r"|\b(?:causes?|caused\s+by|leads?\s+to|results?\s+in)\b",
    re.I,
)
_CAUSAL_NEGATE_RE = re.compile(
    r"不能证明因果|不代表因果|不意味着因果|不构成因果|非因果|仅(?:为)?相关|不推导出?因果|correlation\s+is\s+not\s+causation|non-causal",
    re.I,
)
_DIFF_CONTEXT_RE = re.compile(r"差值|差异|相差|偏差|变化|增量|delta|diff", re.I)
_FOUR_COL_POLICY_RE = re.compile(r"四列完整|所选(?:分析)?列完整|所选列|complete_selected_columns", re.I)
_ALL_COL_POLICY_RE = re.compile(r"全列完整|全表完整|全部列完整|全变量完整|complete_all_columns", re.I)
_MISSING_ZERO_RE = re.compile(r"(?:目标(?:值)?|宣称(?:值|目标)?|论文目标)\s*(?:为|是|=|:)?\s*0(?:\.0+)?\s*(?:%|百分点)?(?![0-9.])", re.I)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sign_of(val: float | None) -> str:
    if val is None or not isinstance(val, (int, float)) or not math.isfinite(val):
        return "unknown"
    if abs(val) < 1e-15:
        return "zero"
    return "positive" if val > 0 else "negative"


def _norm_unit(unit: str | None) -> str:
    u = str(unit or "").strip()
    if u in {"个百分点", "pp", "PP"}:
        return "百分点"
    return u


def _safe_float(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str) and not v.strip():
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _precision_digits_of(raw_str: str | None) -> int | None:
    if raw_str is None:
        return None
    s = str(raw_str).strip().lstrip("+-")
    if not s or not re.fullmatch(r"\d+(?:\.\d+)?", s):
        return None
    return len(s.partition(".")[2]) if "." in s else 0


def _gap(
    code: str,
    detail: str,
    *,
    check_index: int | None = None,
    claim_id: str = "",
    evidence_ids: list[str] | None = None,
    fact_ids: list[str] | None = None,
    actionable_hint: str = "",
    reworkable: bool = True,
) -> dict[str, Any]:
    default_hints = {
        "source_file_corrupted": "重新从已校验复算记录同步白名单证据文件，或重新执行离线复算后再复核。",
        "cross_project_evidence": "禁止跨项目引用证据；请仅在当前项目的工作区 evidence/ 下核验。",
        "stale_evidence": "当前轮次需重新调用只读工具读取并核验证据文件，不可沿用过期轮次编号。",
        "missing_page_anchor": "补充论文原文页码定位或明确标注页码未知，不得杜撰页码。",
        "wrong_page_anchor": "核对 audit_record.json 中已锚定的物理页码，修正错误页码引用。",
        "missing_all_col_sensitivity": "补充读取 diagnostics.json 或执行全列完整敏感性核查，不可跳过敏感性条款。",
        "wrong_citation": "核对本轮实际工具登记的 [E#] 与候选事实编号 [F#]，删除不存在或错配引用。",
        "irrelevant_citation": "为该条款选择与核对内容直接对应的主证据事实（如数值/敏感性/原文锚点），勿泛引无关文件。",
        "derived_evidence_only": "数值与原文锚点结论须关联独立主证据（audit_record.json / results.json / diagnostics.json），不可仅凭派生摘要通过。",
        "sign_mismatch": "核对指标正负号（如负相关 r < 0），修正符号冲突后再提交复核。",
        "unit_mismatch": "严格区分水平单位（% 或无单位）与差值单位（百分点），Pearson r 不附加百分号。",
        "sample_policy_mismatch": "严格区分所选分析列完整（complete_selected_columns）与全列完整（complete_all_columns）样本策略及对应 n。",
        "sample_size_mismatch": "对照 results.json / diagnostics.json 修正样本量 n，禁止使用截断数字或总行数替代有效样本量。",
        "column_or_metric_mismatch": "核对数值对应的具体测量列、主成分分量或分组名称，避免把不同列/分量或总和张冠李戴。",
        "missing_vs_zero_confusion": "缺失/未登记目标值应标记为未知（null/未登记），严禁当作 0 参与比较。",
        "value_mismatch": "逐项对照主算、独立核对、敏感性与论文印刷值，修正与证据不符的数值或过期数值。",
        "unverified_author_intent": "分项舍入可解释差值不等于证实作者采用该方法；如需确认需向研究者请求作者原始脚本。",
        "correlation_as_causation": "相关系数/PCA 仅反映统计关联，改写为相关性表述并明确声明不可推导因果。",
        "needs_external_material": "当前工作区缺少外部原始材料（如作者原始脚本或缺失原文页），请向研究者请求补充或保留缺口。",
        "missing_checklist_item": "补齐全部核对清单条款（1..N）的逐条判定，不得遗漏。",
        "duplicate_checklist_item": "每个核对条款编号只能出现一次，删除重复条款并重新评审。",
        "truncated_or_malformed_output": "模型输出被截断或非合法结构化格式，请缩短上下文后重试该阶段。",
        "unverified_free_text": "请给出带候选事实编号 [F#] 与可核查字段/数值依据的结构化判断，避免空泛自由文本。",
        "model_uncertainty_or_refusal": "模型自身判定为 REVISE/BLOCKED 或证据不足，系统保留原判定不自动放行。",
        "citation_contradiction": "正文提及的事实/证据编号与结构化 fact_ids/evidence_ids 互相矛盾，请保持一致并重新核验。",
        "duplicate_citation": "结构化引用列表包含无意义的重复编号，请去重并只选择与本条款直接对应的事实。",
        "insufficient_facts": "所选事实未覆盖条款要求比较的全部维度（如双样本策略或双路对照），请补充对应事实或标注证据不足。",
        "title_echo_or_off_topic": "判定理由仅复述条款标题、使用占位符或答非所问，缺少具体可核查的实测数值/范围/边界依据。",
        "truncated_column_name": "测量列清单在输出中被截断或未闭合，请核对输入与方法定义并完整列出全部适用列。",
        "missing_column_coverage": "测量列未完整覆盖全部适用列，请对照输入与方法记录补齐缺失列名。",
        "wrong_column_name": "测量列清单包含错误或未登记的列名，请对照输入与方法记录修正列名。",
        "duplicate_column_name": "测量列清单存在重复列名，请去除重复并完整覆盖全部唯一适用列。",
        "missing_column_spec_fact": "请补充核对并引用输入与方法定义事实（audit_record.json#inputs_and_method），勿仅凭论文摘要上下文放行。",
        "missing_boundary_disclosure_fact": "请核对并引用已披露的未核实缺口字段（remaining_gaps / audit_report#limitations），勿仅凭敏感性数值支持边界条款。",
        "statement_off_topic_for_boundary": "请在正文中直接说明核验记录明示的未核实缺口与边界，勿仅在限制说明附注。",
        "missing_rounding_evidence": "请补充核对并引用精度/比较事实（results.json#comparison 或 diagnostics#precision）核实舍入差异。",
        "rounding_diff_mismatch": "请准确区分主算与印刷值的未舍入差值及显示舍入差值，并与比较记录核对一致。",
        "unverified_limitation_claim": "限制说明中的具体数值与边界必须由所选事实逐项支撑，不可作为免责说明跳过。",
    }
    non_reworkable_codes = {"source_file_corrupted", "cross_project_evidence", "needs_external_material"}
    return {
        "code": code,
        "check_index": check_index,
        "claim_id": claim_id,
        "evidence_ids": list(evidence_ids or []),
        "fact_ids": list(fact_ids or []),
        "detail": detail,
        "actionable_hint": actionable_hint or default_hints.get(code, "核对原始证据后修订对应条款。"),
        "reworkable": False if code in non_reworkable_codes else bool(reworkable),
    }


def _verify_evidence_part(
    part: dict[str, Any],
    executor: Any,
    *,
    current_round: int,
    expected_project_id: str = "",
    expected_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate one tool-registered [E#] part for allowlist path, project, round, and live SHA-256."""
    eid = str(part.get("evidence_id") or "")
    tool_name = str(part.get("name") or "")
    part_round = int(part.get("round") or 0)
    file_info = part.get("file") if isinstance(part.get("file"), dict) else {}
    rel_path = str(file_info.get("path") or (part.get("input") or {}).get("path") or "").replace("\\", "/")
    part_pid = str(part.get("project_id") or "")

    issues: list[str] = []
    status = "verified"

    if expected_project_id and part_pid and part_pid != expected_project_id:
        status = "cross_project"
        issues.append(f"[{eid}] 属于其他项目（{part_pid}），禁止跨项目复用。")

    if part_round != current_round:
        if status == "verified":
            status = "stale"
        issues.append(f"[{eid}] 属于第 {part_round} 轮（当前第 {current_round} 轮），已过期需重新读取。")

    if not rel_path or not rel_path.startswith(ALLOWED_EVIDENCE_PREFIX) or ".." in rel_path.split("/"):
        if status == "verified":
            status = "out_of_scope"
        issues.append(f"[{eid}] 路径 `{rel_path or '未知'}` 不在允许的 `{ALLOWED_EVIDENCE_PREFIX}` 只读范围内。")

    live_bytes: bytes | None = None
    live_sha = ""
    if status in {"verified", "stale"} and rel_path:
        try:
            target = resolve_safe_path(executor.workspace_root, rel_path)
            if not target.is_file():
                status = "corrupted"
                issues.append(f"[{eid}] 证据文件 `{rel_path}` 已缺失。")
            else:
                live_bytes = target.read_bytes()
                live_sha = _sha256_bytes(live_bytes)
                rec_sha = str(file_info.get("sha256") or "")
                rec_bytes = file_info.get("bytes")
                rec_mtime = file_info.get("modified_ns")
                stat = target.stat()
                if rec_sha and live_sha != rec_sha:
                    status = "corrupted"
                    issues.append(f"[{eid}] `{rel_path}` 实时 SHA-256 与读取时指纹不一致（文件已变更或损坏）。")
                elif not rec_sha and (
                    (rec_bytes is not None and stat.st_size != rec_bytes)
                    or (rec_mtime is not None and stat.st_mtime_ns != rec_mtime)
                ):
                    status = "corrupted"
                    issues.append(f"[{eid}] `{rel_path}` 大小或修改时间已变化。")
                basename = Path(rel_path).name
                if expected_hashes and basename in expected_hashes and live_sha != expected_hashes[basename]:
                    status = "corrupted"
                    issues.append(f"[{eid}] `{rel_path}` 校验和与源复算登记指纹不一致（可能被篡改）。")
        except (ValueError, OSError) as exc:
            status = "corrupted"
            issues.append(f"[{eid}] 读取证据文件失败：{exc}")

    basename = Path(rel_path).name if rel_path else ""
    independence = "derived_summary" if basename in DERIVED_EVIDENCE_FILES else "primary_source"
    return {
        "evidence_id": eid,
        "tool": tool_name,
        "round": part_round,
        "path": rel_path,
        "basename": basename,
        "independence": independence,
        "integrity": status,
        "issues": issues,
        "sha256": live_sha or str(file_info.get("sha256") or ""),
        "bytes": len(live_bytes) if live_bytes is not None else int(file_info.get("bytes") or 0),
        "_raw_bytes": live_bytes,
    }


def extract_evidence_facts(
    state: ActiveRunState,
    executor: Any,
    *,
    project_id: str = "",
    expected_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build an atomic, live-verified fact catalog strictly from tool-read evidence parts in state."""
    p = state.progress or {}
    current_round = int(p.get("round") or 1)
    exp_pid = project_id or str(p.get("project_id") or "")
    exp_hashes = expected_hashes if expected_hashes is not None else (p.get("grounded_evidence_hashes") or {})

    evidence_index: dict[str, dict[str, Any]] = {}
    corrupted_ids: list[str] = []
    stale_ids: list[str] = []
    cross_project_ids: list[str] = []
    facts: list[dict[str, Any]] = []
    context_meta: dict[str, Any] = {
        "effective_method": "unknown",
        "metric_definition": "",
        "columns": [],
        "group_column": "",
        "unit": "",
        "diff_unit": "",
        "input_sha256": "",
        "anchor_pages": [],
        "paper_identifier": "",
        "target_value": None,
        "target_numeric": None,
        "precision_digits": None,
        "has_sensitivity": False,
        "known_columns_and_metrics": set(),
    }

    # First pass: validate every registered tool part
    valid_parts: list[dict[str, Any]] = []
    for part in discovery.collect(state):
        ev = _verify_evidence_part(
            part,
            executor,
            current_round=current_round,
            expected_project_id=exp_pid,
            expected_hashes=exp_hashes,
        )
        eid = ev["evidence_id"]
        evidence_index[eid] = {k: v for k, v in ev.items() if k != "_raw_bytes"}
        if ev["integrity"] == "corrupted":
            corrupted_ids.append(eid)
        elif ev["integrity"] == "stale":
            stale_ids.append(eid)
        elif ev["integrity"] == "cross_project":
            cross_project_ids.append(eid)
        elif ev["integrity"] == "verified":
            valid_parts.append(ev)

    # Pre-read audit_record.json if verified so results.json / diagnostics.json inherit method/columns/unit cleanly
    audit_obj: dict[str, Any] = {}
    for ev in valid_parts:
        if ev["basename"] == "audit_record.json" and ev["_raw_bytes"]:
            try:
                parsed = json.loads(ev["_raw_bytes"].decode("utf-8"))
                if isinstance(parsed, dict):
                    audit_obj = parsed
            except (ValueError, UnicodeDecodeError):
                ev["integrity"] = "corrupted"
                ev["issues"].append(f"[{ev['evidence_id']}] audit_record.json 非合法 JSON。")
                evidence_index[ev["evidence_id"]]["integrity"] = "corrupted"
                corrupted_ids.append(ev["evidence_id"])
            break

    if audit_obj:
        inp = audit_obj.get("inputs_and_method") or {}
        tgt = audit_obj.get("paper_target") or {}
        eff_m = str(inp.get("effective_method") or "unknown").lower()
        lvl_u = "" if eff_m == "pearson" else _norm_unit(tgt.get("unit") or ("%" if eff_m == "pca" else ""))
        diff_u = "" if eff_m == "pearson" else _norm_unit(tgt.get("diff_unit") or ("百分点" if lvl_u == "%" else lvl_u))
        t_raw = tgt.get("target_value")
        t_raw_s = None if t_raw is None or str(t_raw).strip() == "" else str(t_raw).strip()
        t_num = _safe_float(tgt.get("target_numeric") if tgt.get("target_numeric") is not None else t_raw_s)
        pages = [int(x) for x in (tgt.get("anchor_pages") or []) if isinstance(x, (int, float)) and int(x) > 0]
        cols = [str(c) for c in (inp.get("columns") or []) if str(c).strip()]
        context_meta.update(
            {
                "effective_method": eff_m,
                "metric_definition": str(inp.get("metric_definition") or eff_m),
                "columns": cols,
                "group_column": str(inp.get("group_column") or ""),
                "unit": lvl_u,
                "diff_unit": diff_u,
                "input_sha256": str(inp.get("data_sha256") or ""),
                "anchor_pages": pages,
                "paper_identifier": str(tgt.get("paper_identifier") or ""),
                "target_value": t_raw_s,
                "target_numeric": t_num,
                "precision_digits": int(tgt["precision_digits"]) if tgt.get("precision_digits") is not None and t_raw_s is not None else _precision_digits_of(t_raw_s),
            }
        )
        context_meta["known_columns_and_metrics"].update(cols)

    def _add_fact(entry: dict[str, Any]) -> None:
        fid = f"F{len(facts) + 1}"
        val = _safe_float(entry.get("value"))
        fact = {
            "fact_id": fid,
            "evidence_id": entry["evidence_id"],
            "round": current_round,
            "source_file": entry["source_file"],
            "source_type": entry["source_type"],
            "independence": entry["independence"],
            "derived_from": entry.get("derived_from", ""),
            "locator": entry["locator"],
            "page": entry.get("page"),
            "excerpt": str(entry.get("excerpt") or "")[:240],
            "metric": str(entry.get("metric") or context_meta["metric_definition"] or "unknown"),
            "effective_method": str(entry.get("effective_method") or context_meta["effective_method"] or "unknown"),
            "columns": list(entry.get("columns") or []),
            "group_column": str(entry.get("group_column") or ""),
            "group_name": str(entry.get("group_name") or ""),
            "sample_policy": str(entry.get("sample_policy") or "unknown"),
            "n": int(entry["n"]) if isinstance(entry.get("n"), (int, float)) and not isinstance(entry.get("n"), bool) else None,
            "dropped_rows": int(entry["dropped_rows"]) if isinstance(entry.get("dropped_rows"), (int, float)) else None,
            "missing_cells": int(entry["missing_cells"]) if isinstance(entry.get("missing_cells"), (int, float)) else None,
            "value": val,
            "value_raw": entry.get("value_raw"),
            "sign": _sign_of(val),
            "unit": _norm_unit(entry.get("unit")),
            "diff_unit": _norm_unit(entry.get("diff_unit")),
            "precision_digits": entry.get("precision_digits"),
            "input_sha256": str(entry.get("input_sha256") or context_meta["input_sha256"] or ""),
            "evidence_sha256": entry["evidence_sha256"],
            "summary": str(entry.get("summary") or ""),
            "tags": list(entry.get("tags") or []),
            "extra": dict(entry.get("extra") or {}),
        }
        facts.append(fact)

    # Second pass: extract structured atomic facts from each verified evidence file
    for ev in valid_parts:
        if ev["integrity"] != "verified" or not ev["_raw_bytes"]:
            continue
        eid = ev["evidence_id"]
        rel = ev["path"]
        base = ev["basename"]
        ev_sha = ev["sha256"]

        if base == "audit_record.json" and audit_obj:
            tgt = audit_obj.get("paper_target") or {}
            inp = audit_obj.get("inputs_and_method") or {}
            comp = audit_obj.get("comparison_summary") or {}
            extra = audit_obj.get("extra_analyses") or {}
            in_sum = inp.get("input_summary") or {}
            excerpts = tgt.get("evidence_excerpts") or []
            ex_text = str(excerpts[0].get("snippet") or "")[:200] if excerpts and isinstance(excerpts[0], dict) else ""
            pages = context_meta["anchor_pages"]
            page_loc = f"@ page {','.join(str(x) for x in pages)}" if pages else "@ page unknown"
            t_raw_s = context_meta["target_value"]
            t_num = context_meta["target_numeric"]
            u = context_meta["unit"]
            _add_fact(
                {
                    "evidence_id": eid,
                    "source_file": rel,
                    "source_type": "paper_target",
                    "independence": "primary_source",
                    "locator": f"audit_record.json#paper_target {page_loc}",
                    "page": pages if pages else None,
                    "excerpt": ex_text,
                    "metric": context_meta["metric_definition"],
                    "effective_method": context_meta["effective_method"],
                    "columns": context_meta["columns"],
                    "group_column": context_meta["group_column"],
                    "sample_policy": "unknown",
                    "n": None,
                    "value": t_num,
                    "value_raw": t_raw_s,
                    "unit": u,
                    "diff_unit": context_meta["diff_unit"],
                    "precision_digits": context_meta["precision_digits"],
                    "evidence_sha256": ev_sha,
                    "summary": (
                        f"论文印刷目标={t_raw_s + u if t_raw_s is not None else '未知/未登记'}；"
                        f"锚定页码={pages if pages else '未知'}；"
                        f"方法={context_meta['effective_method']}；测量列={context_meta['columns'] or '未知'}"
                    ),
                    "tags": ["paper_anchor", "columns", "target"],
                }
            )
            _add_fact(
                {
                    "evidence_id": eid,
                    "source_file": rel,
                    "source_type": "input_dataset_spec",
                    "independence": "primary_source",
                    "locator": "audit_record.json#inputs_and_method",
                    "page": None,
                    "metric": context_meta["metric_definition"],
                    "effective_method": context_meta["effective_method"],
                    "columns": context_meta["columns"],
                    "group_column": context_meta["group_column"],
                    "sample_policy": str(inp.get("missing_policy") or "complete_selected_columns"),
                    "n": in_sum.get("used_rows"),
                    "dropped_rows": in_sum.get("dropped_rows"),
                    "missing_cells": in_sum.get("missing_cells"),
                    "value": None,
                    "unit": u,
                    "diff_unit": context_meta["diff_unit"],
                    "evidence_sha256": ev_sha,
                    "summary": (
                        f"样本策略={inp.get('missing_policy') or 'complete_selected_columns'}；"
                        f"总行数={in_sum.get('rows_total', '未知')}，有效 n={in_sum.get('used_rows', '未知')}，"
                        f"剔除={in_sum.get('dropped_rows', '未知')} 行，缺失格={in_sum.get('missing_cells', '未知')}；"
                        f"列={context_meta['columns']}"
                    ),
                    "tags": ["columns", "missing_policy", "sample_n"],
                    "extra": {"rows_total": in_sum.get("rows_total")},
                }
            )
            # Grouped auxiliary correlations (distinct per group!)
            gc = extra.get("grouped_correlations") if isinstance(extra, dict) else None
            if isinstance(gc, dict):
                if _safe_float(gc.get("overall_r")) is not None:
                    _add_fact(
                        {
                            "evidence_id": eid,
                            "source_file": rel,
                            "source_type": "grouped_analysis",
                            "independence": "primary_source",
                            "locator": "audit_record.json#extra_analyses.grouped_correlations.overall_r",
                            "metric": "grouped_overall_pearson_r",
                            "effective_method": "pearson",
                            "columns": context_meta["columns"][:2],
                            "group_column": context_meta["group_column"],
                            "group_name": "overall",
                            "sample_policy": "complete_selected_columns",
                            "n": in_sum.get("used_rows"),
                            "value": gc.get("overall_r"),
                            "unit": "",
                            "evidence_sha256": ev_sha,
                            "summary": f"辅助分组分析合并总体 Pearson r={float(gc['overall_r']):.6f}（n={in_sum.get('used_rows', '未知')}，无单位）",
                            "tags": ["grouped", "auxiliary", "correlation"],
                        }
                    )
                for idx_g, grp in enumerate(gc.get("groups") or []):
                    if not isinstance(grp, dict) or _safe_float(grp.get("value")) is None:
                        continue
                    gname = str(grp.get("name") or f"group_{idx_g}")
                    context_meta["known_columns_and_metrics"].add(gname)
                    _add_fact(
                        {
                            "evidence_id": eid,
                            "source_file": rel,
                            "source_type": "grouped_analysis",
                            "independence": "primary_source",
                            "locator": f"audit_record.json#extra_analyses.grouped_correlations.groups[{idx_g}:{gname}]",
                            "metric": f"grouped_pearson_r:{gname}",
                            "effective_method": "pearson",
                            "columns": context_meta["columns"][:2],
                            "group_column": context_meta["group_column"],
                            "group_name": gname,
                            "sample_policy": "grouped_subset",
                            "n": grp.get("n"),
                            "value": grp.get("value"),
                            "unit": "",
                            "evidence_sha256": ev_sha,
                            "summary": f"辅助分组 {gname} Pearson r={float(grp['value']):.6f}（n={grp.get('n', '未知')}，无单位）",
                            "tags": ["grouped", "auxiliary", "correlation"],
                        }
                    )
            rem_gaps = [str(g).strip() for g in (comp.get("remaining_gaps") or []) if str(g).strip()]
            if rem_gaps:
                _add_fact(
                    {
                        "evidence_id": eid,
                        "source_file": rel,
                        "source_type": "limitation_disclosure",
                        "independence": "primary_source",
                        "locator": "audit_record.json#comparison_summary.remaining_gaps",
                        "excerpt": "；".join(rem_gaps[:3]),
                        "metric": "remaining_gaps",
                        "effective_method": context_meta["effective_method"],
                        "columns": context_meta["columns"],
                        "value": None,
                        "unit": "",
                        "evidence_sha256": ev_sha,
                        "summary": f"已披露未核实缺口：{'；'.join(rem_gaps[:3])}",
                        "tags": ["limitation", "gaps"],
                    }
                )

        elif base == "results.json":
            try:
                res_obj = json.loads(ev["_raw_bytes"].decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                evidence_index[eid]["integrity"] = "corrupted"
                corrupted_ids.append(eid)
                continue
            prim = res_obj.get("primary") if isinstance(res_obj, dict) else None
            chk = res_obj.get("check") if isinstance(res_obj, dict) else None
            comp_r = res_obj.get("comparison") if isinstance(res_obj, dict) else None
            eff_m = context_meta["effective_method"]
            if eff_m == "unknown":
                eff_m = "pca" if (isinstance(prim, dict) and prim.get("components")) else "pearson"
                context_meta["effective_method"] = eff_m
            lvl_u = context_meta["unit"] or ("%" if eff_m == "pca" else "")
            diff_u = context_meta["diff_unit"] or ("百分点" if lvl_u == "%" else "")

            if isinstance(prim, dict) and _safe_float(prim.get("value")) is not None:
                pv = float(prim["value"])
                _add_fact(
                    {
                        "evidence_id": eid,
                        "source_file": rel,
                        "source_type": "primary_calculation",
                        "independence": "primary_source",
                        "locator": "results.json#primary.value",
                        "metric": context_meta["metric_definition"] or eff_m,
                        "effective_method": eff_m,
                        "columns": context_meta["columns"],
                        "sample_policy": "complete_selected_columns",
                        "n": prim.get("used"),
                        "dropped_rows": prim.get("dropped"),
                        "value": pv,
                        "value_raw": f"{pv:.6f}",
                        "unit": lvl_u,
                        "diff_unit": diff_u,
                        "precision_digits": 6,
                        "evidence_sha256": ev_sha,
                        "summary": (
                            f"主算（Path A, {eff_m}）={pv:.6f}{lvl_u}；"
                            f"所选列完整样本 n={prim.get('used', '未知')}，剔除={prim.get('dropped', '未知')} 行"
                        ),
                        "tags": ["primary_numeric", "sample_n", "missing_policy"],
                    }
                )
                for idx_c, cval in enumerate(prim.get("components") or [], 1):
                    cf = _safe_float(cval)
                    if cf is None:
                        continue
                    pc_label = f"PC{idx_c}"
                    context_meta["known_columns_and_metrics"].add(pc_label)
                    _add_fact(
                        {
                            "evidence_id": eid,
                            "source_file": rel,
                            "source_type": "primary_component",
                            "independence": "primary_source",
                            "locator": f"results.json#primary.components[{idx_c - 1}]",
                            "metric": f"pca_{pc_label.lower()}",
                            "effective_method": "pca",
                            "columns": [pc_label],
                            "sample_policy": "complete_selected_columns",
                            "n": prim.get("used"),
                            "value": cf,
                            "value_raw": f"{cf:.4f}",
                            "unit": "%",
                            "diff_unit": "百分点",
                            "precision_digits": 4,
                            "evidence_sha256": ev_sha,
                            "summary": f"主成分分量 {pc_label}={cf:.4f}%（n={prim.get('used', '未知')}）",
                            "tags": ["primary_numeric", "component"],
                        }
                    )

            if isinstance(chk, dict) and _safe_float(chk.get("value")) is not None:
                cv = float(chk["value"])
                mdiff = _safe_float((comp_r or {}).get("method_difference"))
                if mdiff is None and isinstance(prim, dict) and _safe_float(prim.get("value")) is not None:
                    mdiff = abs(float(prim["value"]) - cv)
                _add_fact(
                    {
                        "evidence_id": eid,
                        "source_file": rel,
                        "source_type": "independent_check",
                        "independence": "primary_source",
                        "locator": "results.json#check.value",
                        "metric": context_meta["metric_definition"] or eff_m,
                        "effective_method": eff_m,
                        "columns": context_meta["columns"],
                        "sample_policy": "complete_selected_columns",
                        "n": chk.get("used"),
                        "value": cv,
                        "value_raw": f"{cv:.6f}",
                        "unit": lvl_u,
                        "diff_unit": diff_u,
                        "precision_digits": 6,
                        "evidence_sha256": ev_sha,
                        "summary": (
                            f"独立核对（Path B, {eff_m}）={cv:.6f}{lvl_u}（n={chk.get('used', '未知')}）；"
                            f"两路差={f'{mdiff:.2e}' if mdiff is not None else '未知'}"
                        ),
                        "tags": ["check_numeric", "primary_numeric"],
                        "extra": {"method_difference": mdiff, "methods_agree": bool((comp_r or {}).get("methods_agree", True))},
                    }
                )

            if isinstance(comp_r, dict):
                t_num = _safe_float(comp_r.get("target"))
                p_num = _safe_float((prim or {}).get("value"))
                delta_u = (p_num - t_num) if (p_num is not None and t_num is not None) else None
                rounded_dir = comp_r.get("rounded")
                rounded_parts = comp_r.get("separate_rounding")
                _add_fact(
                    {
                        "evidence_id": eid,
                        "source_file": rel,
                        "source_type": "precision_rounding",
                        "independence": "primary_source",
                        "locator": "results.json#comparison",
                        "metric": "target_comparison_and_rounding",
                        "effective_method": eff_m,
                        "columns": context_meta["columns"],
                        "sample_policy": "complete_selected_columns",
                        "n": (prim or {}).get("used"),
                        "value": delta_u,
                        "value_raw": f"{delta_u:+.6f}" if delta_u is not None else None,
                        "unit": diff_u,
                        "diff_unit": diff_u,
                        "precision_digits": _precision_digits_of(str(rounded_dir)) if rounded_dir is not None else None,
                        "evidence_sha256": ev_sha,
                        "summary": (
                            f"未舍入差值={f'{delta_u:+.6f} {diff_u}'.strip() if delta_u is not None else '无目标值'}；"
                            f"直接舍入={f'{rounded_dir}{lvl_u}' if rounded_dir is not None else '未知'}；"
                            f"分项舍入={f'{rounded_parts}{lvl_u}' if rounded_parts is not None else '无'}；"
                            f"直接匹配印刷={comp_r.get('matches_printed')}"
                        ),
                        "tags": ["rounding", "diff", "primary_numeric"],
                        "extra": {
                            "rounded_direct": _safe_float(rounded_dir),
                            "rounded_direct_raw": str(rounded_dir) if rounded_dir is not None else None,
                            "rounded_by_parts": _safe_float(rounded_parts),
                            "rounded_by_parts_raw": str(rounded_parts) if rounded_parts is not None else None,
                            "matches_printed": comp_r.get("matches_printed"),
                            "target_numeric": t_num,
                        },
                    }
                )

        elif base in {"diagnostics.json", "remediated_diagnostics.json"}:
            try:
                diag_obj = json.loads(ev["_raw_bytes"].decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                evidence_index[eid]["integrity"] = "corrupted"
                corrupted_ids.append(eid)
                continue
            rows_d = diag_obj.get("rows") if isinstance(diag_obj, dict) else None
            prec_d = diag_obj.get("precision") if isinstance(diag_obj, dict) else None
            eff_m = context_meta["effective_method"]
            lvl_u = context_meta["unit"] or ("%" if eff_m == "pca" else "")
            diff_u = context_meta["diff_unit"] or ("百分点" if lvl_u == "%" else "")

            if isinstance(rows_d, dict) and (rows_d.get("n") is not None or _safe_float(rows_d.get("value")) is not None):
                context_meta["has_sensitivity"] = True
                rv = _safe_float(rows_d.get("value"))
                _add_fact(
                    {
                        "evidence_id": eid,
                        "source_file": rel,
                        "source_type": "sensitivity_analysis",
                        "independence": "primary_source",
                        "locator": f"{base}#rows",
                        "metric": f"{context_meta['metric_definition'] or eff_m}_all_complete",
                        "effective_method": eff_m,
                        "columns": context_meta["columns"],
                        "sample_policy": "complete_all_columns",
                        "n": rows_d.get("n"),
                        "value": rv,
                        "value_raw": f"{rv:.6f}" if rv is not None else None,
                        "unit": lvl_u,
                        "diff_unit": diff_u,
                        "precision_digits": 6 if rv is not None else None,
                        "evidence_sha256": ev_sha,
                        "summary": (
                            f"全列完整敏感性（complete_all_columns）n={rows_d.get('n', '未知')}，"
                            f"估计值={f'{rv:.6f}{lvl_u}' if rv is not None else '未知'}，consistent={rows_d.get('consistent')}"
                        ),
                        "tags": ["sensitivity", "missing_policy", "sample_n"],
                    }
                )

            if isinstance(prec_d, dict):
                dr = prec_d.get("direct")[0] if isinstance(prec_d.get("direct"), list) and prec_d.get("direct") else prec_d.get("direct")
                pr = prec_d.get("by_parts")[0] if isinstance(prec_d.get("by_parts"), list) and prec_d.get("by_parts") else prec_d.get("by_parts")
                _add_fact(
                    {
                        "evidence_id": eid,
                        "source_file": rel,
                        "source_type": "precision_rounding",
                        "independence": "primary_source",
                        "locator": f"{base}#precision",
                        "metric": "precision_rounding_audit",
                        "effective_method": eff_m,
                        "columns": context_meta["columns"],
                        "value": _safe_float(dr),
                        "value_raw": str(dr) if dr is not None else None,
                        "unit": lvl_u,
                        "diff_unit": diff_u,
                        "precision_digits": _precision_digits_of(str(dr)) if dr is not None else None,
                        "evidence_sha256": ev_sha,
                        "summary": (
                            f"精度核查：直接舍入={f'{dr}{lvl_u}' if dr is not None else '未知'}，"
                            f"分项先舍入再相加={f'{pr}{lvl_u}' if pr is not None else '无'}，"
                            f"parts_match={prec_d.get('parts_match')}（仅说明算术可能性，不证实作者原始脚本）"
                        ),
                        "tags": ["rounding", "sensitivity"],
                        "extra": {
                            "rounded_direct": _safe_float(dr),
                            "rounded_direct_raw": str(dr) if dr is not None else None,
                            "rounded_by_parts": _safe_float(pr),
                            "rounded_by_parts_raw": str(pr) if pr is not None else None,
                            "parts_match": prec_d.get("parts_match"),
                        },
                    }
                )

        elif base == "results_summary.csv":
            try:
                text = ev["_raw_bytes"].decode("utf-8", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                for row_idx, row in enumerate(reader, 2):
                    pv = _safe_float(row.get("primary_value"))
                    sec = str(row.get("section") or "row").strip()
                    met = str(row.get("metric") or "").strip()
                    ru = _norm_unit(row.get("unit"))
                    rn = int(float(row["used_rows"])) if _safe_float(row.get("used_rows")) is not None else None
                    _add_fact(
                        {
                            "evidence_id": eid,
                            "source_file": rel,
                            "source_type": "summary_table",
                            "independence": "derived_summary",
                            "derived_from": "evidence/results.json",
                            "locator": f"results_summary.csv#row{row_idx}:{sec}:{met}",
                            "metric": met or sec,
                            "effective_method": context_meta["effective_method"],
                            "columns": [met] if met else context_meta["columns"],
                            "sample_policy": "complete_selected_columns" if sec.startswith("primary") else "grouped_subset",
                            "n": rn,
                            "value": pv,
                            "value_raw": str(row.get("primary_value") or "").strip() or None,
                            "unit": ru,
                            "diff_unit": "百分点" if ru == "%" else ru,
                            "evidence_sha256": ev_sha,
                            "summary": f"派生摘要表第{row_idx}行 [{sec}/{met}] 主值={row.get('primary_value') or '—'}{ru}，n={rn if rn is not None else '未知'}（派生自 results.json）",
                            "tags": ["derived_summary", "table"],
                        }
                    )
            except Exception:
                pass

        elif base == "audit_report.md":
            md_txt = ev["_raw_bytes"].decode("utf-8", errors="replace")
            lim_lines = [
                ln.strip("-* ").strip()
                for ln in md_txt.splitlines()
                if any(k in ln for k in ("未运行", "局限", "缺口", "仅验证", "不代表", "未证实", "限制"))
            ]
            excerpt = "；".join(lim_lines[:3])[:220] or "核查报告披露验证范围与未核实缺口。"
            _add_fact(
                {
                    "evidence_id": eid,
                    "source_file": rel,
                    "source_type": "audit_report_limitation",
                    "independence": "derived_summary",
                    "derived_from": "evidence/audit_record.json",
                    "locator": "audit_report.md#limitations",
                    "excerpt": excerpt,
                    "metric": "report_limitations",
                    "effective_method": context_meta["effective_method"],
                    "columns": context_meta["columns"],
                    "value": None,
                    "unit": "",
                    "evidence_sha256": ev_sha,
                    "summary": f"核查报告（派生摘要）边界说明：{excerpt}",
                    "tags": ["limitation", "gaps", "derived_summary"],
                }
            )

        elif base.endswith(".csv"):
            # Generic CSV evidence table support: each numeric column cell gets its own distinct locator & column!
            try:
                text = ev["_raw_bytes"].decode("utf-8", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                for row_idx, row in enumerate(reader, 2):
                    if row_idx > 25:
                        break
                    for col_name, cell_val in row.items():
                        if not col_name:
                            continue
                        fv = _safe_float(cell_val)
                        if fv is None:
                            continue
                        context_meta["known_columns_and_metrics"].add(col_name)
                        _add_fact(
                            {
                                "evidence_id": eid,
                                "source_file": rel,
                                "source_type": "table_measurement",
                                "independence": "primary_source",
                                "locator": f"{base}#row{row_idx}:{col_name}",
                                "metric": col_name,
                                "effective_method": context_meta["effective_method"],
                                "columns": [col_name],
                                "sample_policy": "unknown",
                                "value": fv,
                                "value_raw": str(cell_val).strip(),
                                "unit": "",
                                "evidence_sha256": ev_sha,
                                "summary": f"表 {base} 第{row_idx}行 列 {col_name}={str(cell_val).strip()}",
                                "tags": ["primary_numeric", "columns", "table"],
                            }
                        )
            except Exception:
                pass

    return {
        "round": current_round,
        "project_id": exp_pid,
        "context": {
            **context_meta,
            "known_columns_and_metrics": sorted(context_meta["known_columns_and_metrics"]),
        },
        "evidence_index": evidence_index,
        "corrupted_evidence_ids": sorted(set(corrupted_ids)),
        "stale_evidence_ids": sorted(set(stale_ids)),
        "cross_project_evidence_ids": sorted(set(cross_project_ids)),
        "facts": facts,
        "facts_by_id": {f["fact_id"]: f for f in facts},
    }


def _clause_topic_tags(text: str) -> set[str]:
    t = str(text or "")
    tags: set[str] = set()
    if re.search(r"原文|页码|锚点|宣称|目标|测量列|列定义|变量对", t):
        tags.update({"paper_anchor", "columns", "target"})
    if re.search(r"缺失|全列|四列|敏感性|样本|子集|\bn\b", t, re.I):
        tags.update({"sensitivity", "missing_policy", "sample_n"})
    if re.search(r"主算|独立核对|双路|舍入|精度|相关系数|Pearson|PCA|符号|分组", t, re.I):
        tags.update({"primary_numeric", "check_numeric", "rounding", "diff", "grouped"})
    if re.search(r"缺口|局限|未核实|边界|原始脚本|推测|因果|争议", t):
        tags.update({"limitation", "gaps"})
    return tags


_DIM_LABELS_ZH: dict[str, str] = {
    "paper_target": "论文印刷目标与页码锚点",
    "input_dataset_spec": "样本策略与缺失统计",
    "primary_calculation": "本地主算(Path A)",
    "independent_check": "独立核对(Path B)",
    "sensitivity_analysis": "全列完整敏感性实测",
    "precision_rounding": "舍入精度核查",
    "limitation_disclosure": "未核实边界与缺口披露",
}

_JUDGMENT_TO_VERDICT_STANCE: dict[str, tuple[str, str, str]] = {
    "supported": ("supported", "PASS", "supported"),
    "unsupported": ("unsupported", "BLOCKED", "conflict"),
    "insufficient": ("insufficient", "REVISE", "insufficient"),
    "相符": ("supported", "PASS", "supported"),
    "不符": ("unsupported", "BLOCKED", "conflict"),
    "资料不足": ("insufficient", "REVISE", "insufficient"),
}


def normalize_judgment_fields(obj: dict[str, Any]) -> tuple[str, str, str]:
    """Map mutually exclusive neutral `judgment` (相符|不符|资料不足 or supported|unsupported|insufficient) or legacy verdict/stance.

    Returns (canonical_judgment, model_verdict, model_stance) without ever mutating the raw model object.
    """
    raw_j_orig = str(obj.get("judgment") or obj.get("overall_judgment") or "").strip()
    raw_j = raw_j_orig.lower()
    if raw_j_orig in _JUDGMENT_TO_VERDICT_STANCE:
        return _JUDGMENT_TO_VERDICT_STANCE[raw_j_orig]
    if raw_j in _JUDGMENT_TO_VERDICT_STANCE:
        return _JUDGMENT_TO_VERDICT_STANCE[raw_j]
    raw_v = str(obj.get("verdict") or obj.get("overall_verdict") or "").strip().upper()
    raw_st = str(obj.get("stance") or "").strip().lower()
    if raw_v in {"PASS", "REVISE", "BLOCKED"}:
        st = raw_st or ("supported" if raw_v == "PASS" else ("conflict" if raw_v == "BLOCKED" else "insufficient"))
        j = "supported" if raw_v == "PASS" else ("unsupported" if raw_v == "BLOCKED" else "insufficient")
        return j, raw_v, st
    if raw_st == "supported":
        return "supported", "PASS", "supported"
    if raw_st == "conflict":
        return "unsupported", "BLOCKED", "conflict"
    return "insufficient", "UNVERIFIED", "insufficient"


def _required_dimensions_for_text(text: str, catalog: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    """Infer required evidence dimensions, specific groups/columns, and counter-evidence dimensions from text.

    Strictly label-free and general: inspects ONLY the fields & comparison scope mentioned in `text`.
    """
    t = str(text or "")
    required: list[str] = []
    counter: list[str] = []

    def _req(d: str) -> None:
        if d not in required:
            required.append(d)

    def _ctr(d: str) -> None:
        if d not in required and d not in counter:
            counter.append(d)

    # Order high-signal primary dimensions first so sensitivity/numeric clauses never suffer E1-first bias!
    if re.search(r"全列完整|全表完整|全部列完整|敏感性", t):
        _req("sensitivity_analysis")
    if re.search(r"主算|Path\s*A|双路|四列完整|所选(?:两|分析)?列完整|前两主成分|累计方差|相关系数|Pearson|PCA|复算|估计值", t, re.I):
        _req("primary_calculation")
    if re.search(r"独立核对|Path\s*B|双路", t, re.I):
        _req("independent_check")
    if re.search(r"舍入|精度|差值|差异|百分点", t):
        _req("precision_rounding")
    if re.search(r"原文|论文|印刷|页码|锚点|宣称|目标值|目标=|测量列|列定义|变量对", t):
        _req("paper_target")
    if re.search(r"缺失|总行|剔除|测量列|列定义|样本策略", t):
        _req("input_dataset_spec")
    if re.search(r"缺口|局限|未核实|边界|原始.*脚本|作者.*脚本|作者|推测|因果|争议|相关", t):
        _req("limitation_disclosure")

    # Detect specific named groups / single columns / PC components
    named_targets: list[str] = []
    facts = list(catalog.get("facts") or [])
    known_groups = {str(f.get("group_name") or "") for f in facts if f.get("group_name") and f.get("group_name") != "overall"}
    for g in sorted(known_groups):
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(g)}(?![A-Za-z0-9_])", t, re.I):
            named_targets.append(f"group:{g}")
    for m_pc in _PC_RE.finditer(t):
        pc_tok = m_pc.group(1).upper()
        if f"pc:{pc_tok}" not in named_targets:
            named_targets.append(f"pc:{pc_tok}")

    # Add neutral contrasting / counter-evidence dimensions without leaking labels
    if "primary_calculation" in required and "sensitivity_analysis" not in required:
        _ctr("sensitivity_analysis")
    if "sensitivity_analysis" in required and "primary_calculation" not in required:
        _ctr("primary_calculation")
    if ("primary_calculation" in required or "precision_rounding" in required) and "limitation_disclosure" not in required:
        _ctr("limitation_disclosure")
    if "paper_target" in required and "primary_calculation" not in required:
        _ctr("primary_calculation")

    return required, named_targets, counter


def select_facts_for_proposition(
    catalog: dict[str, Any],
    proposition: str,
    *,
    role_text: str = "",
    max_items: int = 6,
) -> dict[str, Any]:
    """Select candidate facts by required proposition fields & scope (NEVER sequential [:N] truncation!).

    Guarantees both sides of any stated comparison (e.g. selected-column primary + all-column sensitivity,
    or Path A + Path B + non-causation limitation), includes relevant counter-evidence within remaining
    slots, and explicitly reports any missing required primary dimensions so callers never pretend
    missing primary evidence can support inference.
    """
    facts = list(catalog.get("facts") or [])
    query_text = f"{role_text} {proposition}".strip()
    required_dims, named_targets, counter_dims = _required_dimensions_for_text(query_text, catalog)

    if not facts:
        return {
            "facts": [],
            "required_dimensions": required_dims,
            "covered_dimensions": [],
            "missing_dimensions": list(required_dims),
            "missing_note": (
                "缺少关键原始事实：" + "、".join(_DIM_LABELS_ZH.get(d, d) for d in required_dims) + "，无法推断。"
                if required_dims
                else "当前无可用工具事实。"
            ),
        }

    selected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    covered_dims: list[str] = []
    missing_dims: list[str] = []

    def _add(f: dict[str, Any]) -> None:
        if f["fact_id"] not in seen_ids:
            seen_ids.add(f["fact_id"])
            selected.append(f)

    def _best_for_dim(dim: str) -> list[dict[str, Any]]:
        cands = [f for f in facts if f.get("source_type") == dim]
        if not cands:
            return []
        # Prefer primary_source, and for precision_rounding prefer diagnostics/remediated_diagnostics if available
        cands.sort(
            key=lambda f: (
                1 if f.get("independence") == "primary_source" else 0,
                1 if "remediated_diagnostics" in str(f.get("source_file") or "") else 0,
                1 if dim == "precision_rounding" and str(f.get("locator") or "").endswith("#precision") else 0,
                -int(f["fact_id"][1:]),
            ),
            reverse=True,
        )
        return cands

    # Pass 1: Specific named groups / PC components mentioned in proposition
    for nt in named_targets:
        if nt.startswith("group:"):
            gn = nt.split(":", 1)[1].lower()
            m_list = [f for f in facts if str(f.get("group_name") or "").lower() == gn]
            if m_list:
                _add(m_list[0])
            else:
                missing_dims.append(nt)
        elif nt.startswith("pc:"):
            pc = nt.split(":", 1)[1].upper()
            m_list = [f for f in facts if pc in [str(c).upper() for c in (f.get("columns") or [])]]
            if m_list:
                _add(m_list[0])
            else:
                missing_dims.append(nt)

    # Pass 2: Coverage-first — guarantee 1 best primary fact per required dimension (NEVER drop one side of a comparison!)
    for dim in required_dims:
        matches = _best_for_dim(dim)
        if matches:
            _add(matches[0])
            covered_dims.append(dim)
            # If proposition mentions causation and primary limitation lacks explicit causation note, also add audit_report_limitation
            if (
                dim == "limitation_disclosure"
                and re.search(r"因果|caus", query_text, re.I)
                and not re.search(r"因果|caus", str(matches[0].get("summary") or ""), re.I)
            ):
                rep_lim = [f for f in facts if f.get("source_type") == "audit_report_limitation"]
                if rep_lim:
                    _add(rep_lim[0])
        else:
            # Allow audit_report_limitation as fallback for limitation_disclosure if no primary limitation fact exists
            if dim == "limitation_disclosure":
                rep_lim = [f for f in facts if f.get("source_type") == "audit_report_limitation"]
                if rep_lim:
                    _add(rep_lim[0])
                    covered_dims.append(dim)
                    continue
            missing_dims.append(dim)

    # Pass 3: Counter-evidence & contrasting scope facts (within max_items budget)
    budget = max(max_items, len(selected))
    for dim in counter_dims:
        if len(selected) >= budget:
            break
        matches = _best_for_dim(dim)
        if matches:
            _add(matches[0])

    # Pass 4: If fewer than 2 facts selected (e.g. generic query without specific keywords), top up with primary facts
    if len(selected) < min(2, len(facts)):
        prim_facts = sorted(
            facts,
            key=lambda f: (1 if f.get("independence") == "primary_source" else 0, -int(f["fact_id"][1:])),
            reverse=True,
        )
        for f in prim_facts:
            if len(selected) >= max(2, max_items):
                break
            _add(f)

    # Trim ONLY extra counter-evidence if somehow above budget (NEVER drop required dimensions!)
    missing_note = (
        "缺少关键原始事实：" + "、".join(_DIM_LABELS_ZH.get(d, d) for d in missing_dims) + "，无法据此推断。"
        if missing_dims
        else ""
    )
    return {
        "facts": selected[:budget],
        "required_dimensions": required_dims,
        "covered_dimensions": covered_dims,
        "missing_dimensions": missing_dims,
        "missing_note": missing_note,
    }


def select_candidate_facts(
    catalog: dict[str, Any],
    *,
    role_text: str = "",
    clause_text: str = "",
    max_items: int = 6,
) -> list[dict[str, Any]]:
    """Select focused, scope-complete candidate facts relevant to the role or clause (no [:N] blind truncation)."""
    return select_facts_for_proposition(catalog, clause_text, role_text=role_text, max_items=max_items)["facts"]


def format_candidate_facts_prompt(facts: list[dict[str, Any]]) -> str:
    """Render candidate facts compactly with F#, [E#], independence tag, locator, and neutral factual fields."""
    if not facts:
        return "（当前无通过完整性校验的候选工具事实）"
    lines: list[str] = []
    for f in facts:
        src_tag = "独立主证据" if f["independence"] == "primary_source" else f"派生摘要(源自 {f['derived_from']})"
        lines.append(f"- {f['fact_id']} [{f['evidence_id']}] ({src_tag} · {f['locator']}): {f['summary']}")
    return "\n".join(lines)


def format_candidate_facts_compact(facts: list[dict[str, Any]], *, include_evidence_id: bool = False) -> str:
    """Render candidate facts cleanly for small-model blind review without raw JSON locator noise.

    Keeps source role, sample policy, n, value, unit, and boundary explicit so 0.5B models can
    bind fact_ids accurately instead of copying file paths, '@ page 3,5' metadata, or misreading
    IEEE-754 machine-epsilon dual-path differences (e.g. 1.10e-16) as data mismatches.
    """
    if not facts:
        return "（当前无可用工具事实）"
    role_labels = {
        "paper_target": "论文印刷目标",
        "input_dataset_spec": "数据与缺失策略",
        "primary_calculation": "本地主算(Path A)",
        "primary_component": "主成分分量",
        "independent_check": "独立核对(Path B)",
        "sensitivity_analysis": "全列敏感性实测",
        "precision_rounding": "舍入精度核查",
        "grouped_analysis": "分组辅助相关",
        "limitation_disclosure": "未核实边界",
        "audit_report_limitation": "派生边界说明",
        "summary_table": "派生摘要表",
        "table_measurement": "表格实测值",
    }
    lines: list[str] = []
    for f in facts:
        st = str(f.get("source_type") or "")
        role_zh = role_labels.get(st, st or "证据事实")
        indep = "独立主证据" if f.get("independence") == "primary_source" else "派生摘要"
        eid_part = f" [{f['evidence_id']}]" if include_evidence_id else ""
        clean_sum = str(f.get("summary") or "").strip()
        if st == "paper_target" and isinstance(f.get("page"), list) and f["page"]:
            pg_zh = "第" + "、".join(str(x) for x in f["page"]) + "页"
            clean_sum = re.sub(r"锚定页码=\[[^\]]+\]", f"页码={pg_zh}", clean_sum)
        if st == "independent_check":
            ex = f.get("extra") or {}
            if ex.get("methods_agree"):
                clean_sum = re.sub(r"两路差=[^\s；;）)]+", "两路数值一致（浮点误差极小）", clean_sum)
        lines.append(f"- {f['fact_id']}{eid_part} | {role_zh}({indep}) | {clean_sum}")
    return "\n".join(lines)


def build_field_comparison_table(
    text: str,
    candidate_facts: list[dict[str, Any]],
    catalog: dict[str, Any],
    *,
    missing_dimensions: list[str] | None = None,
) -> dict[str, Any]:
    """Build a strictly neutral, general same-field comparison summary for a proposition or clause.

    Shared by BOTH single-proposition blind review and multi-role production Review:
    - Lists declared values, sample policies, n, signs, units, pages, and epistemic claims
      alongside same-field observations from `candidate_facts`.
    - NEVER outputs verdict words (PASS/BLOCKED/supported/unsupported/正确/错误) and NEVER
      prints F# or E# identifiers (never pre-fills model fact_ids!).
    """
    rows: list[dict[str, Any]] = []
    lines: list[str] = []
    ctx = catalog.get("context") or {}
    eff_method = str(ctx.get("effective_method") or "unknown").lower()
    lvl_u = "%" if eff_method == "pca" else _norm_unit(ctx.get("unit"))
    u_label = lvl_u or "无单位"

    def _fmt_obs_for_policy(pol: str) -> str:
        pf = [f for f in candidate_facts if f.get("sample_policy") == pol and f.get("value") is not None]
        if not pf:
            return "未在候选事实中观测到该策略数值"
        parts = []
        for f in pf[:2]:
            role = "主算" if f["source_type"] == "primary_calculation" else (
                "独立核对" if f["source_type"] == "independent_check" else (
                    "全列敏感性" if f["source_type"] == "sensitivity_analysis" else f["source_type"]
                )
            )
            u_s = f.get("unit") or ("无单位" if eff_method == "pearson" else "")
            sgn = "正" if f.get("sign") == "positive" else ("负" if f.get("sign") == "negative" else "零")
            n_s = f"n={f['n']}" if f.get("n") is not None else "n=未知"
            parts.append(f"{role} {n_s}, 值={float(f['value']):.6f}{f.get('unit') or ''}({u_s}, {sgn})")
        return "；".join(parts)

    # 1. Per-subclause numeric, policy, sign & unit field pairs (inherit active sentence policy across commas!)
    subclauses = _split_binding_subclauses(text)
    extracted_vals: list[tuple[float, str]] = []
    active_pol = ""
    for sub in subclauses:
        has_four = bool(_FOUR_COL_POLICY_RE.search(sub))
        has_all = bool(_ALL_COL_POLICY_RE.search(sub))
        if has_four and not has_all:
            active_pol = "complete_selected_columns"
        elif has_all and not has_four:
            active_pol = "complete_all_columns"
        pol = active_pol
        sub_nums = _extract_claim_numbers_with_units(sub)
        sub_ns = [int(m.group(1) or m.group(2)) for m in _N_RE.finditer(sub)]
        if not sub_nums and not sub_ns:
            continue
        pol_zh = "所选列完整" if pol == "complete_selected_columns" else ("全列完整" if pol == "complete_all_columns" else "未指定策略")

        decl_parts = []
        if sub_ns:
            decl_parts.append("n=" + "/".join(str(x) for x in sub_ns))
        for nc in sub_nums[:2]:
            nc_u = nc["unit"] or "无单位"
            nc_sgn = "正" if nc["value"] > 0 else ("负" if nc["value"] < 0 else "零")
            decl_parts.append(f"值={nc['raw']}{nc['unit']}({nc_u}, {nc_sgn})")
            extracted_vals.append((nc["value"], pol_zh))

        if pol:
            obs_str = _fmt_obs_for_policy(pol)
        else:
            # Match by primary/check/paper facts neutrally
            prim_obs = _fmt_obs_for_policy("complete_selected_columns")
            sens_obs = _fmt_obs_for_policy("complete_all_columns")
            obs_parts = [p for p in (prim_obs, sens_obs) if not p.startswith("未在候选事实")]
            obs_str = " | ".join(obs_parts) if obs_parts else f"口径单位={u_label}"

        row = {
            "kind": "field_measurement",
            "scope": pol_zh,
            "declared": ", ".join(decl_parts),
            "observed": obs_str,
        }
        rows.append(row)
        lines.append(f"- 字段对照[{pol_zh}]：命题声称({row['declared']}) | 同范围观测({obs_str})")

    # 2. Comparative inequality arithmetic check (when proposition compares two numbers via 低于/高于/小于/大于)
    if len(extracted_vals) >= 2 and re.search(r"低于|高于|小于|大于|less\s+than|greater\s+than", text, re.I):
        a, _pa = extracted_vals[0]
        b, _pb = extracted_vals[1]
        rel = "<" if a < b else (">" if a > b else "=")
        diff_u = " 百分点" if lvl_u == "%" else ""
        arith_line = f"算术大小关系：{a:g} {rel} {b:g}（差值 {a - b:+.6f}{diff_u}）"
        rows.append({"kind": "arithmetic_order", "detail": arith_line})
        lines.append(f"- {arith_line}")

    # 3. Page anchor comparison
    mentioned_pages, _spans = extract_page_mentions(text)
    if mentioned_pages:
        obs_pages = sorted({int(pg) for f in candidate_facts if isinstance(f.get("page"), list) for pg in f["page"]})
        pg_line = f"页码对照：命题提及第{list(dict.fromkeys(mentioned_pages))}页 | 观测锚定页码={obs_pages or '未知'}"
        rows.append({"kind": "page_anchor", "declared_pages": list(dict.fromkeys(mentioned_pages)), "observed_pages": obs_pages})
        lines.append(f"- {pg_line}")

    # 4. Epistemic boundary (author script intent & causation) — strictly factual separation!
    if _AUTHOR_INTENT_ASSERT_RE.search(text) and not _AUTHOR_INTENT_HEDGE_RE.search(text):
        ep_line = "边界对照：命题包含关于原作者脚本/舍入选择的断定 | 观测边界：本地仅含数值复算与精度核查，未运行作者原始脚本"
        rows.append({"kind": "epistemic_boundary", "boundary_type": "author_intent_claim", "detail": ep_line})
        lines.append(f"- {ep_line}")
    elif _CAUSAL_ASSERT_RE.search(text) and not _CAUSAL_NEGATE_RE.search(text):
        ep_line = "边界对照：命题包含因果关系断定 | 观测边界：本地仅含线性相关/PCA统计量，不含因果干预实验证据"
        rows.append({"kind": "epistemic_boundary", "boundary_type": "causal_claim", "detail": ep_line})
        lines.append(f"- {ep_line}")
    elif _CAUSAL_NEGATE_RE.search(text) or _AUTHOR_INTENT_HEDGE_RE.search(text):
        ep_line = "边界对照：命题明确限定为统计关联或未核实作者原始脚本，与本地边界说明口径一致"
        rows.append({"kind": "epistemic_boundary", "boundary_type": "hedged_boundary", "detail": ep_line})
        lines.append(f"- {ep_line}")

    # 5. Missing required primary dimensions
    miss = list(missing_dimensions or [])
    if miss:
        miss_zh = "、".join(_DIM_LABELS_ZH.get(d, d) for d in miss)
        m_line = f"缺失事实提示：当前候选事实中缺少[{miss_zh}]的原始记录"
        rows.append({"kind": "missing_primary_dimension", "missing": miss, "detail": m_line})
        lines.append(f"- {m_line}")

    return {
        "rows": rows,
        "text": "\n".join(lines) if lines else "- （待检文本不含具体数值对比，请直接对照候选事实与边界说明）",
        "missing_dimensions": miss,
    }


def compute_independent_numeric_check(
    text: str,
    catalog: dict[str, Any],
    *,
    missing_dimensions: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministic field-level numeric audit strictly from verified catalog evidence (G2d.1).

    Computes directly against live-verified `catalog["facts"]` — NEVER trusts model-guessed
    fact IDs or verdicts, NEVER overrides a model refusal, NEVER writes to confirmed KB.
    Strict aggregation: ONE hit NEVER hides another field/direction/policy/sign/unit error!
    """
    status_zh = {"consistent": "相符", "conflict": "冲突", "insufficient": "资料不足"}
    all_facts: list[dict[str, Any]] = list(catalog.get("facts") or [])
    primary_facts = [f for f in all_facts if f.get("independence") == "primary_source"]
    ctx = catalog.get("context") or {}
    eff_method = str(ctx.get("effective_method") or "unknown").lower()

    fields: list[dict[str, Any]] = []
    comparisons: list[dict[str, Any]] = []
    limitations: list[dict[str, Any]] = []

    def _pick_obs_fact(pol: str, sub: str) -> dict[str, Any] | None:
        # Match source role first if explicitly named in subclause
        if _SOURCE_PAPER_RE.search(sub):
            pf = [f for f in primary_facts if f.get("source_type") == "paper_target"]
            if pf:
                return pf[0]
        if _SOURCE_CHECK_RE.search(sub) and not _SOURCE_PRIMARY_RE.search(sub):
            pf = [f for f in primary_facts if f.get("source_type") == "independent_check"]
            if pf:
                return pf[0]
        if pol == "complete_all_columns" or _SOURCE_SENS_RE.search(sub):
            pf = [f for f in primary_facts if f.get("source_type") == "sensitivity_analysis"]
            if pf:
                pf.sort(key=lambda x: 1 if "remediated_diagnostics" in str(x.get("source_file") or "") else 0, reverse=True)
                return pf[0]
            return None
        if pol == "complete_selected_columns" or _SOURCE_PRIMARY_RE.search(sub):
            pf = [f for f in primary_facts if f.get("source_type") == "primary_calculation"]
            if pf:
                return pf[0]
            return None
        # Fallback: primary_calculation if unique
        pf = [f for f in primary_facts if f.get("source_type") == "primary_calculation"]
        return pf[0] if pf else None

    # Parse sentences & subclauses while tracking active policy within each sentence
    paired_points: list[dict[str, Any]] = []
    for sent in re.split(r"[；;。\n]+", text or ""):
        sent = sent.strip()
        if not sent:
            continue
        active_pol = ""
        active_n: int | None = None
        for sub in _split_binding_subclauses(sent):
            has_four = bool(_FOUR_COL_POLICY_RE.search(sub))
            has_all = bool(_ALL_COL_POLICY_RE.search(sub))
            if has_four and not has_all:
                active_pol = "complete_selected_columns"
                active_n = None
            elif has_all and not has_four:
                active_pol = "complete_all_columns"
                active_n = None

            sub_ns = [int(m.group(1) or m.group(2)) for m in _N_RE.finditer(sub)]
            if sub_ns:
                active_n = sub_ns[-1]
            sub_nums = _extract_claim_numbers_with_units(sub)
            if not sub_nums and not sub_ns:
                continue

            obs_f = _pick_obs_fact(active_pol, sub)
            pol_label = (
                "所选列完整" if active_pol == "complete_selected_columns"
                else ("全列完整" if active_pol == "complete_all_columns" else "未指定策略")
            )

            # Handle n-only subclause (record pending n check if no numeric follows in same subclause)
            if not sub_nums and sub_ns:
                decl_n = sub_ns[0]
                if obs_f is None or obs_f.get("n") is None:
                    fields.append(
                        {
                            "target": f"{pol_label}样本量",
                            "sample_policy": active_pol or "unknown",
                            "declared_n": decl_n,
                            "observed_n": None,
                            "declared_value": None,
                            "observed_value": None,
                            "difference": None,
                            "declared_unit": "",
                            "observed_unit": "",
                            "source_evidence_id": obs_f["evidence_id"] if obs_f else "",
                            "source_locator": obs_f["locator"] if obs_f else "",
                            "status": "insufficient",
                            "status_label": status_zh["insufficient"],
                            "detail": f"缺少 {pol_label} 对应的有效样本量观测记录。",
                        }
                    )
                else:
                    obs_n = int(obs_f["n"])
                    st_n = "consistent" if decl_n == obs_n else "conflict"
                    fields.append(
                        {
                            "target": f"{pol_label}样本量",
                            "sample_policy": active_pol or str(obs_f.get("sample_policy") or "unknown"),
                            "declared_n": decl_n,
                            "observed_n": obs_n,
                            "declared_value": None,
                            "observed_value": None,
                            "difference": decl_n - obs_n,
                            "declared_unit": "",
                            "observed_unit": "",
                            "source_evidence_id": obs_f["evidence_id"],
                            "source_locator": obs_f["locator"],
                            "status": st_n,
                            "status_label": status_zh[st_n],
                            "detail": (
                                f"样本量相符（n={obs_n}）。"
                                if st_n == "consistent"
                                else f"样本量冲突：声称 n={decl_n}，观测 n={obs_n}。"
                            ),
                        }
                    )
                continue

            # Numeric measurement subclause
            for nc in sub_nums:
                if nc["is_diff_ctx"]:
                    continue
                decl_v = float(nc["value"])
                decl_u = _norm_unit(nc["unit"])
                decl_sgn = _sign_of(decl_v)
                decl_n = sub_ns[0] if sub_ns else active_n

                if obs_f is None or obs_f.get("value") is None:
                    fields.append(
                        {
                            "target": f"{pol_label}数值",
                            "sample_policy": active_pol or "unknown",
                            "declared_n": decl_n,
                            "observed_n": None,
                            "declared_value": decl_v,
                            "observed_value": None,
                            "difference": None,
                            "declared_unit": decl_u,
                            "observed_unit": "",
                            "source_evidence_id": obs_f["evidence_id"] if obs_f else "",
                            "source_locator": obs_f["locator"] if obs_f else "",
                            "status": "insufficient",
                            "status_label": status_zh["insufficient"],
                            "detail": f"当前核查证据中缺少 {pol_label} 对应的数值观测，无法完成核对。",
                        }
                    )
                    paired_points.append({"scope": pol_label, "declared": decl_v, "observed": None})
                    continue

                obs_v = float(obs_f["value"])
                obs_u = _norm_unit(obs_f.get("unit"))
                obs_sgn = _sign_of(obs_v)
                obs_n = int(obs_f["n"]) if obs_f.get("n") is not None else None
                diff_v = round(decl_v - obs_v, 8)
                errs: list[str] = []

                if decl_n is not None and obs_n is not None and decl_n != obs_n:
                    errs.append(f"样本量冲突（声称 n={decl_n}，观测 n={obs_n}）")
                if eff_method == "pearson" and decl_u in {"%", "百分点"}:
                    errs.append(f"单位冲突（Pearson r 无单位，不应带 `{decl_u}`）")
                elif decl_u and obs_u and decl_u != obs_u:
                    errs.append(f"单位冲突（声称 `{decl_u}`，观测 `{obs_u}`）")
                if decl_sgn != obs_sgn and abs(obs_v) > 1e-9:
                    errs.append(f"符号冲突（声称 {decl_sgn}，观测 {obs_sgn}）")
                elif not _float_matches(decl_v, obs_v, claimed_digits=nc["digits"]):
                    errs.append(f"数值冲突（声称 {nc['raw']}{decl_u}，观测 {obs_v:.6f}{obs_u}，差 {diff_v:+.6f}）")

                st_f = "consistent" if not errs else "conflict"
                fields.append(
                    {
                        "target": f"{pol_label}（{obs_f.get('source_type')}）",
                        "sample_policy": active_pol or str(obs_f.get("sample_policy") or "unknown"),
                        "declared_n": decl_n,
                        "observed_n": obs_n,
                        "declared_value": decl_v,
                        "observed_value": obs_v,
                        "difference": diff_v,
                        "declared_unit": decl_u,
                        "observed_unit": obs_u,
                        "source_evidence_id": obs_f["evidence_id"],
                        "source_locator": obs_f["locator"],
                        "status": st_f,
                        "status_label": status_zh[st_f],
                        "detail": "；".join(errs) if errs else f"数值、单位、符号与样本量均与 {obs_f['locator']} 观测相符。",
                    }
                )
                paired_points.append({"scope": pol_label, "declared": decl_v, "observed": obs_v})

    # Verify comparative direction whenever two values are compared with 低于/小于 vs 高于/大于!
    m_lt = re.search(r"低于|小于|少于|less\s+than|lower\s+than", text or "", re.I)
    m_gt = re.search(r"高于|大于|多于|greater\s+than|higher\s+than", text or "", re.I)
    if len(paired_points) >= 2 and (bool(m_lt) != bool(m_gt)):
        exp_dir = "<" if m_lt else ">"
        p_a, p_b = paired_points[0], paired_points[1]
        decl_ok = (p_a["declared"] < p_b["declared"]) if exp_dir == "<" else (p_a["declared"] > p_b["declared"])
        if p_a["observed"] is None or p_b["observed"] is None:
            c_status = "insufficient"
            c_detail = f"比较方向（{exp_dir}）缺少至少一侧的观测值，无法确认。"
        else:
            obs_ok = (p_a["observed"] < p_b["observed"]) if exp_dir == "<" else (p_a["observed"] > p_b["observed"])
            c_status = "consistent" if (decl_ok and obs_ok) else "conflict"
            obs_rel = "<" if p_a["observed"] < p_b["observed"] else (">" if p_a["observed"] > p_b["observed"] else "=")
            c_detail = (
                f"比较方向相符（观测 {p_a['observed']:.6f} {obs_rel} {p_b['observed']:.6f}，符合声称 `{exp_dir}`）。"
                if c_status == "consistent"
                else f"比较方向冲突：声称 `{exp_dir}`，但声称值 {p_a['declared']:g} vs {p_b['declared']:g}、观测值 {p_a['observed']:.6f} {obs_rel} {p_b['observed']:.6f}。"
            )
        comparisons.append(
            {
                "left_scope": p_a["scope"],
                "right_scope": p_b["scope"],
                "expected_direction": exp_dir,
                "declared_left": p_a["declared"],
                "declared_right": p_b["declared"],
                "observed_left": p_a["observed"],
                "observed_right": p_b["observed"],
                "observed_difference": (
                    round(p_a["observed"] - p_b["observed"], 8)
                    if (p_a["observed"] is not None and p_b["observed"] is not None)
                    else None
                ),
                "status": c_status,
                "status_label": status_zh[c_status],
                "detail": c_detail,
            }
        )

    # Page anchor check
    mentioned_pages, _ = extract_page_mentions(text or "")
    if mentioned_pages:
        obs_pages = sorted({int(pg) for f in primary_facts if isinstance(f.get("page"), list) for pg in f["page"]})
        if not obs_pages:
            limitations.append({"code": "missing_page_anchor", "status": "insufficient", "detail": "证据未记录锚定页码，无法核对页码。"})
        else:
            bad_pgs = [pg for pg in dict.fromkeys(mentioned_pages) if pg not in obs_pages]
            if bad_pgs:
                limitations.append({"code": "wrong_page_anchor", "status": "conflict", "detail": f"页码冲突：提及第 {bad_pgs} 页，观测锚定为 {obs_pages}。"})

    # Unsupported epistemic semantics & missing dimensions (NEVER mark consistent if author intent/causation asserted!)
    if _AUTHOR_INTENT_ASSERT_RE.search(text or "") and not _AUTHOR_INTENT_HEDGE_RE.search(text or ""):
        limitations.append(
            {
                "code": "unverified_author_intent",
                "status": "conflict",
                "detail": "命题断定作者原始脚本采用特定舍入方式；本地数值核对仅涵盖算术结果，未运行作者原始代码，无法证实作者意图。",
            }
        )
    if _CAUSAL_ASSERT_RE.search(text or "") and not _CAUSAL_NEGATE_RE.search(text or ""):
        limitations.append(
            {
                "code": "correlation_as_causation",
                "status": "conflict",
                "detail": "命题包含因果关系断定；本地复算仅验证统计相关性，无法支撑因果推论。",
            }
        )
    miss = list(missing_dimensions or [])
    if miss:
        miss_zh = "、".join(_DIM_LABELS_ZH.get(d, d) for d in miss)
        limitations.append(
            {
                "code": "missing_primary_dimension",
                "status": "insufficient",
                "detail": f"缺少关键原始事实（{miss_zh}），独立数值核对不完整。",
            }
        )

    all_statuses = (
        [x["status"] for x in fields]
        + [x["status"] for x in comparisons]
        + [x["status"] for x in limitations]
    )
    if "conflict" in all_statuses:
        overall = "conflict"
    elif "insufficient" in all_statuses or not fields:
        overall = "insufficient"
    else:
        overall = "consistent"

    return {
        "schema_version": "probelab.independent_numeric_check.v1",
        "overall_status": overall,
        "overall_label": status_zh[overall],
        "fields_checked": len(fields),
        "fields_consistent": sum(1 for x in fields if x["status"] == "consistent"),
        "fields_conflict": sum(1 for x in fields if x["status"] == "conflict"),
        "fields_insufficient": sum(1 for x in fields if x["status"] == "insufficient"),
        "fields": fields,
        "comparisons": comparisons,
        "limitations": limitations,
        "scope_disclaimer": "独立数值核对仅验证指定字段在当前本地数据与样本策略下的数值/口径一致性，不替代独立模型评审，也不代表完整科研结论已获证实。",
    }


def build_blind_review_proposition(clause_text: str, index: int, catalog: dict[str, Any] | None = None) -> str:
    """Turn a checklist clause into a crisp, targeted, neutral proposition for small-model blind review."""
    cl = str(clause_text or "").strip()
    ctx = (catalog or {}).get("context") or {}
    method = str(ctx.get("effective_method") or "").lower()
    if re.search(r"原文.*页码|锚点页码|宣称指标|目标值", cl):
        return (
            f"命题{index}（原文锚点与列范围）：{cl}\n"
            "  核对要点：在同量纲下核对论文印刷目标、页码与测量列；一致选 supported，冲突选 unsupported，缺原始事实选 insufficient。"
        )
    if re.search(r"全列完整|敏感性|缺失值", cl):
        return (
            f"命题{index}（样本策略与敏感性对照）：{cl}\n"
            "  核对要点：分别核对所选列完整与全列完整各自的 n 与数值（不可互换）；缺全列敏感性选 insufficient。"
        )
    if re.search(r"主算|独立核对|双路|舍入|相关系数", cl):
        extra_note = (
            "核对双路实测与舍入解释边界（分项舍入仅说明算术可能，不证实作者脚本）；一致选 supported，冲突/把可能说成证实选 unsupported。"
            if method != "pearson"
            else "核对双路 r 数值、正负号与无单位口径；一致选 supported，符号/单位冲突选 unsupported。"
        )
        return f"命题{index}（双路实测与解释边界）：{cl}\n  核对要点：{extra_note}"
    if re.search(r"缺口|局限|未核实|原始脚本|因果|争议", cl):
        return (
            f"命题{index}（边界与不确定性披露）：{cl}\n"
            "  核对要点：检查是否明确保留未运行作者原始脚本/非因果边界；已保留选 supported，存在未证实作者意图或因果断定选 unsupported。"
        )
    return (
        f"命题{index}：{cl}\n"
        "  核对要点：仅依据同范围、同量纲候选事实在 supported / unsupported / insufficient 中客观择一。"
    )


def _float_matches(claimed: float, expected: float, *, claimed_digits: int | None = None, tol: float = 1e-4) -> bool:
    if abs(claimed - expected) <= tol:
        return True
    if claimed_digits is not None and claimed_digits >= 2:
        # Allow honest rounding at claimed decimal precision (e.g. 88.16 matches 88.156797 at 2 decimals,
        # while rejecting 88.15 as direct-rounded 88.156797 since round(88.156797, 2) == 88.16!)
        rounded_exp = round(expected, claimed_digits)
        if abs(claimed - rounded_exp) <= 10 ** (-claimed_digits) * 0.05 + 1e-12:
            return True
    return False


def _extract_claim_numbers_with_units(text: str) -> list[dict[str, Any]]:
    """Extract boundary-safe numeric assertions from text, skipping E#/F#/PC#/pages/n=X/C# indices."""
    items: list[dict[str, Any]] = []
    # Mask multi-page & single-page expressions safely FIRST without swallowing adjacent wrong values
    masked = _mask_page_mentions(text)
    # Mask raw locator tokens like audit_record.json#groups[0:Adelie] or results.json#components[1]
    masked = re.sub(r"[A-Za-z0-9_.-]+\.(?:json|csv|md)#[A-Za-z0-9_.\[\]:-]+", " ", masked)
    # Mask non-metric identifiers so we never treat E1, F2, PC1, n=342, CHECK 1, RJ-2022-020 as metric values
    masked = re.sub(r"(?<![A-Za-z0-9_])(?:E|F|PC|CL|C)\d+(?![A-Za-z0-9_])", " ", masked, flags=re.I)
    masked = re.sub(r"(?<![A-Za-z0-9_])n\s*=\s*\d+(?![A-Za-z0-9_])|样本(?:量|数)?\s*(?:为|是|=|n=)?\s*\d+(?![A-Za-z0-9_.])", " ", masked, flags=re.I)
    masked = re.sub(r"(?<![A-Za-z0-9_])(?:19|20)\d{2}(?![A-Za-z0-9_])", " ", masked)  # publication years like 2022
    masked = re.sub(r"(?<![A-Za-z0-9_])[A-Za-z]+-\d+(?:-\d+)*(?![A-Za-z0-9_])", " ", masked)  # article IDs like RJ-2022-020
    masked = re.sub(r"(?:剔除|缺失|删除|共|总行数\s*=?\s*)\s*\d+\s*(?:行|列|格|个|项|条|组)?", " ", masked)
    masked = re.sub(r"(?<![A-Za-z0-9_.])\d+\s*(?:个测量列|个分析列|个变量列|个特征列|个变量|个主成分|列|项|条|轮|次|种)", " ", masked)
    masked = re.sub(r"(?<![A-Za-z0-9_])(?:Table|Tab\.|Fig\.|Figure|Section|Sec\.|Eq\.|表|图)\s*[A-Za-z]?\d+(?:\.\d+)?(?![A-Za-z0-9_])", " ", masked, flags=re.I)
    for m in _NUM_UNIT_RE.finditer(masked):
        raw_num = m.group(1)
        raw_unit = _norm_unit(m.group(2))
        val = _safe_float(raw_num)
        if val is None:
            continue
        # Scope diff-context check to the SAME clause immediately preceding this number (never bleed across commas/semicolons!)
        sub_left = re.split(r"[，,；;。\n]", masked[: m.start()])[-1][-22:]
        items.append(
            {
                "raw": raw_num,
                "value": val,
                "unit": raw_unit,
                "digits": _precision_digits_of(raw_num),
                "is_diff_ctx": bool(_DIFF_CONTEXT_RE.search(sub_left)),
                "ctx": sub_left.strip(),
            }
        )
    return items


def _is_title_echo_or_placeholder(statement: str, clause_text: str, *, has_concrete_signal: bool) -> bool:
    """Detect empty placeholder reasons or verbatim checklist-title echoing with zero factual substance."""
    clean = re.sub(r"\[?[EF][1-9]\d*\]?", " ", statement or "", flags=re.I)
    clean = re.sub(r"[\s，,。；;：:（）()\[\]【】\-—_·]+", "", clean).strip()
    if not clean:
        return True
    if _PLACEHOLDER_REASON_RE.fullmatch(clean):
        return True
    if has_concrete_signal:
        return False
    # Strip boilerplate confirmation prefixes/suffixes before comparing to clause title
    stripped = re.sub(r"^(?:已|均已|完成|确认|核查|核对|同意|支持|符合|满足)+", "", clean)
    stripped = re.sub(r"(?:已完成|已核对|已核验|已确认|一致|通过|无误|清晰|合理|成立)+$", "", stripped)
    if not stripped or _PLACEHOLDER_REASON_RE.fullmatch(stripped):
        return True
    if clause_text:
        cl_norm = re.sub(r"[\s，,。；;：:（）()\[\]【】\-—_·]+", "", clause_text).strip()
        if cl_norm and len(stripped) >= 4:
            if stripped in cl_norm or cl_norm in stripped:
                return True
            overlap = sum(1 for ch in stripped if ch in cl_norm)
            if overlap / max(1, len(stripped)) >= 0.85 and len(stripped) <= len(cl_norm) + 4:
                return True
    return False


def _split_binding_subclauses(statement: str) -> list[str]:
    """Split statement into fine-grained subclauses so distinct policies/sources/groups bind locally."""
    primary_parts = re.split(r"[；;。\n]+", statement or "")
    subclauses: list[str] = []
    for seg in primary_parts:
        seg = seg.strip()
        if not seg:
            continue
        # Further split on commas or contrast conjunctions separating paired comparisons
        pieces = re.split(
            r"(?:\s*[，,]\s*|\s*(?:而|相比|对比|低于|高于|大于|小于|versus|whereas|while|\bvs\.?\b)\s*|(?<=\d)\s*(?:与|和)\s*(?=(?:全列|四列|所选|双路|主算|独立|论文|原文|敏感)))",
            seg,
            flags=re.I,
        )
        # Also split when both four-col & all-col policies appear joined by 与/和 (e.g. "四列完整n=342与全列完整n=333")
        for pc in pieces:
            pc = pc.strip()
            if not pc:
                continue
            if _FOUR_COL_POLICY_RE.search(pc) and _ALL_COL_POLICY_RE.search(pc):
                sub_p = re.split(r"\s*(?:与|和|及)\s*", pc)
                subclauses.extend(x.strip() for x in sub_p if x.strip())
            elif _SOURCE_PAPER_RE.search(pc) and (_SOURCE_PRIMARY_RE.search(pc) or _SOURCE_CHECK_RE.search(pc) or "双路" in pc):
                sub_p = re.split(r"\s*(?:与|和|及)\s*", pc)
                subclauses.extend(x.strip() for x in sub_p if x.strip())
            else:
                subclauses.append(pc)
    return subclauses


def _verify_local_bindings(
    statement: str,
    resolved_facts: list[dict[str, Any]],
    all_facts: list[dict[str, Any]],
    ctx: dict[str, Any],
    reject_fn: Any,
) -> None:
    """Bind numbers & sample sizes inside each local subclause to the matching policy, source role, and group/column.

    Prevents the multi-citation loophole where citing several correct files lets swapped values pass!
    """
    if not statement or not resolved_facts:
        return
    known_groups = sorted(
        {str(f.get("group_name") or "").strip() for f in all_facts if f.get("group_name") and str(f.get("group_name")) != "overall"},
        key=len,
        reverse=True,
    )
    single_col_names = sorted(
        {
            str(f["columns"][0]).strip()
            for f in all_facts
            if len(f.get("columns") or []) == 1 and not re.fullmatch(r"PC\d+", str(f["columns"][0]), re.I)
        },
        key=len,
        reverse=True,
    )

    for sub in _split_binding_subclauses(statement):
        # Skip pure rounding-order subclauses (already bound specifically by direct vs by-parts checker)
        if re.search(r"直接(?:四舍五入|舍入)|分项(?:先)?舍入", sub):
            continue
        sub_nums = _extract_claim_numbers_with_units(sub)
        sub_ns = [int(m.group(1) or m.group(2)) for m in _N_RE.finditer(sub)]
        if not sub_nums and not sub_ns:
            continue

        # 1. Sample policy local binding (complete_selected_columns vs complete_all_columns)
        has_four = bool(_FOUR_COL_POLICY_RE.search(sub))
        has_all = bool(_ALL_COL_POLICY_RE.search(sub))
        if has_four != has_all and sub_nums:
            pol = "complete_selected_columns" if has_four else "complete_all_columns"
            pol_facts = [
                f for f in resolved_facts
                if f.get("sample_policy") == pol and f.get("source_type") != "precision_rounding"
            ]
            pol_pool: list[tuple[float, str, bool]] = []
            for f in pol_facts:
                pol_pool.extend(_fact_numeric_pool(f))
            if pol_pool:
                for nc in sub_nums:
                    if nc["is_diff_ctx"]:
                        continue
                    if not any(_float_matches(nc["value"], ev_v, claimed_digits=nc["digits"]) for ev_v, _u, _d in pol_pool):
                        reject_fn(
                            "sample_policy_mismatch",
                            f"样本策略与数值错绑：子句声明 {pol} 对应 {nc['raw']}{nc['unit']}，与所引 {pol} 事实数值不符。",
                        )

        # 2. Epistemic source-role local binding (paper_target vs primary_calculation vs independent_check vs sensitivity)
        is_paper = bool(_SOURCE_PAPER_RE.search(sub))
        is_prim = bool(_SOURCE_PRIMARY_RE.search(sub))
        is_chk = bool(_SOURCE_CHECK_RE.search(sub))
        is_sens = bool(_SOURCE_SENS_RE.search(sub))
        role_flags = [
            ("paper_target", is_paper),
            ("primary_calculation", is_prim),
            ("independent_check", is_chk),
            ("sensitivity_analysis", is_sens),
        ]
        active_roles = [r for r, flag in role_flags if flag]
        if len(active_roles) == 1 and sub_nums:
            target_role = active_roles[0]
            # Allow "双路" clauses to match either primary or independent check
            allowed_roles = {target_role}
            if target_role in {"primary_calculation", "independent_check"} and "双路" in sub:
                allowed_roles = {"primary_calculation", "independent_check"}
            role_facts = [f for f in resolved_facts if f.get("source_type") in allowed_roles]
            role_pool: list[tuple[float, str, bool]] = []
            for f in role_facts:
                role_pool.extend(_fact_numeric_pool(f))
            if role_pool:
                for nc in sub_nums:
                    if nc["is_diff_ctx"]:
                        continue
                    if not any(_float_matches(nc["value"], ev_v, claimed_digits=nc["digits"]) for ev_v, _u, _d in role_pool):
                        reject_fn(
                            "value_mismatch",
                            f"来源角色与数值错绑：子句将 {nc['raw']}{nc['unit']} 归属为 {target_role}，但所引 {target_role} 事实不包含该值。",
                        )
        elif len(active_roles) == 1 and active_roles[0] == "sensitivity_analysis" and sub_ns:
            sens_ns = {int(f["n"]) for f in resolved_facts if f.get("source_type") == "sensitivity_analysis" and f.get("n") is not None}
            if sens_ns:
                for n_val in sub_ns:
                    if n_val not in sens_ns:
                        reject_fn(
                            "sample_policy_mismatch",
                            f"敏感性样本量错绑：子句声明敏感性 n={n_val}，所引敏感性事实实际 n={sorted(sens_ns)}。",
                        )

        # 3. Specific group / single-column local binding (catches Adelie<->Gentoo or colA<->colB swaps!)
        matched_groups = [
            g for g in known_groups
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(g)}(?![A-Za-z0-9_])", sub, re.I)
        ]
        if len(matched_groups) == 1:
            gname = matched_groups[0]
            g_facts = [f for f in resolved_facts if str(f.get("group_name") or "").lower() == gname.lower()]
            if g_facts:
                g_pool = [entry for f in g_facts for entry in _fact_numeric_pool(f)]
                g_ns = {int(f["n"]) for f in g_facts if f.get("n") is not None}
                for nc in sub_nums:
                    if g_pool and not any(_float_matches(nc["value"], ev_v, claimed_digits=nc["digits"]) for ev_v, _u, _d in g_pool):
                        reject_fn(
                            "column_or_metric_mismatch",
                            f"分组数值错绑：分组 {gname} 声明 {nc['raw']}{nc['unit']} 与所引 {gname} 事实不符。",
                        )
                for n_val in sub_ns:
                    if g_ns and n_val not in g_ns:
                        reject_fn(
                            "sample_size_mismatch",
                            f"分组样本量错绑：分组 {gname} 声明 n={n_val}，实际 n={sorted(g_ns)}。",
                        )

        matched_cols = [
            c for c in single_col_names
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(c)}(?![A-Za-z0-9_])", sub, re.I)
        ]
        if len(matched_cols) == 1 and sub_nums:
            cname = matched_cols[0]
            c_facts = [
                f for f in resolved_facts
                if len(f.get("columns") or []) == 1 and str(f["columns"][0]).lower() == cname.lower()
            ]
            if c_facts:
                c_pool = [entry for f in c_facts for entry in _fact_numeric_pool(f)]
                for nc in sub_nums:
                    if c_pool and not any(_float_matches(nc["value"], ev_v, claimed_digits=nc["digits"]) for ev_v, _u, _d in c_pool):
                        reject_fn(
                            "column_or_metric_mismatch",
                            f"列数值错绑：列 {cname} 声明 {nc['raw']}{nc['unit']} 与所引 {cname} 事实不符。",
                        )


def _fact_numeric_pool(fact: dict[str, Any]) -> list[tuple[float, str, bool]]:
    """Return list of (numeric_value, expected_unit, is_diff_value) grounded in a single FactItem."""
    pool: list[tuple[float, str, bool]] = []
    lvl_u = "%" if fact.get("effective_method") == "pca" else _norm_unit(fact.get("unit"))
    diff_u = _norm_unit(fact.get("diff_unit")) or ("百分点" if lvl_u == "%" else "")
    if fact.get("value") is not None:
        is_diff = fact.get("source_type") == "precision_rounding" and fact.get("locator", "").endswith("#comparison")
        pool.append((float(fact["value"]), _norm_unit(fact.get("unit")), is_diff))
        if is_diff:
            pool.append((abs(float(fact["value"])), diff_u or _norm_unit(fact.get("unit")), True))
    ex = fact.get("extra") or {}
    if ex.get("rounded_direct") is not None:
        pool.append((float(ex["rounded_direct"]), lvl_u, False))
    if ex.get("rounded_by_parts") is not None:
        pool.append((float(ex["rounded_by_parts"]), lvl_u, False))
    if ex.get("target_numeric") is not None:
        pool.append((float(ex["target_numeric"]), lvl_u, False))
    if ex.get("rounded_direct") is not None and ex.get("target_numeric") is not None:
        disp_diff = round(float(ex["rounded_direct"]) - float(ex["target_numeric"]), 6)
        pool.append((disp_diff, diff_u, True))
        pool.append((abs(disp_diff), diff_u, True))
    if ex.get("method_difference") is not None:
        pool.append((float(ex["method_difference"]), "", True))
    return pool


def verify_claim_against_facts(
    claim: dict[str, Any],
    catalog: dict[str, Any],
    *,
    clause_text: str = "",
    check_index: int | None = None,
    require_primary_source: bool = True,
    require_fact_ids: bool = False,
) -> dict[str, Any]:
    """Deterministically verify one structured claim/check item against live-verified facts."""
    ev_index: dict[str, dict[str, Any]] = catalog.get("evidence_index") or {}
    facts_by_id: dict[str, dict[str, Any]] = catalog.get("facts_by_id") or {}
    all_facts: list[dict[str, Any]] = catalog.get("facts") or []
    ctx = catalog.get("context") or {}

    claim_id = str(claim.get("claim_id") or (f"CHECK_{check_index}" if check_index else "CL"))
    model_judgment, model_verdict, stance = normalize_judgment_fields(claim)
    claim_type = str(claim.get("claim_type") or "").strip().lower()
    statement = str(claim.get("statement") or claim.get("reason") or "").strip()
    limitation = str(claim.get("limitation") or "").strip()
    full_text = f"{statement} {limitation}".strip()

    # Preserve exact raw model selections separately from deterministic fact->evidence mappings!
    model_fids_raw = [str(x).strip().upper() for x in (claim.get("fact_ids") or []) if str(x).strip()]
    model_eids_raw = [
        re.sub(r"^\[|\]$", "", str(x).strip().upper())
        for x in (claim.get("evidence_ids") or [])
        if str(x).strip()
    ]
    unique_model_fids = list(dict.fromkeys(model_fids_raw))
    unique_model_eids = list(dict.fromkeys(model_eids_raw))

    text_fids = list(dict.fromkeys(_FID_RE.findall(statement)))
    text_eids = list(dict.fromkeys(_EID_RE.findall(statement)))

    # Map valid model_fact_ids uniquely to their current-round evidence_ids (never fabricates model_evidence_ids!)
    mapped_eids_from_facts: list[str] = []
    for fid in unique_model_fids:
        f_obj = facts_by_id.get(fid)
        if f_obj and f_obj.get("evidence_id"):
            if f_obj["evidence_id"] not in mapped_eids_from_facts:
                mapped_eids_from_facts.append(f_obj["evidence_id"])

    if unique_model_fids and unique_model_eids:
        binding_mode = "model_explicit_paired"
        raw_eids = list(dict.fromkeys([*unique_model_eids, *mapped_eids_from_facts]))
    elif unique_model_fids:
        binding_mode = "mapped_from_fact_ids"
        raw_eids = list(mapped_eids_from_facts)
    elif unique_model_eids:
        binding_mode = "model_explicit_e_only"
        raw_eids = list(unique_model_eids)
    elif text_eids and not require_fact_ids:
        binding_mode = "text_legacy_e_only"
        raw_eids = list(text_eids)
    else:
        binding_mode = "none"
        raw_eids = []

    raw_fids = list(unique_model_fids)

    gaps: list[dict[str, Any]] = []
    issues: list[str] = []

    def _reject(code: str, detail: str, *, reworkable: bool = True) -> None:
        issues.append(detail)
        gaps.append(
            _gap(
                code,
                detail,
                check_index=check_index,
                claim_id=claim_id,
                evidence_ids=raw_eids,
                fact_ids=raw_fids,
                reworkable=reworkable,
            )
        )

    # 1. Model refusal / uncertainty -> NEVER upgrade to PASS
    if model_verdict in {"REVISE", "BLOCKED"}:
        # Still record integrity gaps if any cited evidence is corrupted/cross-project
        for eid in raw_eids:
            info = ev_index.get(eid)
            if info and info["integrity"] == "corrupted":
                _reject("source_file_corrupted", f"[{eid}] 源文件已变更或损坏，无法作为有效依据。", reworkable=False)
            elif info and info["integrity"] == "cross_project":
                _reject("cross_project_evidence", f"[{eid}] 属于跨项目证据，不可使用。", reworkable=False)
        non_pass_gaps = gaps + [
            _gap(
                "model_uncertainty_or_refusal",
                f"模型原判为 {model_verdict}（stance={stance}）：{statement or '未提供详情'}",
                check_index=check_index,
                claim_id=claim_id,
                evidence_ids=raw_eids,
                fact_ids=raw_fids,
                reworkable=(model_verdict == "REVISE"),
            )
        ]
        non_pass_facts = [facts_by_id[fid] for fid in raw_fids if fid in facts_by_id]
        np_reqs = compound_clause_audit.derive_clause_requirements(clause_text, catalog)
        np_vparts, np_mparts = compound_clause_audit.build_verified_and_missing_parts(
            clause_text=clause_text,
            statement=statement,
            limitation=limitation,
            resolved_facts=non_pass_facts,
            catalog=catalog,
            reqs=np_reqs,
            col_audit={},
            new_gaps=[],
            existing_gaps=non_pass_gaps,
        )
        return {
            "audit_schema_version": compound_clause_audit.AUDIT_SCHEMA_VERSION,
            "claim_id": claim_id,
            "check_index": check_index,
            "model_judgment": model_judgment,
            "model_verdict": model_verdict,
            "model_stance": stance,
            "statement": statement[:240],
            "limitation": limitation[:200],
            "rule_verdict": "HONORED_NON_PASS",
            "effective_verdict": model_verdict,
            "fact_ids": raw_fids,
            "model_fact_ids": list(model_fids_raw),
            "model_evidence_ids": list(model_eids_raw),
            "mapped_evidence_ids": list(mapped_eids_from_facts),
            "evidence_binding_mode": binding_mode,
            "evidence_ids": raw_eids,
            "locators": [facts_by_id[fid]["locator"] for fid in raw_fids if fid in facts_by_id],
            "issues": issues,
            "gaps": non_pass_gaps,
            "verified_parts": np_vparts,
            "missing_parts": np_mparts,
        }

    # 2. Contradiction between model stance and PASS verdict
    if model_verdict == "PASS" and stance in {"conflict", "insufficient"}:
        _reject("model_uncertainty_or_refusal", f"模型声明立场为 {stance}，与 PASS 判定自相矛盾。")

    # 2b. Duplicate structured citation hygiene (e.g. ["E2", "E2", "E2"] or ["F1", "F1"])
    if len(model_fids_raw) > len(unique_model_fids):
        _reject("duplicate_citation", f"结构化 fact_ids 包含重复编号：{model_fids_raw}。")
    if len(model_eids_raw) > len(unique_model_eids):
        _reject("duplicate_citation", f"结构化 evidence_ids 包含重复编号：{model_eids_raw}。")

    # 2c. Explicit fact_ids required in fact-selection blind review mode
    if require_fact_ids and not unique_model_fids:
        _reject("insufficient_facts", "盲审模式要求明确选择结构化候选事实编号 fact_ids，空列表不可通过。")

    # 3. Validate cited E# and F# existence, round freshness, project scope, and live SHA-256
    resolved_facts: list[dict[str, Any]] = []
    valid_eids: list[str] = []

    for fid in unique_model_fids:
        f = facts_by_id.get(fid)
        if not f:
            _reject("wrong_citation", f"引用了不存在或未通过校验的候选事实编号 {fid}。")
            continue
        resolved_facts.append(f)

    # Check structured F# <-> E# pairing contradiction when model explicitly filled both
    if unique_model_fids and unique_model_eids:
        for f in resolved_facts:
            if f["evidence_id"] not in unique_model_eids:
                _reject(
                    "citation_contradiction",
                    f"结构化 F/E 配对矛盾：所选事实 {f['fact_id']} 实际来自 [{f['evidence_id']}]，不在模型填写的 evidence_ids={unique_model_eids} 中。",
                )

    # Check body text vs structured citation contradiction (catches G2 Run 2: 正文 F26 [E6] vs 结构化 E2/E3/E4!)
    if text_fids:
        if not unique_model_fids:
            _reject(
                "citation_contradiction",
                f"正文与结构化引用矛盾：正文提及候选事实 {text_fids}，但结构化 fact_ids 为空。",
            )
        else:
            missing_tf = [tf for tf in text_fids if tf not in unique_model_fids]
            if missing_tf:
                _reject(
                    "citation_contradiction",
                    f"正文与结构化事实编号矛盾：正文提及 {missing_tf}，但结构化 fact_ids 为 {unique_model_fids}。",
                )
    if text_eids and binding_mode != "text_legacy_e_only":
        allowed_struct_eids = set(unique_model_eids if unique_model_eids else mapped_eids_from_facts)
        if allowed_struct_eids:
            missing_te = [te for te in text_eids if te not in allowed_struct_eids]
            if missing_te:
                _reject(
                    "citation_contradiction",
                    f"正文与结构化证据编号矛盾：正文提及 {missing_te}，但结构化引用仅对应 {sorted(allowed_struct_eids)}。",
                )

    if not raw_eids:
        _reject("wrong_citation", "未引用任何本轮工具证据编号 [E#] 或有效候选事实编号 [F#]，无法通过核验。")

    for eid in raw_eids:
        info = ev_index.get(eid)
        if not info:
            _reject("wrong_citation", f"引用了不存在或未由工具登记的证据编号 [{eid}]。")
            continue
        integ = info["integrity"]
        if integ == "corrupted":
            _reject("source_file_corrupted", f"证据 [{eid}]（{info['path']}）文件校验和不一致或已损坏。", reworkable=False)
        elif integ == "cross_project":
            _reject("cross_project_evidence", f"证据 [{eid}] 属于其他项目，禁止跨项目引用。", reworkable=False)
        elif integ == "stale":
            _reject("stale_evidence", f"证据 [{eid}] 属于旧轮次，本轮必须重新读取验真。")
        elif integ == "out_of_scope":
            _reject("wrong_citation", f"证据 [{eid}] 路径不在允许的白名单 evidence/ 范围内。", reworkable=False)
        else:
            valid_eids.append(eid)

    # Check consistency between selected F# and valid E#
    for f in resolved_facts:
        if f["evidence_id"] not in valid_eids:
            _reject("wrong_citation", f"事实 {f['fact_id']} 对应 [{f['evidence_id']}]，该证据未通过本轮完整性校验。")

    # If model gave valid E# without explicit F# (legacy explicit-E mode), bind to facts from those E#s ONLY
    if not resolved_facts and valid_eids:
        resolved_facts = [f for f in all_facts if f["evidence_id"] in valid_eids]

    # 4. Distinguish independent primary evidence vs derived summary artifacts
    clause_tags = _clause_topic_tags(clause_text)
    is_pure_limitation_clause = bool(clause_tags) and clause_tags <= {"limitation", "gaps"}
    if require_primary_source and resolved_facts and not is_pure_limitation_clause:
        if all(f.get("independence") == "derived_summary" for f in resolved_facts):
            _reject(
                "derived_evidence_only",
                "仅引用派生摘要文件（results_summary.csv / audit_report.md），缺少独立主证据文件支持。",
            )

    # 5. Relevance & sufficiency check against clause requirements (judge by field coverage, never raw citation count!)
    if clause_text and resolved_facts:
        cited_types = {f.get("source_type") for f in resolved_facts}
        cited_policies = {f.get("sample_policy") for f in resolved_facts if f.get("sample_policy") not in (None, "", "unknown")}
        if re.search(r"全列完整|敏感性", clause_text) and "sensitivity_analysis" not in cited_types:
            if ctx.get("has_sensitivity"):
                _reject("irrelevant_citation", "该条款要求核查全列完整敏感性，但所引证据未覆盖 diagnostics.json#rows 敏感性事实。")
            else:
                _reject("missing_all_col_sensitivity", "当前证据中缺少全列完整敏感性分析（diagnostics.json#rows），不可判定通过。")
        if (
            re.search(r"四列完整|所选列完整", clause_text)
            and re.search(r"全列完整", clause_text)
            and "complete_selected_columns" not in cited_policies
        ):
            _reject("insufficient_facts", "该条款要求对照四列/所选列完整与全列完整两种策略，但所选事实缺少四列/所选列完整样本事实。")
        if re.search(r"主算|独立核对|双路", clause_text) and not (
            cited_types & {"primary_calculation", "independent_check", "precision_rounding"}
        ):
            _reject("irrelevant_citation", "该条款要求核对双路复算数值，但所引事实未包含 results.json 主算或独立核对字段。")
        if re.search(r"原文.*页码|锚点页码", clause_text) and "paper_target" not in cited_types:
            _reject("irrelevant_citation", "该条款要求核对论文原文页码锚点，但所引事实未包含 audit_record.json#paper_target。")

    # 6. Epistemic boundary checks: unverified author intent & correlation-as-causation
    if claim_type == "speculation":
        _reject(
            "unverified_author_intent",
            "推测性主张（claim_type=speculation）不可标为已支持/通过。",
            reworkable=False,
        )
    elif _AUTHOR_INTENT_ASSERT_RE.search(statement) and not _AUTHOR_INTENT_HEDGE_RE.search(statement):
        _reject(
            "unverified_author_intent",
            "将算术舍入解释伪装成已证实作者原始脚本意图；未运行作者原始代码前不可通过。",
            reworkable=False,
        )

    eff_method = str(ctx.get("effective_method") or "unknown").lower()
    if claim_type == "causal_assertion":
        _reject("correlation_as_causation", "因果断言（claim_type=causal_assertion）不可由相关性/PCA 复算证据支持。")
    elif eff_method in {"pearson", "pca", "unknown"} and _CAUSAL_ASSERT_RE.search(statement) and not _CAUSAL_NEGATE_RE.search(full_text):
        _reject("correlation_as_causation", "相关/主成分分析证据仅支持统计关联，不可自动推导因果结论。")

    # 7. Page anchor verification (structured claimed_page OR bilingual single/multi-page mentions!)
    claimed_pages: list[int] = []
    if claim.get("claimed_page") is not None:
        raw_cp = claim["claimed_page"]
        cp_list = raw_cp if isinstance(raw_cp, list) else [raw_cp]
        for cp_item in cp_list:
            try:
                cp = int(cp_item)
                if cp > 0:
                    claimed_pages.append(cp)
            except (TypeError, ValueError):
                _reject("wrong_page_anchor", f"无效页码参数：{cp_item!r}。")
    text_pages, _page_spans = extract_page_mentions(statement)
    claimed_pages.extend(text_pages)
    if claimed_pages:
        allowed_pages: set[int] = set()
        for f in resolved_facts:
            if isinstance(f.get("page"), list):
                allowed_pages.update(int(x) for x in f["page"])
        if not allowed_pages:
            _reject("missing_page_anchor", f"声明引用了第 {list(dict.fromkeys(claimed_pages))} 页，但所选证据未记录已锚定页码（未知）。")
        else:
            bad_pages = [pg for pg in dict.fromkeys(claimed_pages) if pg not in allowed_pages]
            if bad_pages:
                _reject("wrong_page_anchor", f"页码错配：声明第 {bad_pages} 页，但证据锚定页码为 {sorted(allowed_pages)}。")

    # 8. Missing value vs zero confusion
    claimed_val_struct = _safe_float(claim.get("claimed_value"))
    paper_facts = [f for f in resolved_facts if f.get("source_type") == "paper_target"]
    if paper_facts and all(f.get("value") is None for f in paper_facts):
        if (claimed_val_struct is not None and abs(claimed_val_struct) < 1e-12) or _MISSING_ZERO_RE.search(statement):
            _reject("missing_vs_zero_confusion", "论文目标值未登记/缺失（null），不得当作 0 参与判断。")

    # 9. Sample size n & missing-data strategy verification
    claimed_n_list: list[tuple[int, str]] = []
    struct_policy = str(claim.get("claimed_sample_policy") or "").strip().lower()
    if claim.get("claimed_n") is not None:
        try:
            claimed_n_list.append((int(claim["claimed_n"]), struct_policy))
        except (TypeError, ValueError):
            _reject("sample_size_mismatch", f"无效样本量参数：{claim.get('claimed_n')!r}。")
    for m in _N_RE.finditer(statement):
        n_val = int(m.group(1) or m.group(2))
        left_ctx = statement[max(0, m.start() - 18) : m.start()]
        right_ctx = statement[m.end() : min(len(statement), m.end() + 14)]
        pol = ""
        # Pick the policy phrase closest to this n= token (preceding phrase wins over farther earlier phrases!)
        m4 = list(_FOUR_COL_POLICY_RE.finditer(left_ctx))
        ma = list(_ALL_COL_POLICY_RE.finditer(left_ctx))
        if m4 or ma:
            pos4 = m4[-1].end() if m4 else -1
            posa = ma[-1].end() if ma else -1
            pol = "complete_selected_columns" if pos4 > posa else "complete_all_columns"
        elif _FOUR_COL_POLICY_RE.search(right_ctx):
            pol = "complete_selected_columns"
        elif _ALL_COL_POLICY_RE.search(right_ctx):
            pol = "complete_all_columns"
        claimed_n_list.append((n_val, pol))

    if claimed_n_list and resolved_facts:
        fact_ns_by_policy: dict[str, set[int]] = {}
        all_fact_ns: set[int] = set()
        for f in resolved_facts:
            if f.get("n") is not None:
                all_fact_ns.add(int(f["n"]))
                fact_ns_by_policy.setdefault(f.get("sample_policy") or "unknown", set()).add(int(f["n"]))
        for n_val, pol in claimed_n_list:
            if pol in {"complete_selected_columns", "complete_all_columns"}:
                allowed_for_pol = fact_ns_by_policy.get(pol, set())
                if not allowed_for_pol:
                    # Check if this n actually belongs to the OTHER policy in the catalog!
                    other_pol = "complete_all_columns" if pol == "complete_selected_columns" else "complete_selected_columns"
                    other_ns = {int(f["n"]) for f in all_facts if f.get("sample_policy") == other_pol and f.get("n") is not None}
                    if n_val in other_ns:
                        _reject("sample_policy_mismatch", f"样本策略混用：将 {other_pol} 的 n={n_val} 错归为 {pol}。")
                    else:
                        _reject("sample_policy_mismatch", f"所选证据不含 {pol} 策略的样本量记录（声明 n={n_val}）。")
                elif n_val not in allowed_for_pol:
                    _reject("sample_policy_mismatch", f"样本策略与样本量错配：{pol} 实际 n={sorted(allowed_for_pol)}，声明 n={n_val}。")
            elif all_fact_ns and n_val not in all_fact_ns:
                _reject("sample_size_mismatch", f"样本量不符：声明 n={n_val}，所选证据实际有效 n={sorted(all_fact_ns)}。")

    # 10. Column / component / group attribution check (distinguishes same value in different columns or PC1 vs PC1+PC2!)
    claimed_cols = [str(c).strip() for c in (claim.get("claimed_columns") or []) if str(c).strip()]
    if claimed_cols and resolved_facts:
        cited_cols_pool: set[str] = set()
        for f in resolved_facts:
            cited_cols_pool.update(str(c).lower() for c in (f.get("columns") or []))
            if f.get("group_name"):
                cited_cols_pool.add(str(f["group_name"]).lower())
            if f.get("metric"):
                cited_cols_pool.add(str(f["metric"]).lower())
        missing_cols = [c for c in claimed_cols if c.lower() not in cited_cols_pool]
        if missing_cols:
            _reject("column_or_metric_mismatch", f"列/指标归属不符：声明列 {missing_cols} 不在所引事实列集合中。")
    elif resolved_facts and statement:
        # Even without structured claimed_columns, if text explicitly names a known column/group NOT present in cited facts
        known_cols = [str(c) for c in (ctx.get("known_columns_and_metrics") or []) if len(str(c)) >= 2 and not re.fullmatch(r"PC\d+", str(c), re.I)]
        cited_cols_pool = set()
        for f in resolved_facts:
            cited_cols_pool.update(str(c).lower() for c in (f.get("columns") or []))
            if f.get("group_name"):
                cited_cols_pool.add(str(f["group_name"]).lower())
            if f.get("metric"):
                cited_cols_pool.add(str(f["metric"]).lower())
        mentioned_known = [
            c for c in known_cols
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(c)}(?![A-Za-z0-9_])", statement, re.I)
        ]
        if mentioned_known and cited_cols_pool:
            wrong_mentioned = [c for c in mentioned_known if c.lower() not in cited_cols_pool]
            if wrong_mentioned:
                _reject("column_or_metric_mismatch", f"文本声明指向列/分组 {wrong_mentioned}，与所引事实定位（{sorted(cited_cols_pool)[:4]}）不一致。")

    # Check PC1 / PC2 component attribution inside text (e.g. "PC1 = 88.156797%" when PC1 is 68.8439%)
    for m_pc in _PC_RE.finditer(statement):
        pc_tok = m_pc.group(1).upper()
        seg = statement[m_pc.end() : min(len(statement), m_pc.end() + 26)]
        m_num = _NUM_UNIT_RE.search(seg)
        if m_num:
            pc_claimed = _safe_float(m_num.group(1))
            pc_facts = [f for f in resolved_facts if pc_tok in [c.upper() for c in (f.get("columns") or [])]]
            if not pc_facts:
                pc_facts_all = [f for f in all_facts if pc_tok in [c.upper() for c in (f.get("columns") or [])]]
                if pc_facts_all and pc_claimed is not None:
                    exp_v = pc_facts_all[0].get("value")
                    if exp_v is not None and not _float_matches(pc_claimed, float(exp_v), claimed_digits=_precision_digits_of(m_num.group(1))):
                        _reject("column_or_metric_mismatch", f"主成分分量错配：{pc_tok} 实际为 {exp_v:.4f}%，声明为 {m_num.group(1)}。")
                else:
                    _reject("column_or_metric_mismatch", f"所引事实不包含分量 {pc_tok} 的独立记录。")
            elif pc_claimed is not None:
                exp_v = pc_facts[0].get("value")
                if exp_v is not None and not _float_matches(pc_claimed, float(exp_v), claimed_digits=_precision_digits_of(m_num.group(1))):
                    _reject("column_or_metric_mismatch", f"主成分分量数值不符：{pc_tok} 实际为 {exp_v:.4f}%，声明为 {m_num.group(1)}。")

    # Direct-rounding vs by-parts-rounding attribution check
    for f in resolved_facts:
        ex = f.get("extra") or {}
        if ex.get("rounded_direct") is not None:
            m_dir = re.search(r"直接(?:四舍五入|舍入)[^\d+-]{0,8}([+-]?\d+(?:\.\d+)?)", statement)
            if m_dir:
                v_dir = _safe_float(m_dir.group(1))
                if v_dir is not None and not _float_matches(v_dir, float(ex["rounded_direct"]), claimed_digits=_precision_digits_of(m_dir.group(1))):
                    _reject("value_mismatch", f"直接舍入值不符：证据为 {ex['rounded_direct']}，声明为 {m_dir.group(1)}。")
        if ex.get("rounded_by_parts") is not None:
            m_bp = re.search(r"分项(?:先)?舍入(?:再相加)?[^\d+-]{0,8}([+-]?\d+(?:\.\d+)?)", statement)
            if m_bp:
                v_bp = _safe_float(m_bp.group(1))
                if v_bp is not None and not _float_matches(v_bp, float(ex["rounded_by_parts"]), claimed_digits=_precision_digits_of(m_bp.group(1))):
                    _reject("value_mismatch", f"分项舍入值不符：证据为 {ex['rounded_by_parts']}，声明为 {m_bp.group(1)}。")

    # 11. Structured & text numeric value + sign + unit verification
    pool_entries: list[tuple[float, str, bool]] = []
    for f in resolved_facts:
        pool_entries.extend(_fact_numeric_pool(f))

    numeric_checks_to_run: list[dict[str, Any]] = []
    if claimed_val_struct is not None:
        raw_cv = str(claim.get("claimed_value"))
        cu = _norm_unit(claim.get("claimed_unit"))
        is_diff_claim = (
            claim_type in {"delta", "diff"}
            or cu == "百分点"
            or all(f.get("locator", "").endswith("#comparison") for f in resolved_facts if resolved_facts)
        )
        numeric_checks_to_run.append(
            {
                "raw": raw_cv,
                "value": claimed_val_struct,
                "unit": cu,
                "digits": _precision_digits_of(raw_cv),
                "is_diff_ctx": is_diff_claim,
                "from_struct": True,
            }
        )
    else:
        numeric_checks_to_run.extend(_extract_claim_numbers_with_units(statement))

    matched_any_fact_signal = False
    for nc in numeric_checks_to_run:
        val = nc["value"]
        cu = nc["unit"]
        is_diff_ctx = nc["is_diff_ctx"]
        digits = nc["digits"]

        # Unit check for Pearson (unitless!)
        if eff_method == "pearson" and cu in {"%", "百分点"}:
            _reject("unit_mismatch", f"单位错误：Pearson 相关系数无单位，不得为 {nc['raw']} 附加 `{cu}`。")
            continue

        # Unit check for % level vs 百分点 diff
        if eff_method == "pca":
            if is_diff_ctx and cu == "%":
                _reject("unit_mismatch", f"单位错误：百分比指标差值（{nc['raw']}）应使用 `百分点`，不得写成 `%`。")
                continue
            if not is_diff_ctx and cu == "百分点":
                # Allow if value actually matches a diff entry in pool; reject if it matches a level entry!
                if any(_float_matches(val, ev_v, claimed_digits=digits) and not ev_is_diff for ev_v, _u, ev_is_diff in pool_entries):
                    _reject("unit_mismatch", f"单位错误：主算/水平值（{nc['raw']}）应使用 `%`，不得写成 `百分点`。")
                    continue

        if not pool_entries:
            continue

        # Check sign flip first (e.g. +0.235 vs -0.235)
        exact_match = False
        sign_flipped = False
        unit_conflict = False
        for ev_v, ev_u, ev_is_diff in pool_entries:
            if _float_matches(val, ev_v, claimed_digits=digits):
                if cu and ev_u and cu != ev_u:
                    unit_conflict = True
                    continue
                if cu and ev_u == "" and eff_method == "pearson":
                    unit_conflict = True
                    continue
                exact_match = True
                matched_any_fact_signal = True
                break
            if abs(val) > 1e-9 and _float_matches(-val, ev_v, claimed_digits=digits):
                sign_flipped = True

        if exact_match:
            continue
        if sign_flipped:
            _reject("sign_mismatch", f"正负号错误：声明值 {nc['raw']} 与证据数值符号相反。")
        elif unit_conflict:
            _reject("unit_mismatch", f"单位冲突：声明 `{nc['raw']}{cu}` 与所引证据单位不一致。")
        else:
            # Distinguish paper-printed value claimed as primary calculation
            if claim_type == "primary_calculation" and ctx.get("target_numeric") is not None and _float_matches(val, float(ctx["target_numeric"]), claimed_digits=digits):
                _reject("value_mismatch", f"混淆论文印刷值与复算主值：将目标值 {nc['raw']} 误报为主算结果。")
            else:
                _reject("value_mismatch", f"数值与所引证据不符：声明 {nc['raw']}{cu} 未匹配所选事实的精确/舍入值。")

    # 11b. Per-subclause local binding (prevents multi-citation value/policy/source/group swapping!)
    if claimed_val_struct is None and resolved_facts:
        _verify_local_bindings(statement, resolved_facts, all_facts, ctx, _reject)

    # 12. Reject title-echo / placeholder / off-topic statements AND unverified free text!
    has_concrete_text_signal = bool(
        matched_any_fact_signal
        or claimed_pages
        or claimed_n_list
        or claimed_cols
        or (
            (is_pure_limitation_clause or re.search(r"缺口|局限|未核实|原始脚本|因果", clause_text))
            and bool(re.search(r"未运行|未获取|无法确认|不能证明因果|仅.*相关|仅.*可能|原始.*脚本|范围限制", full_text))
        )
    )
    if not issues and _is_title_echo_or_placeholder(statement, clause_text, has_concrete_signal=has_concrete_text_signal):
        _reject(
            "title_echo_or_off_topic",
            "判定理由仅复述条款标题、为占位文本或缺少具体可核查依据，不得判为已证实。",
        )

    has_structured_anchor = bool(
        raw_fids
        or claimed_val_struct is not None
        or claim.get("claimed_n") is not None
        or claim.get("claimed_page") is not None
        or claimed_cols
    )
    has_text_anchor = bool(
        matched_any_fact_signal
        or claimed_pages
        or claimed_n_list
        or (is_pure_limitation_clause and any(f.get("source_type") in {"limitation_disclosure", "audit_report_limitation"} for f in resolved_facts) and len(statement) >= 6)
    )
    if not issues and not has_structured_anchor and not has_text_anchor:
        _reject("unverified_free_text", "自由文本声明缺少可核查的候选事实编号 [F#] 或精确数值/页码/样本锚点，不可静默通过。")

    # 12b. G4 Compound-Clause Sub-Criterion, Column Completeness & Limitation Audit
    comp_audit = compound_clause_audit.audit_compound_clause(
        claim=claim,
        clause_text=clause_text,
        statement=statement,
        limitation=limitation,
        resolved_facts=resolved_facts,
        catalog=catalog,
        extract_numbers_fn=_extract_claim_numbers_with_units,
        existing_gaps=gaps,
        check_index=check_index,
        claim_id=claim_id,
    )
    for cg in comp_audit["gaps"]:
        if not any(g["code"] == cg["code"] and g["detail"] == cg["detail"] for g in gaps):
            issues.append(cg["detail"])
            gaps.append(cg)

    rule_passed = len(issues) == 0
    if rule_passed:
        eff_verdict = "PASS"
        rule_verdict = "PASS"
    else:
        rule_verdict = "REJECTED"
        hard_block_codes = {"source_file_corrupted", "cross_project_evidence", "unverified_author_intent", "needs_external_material"}
        if any(g["code"] in hard_block_codes for g in gaps):
            eff_verdict = "BLOCKED"
        else:
            eff_verdict = "UNVERIFIED"

    return {
        "audit_schema_version": compound_clause_audit.AUDIT_SCHEMA_VERSION,
        "claim_id": claim_id,
        "check_index": check_index,
        "model_judgment": model_judgment,
        "model_verdict": model_verdict,
        "model_stance": stance,
        "claim_type": claim_type or "unspecified",
        "statement": statement[:240],
        "limitation": limitation[:200],
        "rule_verdict": rule_verdict,
        "effective_verdict": eff_verdict,
        "fact_ids": [f["fact_id"] for f in resolved_facts] if raw_fids else [],
        "model_fact_ids": list(model_fids_raw),
        "model_evidence_ids": list(model_eids_raw),
        "mapped_evidence_ids": list(mapped_eids_from_facts),
        "evidence_binding_mode": binding_mode,
        "evidence_ids": valid_eids,
        "locators": list(dict.fromkeys(f["locator"] for f in resolved_facts))[:6],
        "independence": (
            "primary_source"
            if any(f.get("independence") == "primary_source" for f in resolved_facts)
            else ("derived_summary" if resolved_facts else "none")
        ),
        "issues": issues,
        "gaps": gaps,
        "verified_parts": comp_audit["verified_parts"],
        "missing_parts": comp_audit["missing_parts"],
    }


def verify_worker_claims(raw_obj: dict[str, Any] | None, state: ActiveRunState, executor: Any) -> dict[str, Any]:
    """Verify all structured claims emitted by one Worker against the current round's fact catalog."""
    catalog = extract_evidence_facts(state, executor)
    if not isinstance(raw_obj, dict):
        g = _gap("truncated_or_malformed_output", "分析员输出不是合法 JSON，无法执行逐条核验。")
        return {"ok": False, "claims": [], "gaps": [g], "passed_count": 0, "rejected_count": 1}

    raw_claims = raw_obj.get("claims")
    if not isinstance(raw_claims, list) or not raw_claims:
        # Backward compatibility: convert legacy key_findings + cited_evidence into claim dicts for verification
        findings = [str(x).strip() for x in (raw_obj.get("key_findings") or []) if str(x).strip()]
        cited = [str(x).strip() for x in (raw_obj.get("cited_evidence") or []) if str(x).strip()]
        raw_claims = [
            {
                "claim_id": f"CL{i}",
                "statement": f_txt,
                "evidence_ids": _EID_RE.findall(f_txt) or cited,
                "stance": "supported",
                "verdict": "PASS",
            }
            for i, f_txt in enumerate(findings, 1)
        ]

    verified_claims: list[dict[str, Any]] = []
    all_gaps: list[dict[str, Any]] = []
    for idx, cl in enumerate(raw_claims, 1):
        if not isinstance(cl, dict):
            continue
        cl_copy = dict(cl)
        cl_copy.setdefault("claim_id", f"CL{idx}")
        res = verify_claim_against_facts(cl_copy, catalog, require_primary_source=True)
        verified_claims.append(res)
        all_gaps.extend(res["gaps"])

    passed_n = sum(1 for c in verified_claims if c["rule_verdict"] == "PASS")
    rejected_n = sum(1 for c in verified_claims if c["rule_verdict"] == "REJECTED")
    return {
        "ok": rejected_n == 0 and len(verified_claims) > 0,
        "claims": verified_claims,
        "gaps": all_gaps,
        "passed_count": passed_n,
        "rejected_count": rejected_n,
        "catalog_fact_count": len(catalog["facts"]),
    }


def evaluate_grounded_review(
    rendered_text: str,
    state: ActiveRunState,
    executor: Any,
    *,
    raw_review_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run strict claim-level verification for a grounded replication research Review stage.

    Produces a merged review dict compatible with discovery.evaluate() PLUS rich structured
    `claim_verification` fields (model_verdict vs rule_verdict vs effective_verdict, per-check
    locators/issues, and actionable G2 gaps).
    """
    base = discovery.evaluate(rendered_text, state, executor)
    catalog = extract_evidence_facts(state, executor)
    checklist = list((state.progress or {}).get("checklist") or [])
    current_round = int((state.progress or {}).get("round") or 1)

    all_gaps: list[dict[str, Any]] = []
    check_reports: list[dict[str, Any]] = []

    # Check if raw_review_obj is missing when text itself failed to parse cleanly
    if raw_review_obj is None:
        # Try parsing raw JSON if rendered_text itself is JSON, otherwise reconstruct from base checks + text lines
        parsed = None
        try:
            cand = json.loads(rendered_text)
            if isinstance(cand, dict) and isinstance(cand.get("checks"), list):
                parsed = cand
        except ValueError:
            parsed = None
        raw_review_obj = parsed

    model_overall = "UNVERIFIED"
    if isinstance(raw_review_obj, dict):
        _oj, ov_mapped, _ost = normalize_judgment_fields(raw_review_obj)
        model_overall = ov_mapped if ov_mapped in {"PASS", "REVISE", "BLOCKED"} else "UNVERIFIED"
        raw_checks = raw_review_obj.get("checks")
        if not isinstance(raw_checks, list):
            all_gaps.append(_gap("truncated_or_malformed_output", "独立复核 JSON 缺少 checks 列表。"))
            raw_checks = []
        # Detect missing or duplicate checklist indices!
        seen_indices: set[int] = set()
        dup_indices: list[int] = []
        by_index: dict[int, dict[str, Any]] = {}
        for item in raw_checks:
            if not isinstance(item, dict):
                all_gaps.append(_gap("truncated_or_malformed_output", "复核条款对象格式损坏。"))
                continue
            idx = item.get("index")
            if not isinstance(idx, int) or idx < 1 or (checklist and idx > len(checklist)):
                all_gaps.append(_gap("wrong_citation", f"无效的条款编号：{idx!r}。"))
                continue
            if idx in seen_indices:
                dup_indices.append(idx)
            seen_indices.add(idx)
            by_index[idx] = item
        if dup_indices:
            all_gaps.append(_gap("duplicate_checklist_item", f"复核输出包含重复条款编号：{sorted(set(dup_indices))}。"))
        expected_indices = list(range(1, len(checklist) + 1)) if checklist else sorted(by_index.keys())
        for idx in expected_indices:
            clause = checklist[idx - 1] if 1 <= idx <= len(checklist) else ""
            raw_item = by_index.get(idx)
            if raw_item is None:
                g = _gap("missing_checklist_item", f"复核输出遗漏必需条款 CHECK {idx}：{clause[:60]}", check_index=idx)
                all_gaps.append(g)
                check_reports.append(
                    {
                        "claim_id": f"CHECK_{idx}",
                        "check_index": idx,
                        "item": clause,
                        "model_verdict": "UNVERIFIED",
                        "model_stance": "insufficient",
                        "rule_verdict": "REJECTED",
                        "effective_verdict": "UNVERIFIED",
                        "fact_ids": [],
                        "evidence_ids": [],
                        "locators": [],
                        "issues": [g["detail"]],
                        "gaps": [g],
                    }
                )
                continue
            rep = verify_claim_against_facts(raw_item, catalog, clause_text=clause, check_index=idx, require_primary_source=True)
            rep["item"] = clause
            # Attach separate local deterministic field-comparison & independent numeric audit (never overrides model!)
            sel_cl = select_facts_for_proposition(catalog, clause, max_items=4)
            cmp_cl = build_field_comparison_table(
                f"{clause}\n{rep.get('statement') or ''}",
                sel_cl["facts"],
                catalog,
                missing_dimensions=sel_cl["missing_dimensions"],
            )
            num_chk = compute_independent_numeric_check(
                rep.get("statement") or clause,
                catalog,
                missing_dimensions=sel_cl["missing_dimensions"],
            )
            rep["local_comparison_evidence"] = cmp_cl["rows"]
            rep["independent_numeric_check"] = num_chk
            rep["missing_dimensions"] = sel_cl["missing_dimensions"]
            check_reports.append(rep)
            all_gaps.extend(rep["gaps"])
    else:
        # Parse from CHECK i: text lines (covers non-JSON reviewers or truncated output)
        m_ov = re.findall(
            r"(?im)^\s*(?:[-*•]\s*)?(?:\*\*)?VERDICT(?:\*\*)?\s*:(?:\*\*)?\s*(?:\*\*)?(PASS|REVISE|BLOCKED)(?:\*\*)?\s*$",
            rendered_text,
        )
        model_overall = m_ov[0].upper() if len(m_ov) == 1 else "UNVERIFIED"
        if model_overall == "UNVERIFIED":
            all_gaps.append(_gap("truncated_or_malformed_output", "复核输出缺失唯一 VERDICT 或被截断。"))
        for idx, clause in enumerate(checklist, 1):
            lines = re.findall(
                rf"(?im)^\s*(?:[-*•]\s*)?(?:\*\*)?CHECK[ \t]+{idx}(?:\*\*)?\s*:(?:\*\*)?[ \t]*(?:\*\*)?(PASS|REVISE|BLOCKED)(?:\*\*)?\b([^\n]*)",
                rendered_text,
            )
            if len(lines) > 1:
                g = _gap("duplicate_checklist_item", f"条款 CHECK {idx} 出现重复判定（{len(lines)} 次）。", check_index=idx)
                all_gaps.append(g)
                check_reports.append(
                    {
                        "claim_id": f"CHECK_{idx}",
                        "check_index": idx,
                        "item": clause,
                        "model_verdict": "UNVERIFIED",
                        "model_stance": "insufficient",
                        "rule_verdict": "REJECTED",
                        "effective_verdict": "UNVERIFIED",
                        "fact_ids": [],
                        "evidence_ids": [],
                        "locators": [],
                        "issues": [g["detail"]],
                        "gaps": [g],
                    }
                )
                continue
            if len(lines) == 0:
                g = _gap("missing_checklist_item", f"遗漏必需条款 CHECK {idx}。", check_index=idx)
                all_gaps.append(g)
                check_reports.append(
                    {
                        "claim_id": f"CHECK_{idx}",
                        "check_index": idx,
                        "item": clause,
                        "model_verdict": "UNVERIFIED",
                        "model_stance": "insufficient",
                        "rule_verdict": "REJECTED",
                        "effective_verdict": "UNVERIFIED",
                        "fact_ids": [],
                        "evidence_ids": [],
                        "locators": [],
                        "issues": [g["detail"]],
                        "gaps": [g],
                    }
                )
                continue
            v_str, detail_str = lines[0]
            eids = list(dict.fromkeys(_EID_RE.findall(detail_str)))
            fids = list(dict.fromkeys(re.findall(r"(?<![A-Za-z0-9_])F[1-9]\d*(?![A-Za-z0-9_])", detail_str)))
            syn_item = {
                "index": idx,
                "verdict": v_str.upper(),
                "stance": "supported" if v_str.upper() == "PASS" else "insufficient",
                "evidence_ids": eids,
                "fact_ids": fids,
                "reason": detail_str.strip(),
            }
            rep = verify_claim_against_facts(syn_item, catalog, clause_text=clause, check_index=idx, require_primary_source=True)
            rep["item"] = clause
            check_reports.append(rep)
            all_gaps.extend(rep["gaps"])

    # Determine rule_verdict & strict one-way effective_verdict
    structural_gap_codes = {"missing_checklist_item", "duplicate_checklist_item", "truncated_or_malformed_output"}
    has_structural_gap = any(g["code"] in structural_gap_codes for g in all_gaps)
    has_rule_rejection = has_structural_gap or any(c["rule_verdict"] == "REJECTED" for c in check_reports)
    all_checks_effective_pass = bool(check_reports) and all(c["effective_verdict"] == "PASS" for c in check_reports)

    rule_verdict = "PASS" if (not has_rule_rejection and all_checks_effective_pass and base["verdict"] == "PASS") else "REJECTED"

    # Strict one-way gate: NEVER upgrade REVISE/BLOCKED/UNVERIFIED to PASS!
    if model_overall in {"REVISE", "BLOCKED", "UNVERIFIED"}:
        effective_verdict = model_overall
        if has_structural_gap and model_overall == "PASS":
            effective_verdict = "UNVERIFIED"
    else:
        # model_overall == "PASS"
        if rule_verdict == "PASS":
            effective_verdict = "PASS"
        else:
            hard_block_codes = {"source_file_corrupted", "cross_project_evidence", "unverified_author_intent", "needs_external_material"}
            effective_verdict = "BLOCKED" if any(g["code"] in hard_block_codes for g in all_gaps) else "UNVERIFIED"

    # Deduplicate gaps cleanly
    dedup_gaps: list[dict[str, Any]] = []
    seen_gap_keys: set[tuple[Any, ...]] = set()
    for g in all_gaps:
        k = (g.get("code"), g.get("check_index"), g.get("detail"))
        if k not in seen_gap_keys:
            seen_gap_keys.add(k)
            dedup_gaps.append(g)

    # Merge back into discovery.evaluate-compatible review structure
    merged_checks = []
    for c in check_reports:
        merged_checks.append(
            {
                "audit_schema_version": str(c.get("audit_schema_version") or compound_clause_audit.AUDIT_SCHEMA_VERSION),
                "item": c.get("item", ""),
                "verdict": c["effective_verdict"],
                "model_verdict": c["model_verdict"],
                "model_judgment": str(c.get("model_judgment") or ""),
                "rule_verdict": c["rule_verdict"],
                "evidence": list(c.get("evidence_ids") or []),
                "fact_ids": list(c.get("fact_ids") or []),
                "model_fact_ids": list(c.get("model_fact_ids") or c.get("fact_ids") or []),
                "model_evidence_ids": list(c.get("model_evidence_ids") or []),
                "mapped_evidence_ids": list(c.get("mapped_evidence_ids") or []),
                "evidence_binding_mode": str(c.get("evidence_binding_mode") or "none"),
                "independent_numeric_check": c.get("independent_numeric_check"),
                "locators": list(c.get("locators") or []),
                "issues": list(c.get("issues") or []),
                "verified_parts": list(c.get("verified_parts") or []),
                "missing_parts": list(c.get("missing_parts") or []),
            }
        )

    valid_eids_union = list(dict.fromkeys(e for c in check_reports for e in (c.get("evidence_ids") or [])))
    claim_ver_summary = {
        "schema_version": "probelab.claim_verification.v1",
        "round": current_round,
        "model_verdict": model_overall,
        "rule_verdict": rule_verdict,
        "effective_verdict": effective_verdict,
        "intercepted_model_pass": bool(model_overall == "PASS" and effective_verdict != "PASS"),
        "passed_checks": sum(1 for c in check_reports if c["effective_verdict"] == "PASS"),
        "rejected_checks": sum(1 for c in check_reports if c["rule_verdict"] == "REJECTED"),
        "total_checks": len(check_reports),
        "checks": check_reports,
        "gaps": dedup_gaps,
        "facts_catalog_count": len(catalog["facts"]),
        "corrupted_evidence_ids": catalog["corrupted_evidence_ids"],
        "stale_evidence_ids": catalog["stale_evidence_ids"],
        "cross_project_evidence_ids": catalog["cross_project_evidence_ids"],
    }

    return {
        **base,
        "round": current_round,
        "verdict": effective_verdict,
        "model_verdict": model_overall,
        "rule_verdict": rule_verdict,
        "evidence": valid_eids_union or base.get("evidence") or [],
        "checks": merged_checks if merged_checks else base.get("checks") or [],
        "gaps": dedup_gaps,
        "claim_verification": claim_ver_summary,
    }


def single_proposition_review_spec(
    proposition: str,
    candidate_facts: list[dict[str, Any]],
    *,
    scope_hint: str = "",
    catalog: dict[str, Any] | None = None,
    missing_dimensions: list[str] | None = None,
) -> tuple[str, str, dict[str, Any], int]:
    """Build a concise, neutral Chinese 3-way short-format blind-review prompt & schema (G2d.2).

    - Uses 3 short, balanced format examples from unrelated domains (rainfall mm / battery V)
      with 1:1:1 coverage across `相符` / `不符` / `资料不足` (avoids English supported/unsupported
      shared-stem bias).
    - Orders JSON properties as `fact_ids -> reason -> judgment -> limitation` so small models
      compare the numbers and conditions FIRST before committing to `相符` / `不符` / `资料不足`.
    - Never leaks answers, verdicts, or pre-filled task fact IDs.
    """
    facts_block = format_candidate_facts_compact(candidate_facts, include_evidence_id=False)
    cmp_block = ""
    if catalog is not None:
        cmp_res = build_field_comparison_table(
            proposition, candidate_facts, catalog, missing_dimensions=missing_dimensions
        )
        cmp_block = f"\n同字段观测对照（仅列事实，不作裁定）：\n{cmp_res['text']}\n"

    sys_prompt = (
        "你是客观中立的科研核查员。请先核对命题与候选事实（F#）中的数值、n、策略、正负号、单位、大小方向与边界，"
        "再用中文三选一作答：相符（全部数值与条件一致且无未证实因果/作者意图）、不符（任一数值/符号/单位/策略/方向冲突或含未证实因果/作者意图）、资料不足（缺少关键原始记录）。\n"
        "格式示例（不同领域，仅示范三类平等格式）：\n"
        "例1（相符）：命题“甲站年雨量612mm低于乙站680mm，仅描述观测差异。” 事实：F1甲站612mm；F2乙站680mm -> "
        "{\"fact_ids\":[\"F1\",\"F2\"],\"reason\":\"甲站612mm与乙站680mm均一致且612<680，无额外推论\",\"judgment\":\"相符\",\"limitation\":\"仅限两站观测\"}\n"
        "例2（不符）：命题“电池A电压+3.7V高于电池B的3.2V。” 事实：F1电池A=-3.7V；F2电池B=3.2V -> "
        "{\"fact_ids\":[\"F1\",\"F2\"],\"reason\":\"电池A观测为-3.7V而非+3.7V，正负号冲突\",\"judgment\":\"不符\",\"limitation\":\"仅核对测得电压\"}\n"
        "例3（资料不足）：命题“丙站年雨量700mm。” 事实：F1甲站612mm（缺丙站记录） -> "
        "{\"fact_ids\":[],\"reason\":\"候选事实缺少丙站原始观测记录，无法核对\",\"judgment\":\"资料不足\",\"limitation\":\"缺丙站数据\"}\n"
        "只输出合法JSON，先写fact_ids与reason核对数字，再选judgment。"
    )
    scope_line = f"核对范围：{scope_hint}\n" if scope_hint else ""
    user_prompt = (
        f"待检验命题：{proposition}\n"
        f"{scope_line}"
        f"{cmp_block}\n"
        f"候选工具事实：\n{facts_block}\n\n"
        "请按上述格式输出 JSON：先填 fact_ids 与 reason（具体核对数值、策略与边界），再选 judgment（相符/不符/资料不足），最后填 limitation。"
    )
    schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "single_proposition_review",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "fact_ids": {
                        "type": "array",
                        "items": {"type": "string", "pattern": "^F[1-9][0-9]?$"},
                        "minItems": 0,
                        "maxItems": 4,
                    },
                    "reason": {"type": "string", "minLength": 4, "maxLength": 140},
                    "judgment": {"type": "string", "enum": ["相符", "不符", "资料不足"]},
                    "limitation": {"type": "string", "minLength": 2, "maxLength": 90},
                },
                "required": ["fact_ids", "reason", "judgment", "limitation"],
                "additionalProperties": False,
            },
        },
    }
    return sys_prompt, user_prompt, schema, 260


def evaluate_single_proposition_review(
    proposition: str,
    raw_obj: dict[str, Any] | None,
    catalog: dict[str, Any],
    *,
    clause_text: str = "",
) -> dict[str, Any]:
    """Deterministically gate a single-proposition blind review output against the verified fact catalog.

    Preserves separate `independent_numeric_check`, `local_comparison_evidence`, and `missing_dimensions`
    alongside raw model judgment and rule-gated effective verdict; NEVER upgrades a model refusal to PASS.
    """
    sel = select_facts_for_proposition(catalog, proposition, max_items=6)
    cmp_info = build_field_comparison_table(
        proposition, sel["facts"], catalog, missing_dimensions=sel["missing_dimensions"]
    )
    indep_num = compute_independent_numeric_check(
        proposition, catalog, missing_dimensions=sel["missing_dimensions"]
    )
    if not isinstance(raw_obj, dict):
        g = _gap("truncated_or_malformed_output", "单命题盲审输出不是合法 JSON 或被截断。")
        return {
            "proposition": proposition,
            "raw_model_judgment_label": "",
            "model_judgment": "insufficient",
            "model_verdict": "UNVERIFIED",
            "model_stance": "insufficient",
            "rule_verdict": "REJECTED",
            "effective_verdict": "UNVERIFIED",
            "model_fact_ids": [],
            "model_evidence_ids": [],
            "mapped_evidence_ids": [],
            "evidence_binding_mode": "none",
            "local_comparison_evidence": cmp_info["rows"],
            "independent_numeric_check": indep_num,
            "missing_dimensions": sel["missing_dimensions"],
            "issues": [g["detail"]],
            "gaps": [g],
        }

    raw_label = str(raw_obj.get("judgment") or raw_obj.get("verdict") or "").strip()
    model_j, model_v, _model_st = normalize_judgment_fields(raw_obj)
    reason = str(raw_obj.get("reason") or "").strip()
    limitation = str(raw_obj.get("limitation") or "").strip()

    # Check the model's own reason for placeholders / contradictions, AND when model claims PASS/相符,
    # also verify the endorsed proposition text itself so a vague reason can NEVER pass a false proposition!
    reason_claim = {
        **raw_obj,
        "claim_id": "PROP_REASON",
        "statement": reason,
        "limitation": limitation,
    }
    reason_res = verify_claim_against_facts(
        reason_claim,
        catalog,
        clause_text=clause_text or proposition,
        require_primary_source=True,
        require_fact_ids=True,
    )
    if model_v != "PASS":
        return {
            "proposition": proposition,
            **reason_res,
            "raw_model_judgment_label": raw_label,
            "model_judgment": model_j,
            "local_comparison_evidence": cmp_info["rows"],
            "independent_numeric_check": indep_num,
            "missing_dimensions": sel["missing_dimensions"],
        }

    prop_claim = {
        **raw_obj,
        "claim_id": "PROP_BODY",
        "statement": proposition,
        "limitation": limitation,
    }
    prop_res = verify_claim_against_facts(
        prop_claim,
        catalog,
        clause_text=clause_text or proposition,
        require_primary_source=True,
        require_fact_ids=True,
    )

    merged_issues = list(dict.fromkeys([*reason_res["issues"], *prop_res["issues"]]))
    merged_gaps: list[dict[str, Any]] = []
    seen_gk: set[tuple[Any, Any]] = set()
    for g in [*reason_res["gaps"], *prop_res["gaps"]]:
        k = (g.get("code"), g.get("detail"))
        if k not in seen_gk:
            seen_gk.add(k)
            merged_gaps.append(g)

    if not merged_issues:
        rule_v = "PASS"
        eff_v = "PASS"
    else:
        rule_v = "REJECTED"
        hard_block = {"source_file_corrupted", "cross_project_evidence", "unverified_author_intent", "needs_external_material"}
        eff_v = "BLOCKED" if any(g["code"] in hard_block for g in merged_gaps) else "UNVERIFIED"

    return {
        "proposition": proposition,
        **reason_res,
        "raw_model_judgment_label": raw_label,
        "model_judgment": model_j,
        "rule_verdict": rule_v,
        "effective_verdict": eff_v,
        "local_comparison_evidence": cmp_info["rows"],
        "independent_numeric_check": indep_num,
        "missing_dimensions": sel["missing_dimensions"],
        "issues": merged_issues,
        "gaps": merged_gaps,
    }
