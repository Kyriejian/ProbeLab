"""Round 5C: Scientific Plan Weave — File-Backed DAG Task Graph + Line-by-Line Protocol Inline Review.

Combines Alma's `plan-weave` protocol (`implementation` / `review` blocks, DAG dependencies,
claim -> submit -> review gate -> rework with `max_review_cycles`, crash-safe disk state under
`<project_cwd>/.probelab/plans/<plan_id>/`) with line-by-line interactive inline review annotations
and one-click AI/offline protocol revision!
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .. import storage
from ..config import load_config, resolve_model_profile, resolve_tool_model
from ..sse.bus import event_bus
from . import dispatch_guard, project_hub
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url
from .runtime import execute_conversation_turn


class PlanStateConflictError(ValueError):
    """Raised when a Plan Weave block state transition conflicts with its current state."""


_TRANSIENT_BLOCK_KEYS = {
    "running",
    "deps_satisfied",
    "missing_depends_on",
    "pending_depends_on",
    "can_execute",
    "execute_disabled_reason",
    "can_review",
    "review_disabled_reason",
}
_LAUNCHING_BLOCKS: set[tuple[str, str]] = set()
_PLAN_STATE_LOCK = threading.RLock()


def _is_bound_active_run(blk: dict[str, Any], run: Any | None) -> bool:
    """Only recognize an event_bus run if it was explicitly bound to this block via execute_plan_block."""
    if run is None or blk.get("status") != "running":
        return False
    bound_run_id = str(blk.get("active_run_id") or "").strip()
    bound_msg_id = str(blk.get("active_assistant_message_id") or "").strip()
    if not bound_run_id and not bound_msg_id:
        return False
    if bound_run_id and str(getattr(run, "run_id", "") or "").strip() != bound_run_id:
        return False
    if bound_msg_id and str(getattr(run, "assistant_message_id", "") or "").strip() != bound_msg_id:
        return False
    return True


def _merge_update_block(
    plan_id: str,
    block_id: str,
    patch: dict[str, Any],
    *,
    plan_status: str | None = None,
    fallback_plan_status: str | None = None,
) -> dict[str, Any]:
    """Re-read the latest plan from storage under lock and update only the specified block."""
    with _PLAN_STATE_LOCK:
        latest = storage.get_research_plan(plan_id)
        if not latest:
            raise LookupError("找不到该实验方案（Plan Weave）。")
        blocks = _strip_transient_blocks([dict(b) for b in (latest.get("blocks") or [])])
        target = next((b for b in blocks if b["id"] == block_id), None)
        if not target:
            raise LookupError("找不到该 DAG 任务块。")
        target.update(patch)
        next_status = plan_status
        if next_status is None and fallback_plan_status is not None:
            has_other_active = any(
                b["id"] != block_id and (b.get("status") == "running" or (plan_id, b["id"]) in _LAUNCHING_BLOCKS)
                for b in blocks
            )
            if not has_other_active:
                next_status = fallback_plan_status
        updated = storage.update_research_plan(plan_id, blocks=blocks, status=next_status)
        assert updated is not None
        return updated


def _clean_depends_on(depends_on: Any) -> list[str]:
    if depends_on is None:
        return []
    if not isinstance(depends_on, list):
        raise ValueError("前置依赖 depends_on 必须是块 ID 列表。")
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in depends_on:
        dep = str(item or "").strip()
        if not dep or dep in seen:
            continue
        seen.add(dep)
        cleaned.append(dep)
    return cleaned


def _validate_blocks_graph(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate block IDs and depends_on references before persisting."""
    normalized: list[dict[str, Any]] = []
    ids: list[str] = []
    seen_ids: set[str] = set()
    for idx, raw in enumerate(blocks):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {idx + 1} 个任务块格式无效。")
        blk = {k: v for k, v in raw.items() if k not in _TRANSIENT_BLOCK_KEYS}
        bid = str(blk.get("id") or "").strip()
        if not bid:
            raise ValueError(f"第 {idx + 1} 个任务块缺少有效 id。")
        if bid in seen_ids:
            raise ValueError(f"存在重复的任务块 ID：{bid}。")
        seen_ids.add(bid)
        ids.append(bid)
        blk["id"] = bid
        blk["depends_on"] = _clean_depends_on(blk.get("depends_on"))
        blk.setdefault("kind", "implementation")
        blk.setdefault("title", f"任务块 {idx + 1}")
        blk.setdefault("brief", "")
        blk.setdefault("acceptance_criteria", [])
        blk.setdefault("runtime_kind", "native")
        blk.setdefault("engine_id", "primary")
        blk.setdefault("status", "pending")
        blk.setdefault("conversation_id", "")
        blk.setdefault("review_cycles", 0)
        blk.setdefault("max_review_cycles", 2)
        blk.setdefault("result_summary", "")
        blk.setdefault("review_notes", "")
        normalized.append(blk)

    valid_ids = set(ids)
    for blk in normalized:
        bid = blk["id"]
        unknown = [d for d in blk["depends_on"] if d not in valid_ids]
        if unknown:
            raise ValueError(f"任务块「{bid}」引用了未知的前置依赖：{', '.join(unknown)}。")
        if bid in blk["depends_on"]:
            raise ValueError(f"任务块「{bid}」不能依赖自身。")
    return normalized


def _validate_new_block_depends(
    existing_blocks: list[dict[str, Any]],
    depends_on: list[str] | None,
    *,
    self_id: str = "",
) -> list[str]:
    cleaned = _clean_depends_on(depends_on)
    valid_ids = {str(b.get("id") or "").strip() for b in existing_blocks}
    unknown = [d for d in cleaned if d not in valid_ids or (self_id and d == self_id)]
    if unknown:
        raise ValueError(f"存在未知或非法的前置依赖块：{', '.join(unknown)}。")
    return cleaned


def _resolve_block_dependencies(
    blk: dict[str, Any],
    status_by_id: dict[str, str],
    valid_ids: set[str],
) -> tuple[bool, list[str], list[str]]:
    bid = str(blk.get("id") or "").strip()
    deps = [str(d).strip() for d in (blk.get("depends_on") or []) if str(d).strip()]
    missing = [d for d in deps if d not in valid_ids or d == bid]
    pending = [d for d in deps if d in valid_ids and d != bid and status_by_id.get(d) != "passed"]
    return (len(missing) == 0 and len(pending) == 0), missing, pending


def _retryable_status(blk: dict[str, Any], deps_passed: bool) -> str:
    if not deps_passed:
        return "pending"
    if blk.get("pre_run_status") == "rework" or int(blk.get("review_cycles", 0)) > 0:
        return "rework"
    return "ready"


def _format_run_failure_reason(status: str, error_detail: str = "", *, empty_content: bool = False) -> str:
    if empty_content:
        return "本轮执行返回了空回复，未进入待审阅状态，已恢复为可重试状态。"
    if status == "stopped":
        return "本轮执行已被停止或取消，已恢复为可重试状态。"
    if status == "needs_api_key":
        return "对话模型尚未配置密钥，未能产出有效结果，已恢复为可重试状态。"
    if status == "missing_record":
        return "未找到本次执行对应的持久化回复记录，已恢复为可重试状态。"
    if status == "interrupted":
        return "本轮执行异常中断且未落盘终态，已恢复为可重试状态。"
    if status in {"paused", "partial"}:
        return f"本轮执行尚未完成（状态：{status}），已恢复为可重试状态。"
    suffix = f"：{error_detail}" if error_detail else ""
    return f"本轮执行失败（状态：{status}）{suffix}，已恢复为可重试状态。"


def _evaluate_block_actions(
    blk: dict[str, Any],
    *,
    deps_satisfied: bool,
    missing_deps: list[str],
    pending_deps: list[str],
    is_running: bool,
) -> dict[str, Any]:
    status = str(blk.get("status") or "pending")
    if missing_deps:
        can_execute = False
        exec_reason = f"任务块存在未知前置依赖：{', '.join(missing_deps)}。"
    elif is_running or status == "running":
        can_execute = False
        exec_reason = "该任务块正在执行中，请勿重复启动。"
    elif not deps_satisfied:
        can_execute = False
        exec_reason = f"前置依赖尚未通过验收（{', '.join(pending_deps)}），暂不能启动。"
    elif status in {"ready", "rework"}:
        can_execute = True
        exec_reason = ""
    elif status == "in_review":
        can_execute = False
        exec_reason = "该任务块已完成本轮执行，请先完成审阅裁定。"
    elif status == "blocked":
        can_execute = False
        exec_reason = "该任务块已达最大返工次数并处于封锁状态，无法再次启动。"
    elif status == "passed":
        can_execute = False
        exec_reason = "该任务块已审阅通过，无需重复执行。"
    else:
        can_execute = False
        exec_reason = f"当前状态（{status}）不可启动执行。"

    if missing_deps:
        can_review = False
        review_reason = f"任务块存在未知前置依赖：{', '.join(missing_deps)}，不能审阅。"
    elif is_running or status == "running":
        can_review = False
        review_reason = "该任务块仍在运行中，完成后才可审阅。"
    elif not deps_satisfied:
        can_review = False
        review_reason = f"前置依赖尚未全部通过（{', '.join(pending_deps)}），不能审阅。"
    elif status == "in_review":
        can_review = True
        review_reason = ""
    elif status == "passed":
        can_review = False
        review_reason = "该任务块已审阅通过，请勿重复审阅。"
    elif status == "blocked":
        can_review = False
        review_reason = "该任务块已达最大返工次数并被封锁，不能继续审阅。"
    elif status == "rework":
        can_review = False
        review_reason = "该返工任务块尚未重新执行，需重跑完成后才可再次审阅。"
    else:
        can_review = False
        review_reason = "该任务块尚未执行完成，请先启动执行并等待完成。"

    return {
        "running": is_running,
        "deps_satisfied": deps_satisfied,
        "missing_depends_on": missing_deps,
        "pending_depends_on": pending_deps,
        "can_execute": can_execute,
        "execute_disabled_reason": exec_reason,
        "can_review": can_review,
        "review_disabled_reason": review_reason,
    }


def _reconcile_finished_run_block(blk: dict[str, Any], *, cid: str, deps_passed: bool) -> bool:
    """Reconcile a block marked 'running' once its run is no longer active on event_bus."""
    target_msg_id = str(blk.get("active_assistant_message_id") or "").strip()
    if not cid or not target_msg_id:
        blk["status"] = _retryable_status(blk, deps_passed)
        blk["result_summary"] = ""
        blk["last_run_status"] = "missing_record"
        blk["last_run_error"] = _format_run_failure_reason("missing_record")
        blk["active_run_id"] = ""
        blk["active_assistant_message_id"] = ""
        return True

    msgs = storage.list_messages(cid)
    target_msg = next(
        (m for m in msgs if m.get("id") == target_msg_id and m.get("role") == "assistant"),
        None,
    )
    if not target_msg:
        blk["status"] = _retryable_status(blk, deps_passed)
        blk["result_summary"] = ""
        blk["last_run_status"] = "missing_record"
        blk["last_run_error"] = _format_run_failure_reason("missing_record")
        blk["active_run_id"] = ""
        blk["active_assistant_message_id"] = ""
        return True

    meta = target_msg.get("metadata") or {}
    msg_status = str(meta.get("status") or "").strip()
    content = str(target_msg.get("content") or "").strip()

    if msg_status == "completed" and content:
        blk["status"] = "in_review"
        blk["result_summary"] = " ".join(content.split())[:320]
        blk["completed_message_id"] = target_msg_id
        blk["last_run_status"] = "completed"
        blk["last_run_error"] = ""
        blk["active_run_id"] = ""
        blk["active_assistant_message_id"] = ""
        return True

    resolved_status = "interrupted" if msg_status == "running" else (msg_status or "invalid_output")
    blk["status"] = _retryable_status(blk, deps_passed)
    blk["result_summary"] = ""
    blk["last_run_status"] = resolved_status
    blk["last_run_error"] = _format_run_failure_reason(
        resolved_status,
        str(meta.get("error") or "").strip(),
        empty_content=(msg_status == "completed" and not content),
    )
    blk["active_run_id"] = ""
    blk["active_assistant_message_id"] = ""
    return True


def _strip_transient_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in b.items() if k not in _TRANSIENT_BLOCK_KEYS} for b in blocks]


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
    """Compute ready/blocked/in_review states from depends_on + bound runs + persisted terminal message."""
    with _PLAN_STATE_LOCK:
        plan_id = plan["id"]
        fresh = storage.get_research_plan(plan_id)
        base_plan = fresh if fresh is not None else plan
        active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
        blocks = _strip_transient_blocks([dict(b) for b in (base_plan.get("blocks") or [])])
        valid_ids = {str(b.get("id") or "").strip() for b in blocks}
        status_by_id = {b["id"]: b.get("status", "pending") for b in blocks}
        changed = False

        for b in blocks:
            bid = b["id"]
            cid = b.get("conversation_id") or ""
            run = active_runs.get(cid) if cid else None
            deps_passed, _, _ = _resolve_block_dependencies(b, status_by_id, valid_ids)
            is_launching = (plan_id, bid) in _LAUNCHING_BLOCKS
            if is_launching:
                # Block is currently inside execute_plan_block await; never prematurely recover it
                status_by_id[bid] = b.get("status", "running")
                continue
            if b.get("status") == "running":
                if not _is_bound_active_run(b, run):
                    if _reconcile_finished_run_block(b, cid=cid, deps_passed=deps_passed):
                        changed = True
            status_by_id[bid] = b["status"]

        for b in blocks:
            deps_passed, _, _ = _resolve_block_dependencies(b, status_by_id, valid_ids)
            if b["status"] in {"pending", "ready"}:
                target = "ready" if deps_passed else "pending"
                if b["status"] != target:
                    b["status"] = target
                    changed = True
            status_by_id[b["id"]] = b["status"]

        persisted_plan = base_plan
        if changed:
            updated = storage.update_research_plan(plan_id, blocks=_strip_transient_blocks(blocks))
            if updated:
                persisted_plan = updated
                _sync_plan_to_disk(persisted_plan)
                blocks = _strip_transient_blocks([dict(b) for b in (persisted_plan.get("blocks") or [])])
                status_by_id = {b["id"]: b.get("status", "pending") for b in blocks}

        enriched_blocks: list[dict[str, Any]] = []
        for b in blocks:
            bid = b["id"]
            cid = b.get("conversation_id") or ""
            run = active_runs.get(cid) if cid else None
            is_running = ((plan_id, bid) in _LAUNCHING_BLOCKS) or _is_bound_active_run(b, run)
            deps_passed, missing_deps, pending_deps = _resolve_block_dependencies(b, status_by_id, valid_ids)
            flags = _evaluate_block_actions(
                b,
                deps_satisfied=deps_passed,
                missing_deps=missing_deps,
                pending_deps=pending_deps,
                is_running=is_running,
            )
            enriched_blocks.append({**b, **flags})

        return {**persisted_plan, "blocks": enriched_blocks}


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
    if blocks is not None and len(blocks) > 0:
        blks = _validate_blocks_graph(blocks)
    else:
        blks = _default_dag_blocks(title)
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
    validated_blocks = _validate_blocks_graph(blocks) if blocks is not None else None
    updated = storage.update_research_plan(
        plan_id,
        title=title,
        goal=goal,
        status=status,
        plan_md=plan_md,
        blocks=validated_blocks,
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
    with _PLAN_STATE_LOCK:
        plan = storage.get_research_plan(plan_id)
        if not plan:
            raise LookupError("找不到该实验方案。")
        blocks = list(plan.get("blocks") or [])
        bid = f"blk_{len(blocks) + 1}_{uuid.uuid4().hex[:4]}"
        validated_deps = _validate_new_block_depends(blocks, depends_on, self_id=bid)
        blk = {
            "id": bid,
            "kind": "review" if kind == "review" else "implementation",
            "title": (title or "未命名任务块").strip()[:140],
            "brief": (brief or "").strip()[:2000],
            "depends_on": validated_deps,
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
        updated = storage.update_research_plan(plan_id, blocks=_strip_transient_blocks(blocks))
        assert updated is not None
        _sync_plan_to_disk(updated)
        synced = _recompute_dag_statuses(updated)
        synced_blk = next((b for b in synced["blocks"] if b["id"] == bid), blk)
        return {"block": synced_blk, "plan": synced}


async def execute_plan_block(
    plan_id: str,
    block_id: str,
    *,
    permission_mode: str = "workspace",
    max_parallel: int | None = None,
    lease_already_reserved: bool = False,
) -> dict[str, Any]:
    launch_key = (plan_id, block_id)
    lease_key = dispatch_guard.plan_block_lease_key(plan_id, block_id)
    reserved_here = False
    with _PLAN_STATE_LOCK:
        if launch_key in _LAUNCHING_BLOCKS:
            raise PlanStateConflictError("该任务块正在启动中，请勿重复点击。")

        plan = get_plan_synced(plan_id)
        raw_blocks = [dict(b) for b in (plan.get("blocks") or [])]
        blk = next((b for b in raw_blocks if b["id"] == block_id), None)
        if not blk:
            raise LookupError("找不到该 DAG 任务块。")

        missing_deps = list(blk.get("missing_depends_on") or [])
        if missing_deps:
            raise ValueError(f"任务块包含未知前置依赖：{', '.join(missing_deps)}，无法启动。")
        if not blk.get("deps_satisfied", False):
            pending_deps = list(blk.get("pending_depends_on") or [])
            suffix = f"（{', '.join(pending_deps)}）" if pending_deps else ""
            raise ValueError(f"该任务块存在尚未通过验收的前置依赖块{suffix}，无法提前执行。")

        existing_cid = blk.get("conversation_id") or ""
        if blk.get("running") or blk.get("status") == "running":
            raise PlanStateConflictError("该任务块正在执行中，请勿重复启动。")
        if existing_cid and event_bus.get_run(existing_cid) is not None:
            raise PlanStateConflictError("该任务块关联会话已有运行中的任务，请等待完成后再启动。")
        if blk.get("status") not in {"ready", "rework"}:
            raise PlanStateConflictError(
                blk.get("execute_disabled_reason") or f"当前状态（{blk.get('status')}）不允许启动执行。"
            )

        if not lease_already_reserved:
            try:
                dispatch_guard.reserve_slot(
                    plan["project_id"],
                    lease_key,
                    max_parallel=max_parallel,
                    plan_id=plan_id,
                    block_id=block_id,
                )
                reserved_here = True
            except dispatch_guard.DispatchLimitConflictError as exc:
                raise PlanStateConflictError(str(exc)) from exc

        prev_status = str(blk.get("status") or "ready")
        prev_plan_status = str(plan.get("status") or "draft")
        is_review_block = blk.get("kind") == "review"
        cid = existing_cid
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

        dep_summaries = [
            f"- {b['title']}: {b.get('result_summary') or '已通过'}"
            for b in raw_blocks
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

        _LAUNCHING_BLOCKS.add(launch_key)
        _merge_update_block(
            plan_id,
            block_id,
            {
                "conversation_id": cid,
                "pre_run_status": prev_status,
                "status": "running",
                "result_summary": "",
                "active_run_id": "",
                "active_assistant_message_id": "",
                "completed_message_id": "",
                "last_run_status": "launching",
                "last_run_error": "",
            },
            plan_status="executing",
        )

    try:
        try:
            run_res = await execute_conversation_turn(
                conversation_id=cid,
                user_text="\n\n".join(prompt_lines),
                mode_params=mode_params,
            )
        except Exception as exc:
            with _PLAN_STATE_LOCK:
                _LAUNCHING_BLOCKS.discard(launch_key)
                dispatch_guard.release_lease(lease_key)
                updated_err = _merge_update_block(
                    plan_id,
                    block_id,
                    {
                        "status": prev_status,
                        "result_summary": "",
                        "active_run_id": "",
                        "active_assistant_message_id": "",
                        "last_run_status": "launch_failed",
                        "last_run_error": f"启动执行异常：{exc or type(exc).__name__}，已恢复为可重试状态。",
                    },
                    fallback_plan_status=prev_plan_status,
                )
                _sync_plan_to_disk(updated_err)
            raise

        asst_msg = run_res.get("assistant_message") if isinstance(run_res, dict) else None
        asst_msg_id = str(asst_msg.get("id") or "").strip() if isinstance(asst_msg, dict) else ""
        run_id = str(run_res.get("run_id") or "").strip() if isinstance(run_res, dict) else ""

        with _PLAN_STATE_LOCK:
            if not asst_msg_id or not run_id:
                err_msg = "启动未产生有效运行记录（缺少 run_id 或 assistant_message.id），已恢复为可重试状态。"
                _LAUNCHING_BLOCKS.discard(launch_key)
                dispatch_guard.release_lease(lease_key)
                updated_invalid = _merge_update_block(
                    plan_id,
                    block_id,
                    {
                        "status": prev_status,
                        "result_summary": "",
                        "active_run_id": "",
                        "active_assistant_message_id": "",
                        "last_run_status": "invalid_run",
                        "last_run_error": err_msg,
                    },
                    fallback_plan_status=prev_plan_status,
                )
                _sync_plan_to_disk(updated_invalid)
                raise ValueError(err_msg)

            _merge_update_block(
                plan_id,
                block_id,
                {
                    "active_run_id": run_id,
                    "active_assistant_message_id": asst_msg_id,
                    "last_run_status": "running",
                    "last_run_error": "",
                },
                plan_status="executing",
            )
            dispatch_guard.activate_lease(
                lease_key,
                project_id=plan["project_id"],
                conversation_id=cid,
                run_id=run_id,
                assistant_message_id=asst_msg_id,
                plan_id=plan_id,
                block_id=block_id,
            )
            _LAUNCHING_BLOCKS.discard(launch_key)
            refreshed = get_plan_synced(plan_id)
            _sync_plan_to_disk(refreshed)
            return {"plan": refreshed, "conversation_id": cid, "run_id": run_id}
    finally:
        with _PLAN_STATE_LOCK:
            if launch_key in _LAUNCHING_BLOCKS:
                _LAUNCHING_BLOCKS.discard(launch_key)
                if reserved_here or lease_already_reserved:
                    dispatch_guard.release_lease(lease_key)


def review_plan_block(
    plan_id: str,
    block_id: str,
    *,
    passed: bool,
    notes: str = "",
) -> dict[str, Any]:
    """Plan Weave review gate: only in_review blocks with satisfied dependencies may be reviewed."""
    with _PLAN_STATE_LOCK:
        plan = get_plan_synced(plan_id)
        raw_blocks = [dict(b) for b in (plan.get("blocks") or [])]
        blk = next((b for b in raw_blocks if b["id"] == block_id), None)
        if not blk:
            raise LookupError("找不到该 DAG 任务块。")

        missing_deps = list(blk.get("missing_depends_on") or [])
        if missing_deps:
            raise ValueError(f"任务块包含未知前置依赖：{', '.join(missing_deps)}，不能审阅。")
        if blk.get("running") or blk.get("status") == "running" or (plan_id, block_id) in _LAUNCHING_BLOCKS:
            raise PlanStateConflictError("该任务块仍在运行中，完成后才可审阅。")
        if not blk.get("deps_satisfied", False):
            pending_deps = list(blk.get("pending_depends_on") or [])
            suffix = f"（{', '.join(pending_deps)}）" if pending_deps else ""
            raise PlanStateConflictError(f"该任务块存在尚未通过验收的前置依赖块{suffix}，不能审阅。")
        if blk.get("status") != "in_review":
            raise PlanStateConflictError(
                blk.get("review_disabled_reason") or f"当前状态（{blk.get('status')}）不允许审阅。"
            )

        if passed:
            patch: dict[str, Any] = {
                "status": "passed",
                "review_notes": notes.strip() or "审阅门控通过，已解锁下游依赖块。",
                "reviewed_message_id": str(blk.get("completed_message_id") or ""),
            }
        else:
            next_cycles = int(blk.get("review_cycles", 0)) + 1
            max_c = int(blk.get("max_review_cycles", 2))
            patch = {
                "review_cycles": next_cycles,
                "status": "blocked" if next_cycles >= max_c else "rework",
                "review_notes": notes.strip() or "审阅未通过，请补充证据后重新执行。",
                "reviewed_message_id": str(blk.get("completed_message_id") or ""),
                "completed_message_id": "",
                "active_run_id": "",
                "active_assistant_message_id": "",
            }

        merged = _merge_update_block(plan_id, block_id, patch)
        all_passed = bool(merged["blocks"]) and all(x.get("status") == "passed" for x in merged["blocks"])
        if all_passed and merged["status"] != "completed":
            merged = storage.update_research_plan(plan_id, status="completed") or merged
        _sync_plan_to_disk(merged)
        return {"plan": _recompute_dag_statuses(merged)}


def export_plan_to_board(plan_id: str) -> dict[str, Any]:
    """Idempotently export/sync a Plan Weave's DAG blocks into a linked Research Board in the same project."""
    with _PLAN_STATE_LOCK:
        plan = get_plan_synced(plan_id)
        pid = plan["project_id"]
        ver = int(plan.get("version") or 1)
        existing_board = storage.find_board_by_plan(pid, plan_id)
        reused = existing_board is not None
        if existing_board:
            board = storage.update_board(
                existing_board["id"],
                title=f"方案看板 · {plan['title']}",
                description=f"关联实验方案「{plan['title']}」(v{ver})，复用方案依赖与人工审阅门控。",
                source_plan_id=plan_id,
                source_plan_version=ver,
            ) or existing_board
        else:
            board = storage.create_board(
                project_id=pid,
                title=f"方案看板 · {plan['title']}",
                description=f"关联实验方案「{plan['title']}」(v{ver})，复用方案依赖与人工审阅门控。",
                max_parallel=dispatch_guard.DEFAULT_PROJECT_MAX_PARALLEL,
                source_plan_id=plan_id,
                source_plan_version=ver,
            )

        existing_by_block: dict[str, dict[str, Any]] = {
            c["plan_block_id"]: c
            for c in (board.get("cards") or [])
            if c.get("source_kind") == "plan_block" and c.get("plan_id") == plan_id and c.get("plan_block_id")
        }
        created_cards = 0
        updated_cards = 0
        for idx, b in enumerate(plan.get("blocks") or []):
            col = (
                "done"
                if b.get("status") == "passed"
                else ("doing" if b.get("status") == "running" else ("review" if b.get("status") == "in_review" else "todo"))
            )
            deps = [str(d).strip() for d in (b.get("depends_on") or []) if str(d).strip()]
            existing_card = existing_by_block.get(b["id"])
            if existing_card:
                storage.update_board_card(
                    existing_card["id"],
                    title=b["title"],
                    brief=b.get("brief") or "",
                    column_status=col,
                    runtime_kind=b.get("runtime_kind") or "native",
                    engine_id=b.get("engine_id") or "primary",
                    isolated=(b.get("kind") == "review"),
                    conversation_id=b.get("conversation_id") or "",
                    last_summary=b.get("result_summary") or "",
                    plan_version=ver,
                    depends_on=deps,
                    requires_review=True,
                    last_run_status=str(b.get("last_run_status") or ""),
                    last_run_error=str(b.get("last_run_error") or ""),
                    review_notes=str(b.get("review_notes") or ""),
                    order_index=idx,
                )
                updated_cards += 1
            else:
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
                    source_kind="plan_block",
                    plan_id=plan_id,
                    plan_block_id=b["id"],
                    plan_version=ver,
                    depends_on=deps,
                    requires_review=True,
                    last_run_status=str(b.get("last_run_status") or ""),
                    last_run_error=str(b.get("last_run_error") or ""),
                    review_notes=str(b.get("review_notes") or ""),
                )
                created_cards += 1

    from . import orchestrator

    return {
        "board": orchestrator.get_board_synced(board["id"]),
        "reused": reused,
        "created_cards": created_cards,
        "updated_cards": updated_cards,
    }
