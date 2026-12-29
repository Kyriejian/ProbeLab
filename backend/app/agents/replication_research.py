"""Reusable bounded multi-role research loop grounded in a verified replication run.

Strictly copies ONLY allowlisted sanitized evidence artifacts (never raw PDFs, raw CSVs,
fulltext dumps, secrets, or host paths) into an isolated auto_discovery conversation inside
the same project, registers an approved exploration node so Reviewer NEXT suggestions persist
as pending follow-ups without auto-execution, and launches ProbeLab's real discovery+parallel
runtime with table_only=True (no shell, no python exec, no CLI, no MCP, no web search).

For bound local/small models (controlled_small_model=True), the prepare phase executes the
real safe read-only ToolExecutor tools (read_file, profile_table) to register genuine [E#]
evidence with file fingerprints and builds a compact factual dossier so each role runs with
independent compact context and JSON-schema-constrained output while keeping all model
decisions unscripted and verified by independent deterministic rules + discovery.evaluate().
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .. import storage
from ..config import load_config
from ..files.workspace_fs import resolve_safe_path
from ..sse.bus import ActiveRunState, event_bus
from . import claim_verification, discovery, exploration, replication_audit
from .privacy import is_local_url
from .research import checkpoint
from .runtime import execute_conversation_turn
from .tools import ToolExecutor

EVIDENCE_ALLOWLIST: tuple[str, ...] = (
    "audit_record.json",
    "results.json",
    "diagnostics.json",
    "results_summary.csv",
    "audit_report.md",
)

DEFAULT_CHECKLIST: list[str] = [
    "核对论文原文锚点页码、宣称指标与4个测量列定义，明确未验证边界",
    "核对缺失值统计及四列完整与全列完整两种样本策略下的数值敏感性",
    "核对主算与独立核对双路结果及直接舍入与分项舍入顺序对印刷值差异的解释边界",
    "明确保留尚未核实的缺口与争议（如未运行作者原始脚本），不将推测说成已证实",
]

PEARSON_DEFAULT_CHECKLIST: list[str] = [
    "核对论文原文锚点页码、宣称目标值（或未登记状态）与双变量测量列定义",
    "核对缺失值统计、所选列完整样本量 n 及全列完整敏感性分析（若有）",
    "核对双路 Pearson 相关系数 r 的数值、正负号、精度与无单位口径一致性",
    "明确区分相关性与因果性并保留未核实缺口（如未运行作者原始脚本），不将推测说成已证实",
]


def _default_checklist_for_run(run: dict[str, Any]) -> list[str]:
    rec = run.get("record") or {}
    inp = rec.get("inputs_and_method") or {}
    method = str(inp.get("effective_method") or "").strip().lower()
    has_diag = any(str(item.get("name") or "") == "diagnostics.json" for item in (rec.get("artifacts_manifest") or []))
    if method == "pearson":
        items = list(PEARSON_DEFAULT_CHECKLIST)
        if not has_diag:
            items[1] = "核对缺失值统计与所选列完整样本量 n"
        return items
    return list(DEFAULT_CHECKLIST)

DEFAULT_CRITERIA = (
    "所有关键数值、样本量与页码必须来自本轮实际工具读取的 evidence/ 核查文件并标注证据编号 [E#]；"
    "必须区分本机双路计算结果、模型推理判断与尚未核实的缺口，严禁伪造数字或省略局限性。"
)

CONTROLLED_TOOL_PLAN: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("audit_record.json", "read_file", {"path": "evidence/audit_record.json", "start_line": 1, "end_line": 260}),
    ("results.json", "read_file", {"path": "evidence/results.json", "start_line": 1, "end_line": 140}),
    ("diagnostics.json", "read_file", {"path": "evidence/diagnostics.json", "start_line": 1, "end_line": 80}),
    ("results_summary.csv", "profile_table", {"path": "evidence/results_summary.csv"}),
    ("audit_report.md", "read_file", {"path": "evidence/audit_report.md", "start_line": 1, "end_line": 160}),
)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _parse_json_obj(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    candidates = [cleaned]
    fb = raw.find("{")
    lb = raw.rfind("}")
    if fb >= 0 and lb > fb:
        candidates.append(raw[fb : lb + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    return None


def _load_verified_evidence_blobs(project_id: str, run_id: str) -> tuple[dict[str, Any], dict[str, bytes], dict[str, str]]:
    run = replication_audit.get_project_replication(project_id, run_id)
    if not run:
        raise LookupError("找不到该项目的复算记录（禁止跨项目发起证据研究）。")
    if run.get("legacy"):
        raise replication_audit.AuditPackIntegrityError("旧版复算记录缺少完整性校验清单，请先重新执行复算。")
    rec = run.get("record") or {}
    meta = rec.get("run_meta") or {}
    if meta.get("verdict_status") in {"failed", "stopped", "read_only"}:
        raise ValueError(f"当前复算记录状态（{meta.get('verdict_label') or meta.get('verdict_status')}）不包含完整双路数值证据，无法发起闭环研究。")

    folder = str(run.get("folder") or "").strip()
    src_conv = storage.get_conversation(run.get("conversation_id") or "")
    if not folder or not src_conv or src_conv.get("project_id") != project_id:
        raise replication_audit.AuditPackIntegrityError("复算记录工作区归属异常，拒绝启动。")

    src_root = Path(src_conv["cwd"])
    recorded_by_name = {
        str(item.get("name")): item for item in (rec.get("artifacts_manifest") or []) if item.get("name")
    }
    blobs: dict[str, bytes] = {}
    hashes: dict[str, str] = {}
    for fname in EVIDENCE_ALLOWLIST:
        if fname in replication_audit.FORBIDDEN_PACK_NAMES:
            continue
        item = recorded_by_name.get(fname)
        if not item:
            if fname in {"audit_record.json", "results.json", "results_summary.csv"}:
                raise replication_audit.AuditPackIntegrityError(f"复算记录缺少关键证据文件：{fname}")
            continue
        expected_sha = str(item.get("sha256") or "")
        fpath = resolve_safe_path(src_root, f"{folder}/{fname}")
        if not fpath.is_file():
            raise replication_audit.AuditPackIntegrityError(f"证据文件已缺失：{fname}")
        raw = fpath.read_bytes()
        actual_sha = _sha256(raw)
        if not expected_sha or actual_sha != expected_sha:
            raise replication_audit.AuditPackIntegrityError(f"证据文件校验和不一致（可能被篡改）：{fname}")
        blobs[fname] = raw
        hashes[fname] = actual_sha
    return run, blobs, hashes


def _register_exploration_node(
    project_id: str,
    *,
    title: str,
    task: str,
    criteria: str,
    evidence_files: list[str],
    file_cid: str,
) -> tuple[str, int]:
    """Create one approved exploration candidate node so Reviewer NEXT suggestions persist as pending follow-ups."""
    node_id = uuid.uuid4().hex
    with storage.get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT revision, space_json FROM exploration_spaces WHERE project_id=?", (project_id,)).fetchone()
        if row:
            rev = int(row["revision"]) + 1
            space = json.loads(row["space_json"])
        else:
            rev = 1
            space = {"profile": exploration.Profile(topics=[title[:80]], auto_followup=True).model_dump(), "nodes": []}
        nodes = list(space.get("nodes") or [])
        nodes.append(
            {
                "id": node_id,
                "parent": "",
                "from_run": "",
                "title": title[:80],
                "task": task[:1200],
                "criteria": criteria[:1200],
                "origin": "replication_evidence",
                "created": time.time(),
                "dismissed": False,
                "files": evidence_files[:6],
                "file_cid": file_cid,
            }
        )
        space["nodes"] = nodes
        if row:
            db.execute(
                "UPDATE exploration_spaces SET revision=?, space_json=? WHERE project_id=?",
                (rev, json.dumps(space, ensure_ascii=False), project_id),
            )
        else:
            db.execute(
                "INSERT INTO exploration_spaces (project_id, revision, space_json) VALUES (?, ?, ?)",
                (project_id, rev, json.dumps(space, ensure_ascii=False)),
            )
    return node_id, rev


def _build_research_prompt(run: dict[str, Any], staged_files: list[str], custom_question: str = "") -> str:
    rec = run.get("record") or {}
    tgt = rec.get("paper_target") or {}
    inp = rec.get("inputs_and_method") or {}
    paper_id = str(tgt.get("paper_identifier") or "已核验公开论文")
    metric_desc = str(inp.get("metric_description") or "目标指标")
    files_list = "、".join(staged_files)
    question = custom_question.strip() or (
        f"基于工作区 evidence/ 下已通过 SHA-256 校验的公开复算证据文件（{files_list}），"
        f"研究 {paper_id} 的 {metric_desc}：核查测量列、缺失值、四列完整与全列完整策略、"
        "主算与独立核对数值、舍入顺序（直接舍入 vs 分项舍入）及尚未核实的证据边界。"
    )
    return (
        f"{question}\n\n"
        "请严格遵守以下研究规则：\n"
        "1. 规划阶段（Planner）拆分为恰好 2 个无相互依赖、可并行执行的独立角色任务：\n"
        "   - 任务 A（原文与口径边界分析员）：核对论文目标值、页码锚点、测量列定义及证据边界。\n"
        "   - 任务 B（数值与敏感性核查员）：核对两路独立计算数值、四列完整与全列完整样本策略及舍入顺序。\n"
        "2. 独立评审阶段（Reviewer）严格按核对清单逐条审查 [E#] 实测证据，给出 CHECK 1..4、唯一 VERDICT 与一条具体 NEXT 后续建议；"
        "若缺少可核查证据不得通过。\n"
        "3. 最终综合阶段（Writer）必须区分本机双路计算结果、模型判断与尚未证实的缺口（如未执行作者原始脚本），控制篇幅精炼清晰。"
    )


def _extract_compact_brief(
    executor: ToolExecutor,
    eid_by_file: dict[str, str],
    *,
    state: ActiveRunState | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Build structured atomic facts & neutral compact brief strictly from actually tool-read evidence files."""
    if state is not None:
        catalog = claim_verification.extract_evidence_facts(state, executor)
    else:
        # Lightweight fallback for direct unit callers without an ActiveRunState
        syn_state = ActiveRunState(conversation_id="", run_id="", assistant_message_id="")
        syn_state.progress = {"round": 1}
        for fname, eid in eid_by_file.items():
            rel = f"evidence/{fname}"
            st = discovery.file_stamp(executor, rel)
            if st:
                syn_state.parts.append(
                    {
                        "type": "tool",
                        "id": f"syn_{eid}",
                        "name": "read_file",
                        "status": "done",
                        "evidence_id": eid,
                        "round": 1,
                        "file": st,
                        "output": "ok",
                    }
                )
        catalog = claim_verification.extract_evidence_facts(syn_state, executor)

    facts = catalog.get("facts") or []
    ctx = catalog.get("context") or {}
    det_nums: dict[str, Any] = {
        "effective_method": ctx.get("effective_method"),
        "paper_printed": ctx.get("target_value"),
        "target_numeric": ctx.get("target_numeric"),
        "pages": ", ".join(str(x) for x in (ctx.get("anchor_pages") or [])) or "未定位",
        "columns": list(ctx.get("columns") or []),
        "unit": ctx.get("unit", ""),
        "diff_unit": ctx.get("diff_unit", ""),
    }
    for f in facts:
        st = f.get("source_type")
        if st == "primary_calculation":
            det_nums["primary_value"] = f.get("value")
            det_nums["four_col_n"] = f.get("n")
            det_nums["four_col_dropped"] = f.get("dropped_rows")
        elif st == "independent_check":
            det_nums["check_value"] = f.get("value")
        elif st == "primary_component" and f.get("metric") == "pca_pc1":
            det_nums["pc1"] = f.get("value")
        elif st == "primary_component" and f.get("metric") == "pca_pc2":
            det_nums["pc2"] = f.get("value")
        elif st == "sensitivity_analysis":
            det_nums["all_col_n"] = f.get("n")
            det_nums["all_col_value"] = f.get("value")
        elif st == "precision_rounding":
            ex = f.get("extra") or {}
            if ex.get("rounded_direct_raw") is not None:
                det_nums["direct_rounded"] = ex["rounded_direct_raw"]
            if ex.get("rounded_by_parts_raw") is not None:
                det_nums["by_parts_rounded"] = ex["rounded_by_parts_raw"]

    brief = claim_verification.format_candidate_facts_prompt(facts)
    return brief, det_nums, catalog


async def prepare_evidence_stage(state: ActiveRunState, executor: ToolExecutor) -> str:
    """Execute real safe read-only tools (read_file / profile_table) to register genuine [E#] evidence."""
    p = state.progress
    current = int(p.get("round") or 1)
    stage_prefix = f"prepare_{current}_"
    eid_by_file: dict[str, str] = {}
    recorded_lines: list[str] = []

    for fname, tool_name, tool_args in CONTROLLED_TOOL_PLAN:
        rel_path = str(tool_args.get("path") or "")
        try:
            target = resolve_safe_path(executor.workspace_root, rel_path)
            if not target.is_file():
                continue
        except (ValueError, OSError):
            continue

        tool_part_id = f"{stage_prefix}tool_{fname.replace('.', '_')}"
        base_part = {
            "id": tool_part_id,
            "type": "tool",
            "name": tool_name,
            "input": tool_args,
            "stage": stage_prefix,
            "project_id": str(p.get("project_id") or ""),
        }
        event_bus.upsert_part(state.conversation_id, {**base_part, "status": "running", "output": ""})
        output_text, is_error, _artifacts = await executor.execute(tool_name, tool_args)
        obs = discovery.evidence(state, tool_name, output_text, is_error, executor, tool_args)
        done_part = {
            **base_part,
            "status": "error" if is_error else "done",
            "output": output_text[:12000],
            **obs,
        }
        event_bus.upsert_part(state.conversation_id, done_part)
        if obs.get("evidence_id"):
            eid_by_file[fname] = obs["evidence_id"]
            recorded_lines.append(f"- [{obs['evidence_id']}] `{tool_name}` -> `{rel_path}` ({obs['file']['bytes']} B)")

    checkpoint(state)
    brief, det_nums, catalog = _extract_compact_brief(executor, eid_by_file, state=state)
    p["evidence_brief"] = brief
    p["evidence_id_map"] = eid_by_file
    p["deterministic_numbers"] = det_nums
    p["fact_catalog"] = {
        "round": catalog["round"],
        "context": catalog["context"],
        "evidence_index": catalog["evidence_index"],
        "facts": catalog["facts"],
        "facts_by_id": catalog["facts_by_id"],
    }
    if not recorded_lines:
        return "未读取到任何有效的 evidence/ 只读核查文件，本轮无可用工具证据。"
    return (
        f"已通过只读工具实际读取并登记以下证据（含 SHA-256 指纹校验，提取 {len(catalog['facts'])} 条原子可核验事实）：\n"
        + "\n".join(recorded_lines)
    )


async def refresh_evidence_round(state: ActiveRunState, executor: ToolExecutor) -> None:
    """Re-verify staged evidence files via real read_file calls when entering a rework round > 1."""
    p = state.progress
    current = int(p.get("round") or 1)
    if current <= 1:
        return
    if any(part.get("round") == current for part in discovery.collect(state)):
        return
    await prepare_evidence_stage(state, executor)


LOCAL_SLOT_CONTEXT_LIMIT = 4096
CONTEXT_SAFETY_RESERVE = 320


class ContextBudgetExceededError(ValueError):
    """Raised when a prompt still exceeds the local context window after active compression (never blind-retried)."""


def estimate_prompt_tokens(sys_prompt: str, user_prompt: str) -> int:
    """Conservative CJK-aware token estimator calibrated to local Qwen2.5-0.5B llama.cpp tokenizer."""
    combined = f"{sys_prompt or ''}\n{user_prompt or ''}"
    cjk = sum(1 for ch in combined if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef")
    other = len(combined) - cjk
    return int(round(cjk * 1.18 + other * 0.42)) + 72


def enforce_context_budget(
    phase: str,
    sys_prompt: str,
    user_prompt: str,
    max_tokens: int,
    *,
    context_limit: int = LOCAL_SLOT_CONTEXT_LIMIT,
) -> tuple[str, str, int, dict[str, Any]]:
    """Actively compress and degrade controlled prompts to stay safely inside a 4096-token local slot.

    Preserves core factual evidence & boundary disclosures; if still over budget after maximum
    safe compression, raises ContextBudgetExceededError with an actionable message (no blind retry).
    """
    est_before = estimate_prompt_tokens(sys_prompt, user_prompt)
    prompt_budget = context_limit - max_tokens - CONTEXT_SAFETY_RESERVE
    steps: list[str] = []
    cur_usr = user_prompt
    cur_max = max_tokens

    if est_before > prompt_budget:
        # Step 1: Trim candidate worker summary block first while keeping key numeric & boundary lines
        m_ws = re.search(r"(当前候选分析摘要（仅作待核查材料）：\n)(.*?)(\n\n请逐项裁定|\Z)", cur_usr, flags=re.S)
        if m_ws and len(m_ws.group(2)) > 240:
            ws_body = m_ws.group(2)
            kept = [
                ln.strip()
                for ln in ws_body.splitlines()
                if ln.strip() and re.search(r"\d|未运行|缺口|边界|敏感性|主算|核对", ln)
            ]
            compact_ws = ("\n".join(kept) if kept else ws_body)[:240] + "…"
            cur_usr = cur_usr[: m_ws.start(2)] + compact_ws + cur_usr[m_ws.end(2) :]
            steps.append("trim_worker_summaries")

    if estimate_prompt_tokens(sys_prompt, cur_usr) > prompt_budget:
        # Step 2: Trim shared same-field comparison block to top 2 critical lines (keep boundaries/missing!)
        m_cmp = re.search(r"(同字段观测对照（仅列事实，不作裁定）：\n)(.*?)(\n\n当前候选分析摘要|\Z)", cur_usr, flags=re.S)
        if m_cmp:
            c_lines = [ln for ln in m_cmp.group(2).splitlines() if ln.strip()]
            if len(c_lines) > 2:
                priority = [ln for ln in c_lines if "边界" in ln or "缺失" in ln]
                others = [ln for ln in c_lines if ln not in priority]
                kept_cmp = (others[:1] + priority[:1]) if priority else c_lines[:2]
                cur_usr = cur_usr[: m_cmp.start(2)] + "\n".join(kept_cmp) + cur_usr[m_cmp.end(2) :]
                steps.append("trim_comparison_table")

    if estimate_prompt_tokens(sys_prompt, cur_usr) > prompt_budget:
        # Step 3: Shorten individual long bullet lines while keeping F#, numbers, n, and boundary markers
        shortened_lines = []
        for ln in cur_usr.splitlines():
            if len(ln) > 95:
                shortened_lines.append(ln[:92] + "…")
            else:
                shortened_lines.append(ln)
        cur_usr = "\n".join(shortened_lines)
        steps.append("shorten_long_lines")

    if estimate_prompt_tokens(sys_prompt, cur_usr) > prompt_budget and cur_max > 360:
        # Step 4: Moderately lower completion cap to protect prompt headroom inside 4096 slot
        cur_max = max(360, min(cur_max, 460))
        prompt_budget = context_limit - cur_max - CONTEXT_SAFETY_RESERVE
        steps.append(f"cap_max_tokens_{cur_max}")

    if estimate_prompt_tokens(sys_prompt, cur_usr) > prompt_budget:
        # Step 5: Hard truncate user prompt tail only as last resort before refusing
        max_chars = max(400, int((prompt_budget - estimate_prompt_tokens(sys_prompt, "")) / 1.1))
        if len(cur_usr) > max_chars and max_chars >= 400:
            cur_usr = cur_usr[: max_chars - 24] + "\n…（已按上下文上限截断非关键背景）"
            steps.append("hard_trim_nonessential_tail")

    est_after = estimate_prompt_tokens(sys_prompt, cur_usr)
    if est_after + cur_max > context_limit - 128:
        raise ContextBudgetExceededError(
            f"阶段 {phase} 提示词经主动压缩后仍预计需 {est_after + cur_max} tokens（超过本地 {context_limit} 上下文上限），"
            "已安全停止而非盲目重试；请减少核对清单条数或缩短输入摘要后重试。"
        )
    telemetry = {
        "phase": phase,
        "context_limit": context_limit,
        "estimated_tokens_before": est_before,
        "estimated_tokens_after": est_after,
        "max_tokens": cur_max,
        "degraded": bool(steps),
        "degradation_steps": steps,
    }
    return sys_prompt, cur_usr, cur_max, telemetry


def _compact_plan_brief(catalog: dict[str, Any] | None, fallback_brief: str) -> str:
    """Compact high-level overview (~6 primary facts) for Planner & Writer so small-model context stays crisp."""
    if not isinstance(catalog, dict) or not catalog.get("facts"):
        return fallback_brief[:1000]
    high_level_types = {
        "paper_target",
        "input_dataset_spec",
        "primary_calculation",
        "independent_check",
        "sensitivity_analysis",
        "precision_rounding",
        "limitation_disclosure",
    }
    picked = [
        f for f in catalog["facts"]
        if f.get("independence") == "primary_source" and f.get("source_type") in high_level_types
    ][:7]
    if not picked:
        picked = catalog["facts"][:6]
    return claim_verification.format_candidate_facts_prompt(picked)


def controlled_stage_spec(
    phase: str,
    state: ActiveRunState,
    *,
    task: dict[str, Any] | None = None,
    worker_summaries: str = "",
) -> tuple[str, str, dict[str, Any], int]:
    """Build compact independent per-role prompt + non-predetermined JSON schema + bounded max_tokens."""
    p = state.progress
    brief = str(p.get("evidence_brief") or "（无已登记工具证据）")
    catalog = p.get("fact_catalog") if isinstance(p.get("fact_catalog"), dict) else None
    compact_brief = _compact_plan_brief(catalog, brief)
    checklist = list(p.get("checklist") or DEFAULT_CHECKLIST)
    checklist_txt = "\n".join(f"{i}. {item}" for i, item in enumerate(checklist, 1))
    eids_available = sorted(
        {part["evidence_id"] for part in discovery.collect(state) if part.get("round") == p.get("round")}
    )
    eids_str = ", ".join(eids_available) if eids_available else "无"

    if phase == "plan":
        sys_prompt = (
            "你是科研任务规划员(Planner)。把复算核查拆成恰好2个可并行、无相互依赖的角色任务(depends_on为空数组[])，"
            "分别负责：(1)原文锚点、测量列与边界；(2)双路数值、缺失值策略与舍入顺序。只输出合法JSON。"
        )
        user_prompt = (
            f"已登记工具证据({eids_str})：\n{compact_brief}\n\n"
            f"核对清单：\n{checklist_txt}\n\n"
            "请输出包含恰好2个独立worker的JSON计划（id用A和B，depends_on必须为空数组[]，scope简洁写明核查重点，控制在60字内）。"
        )
        schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "research_plan",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "workers": {
                            "type": "array",
                            "minItems": 2,
                            "maxItems": 2,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,16}$"},
                                    "name": {"type": "string", "minLength": 2, "maxLength": 28},
                                    "scope": {"type": "string", "minLength": 8, "maxLength": 110},
                                    "depends_on": {"type": "array", "items": {"type": "string"}, "maxItems": 0},
                                },
                                "required": ["id", "name", "scope", "depends_on"],
                                "additionalProperties": False,
                            },
                        }
                    },
                    "required": ["workers"],
                    "additionalProperties": False,
                },
            },
        }
        return sys_prompt, user_prompt, schema, 340

    if phase == "work":
        t_name = str((task or {}).get("name") or "分析员")
        t_scope = str((task or {}).get("scope") or "核查证据并给出判断")
        if catalog and catalog.get("facts"):
            cand_facts = claim_verification.select_candidate_facts(
                catalog, role_text=f"{t_name} {t_scope}", max_items=4
            )
            role_brief = claim_verification.format_candidate_facts_compact(cand_facts, include_evidence_id=False)
        else:
            role_brief = compact_brief
        sys_prompt = (
            f"你是独立科研分析员（{t_name}）。只能依据下方候选工具事实（F#）作简洁实证判断，"
            "在同量纲、同样本策略与同变量范围内核对数值、符号、单位与页码；"
            "严格区分论文印刷值、本地实测、算术可能解释与未证实的作者意图/因果；不得编造数字，不抄写路径元数据。只输出合法JSON。"
        )
        user_prompt = (
            f"你的子任务：{t_scope}\n\n"
            f"候选工具事实（请仅填选真正用到的 F#，勿盲选第一项）：\n{role_brief}\n\n"
            "请输出JSON：role_summary(一句带具体数值/页码或边界的核心判断)、key_findings(2条带精确数值/策略的发现)、"
            "claims(1-2条结构化声明，每条含 statement/fact_ids/stance[supported|conflict|insufficient]/limitation)、"
            "limitations(1-2条尚未核实的边界，如未运行作者原始脚本)。"
        )
        schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "worker_analysis",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "role_summary": {"type": "string", "minLength": 8, "maxLength": 110},
                        "key_findings": {"type": "array", "items": {"type": "string", "minLength": 4, "maxLength": 95}, "minItems": 2, "maxItems": 2},
                        "claims": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 2,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "statement": {"type": "string", "minLength": 6, "maxLength": 100},
                                    "fact_ids": {"type": "array", "items": {"type": "string", "pattern": "^F[1-9][0-9]?$"}, "minItems": 1, "maxItems": 2},
                                    "stance": {"type": "string", "enum": ["supported", "conflict", "insufficient"]},
                                    "limitation": {"type": "string", "minLength": 2, "maxLength": 70},
                                },
                                "required": ["statement", "fact_ids", "stance", "limitation"],
                                "additionalProperties": False,
                            },
                        },
                        "limitations": {"type": "array", "items": {"type": "string", "minLength": 4, "maxLength": 90}, "minItems": 1, "maxItems": 2},
                    },
                    "required": ["role_summary", "key_findings", "claims", "limitations"],
                    "additionalProperties": False,
                },
            },
        }
        return sys_prompt, user_prompt, schema, 520

    if phase == "review":
        # Strip any prior-round verdict / rule-rejection bias so independent re-review stays strictly neutral!
        neutral_worker_summaries = re.sub(r"\*\*【独立程序规则核验】\*\*：[^\n]*", "", worker_summaries or "").strip()
        if catalog and catalog.get("facts"):
            union_cands: list[dict[str, Any]] = []
            seen_cfids: set[str] = set()
            all_missing_dims: list[str] = []
            clause_lines: list[str] = []
            facts_by_id = catalog.get("facts_by_id") or {f["fact_id"]: f for f in catalog["facts"] if isinstance(f, dict) and f.get("fact_id")}
            for idx_cl, cl_txt in enumerate(checklist, 1):
                sel = claim_verification.select_facts_for_proposition(catalog, cl_txt, max_items=3)
                for cf in sel["facts"]:
                    if cf["fact_id"] not in seen_cfids:
                        seen_cfids.add(cf["fact_id"])
                        union_cands.append(cf)
                for md in sel["missing_dimensions"]:
                    if md not in all_missing_dims:
                        all_missing_dims.append(md)
                miss_tag = f" [缺失:{sel['missing_note']}]" if sel["missing_note"] else ""
                # NEVER pre-assign or hint F# IDs per clause; model picks fact_ids independently from the pool!
                clause_lines.append(f"{idx_cl}. {cl_txt}{miss_tag}")
            # Include any targeted same-round relocated facts (bounded & neutral, never auto-assigned!)
            t_ctx = p.get("targeted_remediation_context")
            if isinstance(t_ctx, dict) and int(t_ctx.get("round") or 0) == int(p.get("round") or 1):
                for rfid in list(t_ctx.get("relocated_fact_ids") or [])[:4]:
                    rf = facts_by_id.get(str(rfid))
                    if rf and rf["fact_id"] not in seen_cfids:
                        seen_cfids.add(rf["fact_id"])
                        union_cands.append(rf)
            facts_pool_block = claim_verification.format_candidate_facts_compact(union_cands, include_evidence_id=False)
            cmp_shared = claim_verification.build_field_comparison_table(
                neutral_worker_summaries[:380],
                union_cands,
                catalog,
                missing_dimensions=all_missing_dims,
            )
            cmp_lines = cmp_shared["text"].splitlines()[:4]
            cmp_section = ("\n\n同字段观测对照（仅列事实，不作裁定）：\n" + "\n".join(cmp_lines)) if cmp_shared["rows"] else ""
            review_evidence_view = (
                "待核验条款：\n"
                + "\n".join(clause_lines)
                + "\n\n去重候选工具事实（每条仅列一次，请按条款独立选择对应 F#）：\n"
                + facts_pool_block
                + cmp_section
            )
        else:
            review_evidence_view = f"已登记证据摘要：\n{compact_brief}"
        sys_prompt = (
            "你是客观、中立的独立盲审复核员(Reviewer)。逐条核验下方条款，先选出与该条款全部子项直接对应的事实编号 fact_ids（F#），"
            "核对具体数值、页码、完整测量列名（不截断）与边界披露；limitation 中不得放入未被所选 fact_ids 支撑的数字或推断。"
            "再在中文三选一中客观择一：相符（条款全部子项均由所选事实支撑且无未证实因果/作者意图）、"
            "不符（存在数值/列名/策略/符号/单位/页码冲突或含未证实作者意图/因果断定）、资料不足（缺少关键原始事实无法核验）。"
            "严禁复述条款标题、把路径元数据当陈述或在 fact_ids 填重复编号。只输出合法JSON。"
        )
        user_prompt = (
            f"{review_evidence_view}\n\n"
            f"当前候选分析摘要（仅作待核查材料）：\n{neutral_worker_summaries[:420] or '（无分析员产出）'}\n\n"
            f"请逐项裁定 index=1..{len(checklist)}（不可遗漏或重复），每项先填 fact_ids 与 reason（具体核对数值/完整列名/页码/边界，勿抄标题或截断列名），"
            "再选 judgment（相符/不符/资料不足），最后填 limitation（仅写有据边界）；"
            "并给出总判定 overall_judgment（相符/不符/资料不足）与一条具体后续建议 next_step（JSON格式）。"
        )
        schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "independent_review",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "checks": {
                            "type": "array",
                            "minItems": len(checklist),
                            "maxItems": len(checklist),
                            "items": {
                                "type": "object",
                                "properties": {
                                    "index": {"type": "integer", "minimum": 1, "maximum": len(checklist)},
                                    "fact_ids": {
                                        "type": "array",
                                        "items": {"type": "string", "pattern": "^F[1-9][0-9]?$"},
                                        "minItems": 0,
                                        "maxItems": 3,
                                    },
                                    "reason": {"type": "string", "minLength": 6, "maxLength": 160},
                                    "judgment": {"type": "string", "enum": ["相符", "不符", "资料不足"]},
                                    "limitation": {"type": "string", "minLength": 2, "maxLength": 95},
                                },
                                "required": ["index", "fact_ids", "reason", "judgment", "limitation"],
                                "additionalProperties": False,
                            },
                        },
                        "overall_judgment": {"type": "string", "enum": ["相符", "不符", "资料不足"]},
                        "next_step": {"type": "string", "minLength": 6, "maxLength": 90},
                    },
                    "required": ["checks", "overall_judgment", "next_step"],
                    "additionalProperties": False,
                },
            },
        }
        sys_p, usr_p, eff_max, ctx_tel = enforce_context_budget("review", sys_prompt, user_prompt, 720)
        guards = list(p.get("context_guard") or [])
        guards.append(ctx_tel)
        p["context_guard"] = guards[-12:]
        return sys_p, usr_p, schema, eff_max

    # phase == "deliver"
    outcome_label = discovery.OUTCOMES.get(str(p.get("outcome") or ""), "部分交付")
    last_rev = (p.get("reviews") or [{}])[-1]
    rev_verdict = last_rev.get("verdict", "UNVERIFIED")
    cv = last_rev.get("claim_verification") if isinstance(last_rev.get("claim_verification"), dict) else {}
    gaps = list(cv.get("gaps") or [])
    gaps_txt = (
        "\n".join(f"- [{g.get('code')}] 条款{g.get('check_index') or '-'}: {g.get('detail')}" for g in gaps[:6])
        if gaps
        else "无规则拦截缺口"
    )
    sys_prompt = (
        "你是科研综合撰写员(Writer)。整合本机双路计算事实、分析员判断与独立复核结果，"
        "严格区分本机确定性计算、模型原始判断与独立规则拦截缺口，绝不能把被规则拦截或未通过的主张写成已证实事实。只输出合法JSON。"
    )
    user_prompt = (
        f"调度器最终判定：{outcome_label}（模型原判={cv.get('model_verdict', rev_verdict)}，规则裁定={cv.get('rule_verdict', '未知')}，生效终态={rev_verdict}）\n"
        f"规则拦截与缺口列表：\n{gaps_txt}\n\n"
        f"已登记工具证据：\n{compact_brief}\n\n"
        f"分析员摘要：\n{worker_summaries[:900]}\n\n"
        "请输出简洁结构化综合报告JSON：conclusion(总论，<=120字)、deterministic_facts(2条本机双路计算事实)、"
        "model_judgments(1-2条模型多角色判断)、unresolved_gaps(1-2条未核实缺口与边界)、next_suggestion(待确认后续建议)。"
    )
    schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "final_synthesis",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "conclusion": {"type": "string", "minLength": 10, "maxLength": 130},
                    "deterministic_facts": {"type": "array", "items": {"type": "string", "minLength": 4, "maxLength": 85}, "minItems": 2, "maxItems": 3},
                    "model_judgments": {"type": "array", "items": {"type": "string", "minLength": 4, "maxLength": 85}, "minItems": 1, "maxItems": 2},
                    "unresolved_gaps": {"type": "array", "items": {"type": "string", "minLength": 4, "maxLength": 85}, "minItems": 1, "maxItems": 2},
                    "next_suggestion": {"type": "string", "minLength": 6, "maxLength": 85},
                },
                "required": ["conclusion", "deterministic_facts", "model_judgments", "unresolved_gaps", "next_suggestion"],
                "additionalProperties": False,
            },
        },
    }
    sys_p, usr_p, eff_max, ctx_tel = enforce_context_budget("deliver", sys_prompt, user_prompt, 560)
    guards = list(p.get("context_guard") or [])
    guards.append(ctx_tel)
    p["context_guard"] = guards[-12:]
    return sys_p, usr_p, schema, eff_max


def format_and_verify_worker_output(
    raw_text: str,
    state: ActiveRunState,
    executor: ToolExecutor | None = None,
    *,
    task_id: str = "",
) -> str:
    """Faithfully render worker JSON and append an independent deterministic claim-level rule check."""
    obj = _parse_json_obj(raw_text)
    if not obj:
        return raw_text
    available = {part["evidence_id"] for part in discovery.collect(state)}
    facts_by_id = ((state.progress or {}).get("fact_catalog") or {}).get("facts_by_id") or {}
    cited_raw = [str(x).strip().upper() for x in (obj.get("cited_evidence") or []) if str(x).strip()]
    cited_norm = [re.sub(r"^\[|\]$", "", x) for x in cited_raw]
    # Also gather model-selected fact_ids from structured claims without fabricating self-typed E#
    claim_fids: list[str] = []
    mapped_eids: list[str] = []
    for cl in (obj.get("claims") or []):
        if isinstance(cl, dict):
            for fid in (cl.get("fact_ids") or []):
                fn = str(fid).strip().upper()
                if fn and fn not in claim_fids:
                    claim_fids.append(fn)
                    fobj = facts_by_id.get(fn)
                    if fobj and fobj.get("evidence_id") and fobj["evidence_id"] not in mapped_eids:
                        mapped_eids.append(fobj["evidence_id"])
    effective_eids = list(dict.fromkeys(cited_norm if cited_norm else mapped_eids))
    valid_refs = [x for x in effective_eids if x in available]
    invalid_refs = [x for x in effective_eids if x not in available]

    findings = "\n".join(f"- {x}" for x in (obj.get("key_findings") or []))
    limits = "\n".join(f"- {x}" for x in (obj.get("limitations") or []))

    if executor is not None:
        v_res = claim_verification.verify_worker_claims(obj, state, executor)
        if task_id and isinstance(state.progress, dict):
            w_checks = dict(state.progress.get("worker_claim_checks") or {})
            w_checks[f"r{int(state.progress.get('round') or 1)}_{task_id}"] = {
                "passed_count": v_res["passed_count"],
                "rejected_count": v_res["rejected_count"],
                "gap_codes": sorted({str(g.get("code") or "") for g in v_res.get("gaps") or [] if g.get("code")}),
            }
            state.progress["worker_claim_checks"] = w_checks
        rejected_notes = [
            f"{c['claim_id']}: {'；'.join(c['issues'])}"
            for c in v_res["claims"]
            if c["rule_verdict"] == "REJECTED"
        ]
        rule_note = (
            f"有效引用={', '.join(valid_refs) or '无'}；无效引用={', '.join(invalid_refs) or '无'}；"
            f"逐条声明核验：通过 {v_res['passed_count']}/{len(v_res['claims'])}，拦截 {v_res['rejected_count']} 条"
            + (f"（拦截项：{' | '.join(rejected_notes[:3])}）" if rejected_notes else "")
        )
    else:
        rule_note = f"有效引用={', '.join(valid_refs) or '无'}；无效引用={', '.join(invalid_refs) or '无'}"

    cite_display = (
        ", ".join(f"[{x}]" for x in cited_norm)
        if cited_norm
        else (f"由事实 {', '.join(claim_fids)} 映射 -> {', '.join(f'[{x}]' for x in mapped_eids)}" if claim_fids else "无")
    )
    return (
        f"**模型分析摘要**：{obj.get('role_summary', '')}\n"
        f"**关键发现**：\n{findings}\n"
        f"**模型引用**：{cite_display}\n"
        f"**未核实边界**：\n{limits}\n"
        f"**【独立程序规则核验】**：{rule_note}"
    )


def render_review_json(raw_text: str, state: ActiveRunState | None = None) -> str:
    """Faithfully render structured Reviewer JSON to CHECK/VERDICT/NEXT without fabricating evidence or upgrading verdicts.

    When the model uses fact-ID selection (`fact_ids` without explicit `evidence_ids`), maps each
    verified current-round `fact_id` deterministically to its unique `[E#]` for discovery.evaluate(),
    while keeping `state.progress['_last_review_raw_obj']` untouched so claim_verification preserves
    the exact raw model selections (`model_fact_ids`, `model_evidence_ids`, `mapped_evidence_ids`).
    """
    obj = _parse_json_obj(raw_text)
    if state is not None and isinstance(state.progress, dict):
        state.progress["_last_review_raw_obj"] = obj
    if not obj or not isinstance(obj.get("checks"), list) or not (obj.get("overall_verdict") or obj.get("overall_judgment")):
        return raw_text
    facts_by_id = (
        ((state.progress or {}).get("fact_catalog") or {}).get("facts_by_id") or {}
        if state is not None
        else {}
    )
    lines: list[str] = []
    for pos, chk in enumerate(obj["checks"], 1):
        if not isinstance(chk, dict):
            return raw_text
        idx = chk.get("index") if isinstance(chk.get("index"), int) and chk.get("index") > 0 else pos
        _cj, v, _cst = claim_verification.normalize_judgment_fields(chk)
        if v not in {"PASS", "REVISE", "BLOCKED"}:
            return raw_text
        raw_eids = chk.get("evidence_ids") if isinstance(chk.get("evidence_ids"), list) else []
        norm_eids = [
            re.sub(r"^\[|\]$", "", str(x).strip().upper())
            for x in raw_eids
            if re.fullmatch(r"\[?E[1-9]\d*\]?", str(x).strip(), flags=re.I)
        ]
        raw_fids = chk.get("fact_ids") if isinstance(chk.get("fact_ids"), list) else []
        norm_fids = [
            str(x).strip().upper()
            for x in raw_fids
            if re.fullmatch(r"F[1-9]\d*", str(x).strip(), flags=re.I)
        ]
        # Deterministic current-round fact -> evidence mapping ONLY when explicit evidence_ids omitted
        mapped_eids: list[str] = []
        if not norm_eids and norm_fids and facts_by_id:
            for fid in dict.fromkeys(norm_fids):
                fobj = facts_by_id.get(fid)
                if fobj and fobj.get("evidence_id") and fobj["evidence_id"] not in mapped_eids:
                    mapped_eids.append(fobj["evidence_id"])
        display_eids = list(dict.fromkeys(norm_eids if norm_eids else mapped_eids))
        ev_tag = " ".join(f"[{e}]" for e in display_eids)
        fid_tag = " ".join(dict.fromkeys(norm_fids))
        reason = str(chk.get("reason") or "").replace("\n", " ").strip()
        parts = [f"CHECK {idx}: {v}"]
        if ev_tag:
            parts.append(ev_tag)
        if fid_tag:
            parts.append(f"({fid_tag})")
        if reason:
            parts.append(reason)
        lines.append(" ".join(parts))
    _oj, overall, _ost = claim_verification.normalize_judgment_fields(obj)
    if overall not in {"PASS", "REVISE", "BLOCKED"}:
        return raw_text
    lines.append(f"VERDICT: {overall}")
    nxt = str(obj.get("next_step") or "").replace("\n", " ").strip()
    if nxt:
        lines.append(f"NEXT: {nxt}")
    return "\n".join(lines)


def render_deliver_json(raw_text: str, state: ActiveRunState | None = None) -> str:
    """Faithfully render structured Writer JSON into clear Markdown sections, preserving rule interceptions."""
    obj = _parse_json_obj(raw_text)
    if not obj or not obj.get("conclusion"):
        return raw_text
    facts = "\n".join(f"- {x}" for x in (obj.get("deterministic_facts") or []))
    judgments = "\n".join(f"- {x}" for x in (obj.get("model_judgments") or []))
    gaps = "\n".join(f"- {x}" for x in (obj.get("unresolved_gaps") or []))
    nxt = str(obj.get("next_suggestion") or "").strip()

    intercept_block = ""
    if state is not None and isinstance(state.progress, dict):
        revs = state.progress.get("reviews") or []
        last_rev = revs[-1] if revs else {}
        cv = last_rev.get("claim_verification") if isinstance(last_rev.get("claim_verification"), dict) else {}
        if cv and (cv.get("effective_verdict") != "PASS" or cv.get("gaps")):
            gap_lines = "\n".join(
                f"- `{g.get('code')}`（条款 {g.get('check_index') or '-'}）：{g.get('detail')}"
                for g in (cv.get("gaps") or [])[:10]
            )
            intercept_block = (
                "\n\n## 独立规则核验与拦截说明（未通过项不可视为事实）\n\n"
                f"- **模型原始判断**：`{cv.get('model_verdict', 'UNVERIFIED')}` · "
                f"**独立规则裁定**：`{cv.get('rule_verdict', 'REJECTED')}` · "
                f"**生效终态**：`{cv.get('effective_verdict', 'UNVERIFIED')}`\n"
                + (f"{gap_lines}" if gap_lines else "")
            )

    return (
        f"## 综合结论\n\n{obj.get('conclusion', '')}\n\n"
        f"## 本机双路复算确定性事实\n\n{facts}\n\n"
        f"## 模型多角色判断\n\n{judgments}\n\n"
        f"## 尚未核实缺口与边界\n\n{gaps}{intercept_block}\n\n"
        f"## 后续研究建议（待确认）\n\n{nxt}"
    )


async def launch_grounded_research_loop(
    project_id: str,
    run_id: str,
    *,
    question: str = "",
    max_rounds: int = 2,
    max_calls: int = 12,
    parallelism: int = 2,
    checklist: list[str] | None = None,
    criteria: str = "",
    controlled_small_model: bool | None = None,
    pre_review_remediation: bool = True,
) -> dict[str, Any]:
    """Start a bounded, read-only, multi-role research loop grounded in verified replication artifacts."""
    cfg = load_config()
    local_backend = is_local_url(cfg.chat.base_url)
    if not cfg.chat.api_key.strip() and not local_backend:
        raise ValueError("发起多角色证据研究需要先配置对话模型（支持本地或已授权模型接口）。")

    use_controlled = bool(local_backend) if controlled_small_model is None else bool(controlled_small_model)
    run, blobs, hashes = _load_verified_evidence_blobs(project_id, run_id)
    rec = run.get("record") or {}
    tgt = rec.get("paper_target") or {}
    title = f"多角色证据研究 · {str(tgt.get('paper_identifier') or run_id).split('/')[-1][:36]}"

    conv = storage.create_conversation(
        project_id=project_id,
        title=title,
        workspace_mode="auto_discovery",
        workflow_mode="auto_pilot",
        execution_style="loop",
        topology="novix_5_agent",
        metadata={
            "source_replication_run_id": run_id,
            "grounded_evidence_hashes": hashes,
            "controlled_small_model": use_controlled,
        },
    )

    conv_root = Path(conv["cwd"])
    ev_dir = conv_root / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    staged_rel_paths: list[str] = []
    for fname, raw in blobs.items():
        (ev_dir / fname).write_bytes(raw)
        staged_rel_paths.append(f"evidence/{fname}")

    clean_checklist = [str(x).strip() for x in (checklist or _default_checklist_for_run(run)) if str(x).strip()][:8]
    clean_criteria = (criteria or DEFAULT_CRITERIA).strip()
    prompt = _build_research_prompt(run, staged_rel_paths, custom_question=question)

    node_id, rev = _register_exploration_node(
        project_id,
        title=title,
        task=prompt,
        criteria=clean_criteria,
        evidence_files=staged_rel_paths,
        file_cid=conv["id"],
    )

    bounded_calls = max(6, min(14, int(max_calls)))
    bounded_rounds = max(1, min(2, int(max_rounds)))
    bounded_par = max(1, min(2, int(parallelism)))

    mode_params: dict[str, Any] = {
        "table_only": True,
        "sources": [],
        "parallel": True,
        "parallelism": bounded_par,
        "max_rounds": bounded_rounds,
        "max_calls": bounded_calls,
        "pause_after_plan": False,
        "skip_prepare": not use_controlled,
        "replication_grounded": True,
        "controlled_small_model": use_controlled,
        "pre_review_remediation": bool(pre_review_remediation),
        "project_id": project_id,
        "grounded_evidence_hashes": hashes,
        "criteria": clean_criteria,
        "checklist": clean_checklist,
        "checklist_confirmed": True,
        "candidate_id": node_id,
        "candidate_approved": True,
        "candidate_revision": rev,
        "source_replication_run_id": run_id,
    }

    res = await execute_conversation_turn(
        conversation_id=conv["id"],
        user_text=prompt,
        attachments=staged_rel_paths,
        mode_params=mode_params,
    )
    return {
        **res,
        "conversation_id": conv["id"],
        "source_replication_run_id": run_id,
        "candidate_id": node_id,
        "staged_evidence": staged_rel_paths,
        "evidence_hashes": hashes,
        "controlled_small_model": use_controlled,
    }
