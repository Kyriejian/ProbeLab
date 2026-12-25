"""Round 5C: Scientific Plan Weave — File-Backed DAG Task Graph + Line-by-Line Protocol Inline Review.

Combines Alma's `plan-weave` protocol (`implementation` / `review` blocks, DAG dependencies,
claim -> submit -> review gate -> rework with `max_review_cycles`, crash-safe disk state under
`<project_cwd>/.probelab/plans/<plan_id>/`) with line-by-line interactive inline review annotations
and one-click AI/offline protocol revision!
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .. import storage
from ..config import load_config, resolve_model_profile, resolve_tool_model
from ..sse.bus import event_bus
from . import project_hub
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url
from .runtime import execute_conversation_turn


def _default_protocol_md(title: str, goal: str) -> str:
    clean_title = title.strip() or "科研实验方案"
    clean_goal = goal.strip() or "明确研究假说、基线对照、统计学检验与发表级产物交付。"
    return f"""# {clean_title}

## 1. 核心科学问题与假说
- 目标概述：{clean_goal}
- 关键可证伪假说（H1）：核心方法在主要指标上显著优于最强公开基线，且在消融移除关键模块后性能出现统计显著下降。

## 2. 数据集、基线与实验对照
- 数据划分：采用固定随机种子（至少 3 组独立种子）的分层划分，严格隔离训练集、验证集与测试集，严禁数据泄露。
- 基线对照：纳入至少 2 组领域公认强基线，所有对比方法共享相同特征预算与评估脚本。

## 3. 执行与统计验收标准
- 主要定量指标：同时汇报均值 ± 标准差与 95% 置信区间。
- 显著性检验：使用配对检验（如 Wilcoxon signed-rank 或 paired t-test），并标注多重比较校正方法。
- 产物落盘：实验代码、原始 CSV 结果表与高分辨率图表须写入工作区以便审阅与论文引用。

## 4. 风险点与红队盲审检查项
- 边界条件：主动测试分布外（OOD）或小样本退化场景并如实记录阴性结果。
- 独立盲审：执行完成后由 `--isolated` 盲审块对照原始数据与代码逐条核查。
"""


def _default_dag_blocks(title: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "blk_1",
            "kind": "implementation",
            "title": "文献基线核查与实验脚本脚手架",
            "brief": f"围绕「{title}」确认基线方法、数据集划分与可复现脚本框架，写入工作区。",
            "depends_on": [],
            "acceptance_criteria": ["包含可追溯基线引用或数据说明", "工作区落盘可执行脚本或配置"],
            "runtime_kind": "native",
            "engine_id": "primary",
            "status": "ready",
            "conversation_id": "",
            "review_cycles": 0,
            "max_review_cycles": 2,
            "result_summary": "",
            "review_notes": "",
        },
        {
            "id": "blk_2",
            "kind": "implementation",
            "title": "对照实验与消融定量执行",
            "brief": "在相同划分与多种子下运行主方法、强基线与消融实验，输出原始 CSV 与汇总指标。",
            "depends_on": ["blk_1"],
            "acceptance_criteria": ["输出定量指标（均值±标准差）", "至少包含 2 组对比或消融结果"],
            "runtime_kind": "native",
            "engine_id": "primary",
            "status": "pending",
            "conversation_id": "",
            "review_cycles": 0,
            "max_review_cycles": 2,
            "result_summary": "",
            "review_notes": "",
        },
        {
            "id": "blk_3",
            "kind": "review",
            "title": "独立盲审门控 (--isolated)",
            "brief": "独立检查前序实验的统计显著性、数据泄露风险、负结果披露与数值一致性。",
            "depends_on": ["blk_2"],
            "acceptance_criteria": ["完成逐条盲审检查", "给出通过/返工裁定与改进清单"],
            "runtime_kind": "native",
            "engine_id": "primary",
            "status": "pending",
            "conversation_id": "",
            "review_cycles": 0,
            "max_review_cycles": 2,
            "result_summary": "",
            "review_notes": "",
        },
    ]


def _sync_plan_to_disk(plan: dict[str, Any]) -> str:
    """Persist crash-safe Plan Weave files under <project_cwd>/.probelab/plans/<plan_id>/."""
    pid = project_hub.resolve_project_id(plan.get("project_id") or "default", strict=False)
    proj = storage.get_project(pid)
    if not proj or not proj.get("cwd"):
        return plan.get("disk_dir") or ""
    plan_dir = (Path(proj["cwd"]) / ".probelab" / "plans" / plan["id"]).resolve()
    try:
        plan_dir.mkdir(parents=True, exist_ok=True)
        (plan_dir / "plan.md").write_text(plan.get("plan_md") or "", encoding="utf-8")
        (plan_dir / "plan.json").write_text(
            json.dumps(
                {
                    "id": plan["id"],
                    "title": plan["title"],
                    "goal": plan["goal"],
                    "version": plan["version"],
                    "status": plan["status"],
                    "blocks": plan["blocks"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        (plan_dir / "state.json").write_text(
            json.dumps(
                {
                    "updated_at": plan["updated_at"],
                    "annotations": plan["annotations"],
                    "revisions": plan["revisions"],
                    "stats": plan["stats"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return str(plan_dir)
    except Exception:
        return plan.get("disk_dir") or ""


def _recompute_dag_statuses(plan: dict[str, Any]) -> dict[str, Any]:
    """Compute ready/blocked states from depends_on + live event_bus execution status."""
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    blocks = [dict(b) for b in (plan.get("blocks") or [])]
    status_by_id = {b["id"]: b.get("status", "pending") for b in blocks}
    changed = False

    for b in blocks:
        cid = b.get("conversation_id") or ""
        run = active_runs.get(cid) if cid else None
        b["running"] = run is not None
        if run is not None and b.get("status") != "running":
            b["status"] = "running"
            changed = True
        elif cid and run is None and b.get("status") == "running":
            # Execution finished -> move into review gate and capture excerpt
            msgs = storage.list_messages(cid)
            last_asst = next((m for m in reversed(msgs) if m.get("role") == "assistant" and str(m.get("content") or "").strip()), None)
            if last_asst:
                b["result_summary"] = " ".join(str(last_asst["content"]).split())[:320]
            b["status"] = "in_review"
            changed = True
        status_by_id[b["id"]] = b["status"]

    for b in blocks:
        deps = b.get("depends_on") or []
        deps_passed = all(status_by_id.get(dep) == "passed" for dep in deps)
        b["deps_satisfied"] = deps_passed
        if b["status"] in {"pending", "ready"}:
            target = "ready" if deps_passed else "pending"
            if b["status"] != target:
                b["status"] = target
                changed = True

    if changed:
        updated = storage.update_research_plan(plan["id"], blocks=blocks)
        if updated:
            plan = updated
            _sync_plan_to_disk(plan)
            # Re-attach transient running/deps_satisfied flags
            for b, raw_b in zip(plan["blocks"], blocks):
                b["running"] = raw_b.get("running", False)
                b["deps_satisfied"] = raw_b.get("deps_satisfied", True)
            return plan
    return {**plan, "blocks": blocks}


def list_plans_synced(project_id: str | None = None) -> list[dict[str, Any]]:
    pid = project_hub.resolve_project_id(project_id, strict=False) if project_id and project_id != "all" else None
    return [_recompute_dag_statuses(p) for p in storage.list_research_plans(project_id=pid)]


def get_plan_synced(plan_id: str) -> dict[str, Any]:
    p = storage.get_research_plan(plan_id)
    if not p:
        raise LookupError("找不到该实验方案（Plan Weave）。")
    return _recompute_dag_statuses(p)


def create_plan(
    *,
    project_id: str = "default",
    conversation_id: str = "",
    title: str,
    goal: str = "",
    plan_md: str = "",
    blocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    pid = project_hub.resolve_project_id(project_id, strict=False)
    md = plan_md.strip() if plan_md.strip() else _default_protocol_md(title, goal)
    blks = blocks if blocks is not None and len(blocks) > 0 else _default_dag_blocks(title)
    plan = storage.create_research_plan(
        project_id=pid,
        conversation_id=conversation_id,
        title=title,
        goal=goal,
        plan_md=md,
        blocks=blks,
    )
    disk_dir = _sync_plan_to_disk(plan)
    if disk_dir:
        plan = storage.update_research_plan(plan["id"], disk_dir=disk_dir) or plan
    return _recompute_dag_statuses(plan)


def update_plan_content(
    plan_id: str,
    *,
    title: str | None = None,
    goal: str | None = None,
    status: str | None = None,
    plan_md: str | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    existing = storage.get_research_plan(plan_id)
    if not existing:
        raise LookupError("找不到该实验方案。")
    updated = storage.update_research_plan(
        plan_id,
        title=title,
        goal=goal,
        status=status,
        plan_md=plan_md,
        blocks=blocks,
    )
    assert updated is not None
    _sync_plan_to_disk(updated)
    return _recompute_dag_statuses(updated)


def add_inline_annotation(
    plan_id: str,
    *,
    line_number: int,
    comment: str,
    quote: str = "",
    severity: str = "must_fix",
    author: str = "researcher",
) -> dict[str, Any]:
    plan = storage.get_research_plan(plan_id)
    if not plan:
        raise LookupError("找不到该实验方案。")
    clean_comment = (comment or "").strip()
    if not clean_comment:
        raise ValueError("请输入批注意见内容。")
    lines = (plan.get("plan_md") or "").splitlines()
    ln = max(1, min(max(1, len(lines)), int(line_number)))
    resolved_quote = (quote or (lines[ln - 1] if lines else "")).strip()[:200]
    sev = severity if severity in {"must_fix", "suggestion", "question"} else "must_fix"
    ann = {
        "id": "ann_" + uuid.uuid4().hex[:8],
        "line_number": ln,
        "quote": resolved_quote,
        "comment": clean_comment[:1000],
        "severity": sev,
        "author": author,
        "status": "open",
        "created_at": time.time(),
    }
    annotations = list(plan.get("annotations") or []) + [ann]
    next_st = "in_review" if plan["status"] == "draft" else plan["status"]
    updated = storage.update_research_plan(plan_id, annotations=annotations, status=next_st)
    assert updated is not None
    _sync_plan_to_disk(updated)
    return {"annotation": ann, "plan": _recompute_dag_statuses(updated)}


def update_inline_annotation(
    plan_id: str,
    annotation_id: str,
    *,
    status: str | None = None,
    comment: str | None = None,
    delete: bool = False,
) -> dict[str, Any]:
    plan = storage.get_research_plan(plan_id)
    if not plan:
        raise LookupError("找不到该实验方案。")
    anns = list(plan.get("annotations") or [])
    if delete:
        next_anns = [a for a in anns if a["id"] != annotation_id]
    else:
        next_anns = []
        for a in anns:
            if a["id"] == annotation_id:
                cp = dict(a)
                if status in {"open", "resolved"}:
                    cp["status"] = status
                if comment is not None and comment.strip():
                    cp["comment"] = comment.strip()[:1000]
                next_anns.append(cp)
            else:
                next_anns.append(a)
    updated = storage.update_research_plan(plan_id, annotations=next_anns)
    assert updated is not None
    _sync_plan_to_disk(updated)
    return {"plan": _recompute_dag_statuses(updated)}


async def revise_plan_from_annotations(
    plan_id: str,
    *,
    model_profile_id: str = "",
    extra_note: str = "",
) -> dict[str, Any]:
    """Revise `plan_md` to address all open inline annotations (LLM Privacy-Shielded or deterministic offline)."""
    plan = storage.get_research_plan(plan_id)
    if not plan:
        raise LookupError("找不到该实验方案。")
    open_anns = [a for a in (plan.get("annotations") or []) if a.get("status") != "resolved"]
    if not open_anns and not extra_note.strip():
        raise ValueError("当前没有未解决的行内批注，无需修订。")

    old_md = plan.get("plan_md") or ""
    cfg = load_config()
    pair = resolve_model_profile(cfg, model_profile_id) if model_profile_id and model_profile_id != "primary" else None
    chat_cfg = pair[0] if pair else resolve_tool_model(cfg, "plan_revise")

    used_model = False
    new_md = old_md

    if chat_cfg.api_key.strip() or is_local_url(chat_cfg.base_url):
        ann_lines = "\n".join(
            f"- 第 {a['line_number']} 行 [{a['severity']}] 原文「{a.get('quote', '')}」 → 批注：{a['comment']}"
            for a in open_anns
        )
        sys_prompt = (
            "你是严谨的科研实验方案架构师。请严格根据研究者留下的逐行审阅批注修订 Markdown 实验方案。"
            "保留原文档结构与合理部分，逐条落实所有 `must_fix` 与 `suggestion` 意见，直接输出修订后的完整 Markdown 正文（不要包裹在多余代码块中）。"
        )
        user_msg = (
            f"【当前实验方案 v{plan['version']}】\n{old_md}\n\n"
            f"【待落实的行内审阅批注】\n{ann_lines or '（无行内批注）'}"
            + (f"\n\n【补充修订要求】\n{extra_note.strip()}" if extra_note.strip() else "")
        )
        try:
            resp = await complete_chat(
                cfg=chat_cfg,
                messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
                tools=None,
                stream=False,
                max_tokens=3200,
            )
            candidate = (resp.text or "").strip()
            if len(candidate) >= 60:
                new_md = candidate
                used_model = True
        except PrivacyBlockedError:
            raise
        except Exception:
            used_model = False

    if not used_model:
        # Clean deterministic offline revision: weave annotations directly after targeted lines!
        src_lines = old_md.splitlines()
        inserts_by_line: dict[int, list[str]] = {}
        for a in open_anns:
            ln = max(1, min(max(1, len(src_lines)), int(a.get("line_number", 1))))
            tag = "必须落实" if a.get("severity") == "must_fix" else ("建议优化" if a.get("severity") == "suggestion" else "待澄清")
            inserts_by_line.setdefault(ln, []).append(f"  - **[v{plan['version'] + 1} 修订 · {tag}]** {a['comment']}")
        rebuilt: list[str] = []
        for idx, line in enumerate(src_lines, 1):
            rebuilt.append(line)
            for ins in inserts_by_line.get(idx, []):
                rebuilt.append(ins)
        if extra_note.strip():
            rebuilt.append(f"\n- **[v{plan['version'] + 1} 补充修订]** {extra_note.strip()}")
        new_md = "\n".join(rebuilt)

    next_ver = int(plan["version"]) + 1
    resolved_anns = [{**a, "status": "resolved"} if a.get("status") != "resolved" else a for a in (plan.get("annotations") or [])]
    revisions = list(plan.get("revisions") or []) + [
        {
            "version": next_ver,
            "ts": time.time(),
            "summary": f"已落实 {len(open_anns)} 条行内批注" + (f"（模型：{chat_cfg.model}）" if used_model else "（本地结构化修订）"),
            "addressed_count": len(open_anns),
            "used_model": used_model,
        }
    ]
    updated = storage.update_research_plan(
        plan_id,
        version=next_ver,
        plan_md=new_md,
        annotations=resolved_anns,
        revisions=revisions[-30:],
        status="approved" if plan["status"] in {"draft", "in_review"} else plan["status"],
    )
    assert updated is not None
    _sync_plan_to_disk(updated)
    return {"plan": _recompute_dag_statuses(updated), "used_model": used_model, "addressed_count": len(open_anns)}


def add_plan_block(
    plan_id: str,
    *,
    title: str,
    brief: str = "",
    kind: str = "implementation",
    depends_on: list[str] | None = None,
    acceptance_criteria: list[str] | None = None,
    runtime_kind: str = "native",
    engine_id: str = "primary",
    max_review_cycles: int = 2,
) -> dict[str, Any]:
    plan = storage.get_research_plan(plan_id)
    if not plan:
        raise LookupError("找不到该实验方案。")
    blocks = list(plan.get("blocks") or [])
    bid = f"blk_{len(blocks) + 1}_{uuid.uuid4().hex[:4]}"
    blk = {
        "id": bid,
        "kind": "review" if kind == "review" else "implementation",
        "title": (title or "未命名任务块").strip()[:140],
        "brief": (brief or "").strip()[:2000],
        "depends_on": [str(x) for x in (depends_on or []) if any(b["id"] == x for b in blocks)],
        "acceptance_criteria": [str(x).strip() for x in (acceptance_criteria or []) if str(x).strip()],
        "runtime_kind": "cli" if runtime_kind == "cli" else "native",
        "engine_id": (engine_id or "primary").strip()[:80],
        "status": "pending",
        "conversation_id": "",
        "review_cycles": 0,
        "max_review_cycles": max(1, min(6, int(max_review_cycles))),
        "result_summary": "",
        "review_notes": "",
    }
    blocks.append(blk)
    updated = storage.update_research_plan(plan_id, blocks=blocks)
    assert updated is not None
    _sync_plan_to_disk(updated)
    return {"block": blk, "plan": _recompute_dag_statuses(updated)}


async def execute_plan_block(
    plan_id: str,
    block_id: str,
    *,
    permission_mode: str = "workspace",
) -> dict[str, Any]:
    plan = get_plan_synced(plan_id)
    blocks = [dict(b) for b in (plan.get("blocks") or [])]
    blk = next((b for b in blocks if b["id"] == block_id), None)
    if not blk:
        raise LookupError("找不到该 DAG 任务块。")
    if not blk.get("deps_satisfied", True):
        raise ValueError("该任务块存在尚未通过验收的前置依赖块，无法提前执行。")

    is_review_block = blk.get("kind") == "review"
    cid = blk.get("conversation_id") or ""
    conv = storage.get_conversation(cid) if cid else None
    if not conv:
        rk = blk.get("runtime_kind") or "native"
        eid = blk.get("engine_id") or "primary"
        conv = storage.create_conversation(
            project_id=plan["project_id"],
            title=f"{'方案盲审 · ' if is_review_block else '方案执行 · '}{blk['title']}",
            workspace_mode="focused",
            workflow_mode="auto_pilot",
            execution_style="task",
            topology="single",
            metadata={
                "plan_id": plan["id"],
                "plan_block_id": block_id,
                "isolated": is_review_block,
                "runtime_kind": rk,
                "cli_agent_id": eid if rk == "cli" else "",
            },
        )
        cid = conv["id"]

    blk["conversation_id"] = cid
    blk["status"] = "running"
    for idx, x in enumerate(blocks):
        if x["id"] == block_id:
            blocks[idx] = blk
    storage.update_research_plan(plan_id, blocks=blocks, status="executing")

    dep_summaries = [
        f"- {b['title']}: {b.get('result_summary') or '已通过'}"
        for b in blocks
        if b["id"] in (blk.get("depends_on") or [])
    ]
    prompt_lines = [
        f"【Plan Weave 执行块 · {plan['title']} (v{plan['version']})】",
        f"任务块：{blk['title']} ({'独立盲审门控' if is_review_block else '实验执行块'})",
        f"执行要求：{blk.get('brief') or blk['title']}",
    ]
    if blk.get("acceptance_criteria"):
        prompt_lines.append("验收条款：" + "；".join(blk["acceptance_criteria"]))
    if dep_summaries:
        prompt_lines.append("前置依赖成果：\n" + "\n".join(dep_summaries))
    if blk.get("review_notes"):
        prompt_lines.append(f"上轮审阅打回意见（请重点修复）：\n{blk['review_notes']}")
    prompt_lines.append(f"\n完整实验方案摘录：\n{(plan.get('plan_md') or '')[:2200]}")

    rk = blk.get("runtime_kind") or "native"
    eid = blk.get("engine_id") or "primary"
    mode_params: dict[str, Any] = {"isolated": is_review_block, "permission_mode": permission_mode}
    if rk == "cli" and eid:
        mode_params.update({"runtime_kind": "cli", "cli_agent_id": eid, "cli_permission": permission_mode})
    elif eid and eid != "primary":
        mode_params["model_profile_id"] = eid

    run_res = await execute_conversation_turn(
        conversation_id=cid,
        user_text="\n\n".join(prompt_lines),
        mode_params=mode_params,
    )
    refreshed = get_plan_synced(plan_id)
    _sync_plan_to_disk(refreshed)
    return {"plan": refreshed, "conversation_id": cid, "run_id": run_res.get("run_id")}


def review_plan_block(
    plan_id: str,
    block_id: str,
    *,
    passed: bool,
    notes: str = "",
) -> dict[str, Any]:
    """Plan Weave review gate: pass unlocks downstream blocks; fail triggers rework cycle up to max_review_cycles."""
    plan = get_plan_synced(plan_id)
    blocks = [dict(b) for b in (plan.get("blocks") or [])]
    blk = next((b for b in blocks if b["id"] == block_id), None)
    if not blk:
        raise LookupError("找不到该 DAG 任务块。")

    if passed:
        blk["status"] = "passed"
        blk["review_notes"] = notes.strip() or "审阅门控通过，已解锁下游依赖块。"
    else:
        blk["review_cycles"] = int(blk.get("review_cycles", 0)) + 1
        max_c = int(blk.get("max_review_cycles", 2))
        blk["status"] = "blocked" if blk["review_cycles"] >= max_c else "rework"
        blk["review_notes"] = notes.strip() or "审阅未通过，请补充证据后重新执行。"

    for idx, x in enumerate(blocks):
        if x["id"] == block_id:
            blocks[idx] = blk
    all_passed = bool(blocks) and all(x.get("status") == "passed" for x in blocks)
    updated = storage.update_research_plan(
        plan_id,
        blocks=blocks,
        status="completed" if all_passed else plan["status"],
    )
    assert updated is not None
    _sync_plan_to_disk(updated)
    return {"plan": _recompute_dag_statuses(updated)}


def export_plan_to_board(plan_id: str) -> dict[str, Any]:
    """One-click convert a Plan Weave's DAG blocks into a dedicated Research Board."""
    plan = get_plan_synced(plan_id)
    board = storage.create_board(
        project_id=plan["project_id"],
        title=f"方案看板 · {plan['title']}",
        description=f"由 Plan Weave「{plan['title']}」(v{plan['version']}) 自动生成的并行科研看板。",
    )
    for b in plan.get("blocks") or []:
        col = "done" if b.get("status") == "passed" else ("doing" if b.get("status") == "running" else ("review" if b.get("status") == "in_review" else "todo"))
        storage.create_board_card(
            board_id=board["id"],
            title=b["title"],
            brief=b.get("brief") or "",
            column_status=col,
            runtime_kind=b.get("runtime_kind") or "native",
            engine_id=b.get("engine_id") or "primary",
            isolated=(b.get("kind") == "review"),
            conversation_id=b.get("conversation_id") or "",
            last_summary=b.get("result_summary") or "",
        )
    from . import orchestrator

    return {"board": orchestrator.get_board_synced(board["id"])}
