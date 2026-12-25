"""Round 5C: Alma-Inspired Long-Horizon Scientific Missions (Sprint Contracts & Independent Blind Evaluation).

Solves the core self-grading failure mode of autonomous research agents:
1. Every Mission breaks a multi-step scientific objective into ordered Sprints.
2. Before running, each Sprint signs a versioned verifiable Contract (criteria, thresholds, required checks).
3. The Generator runs in its own thread with the signed Contract + any previous rejection feedback.
4. An independent Evaluator grades the Generator's actual output & workspace files under --isolated
   (zero project prior bias!), supporting both Privacy-Shielded LLM grading and offline deterministic
   scientific auditing, feeding failures cleanly into rework attempts and promoting passed sprints
   directly into Project Knowledge Metabolism!
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .. import storage
from ..config import load_config, resolve_model_profile
from ..sse.bus import event_bus
from . import cli_agents, infra, project_hub
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url
from .runtime import execute_conversation_turn

MISSION_TEMPLATES: dict[str, dict[str, Any]] = {
    "full_research": {
        "label": "完整实验验证与投稿冲刺 (4 阶段)",
        "sprints": [
            {
                "title": "Sprint 1 · 文献基线与缺口核实",
                "description": "检索近 3 年高相关基线论文，确认核心对比方法、公开数据集与可量化 SOTA 指标。",
                "criteria": [
                    {"id": "c1", "label": "真实文献溯源", "check": "至少核验 3 篇可追溯 DOI/arXiv 基线论文，无编造引用", "threshold": ">= 3 篇核验文献", "required": True},
                    {"id": "c2", "label": "量化对比表", "check": "形成包含数据集、指标与局限性的基线对比汇总", "threshold": "含具体数值指标", "required": True},
                ],
            },
            {
                "title": "Sprint 2 · 核心方法与基线对照实验",
                "description": "编写可复现脚本，在相同划分下运行主方法与至少 2 个强基线并导出原始结果表。",
                "criteria": [
                    {"id": "c1", "label": "可复现实验脚本", "check": "在工作区生成可执行脚本并记录真实运行输出", "threshold": "脚本与输出落盘", "required": True},
                    {"id": "c2", "label": "强基线与消融对比", "check": "报告主方法 vs 基线的定量指标差异与方差/置信区间", "threshold": "含定量均值±标准差", "required": True},
                ],
            },
            {
                "title": "Sprint 3 · 统计显著性与红队鲁棒性检验",
                "description": "补充统计显著性检验（p 值 / 置信区间）、边界失效分析与潜在数据泄露排查。",
                "criteria": [
                    {"id": "c1", "label": "统计检验完备", "check": "给出统计检验方法与合理 p 值 / 效应量，无统计学越界", "threshold": "0 < p < 1 且方法明确", "required": True},
                    {"id": "c2", "label": "局限与负结果披露", "check": "明确列出至少 2 条边界条件或失败案例", "threshold": ">= 2 条局限分析", "required": True},
                ],
            },
            {
                "title": "Sprint 4 · 发表级图表与手稿组装",
                "description": "整理高分辨率图表与原始 CSV，撰写图文一致的 Results & Discussion 并通过审稿核验。",
                "criteria": [
                    {"id": "c1", "label": "图表与数据闭环", "check": "产出清晰图表或 LaTeX 章节且正文数值与原始数据一致", "threshold": "零无依据数值", "required": True},
                    {"id": "c2", "label": "投稿就绪总结", "check": "提供可直接提交审阅的完整结论与复现说明", "threshold": "结构完整可复现", "required": True},
                ],
            },
        ],
    },
    "repro_ablation": {
        "label": "论文复现与消融核验冲刺 (3 阶段)",
        "sprints": [
            {
                "title": "Sprint 1 · 原文指标与实验设置拆解",
                "description": "抽取目标论文的数据集、预处理、超参数与声称核心指标，标记缺失细节。",
                "criteria": [
                    {"id": "c1", "label": "复现参数清单", "check": "明确列出数据集、评价指标与所有关键超参数", "threshold": "参数表完整", "required": True},
                    {"id": "c2", "label": "差异与风险标注", "check": "标注原文未披露的随机种子或预处理模糊项", "threshold": "含风险提示", "required": True},
                ],
            },
            {
                "title": "Sprint 2 · 独立复算与误差归因",
                "description": "在沙箱中独立运行复现脚本，逐项比对复算数值与论文宣称数值。",
                "criteria": [
                    {"id": "c1", "label": "实测复算数据落盘", "check": "在工作区产出复现脚本与定量对比表（CSV/MD）", "threshold": "含实测数值对比", "required": True},
                    {"id": "c2", "label": "偏差分析", "check": "对超出 2% 偏差的指标给出可验证原因排查", "threshold": "定量误差说明", "required": True},
                ],
            },
            {
                "title": "Sprint 3 · 消融实验与结论核准",
                "description": "逐一移除核心组件验证贡献度，输出最终独立复现裁定报告。",
                "criteria": [
                    {"id": "c1", "label": "消融定量证据", "check": "至少包含 2 组消融对照并量化性能变化", "threshold": ">= 2 组消融", "required": True},
                    {"id": "c2", "label": "可复现裁定结论", "check": "给出支持/部分支持/不支持原结论的客观裁定", "threshold": "明确证据链", "required": True},
                ],
            },
        ],
    },
    "custom": {
        "label": "自定义单冲刺起步",
        "sprints": [
            {
                "title": "Sprint 1 · 首轮核心验证",
                "description": "围绕总目标执行第一阶段定量实验、分析或文献证据核查。",
                "criteria": [
                    {"id": "c1", "label": "可核验证据输出", "check": "结论基于真实工具执行、文献引用或工作区数据", "threshold": "零编造证据", "required": True},
                    {"id": "c2", "label": "明确局限与下一步", "check": "指出尚未验证的边界与后续改进建议", "threshold": "含局限说明", "required": True},
                ],
            }
        ],
    },
}


def _sync_mission_runtime(mission: dict[str, Any]) -> dict[str, Any]:
    """Attach live running flags from event_bus and auto-reconcile sprint states."""
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    now = time.time()
    enriched_sprints: list[dict[str, Any]] = []
    for sp in mission.get("sprints") or []:
        s = dict(sp)
        gen_cid = s.get("generator_conversation_id") or ""
        gen_run = active_runs.get(gen_cid) if gen_cid else None
        s["generator_running"] = gen_run is not None
        s["generator_elapsed_s"] = max(0, int(now - gen_run.started_at)) if gen_run else 0
        # If generator just finished while sprint was marked 'running', transition to 'evaluating' (ready for blind grade)
        if gen_cid and gen_run is None and s["status"] == "running":
            updated = storage.update_mission_sprint(s["id"], status="evaluating")
            if updated:
                s.update(updated)
                s["generator_running"] = False
                s["generator_elapsed_s"] = 0
        # Attach compact preview of generator output
        if gen_cid:
            msgs = storage.list_messages(gen_cid)
            last_asst = next((m for m in reversed(msgs) if m.get("role") == "assistant" and str(m.get("content") or "").strip()), None)
            s["generator_preview"] = " ".join(str(last_asst["content"]).split())[:260] if last_asst else ""
            conv = storage.get_conversation(gen_cid)
            s["workspace_files"] = _list_recent_workspace_files(conv["cwd"]) if conv else []
        else:
            s["generator_preview"] = ""
            s["workspace_files"] = []
        enriched_sprints.append(s)

    passed = sum(1 for x in enriched_sprints if x["status"] == "passed")
    total = len(enriched_sprints)
    m_out = {
        **mission,
        "sprints": enriched_sprints,
        "progress": {
            "total": total,
            "passed": passed,
            "percent": int(round((passed / total) * 100)) if total else 0,
        },
    }
    if total > 0 and passed == total and m_out["status"] == "active":
        storage.update_mission(m_out["id"], status="completed")
        m_out["status"] = "completed"
    return m_out


def _list_recent_workspace_files(cwd: str, limit: int = 20) -> list[str]:
    root = Path(cwd)
    if not root.is_dir():
        return []
    out: list[str] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".") or "/." in rel:
            continue
        out.append(rel)
        if len(out) >= limit:
            break
    return sorted(out)


def list_missions_synced(project_id: str | None = None) -> list[dict[str, Any]]:
    pid = project_hub.resolve_project_id(project_id, strict=False) if project_id and project_id != "all" else None
    return [_sync_mission_runtime(m) for m in storage.list_missions(project_id=pid)]


def get_mission_synced(mission_id: str) -> dict[str, Any]:
    m = storage.get_mission(mission_id)
    if not m:
        raise LookupError("找不到该科研冲刺任务（Mission）。")
    return _sync_mission_runtime(m)


def create_mission_from_template(
    *,
    project_id: str = "default",
    title: str,
    objective: str = "",
    template: str = "full_research",
    generator_runtime_kind: str = "native",
    generator_engine_id: str = "primary",
    evaluator_runtime_kind: str = "native",
    evaluator_engine_id: str = "primary",
) -> dict[str, Any]:
    pid = project_hub.resolve_project_id(project_id, strict=False)
    mission = storage.create_mission(
        project_id=pid,
        title=title,
        objective=objective,
        generator_runtime_kind=generator_runtime_kind,
        generator_engine_id=generator_engine_id,
        evaluator_runtime_kind=evaluator_runtime_kind,
        evaluator_engine_id=evaluator_engine_id,
    )
    tpl = MISSION_TEMPLATES.get(template) or MISSION_TEMPLATES["custom"]
    for sp in tpl["sprints"]:
        storage.create_mission_sprint(
            mission_id=mission["id"],
            title=sp["title"],
            description=sp["description"],
            criteria=sp["criteria"],
            contract_status="draft",
        )
    return get_mission_synced(mission["id"])


async def run_sprint_generator(
    sprint_id: str,
    *,
    extra_instruction: str = "",
    permission_mode: str = "workspace",
) -> dict[str, Any]:
    sprint = storage.get_mission_sprint(sprint_id)
    if not sprint:
        raise LookupError("找不到该冲刺阶段（Sprint）。")
    mission = storage.get_mission(sprint["mission_id"])
    if not mission:
        raise LookupError("找不到所属科研冲刺（Mission）。")

    contract = sprint.get("active_contract")
    if not contract or not contract.get("criteria"):
        raise ValueError("该 Sprint 尚未定义验收契约条款，请先编辑并签署契约。")
    if contract.get("status") != "agreed":
        # Auto-sign draft contract on explicit run so user doesn't hit unnecessary friction
        contract = storage.save_sprint_contract(
            sprint_id=sprint_id,
            criteria=contract["criteria"],
            status="agreed",
            note="启动执行时自动签署生效",
        )

    cid = sprint.get("generator_conversation_id") or ""
    conv = storage.get_conversation(cid) if cid else None
    if not conv:
        rk = mission["generator_runtime_kind"]
        eid = mission["generator_engine_id"]
        conv = storage.create_conversation(
            project_id=mission["project_id"],
            title=f"冲刺 S{sprint['sprint_number']} · {sprint['title']}",
            workspace_mode="focused",
            workflow_mode="auto_pilot",
            execution_style="task",
            topology="single",
            metadata={
                "mission_id": mission["id"],
                "sprint_id": sprint_id,
                "runtime_kind": rk,
                "cli_agent_id": eid if rk == "cli" else "",
                "model_profile_id": eid if rk == "native" and eid != "primary" else "",
            },
        )
        cid = conv["id"]

    next_attempt = int(sprint["attempt_count"]) + 1
    storage.update_mission_sprint(
        sprint_id,
        generator_conversation_id=cid,
        attempt_count=next_attempt,
        status="running",
    )

    criteria_lines = "\n".join(
        f"- [{c.get('id', idx+1)}] **{c.get('label', '验收项')}**：{c.get('check', '')}（门槛：{c.get('threshold', '明确达标')}）"
        for idx, c in enumerate(contract["criteria"])
    )
    prompt_parts = [
        f"【科研冲刺执行 · {mission['title']} / Sprint {sprint['sprint_number']} (第 {next_attempt} 轮尝试)】",
        f"总研究目标：{mission['objective'] or mission['title']}",
        f"本阶段目标：{sprint['title']} — {sprint['description']}",
        "\n### 已签署验收契约（后续将由独立盲审 Evaluator 逐条核验）\n" + criteria_lines,
    ]
    prev_eval = sprint.get("latest_evaluation")
    if prev_eval and not prev_eval.get("overall_passed"):
        failed_items = [
            f"- {g.get('label')}: {g.get('critique') or '未达标'}"
            for g in (prev_eval.get("grades") or [])
            if not g.get("passed")
        ]
        prompt_parts.append(
            "\n### 上一轮独立验收未通过反馈（请逐条定向修复）\n"
            + (prev_eval.get("feedback_summary") or "")
            + ("\n" + "\n".join(failed_items) if failed_items else "")
        )
    if extra_instruction.strip():
        prompt_parts.append(f"\n### 研究者补充要求\n{extra_instruction.strip()}")

    rk = mission["generator_runtime_kind"]
    eid = mission["generator_engine_id"]
    mode_params: dict[str, Any] = {"permission_mode": permission_mode}
    if rk == "cli" and eid:
        mode_params.update({"runtime_kind": "cli", "cli_agent_id": eid, "cli_permission": permission_mode})
    elif eid and eid != "primary":
        mode_params["model_profile_id"] = eid

    run_res = await execute_conversation_turn(
        conversation_id=cid,
        user_text="\n".join(prompt_parts),
        mode_params=mode_params,
    )
    return {
        "mission": get_mission_synced(mission["id"]),
        "sprint_id": sprint_id,
        "conversation_id": cid,
        "run_id": run_res.get("run_id"),
    }


def _deterministic_grade_contract(
    *,
    criteria: list[dict[str, Any]],
    output_text: str,
    workspace_files: list[str],
) -> tuple[list[dict[str, Any]], float, bool, str]:
    """Zero-key deterministic scientific grader checking real evidence, numbers, citations, files, and limitations."""
    txt = (output_text or "").strip()
    low = txt.lower()
    has_numbers = len(re.findall(r"\b\d+(?:\.\d+)?\b", txt)) >= 3
    has_stats = bool(re.search(r"(?:p\s*[<=>]\s*0?\.\d+|±|ci|置信区间|标准差|std|rmse|mae|f1|accuracy|auc|r2|r²)", low))
    has_citations = bool(re.search(r"(?:10\.\d{4,9}/|arxiv[:.\s]?\d{4}\.\d{4,5}|doi|\[\d+\])", low))
    has_limits = bool(re.search(r"(?:局限|不足|边界|风险|失败|limitation|caveat|failure|future work)", low))
    has_files = len(workspace_files) > 0

    grades: list[dict[str, Any]] = []
    required_all_passed = True
    for idx, c in enumerate(criteria):
        cid = str(c.get("id") or f"c{idx+1}")
        label = str(c.get("label") or f"条款 {idx+1}")
        chk = f"{label} {c.get('check', '')} {c.get('threshold', '')}".lower()
        required = bool(c.get("required", True))

        score = 4.0 if len(txt) >= 120 else (2.0 if txt else 0.0)
        ev_bits: list[str] = []
        crit_bits: list[str] = []

        if len(txt) < 60:
            crit_bits.append("尚未生成足够详实的冲刺产出文本。")
        else:
            ev_bits.append(f"产出正文 {len(txt)} 字符")

        if any(k in chk for k in ("文献", "doi", "arxiv", "引用", "citation", "paper")):
            if has_citations:
                score += 4.5
                ev_bits.append("检测到可追溯文献/DOI/arXiv 标识")
            else:
                crit_bits.append("缺少可核验的 DOI / arXiv / 编号文献溯源。")
        elif any(k in chk for k in ("脚本", "文件", "csv", "落盘", "代码", "复现", "图表", "latex")):
            if has_files:
                score += 4.5
                ev_bits.append(f"工作区已生成 {len(workspace_files)} 个产物文件 ({', '.join(workspace_files[:3])})")
            else:
                crit_bits.append("工作区尚未检测到脚本/数据/图表落盘文件。")
        elif any(k in chk for k in ("统计", "p 值", "显著", "定量", "指标", "数值", "消融", "对比", "基线")):
            if has_stats or has_numbers:
                score += 4.5 if has_stats else 3.2
                ev_bits.append("包含定量实验指标或统计显著性表达")
            else:
                crit_bits.append("缺少定量对比指标或统计检验数值。")
        elif any(k in chk for k in ("局限", "负结果", "风险", "边界", "失败", "limitation")):
            if has_limits:
                score += 4.5
                ev_bits.append("明确披露了边界条件、局限性或潜在风险")
            else:
                crit_bits.append("未明确披露方法局限性或失败边界。")
        else:
            if has_numbers or has_files or has_citations:
                score += 4.0
                ev_bits.append("具备可核验数据/文件/文献支撑")
            elif len(txt) >= 200:
                score += 3.0
                ev_bits.append("论述较完整，建议补充量化证据")

        score = round(min(10.0, score), 1)
        passed = score >= 7.0
        if required and not passed:
            required_all_passed = False
        grades.append(
            {
                "criterion_id": cid,
                "label": label,
                "score": score,
                "passed": passed,
                "required": required,
                "evidence": "；".join(ev_bits) if ev_bits else "无明显证据",
                "critique": "；".join(crit_bits) if crit_bits else "已满足本项验收要求。",
            }
        )

    avg = round(sum(g["score"] for g in grades) / len(grades), 2) if grades else 0.0
    overall_passed = bool(grades) and required_all_passed and avg >= 7.0
    if overall_passed:
        summary = f"独立确定性核验通过（均分 {avg}/10），各项必选契约条款均有可核验产出支撑。"
    else:
        failed_labels = [g["label"] for g in grades if not g["passed"]]
        summary = f"独立验收未通过（均分 {avg}/10），以下条款需补充证据后返工：{'、'.join(failed_labels)}。"
    return grades, avg, overall_passed, summary


async def evaluate_sprint_independent(
    sprint_id: str,
    *,
    evaluator_model_id: str = "",
    manual_note: str = "",
    force_verdict: str = "",
) -> dict[str, Any]:
    """Run an independent --isolated blind Evaluator against the signed Sprint Contract."""
    sprint = storage.get_mission_sprint(sprint_id)
    if not sprint:
        raise LookupError("找不到该冲刺阶段（Sprint）。")
    mission = storage.get_mission(sprint["mission_id"])
    if not mission:
        raise LookupError("找不到所属科研冲刺（Mission）。")
    contract = sprint.get("active_contract")
    if not contract or not contract.get("criteria"):
        raise ValueError("该 Sprint 缺少验收契约条款，无法执行验收。")

    gen_cid = sprint.get("generator_conversation_id") or ""
    gen_conv = storage.get_conversation(gen_cid) if gen_cid else None
    gen_msgs = storage.list_messages(gen_cid) if gen_cid else []
    asst_texts = [str(m.get("content") or "") for m in gen_msgs if m.get("role") == "assistant" and str(m.get("content") or "").strip()]
    output_text = "\n\n---\n\n".join(asst_texts[-3:]) if asst_texts else ""
    workspace_files = _list_recent_workspace_files(gen_conv["cwd"]) if gen_conv else []

    attempt_num = max(1, int(sprint["attempt_count"]) or (len(sprint.get("evaluations") or []) + 1))

    # Optional researcher manual override verdict ("pass" or "rework")
    if force_verdict in {"pass", "rework"}:
        passed = force_verdict == "pass"
        grades = [
            {
                "criterion_id": str(c.get("id") or f"c{i+1}"),
                "label": str(c.get("label") or f"条款 {i+1}"),
                "score": 9.0 if passed else 5.0,
                "passed": passed,
                "required": bool(c.get("required", True)),
                "evidence": manual_note.strip() or ("研究者人工核验通过" if passed else "研究者人工要求返工"),
                "critique": "" if passed else (manual_note.strip() or "请按研究者反馈补充修订"),
            }
            for i, c in enumerate(contract["criteria"])
        ]
        ev = storage.add_sprint_evaluation(
            sprint_id=sprint_id,
            contract_id=contract["id"],
            attempt_number=attempt_num,
            generator_conversation_id=gen_cid,
            grades=grades,
            overall_score=9.0 if passed else 5.0,
            overall_passed=passed,
            feedback_summary=manual_note.strip() or ("研究者已人工裁定通过本冲刺。" if passed else "研究者打回返工。"),
            evaluator_mode="manual_verdict",
        )
        _apply_evaluation_outcome(mission, sprint, ev)
        return {"evaluation": ev, "mission": get_mission_synced(mission["id"])}

    # Try independent --isolated Blind LLM Evaluator (Privacy Shield protected), fallback to deterministic audit
    cfg = load_config()
    eval_eid = evaluator_model_id or mission.get("evaluator_engine_id") or "primary"
    pair = resolve_model_profile(cfg, eval_eid) if eval_eid and eval_eid != "primary" else None
    chat_cfg = pair[0] if pair else cfg.chat

    grades: list[dict[str, Any]]
    avg_score: float
    overall_passed: bool
    feedback_summary: str
    eval_mode = "deterministic_audit"

    if (chat_cfg.api_key.strip() or is_local_url(chat_cfg.base_url)) and output_text.strip():
        sys_prompt = (
            "你是独立的科研冲刺盲审验收官（Independent Blind Evaluator，--isolated 模式）。\n"
            "你与执行者完全隔离，没有任何项目先验偏见。请严格对照「已签署验收契约条款」，"
            "仅依据执行者提交的真实产出文本与工作区产物文件清单逐条客观打分（0-10 分，>=7.0 视为通过）。\n"
            "严禁放水：若缺乏真实数据、引用或落盘证据必须判为不通过并给出具体返工指引。\n"
            "必须只输出合法 JSON 对象，格式：\n"
            '{"grades":[{"criterion_id":"c1","label":"...","score":8.5,"passed":true,"evidence":"...","critique":"..."}],'
            '"overall_passed":true,"feedback_summary":"一句话总结验收裁定与核心返工点"}'
        )
        user_payload = (
            f"【冲刺阶段】Sprint {sprint['sprint_number']} · {sprint['title']}\n"
            f"【验收契约条款 JSON】\n{json.dumps(contract['criteria'], ensure_ascii=False)}\n\n"
            f"【工作区已生成文件】\n{json.dumps(workspace_files, ensure_ascii=False)}\n\n"
            f"【执行者最终产出摘录】\n{output_text[:6000]}"
            + (f"\n\n【研究者补充审查关注点】{manual_note.strip()}" if manual_note.strip() else "")
        )
        try:
            resp = await complete_chat(
                cfg=chat_cfg,
                messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_payload}],
                tools=None,
                stream=False,
                max_tokens=1800,
            )
            raw_json = _extract_json_object(resp.text or "")
            if raw_json and isinstance(raw_json.get("grades"), list) and raw_json["grades"]:
                grades = []
                crit_req = {str(c.get("id")): bool(c.get("required", True)) for c in contract["criteria"]}
                for idx, g in enumerate(raw_json["grades"]):
                    cid = str(g.get("criterion_id") or f"c{idx+1}")
                    sc = round(max(0.0, min(10.0, float(g.get("score", 0)))), 1)
                    ps = bool(g.get("passed", sc >= 7.0))
                    grades.append(
                        {
                            "criterion_id": cid,
                            "label": str(g.get("label") or f"条款 {idx+1}"),
                            "score": sc,
                            "passed": ps,
                            "required": crit_req.get(cid, True),
                            "evidence": str(g.get("evidence") or "")[:400],
                            "critique": str(g.get("critique") or "")[:400],
                        }
                    )
                avg_score = round(sum(x["score"] for x in grades) / len(grades), 2)
                req_ok = all(x["passed"] for x in grades if x["required"])
                overall_passed = bool(raw_json.get("overall_passed", req_ok)) and req_ok and avg_score >= 7.0
                feedback_summary = str(raw_json.get("feedback_summary") or "").strip() or (
                    f"独立盲审模型（{chat_cfg.model}）评分 {avg_score}/10。"
                )
                eval_mode = f"llm_blind:{chat_cfg.model}"
            else:
                grades, avg_score, overall_passed, feedback_summary = _deterministic_grade_contract(
                    criteria=contract["criteria"], output_text=output_text, workspace_files=workspace_files
                )
        except PrivacyBlockedError:
            raise
        except Exception:
            grades, avg_score, overall_passed, feedback_summary = _deterministic_grade_contract(
                criteria=contract["criteria"], output_text=output_text, workspace_files=workspace_files
            )
    else:
        grades, avg_score, overall_passed, feedback_summary = _deterministic_grade_contract(
            criteria=contract["criteria"], output_text=output_text, workspace_files=workspace_files
        )

    ev = storage.add_sprint_evaluation(
        sprint_id=sprint_id,
        contract_id=contract["id"],
        attempt_number=attempt_num,
        generator_conversation_id=gen_cid,
        grades=grades,
        overall_score=avg_score,
        overall_passed=overall_passed,
        feedback_summary=feedback_summary,
        evaluator_mode=eval_mode,
    )
    _apply_evaluation_outcome(mission, sprint, ev)
    if ev["overall_passed"]:
        try:
            await infra.run_lifecycle_hooks(
                "post_sprint_pass",
                payload={
                    "event": "post_sprint_pass",
                    "project_id": mission["project_id"],
                    "mission_id": mission["id"],
                    "sprint_id": sprint_id,
                    "score": ev["overall_score"],
                },
                match_target=sprint["title"],
            )
        except Exception:
            pass
    return {"evaluation": ev, "mission": get_mission_synced(mission["id"])}


def _apply_evaluation_outcome(mission: dict[str, Any], sprint: dict[str, Any], ev: dict[str, Any]) -> None:
    next_status = "passed" if ev["overall_passed"] else "needs_rework"
    storage.update_mission_sprint(sprint["id"], status=next_status)
    # When a Sprint passes independent evaluation, promote verified achievement into Project Knowledge Metabolism!
    if ev["overall_passed"]:
        try:
            fp = f"mission_sprint_pass:{sprint['id']}"
            storage.upsert_knowledge_card(
                project_id=mission["project_id"],
                card_type="verified_finding",
                title=f"冲刺验收通过：{mission['title']} · S{sprint['sprint_number']} {sprint['title']}"[:200],
                summary=ev["feedback_summary"][:1200],
                evidence="\n".join(
                    f"- {g['label']} ({g['score']}/10): {g.get('evidence', '')}" for g in (ev.get("grades") or [])
                )[:1400],
                source_type="conversation",
                source_id=sprint.get("generator_conversation_id") or mission["id"],
                source_label=f"Mission {mission['title']}",
                confidence=min(0.98, max(0.75, ev["overall_score"] / 10.0)),
                tags=["mission_passed", f"sprint_{sprint['sprint_number']}"],
                fingerprint=fp,
            )
            project_hub.sync_project_knowledge_ledger(mission["project_id"])
        except Exception:
            pass


def _extract_json_object(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    m = re.search(r"\{.*\}", cleaned, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None
