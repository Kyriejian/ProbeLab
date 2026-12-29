"""Round 5B: Alma-Inspired Multi-Agent Lead Orchestrator, Blind-Review Isolation,
Research Board Kanban, and Cross-Agent Handoff.

Keeps 100% compatibility with ProbeLab Native Agent, Multi-Model Pool, and local CLI Agents
(Claude Code / Codex / OpenCode / Pi / AGY / Custom).
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

from .. import storage
from ..config import load_config
from ..sse.bus import event_bus
from . import cli_agents, dispatch_guard, plan_weave, project_hub
from .runtime import execute_conversation_turn


class BoardStateConflictError(ValueError):
    """Raised when a board card action conflicts with plan gates, running state, or concurrency limits."""


class BoardLaunchError(RuntimeError):
    """Raised when launching an independent board card fails after persisting failure diagnostics."""


_BOARD_LOCK = threading.RLock()
_LAUNCHING_CARDS: set[str] = set()


def _last_assistant_excerpt(conversation_id: str, max_chars: int = 240) -> str:
    msgs = storage.list_messages(conversation_id)
    for m in reversed(msgs):
        if m.get("role") == "assistant" and str(m.get("content") or "").strip():
            txt = " ".join(str(m["content"]).split())
            return (txt[:max_chars] + "…") if len(txt) > max_chars else txt
    return ""


def _resolve_agent_label(runtime_kind: str, engine_id: str, model: str = "") -> str:
    if runtime_kind == "cli" and engine_id:
        cfg = load_config()
        ag = cli_agents.get_cli_agent(cfg, engine_id)
        if ag:
            return f"{ag.name}{f' ({model})' if model else ''}"
        return f"CLI:{engine_id}"
    if engine_id and engine_id != "primary":
        cfg = load_config()
        for p in cfg.model_pool:
            if p.id == engine_id:
                return p.name
    return model or "ProbeLab Native Agent"


def _build_engine_mode_params(
    *,
    runtime_kind: str,
    engine_id: str,
    model: str = "",
    effort: str = "high",
    permission_mode: str = "workspace",
    isolated: bool = False,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "isolated": bool(isolated),
        "permission_mode": permission_mode,
    }
    if runtime_kind == "cli" and engine_id:
        base.update(
            {
                "runtime_kind": "cli",
                "cli_agent_id": engine_id,
                "cli_model": model,
                "cli_effort": effort,
                "cli_permission": permission_mode,
            }
        )
    elif engine_id and engine_id != "primary":
        base["model_profile_id"] = engine_id
    return base


# ---- 1. Lead Mode (Alma `alma-lead` adapted for Scientific Research) ----

def toggle_lead_mode(conversation_id: str, *, enabled: bool = True, goal: str = "") -> dict[str, Any]:
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise LookupError("找不到该会话。")
    patch: dict[str, Any] = {"is_lead": bool(enabled)}
    if goal is not None and goal.strip():
        patch["lead_goal"] = goal.strip()[:600]
    updated = storage.update_conversation(conversation_id, metadata=patch)
    return {"conversation": updated, "lead": get_lead_status(conversation_id)}


async def spawn_lead_child(
    lead_id: str,
    *,
    title: str,
    brief: str,
    runtime_kind: str = "native",
    engine_id: str = "primary",
    model: str = "",
    effort: str = "high",
    permission_mode: str = "workspace",
    isolated: bool = False,
    auto_run: bool = True,
) -> dict[str, Any]:
    lead = storage.get_conversation(lead_id)
    if not lead:
        raise LookupError("找不到统帅主会话。")
    clean_title = (title or "子智能体任务").strip()[:120]
    clean_brief = (brief or "").strip()
    if auto_run and not clean_brief:
        raise ValueError("派发子线程执行时必须提供明确的任务简报（brief）。")

    # Ensure parent is marked as a Lead conversation
    if not (lead.get("metadata") or {}).get("is_lead"):
        storage.update_conversation(lead_id, metadata={"is_lead": True})

    rk = "cli" if runtime_kind == "cli" else "native"
    child_meta: dict[str, Any] = {
        "parent_lead_id": lead_id,
        "parent_lead_title": lead["title"],
        "isolated": bool(isolated),
        "runtime_kind": rk,
        "cli_agent_id": engine_id if rk == "cli" else "",
        "model_profile_id": engine_id if rk == "native" and engine_id != "primary" else "",
        "role_label": clean_title,
    }
    prefix = "盲审 · " if isolated else "子线程 · "
    full_title = clean_title if clean_title.startswith(("盲审", "子线程")) else f"{prefix}{clean_title}"

    child = storage.create_conversation(
        project_id=lead.get("project_id") or "default",
        title=full_title,
        workspace_mode="focused",
        workflow_mode=lead.get("workflow_mode") or "auto_pilot",
        execution_style="task",
        topology="single",
        compute_target=lead.get("compute_target") or "cpu",
        model=model if rk == "native" else "",
        metadata=child_meta,
    )

    run_info: dict[str, Any] | None = None
    if auto_run and clean_brief:
        header = (
            f"【独立盲审子任务（来自统帅线程：{lead['title']}）】\n"
            if isolated
            else f"【统帅派发子任务（父线程：{lead['title']}）】\n"
        )
        mode_params = _build_engine_mode_params(
            runtime_kind=rk,
            engine_id=engine_id,
            model=model,
            effort=effort,
            permission_mode=permission_mode,
            isolated=isolated,
        )
        run_info = await execute_conversation_turn(
            conversation_id=child["id"],
            user_text=f"{header}{clean_brief}",
            mode_params=mode_params,
        )
        child = storage.get_conversation(child["id"]) or child

    return {
        "child": child,
        "run_id": (run_info or {}).get("run_id"),
        "lead": get_lead_status(lead_id),
    }


def get_lead_status(lead_id: str) -> dict[str, Any]:
    lead = storage.get_conversation(lead_id)
    if not lead:
        raise LookupError("找不到该会话。")
    all_convs = storage.list_conversations(project_id=lead.get("project_id") or "default")
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    now = time.time()

    children: list[dict[str, Any]] = []
    needs_you: list[dict[str, Any]] = []
    working: list[dict[str, Any]] = []
    finished: list[dict[str, Any]] = []

    for c in all_convs:
        meta = c.get("metadata") or {}
        if meta.get("parent_lead_id") != lead_id:
            continue
        cid = c["id"]
        run = active_runs.get(cid)
        rk = str(meta.get("runtime_kind") or "native")
        eid = str(meta.get("cli_agent_id") or meta.get("model_profile_id") or "primary")
        agent_label = (run.agent_label if run and run.agent_label else _resolve_agent_label(rk, eid, c.get("model") or ""))
        approvals = event_bus.pending_approvals(cid) if run else []
        state = "needs_you" if approvals else ("working" if run else "finished")
        summary = _last_assistant_excerpt(cid, 240)
        if run and not summary:
            for p in reversed(run.parts):
                if p.get("type") in {"text", "reasoning", "cli_run", "tool"}:
                    summary = str(p.get("text") or p.get("output") or p.get("name") or "")[:180]
                    if summary:
                        break
        entry = {
            "conversation_id": cid,
            "title": c["title"],
            "role_label": str(meta.get("role_label") or c["title"]),
            "isolated": bool(meta.get("isolated")),
            "runtime_kind": rk,
            "engine_id": eid,
            "agent_label": agent_label,
            "state": state,
            "status": c.get("status") or "idle",
            "elapsed_s": max(0, int(now - run.started_at)) if run else 0,
            "approvals": approvals,
            "last_summary": summary,
            "updated_at": c["updated_at"],
        }
        children.append(entry)
        if state == "needs_you":
            needs_you.append(entry)
        elif state == "working":
            working.append(entry)
        else:
            finished.append(entry)

    # Render Alma-style <lead-report> digest
    lines = [
        f"<lead-report lead=\"{lead['title']}\" total=\"{len(children)}\" working=\"{len(working)}\" needs_you=\"{len(needs_you)}\" finished=\"{len(finished)}\">"
    ]
    if needs_you:
        lines.append("## 待你审批 / 决策")
        for it in needs_you:
            lines.append(f"- **{it['title']}** ({it['agent_label']})：等待确认 {len(it['approvals'])} 项操作")
    if working:
        lines.append("## 并行执行中")
        for it in working:
            tag = " [盲审隔离]" if it["isolated"] else ""
            lines.append(f"- **{it['title']}**{tag} ({it['agent_label']} · {it['elapsed_s']}s)：{it['last_summary'] or '执行中…'}")
    if finished:
        lines.append("## 已回报成果")
        for it in finished:
            tag = " [盲审隔离]" if it["isolated"] else ""
            lines.append(f"- **{it['title']}**{tag} ({it['agent_label']})：{it['last_summary'] or '已完成（无正文摘要）'}")
    if not children:
        lines.append("尚无派发子线程。点击「派发子智能体 / 盲审评审」即可并发协作。")
    lines.append("</lead-report>")

    lead_meta = lead.get("metadata") or {}
    return {
        "lead_id": lead_id,
        "is_lead": bool(lead_meta.get("is_lead")) or len(children) > 0,
        "lead_goal": str(lead_meta.get("lead_goal") or ""),
        "counts": {
            "total": len(children),
            "needs_you": len(needs_you),
            "working": len(working),
            "finished": len(finished),
        },
        "children": children,
        "report_markdown": "\n".join(lines),
    }


# ---- 2. Cross-Agent Handoff (Alma `/handoff` adapted for ProbeLab) ----

async def handoff_conversation(
    source_id: str,
    *,
    target_runtime_kind: str = "native",
    target_engine_id: str = "primary",
    target_model: str = "",
    target_effort: str = "high",
    permission_mode: str = "workspace",
    note: str = "",
    isolated: bool = False,
    auto_run: bool = False,
) -> dict[str, Any]:
    src = storage.get_conversation(source_id)
    if not src:
        raise LookupError("找不到待交接的源会话。")
    msgs = storage.list_messages(source_id)
    rk = "cli" if target_runtime_kind == "cli" else "native"
    target_label = _resolve_agent_label(rk, target_engine_id, target_model)

    # Synthesize compact structured handoff brief
    digest_lines: list[str] = []
    if not isolated:
        for m in msgs[-8:]:
            role = "用户" if m["role"] == "user" else "智能体"
            body = " ".join(str(m.get("content") or "").split())[:360]
            if body:
                digest_lines.append(f"- [{role}] {body}")
    handoff_parts = [
        f"【跨智能体任务交接 (Handoff → {target_label})】",
        f"- 来源会话：{src['title']} (`probelab://thread/{source_id}`)",
        f"- 源工作区路径：`{src['cwd']}`",
        f"- 隔离模式：{'独立盲审隔离 (--isolated)' if isolated else '继承源会话关键摘要'}",
    ]
    if digest_lines:
        handoff_parts.append("\n### 交接前关键进展\n" + "\n".join(digest_lines))
    if note.strip():
        handoff_parts.append(f"\n### 接力任务指令\n{note.strip()}")
    else:
        handoff_parts.append("\n### 接力任务指令\n请基于以上交接上下文继续推进研究、验证并输出完整交付产物。")
    handoff_prompt = "\n".join(handoff_parts)

    new_title = f"交接→{target_label.split(' ')[0]} · {src['title'][:36]}"
    target_conv = storage.create_conversation(
        project_id=src.get("project_id") or "default",
        title=new_title,
        workspace_mode="focused",
        workflow_mode=src.get("workflow_mode") or "auto_pilot",
        execution_style="task",
        topology="single",
        compute_target=src.get("compute_target") or "cpu",
        model=target_model if rk == "native" else "",
        metadata={
            "handoff_from_id": source_id,
            "handoff_from_title": src["title"],
            "isolated": bool(isolated),
            "runtime_kind": rk,
            "cli_agent_id": target_engine_id if rk == "cli" else "",
            "model_profile_id": target_engine_id if rk == "native" and target_engine_id != "primary" else "",
        },
    )

    run_id = None
    if auto_run:
        mode_params = _build_engine_mode_params(
            runtime_kind=rk,
            engine_id=target_engine_id,
            model=target_model,
            effort=target_effort,
            permission_mode=permission_mode,
            isolated=isolated,
        )
        res = await execute_conversation_turn(
            conversation_id=target_conv["id"],
            user_text=handoff_prompt,
            mode_params=mode_params,
        )
        run_id = res.get("run_id")
        target_conv = storage.get_conversation(target_conv["id"]) or target_conv

    return {
        "conversation": target_conv,
        "handoff_prompt": handoff_prompt,
        "target_label": target_label,
        "run_id": run_id,
    }


# ---- 3. Research Board Kanban (Unified Plan-Linked Gates, Bound Independent Runs & Concurrency) ----

def _is_bound_card_active_run(card: dict[str, Any], run: Any) -> bool:
    if run is None:
        return False
    rid = str(card.get("active_run_id") or "").strip()
    if not rid or str(getattr(run, "run_id", "") or "") != rid:
        return False
    mid = str(card.get("active_assistant_message_id") or "").strip()
    if mid and str(getattr(run, "assistant_message_id", "") or "") != mid:
        return False
    return True


def _map_plan_block_to_column(status: str) -> str:
    if status == "passed":
        return "done"
    if status == "running":
        return "doing"
    if status == "in_review":
        return "review"
    return "todo"


def _format_card_failure(status: str, error_detail: str = "", *, empty_content: bool = False) -> str:
    if empty_content:
        return "本轮执行返回空回复，未进入审阅，请检查后重试。"
    if status == "stopped":
        return "本轮执行已停止，已保留原有记录，可手动重试。"
    if status == "needs_api_key":
        return "对话模型尚未配置密钥或本地端点，请先配置后再重试。"
    if status == "missing_record":
        return "未找到本次执行绑定的回复记录，不可自动进入审阅，请重新执行。"
    if status == "interrupted":
        return "本轮执行因服务重启或异常中断，未落盘完整终态，可检查原会话或手动重试。"
    suffix = f"：{error_detail}" if error_detail else ""
    return f"本轮执行失败{suffix}，可重试。"


def _reconcile_independent_card(
    card: dict[str, Any],
    *,
    active_runs: dict[str, Any],
    now: float,
) -> tuple[dict[str, Any], bool, int, list[dict[str, Any]]]:
    """Reconcile a manual or gathered board card strictly against its bound (run_id, assistant_message_id)."""
    c = dict(card)
    cid = str(c.get("conversation_id") or "")
    card_id = c["id"]
    run = active_runs.get(cid) if cid else None

    with _BOARD_LOCK:
        is_launching = card_id in _LAUNCHING_CARDS
    if is_launching:
        return c, True, 0, []

    if _is_bound_card_active_run(c, run):
        approvals = event_bus.pending_approvals(cid) if run else []
        elapsed_s = max(0, int(now - float(getattr(run, "started_at", now) or now)))
        if c["column_status"] != "doing":
            updated = storage.update_board_card(card_id, column_status="doing")
            if updated:
                c.update(updated)
        return c, True, elapsed_s, approvals

    # Reconcile a card that was marked launching/running with bound message ID once its run disappears
    bound_msg_id = str(c.get("active_assistant_message_id") or "").strip()
    if c.get("last_run_status") in {"launching", "running"} or (c.get("column_status") == "doing" and bound_msg_id):
        bound_msg = storage.get_message(bound_msg_id) if bound_msg_id else None
        if not bound_msg or bound_msg.get("conversation_id") != cid or bound_msg.get("role") != "assistant":
            next_col = c.get("pre_run_status") if c.get("pre_run_status") in {"todo", "review"} else "todo"
            updated = storage.update_board_card(
                card_id,
                column_status=next_col,
                active_run_id="",
                active_assistant_message_id="",
                last_run_status="missing_record",
                last_run_error=_format_card_failure("missing_record"),
            )
            if updated:
                c.update(updated)
            dispatch_guard.release_lease(dispatch_guard.board_card_lease_key(card_id))
            return c, False, 0, []

        meta = bound_msg.get("metadata") or {}
        msg_status = str(meta.get("status") or "").strip()
        content = str(bound_msg.get("content") or "").strip()
        if msg_status == "completed" and content:
            excerpt = " ".join(content.split())[:300]
            updated = storage.update_board_card(
                card_id,
                column_status="review",
                last_summary=excerpt,
                completed_message_id=bound_msg["id"],
                active_run_id="",
                active_assistant_message_id="",
                last_run_status="completed",
                last_run_error="",
            )
            if updated:
                c.update(updated)
        else:
            resolved_st = "interrupted" if msg_status == "running" else (msg_status or "failed")
            if msg_status == "completed" and not content:
                resolved_st = "failed"
            next_col = c.get("pre_run_status") if c.get("pre_run_status") in {"todo", "review"} else "todo"
            updated = storage.update_board_card(
                card_id,
                column_status=next_col,
                active_run_id="",
                active_assistant_message_id="",
                last_run_status=resolved_st,
                last_run_error=_format_card_failure(
                    resolved_st,
                    str(meta.get("error") or content[:180]).strip(),
                    empty_content=(msg_status == "completed" and not content),
                ),
            )
            if updated:
                c.update(updated)
        dispatch_guard.release_lease(dispatch_guard.board_card_lease_key(card_id))
        return c, False, 0, []

    # Legacy unbound card stuck in 'doing' with no active_assistant_message_id: never steal random reply!
    if c.get("column_status") == "doing" and not bound_msg_id:
        if run is not None:
            approvals = event_bus.pending_approvals(cid)
            return c, True, max(0, int(now - float(getattr(run, "started_at", now) or now))), approvals
        updated = storage.update_board_card(
            card_id,
            column_status="todo",
            last_run_status="interrupted",
            last_run_error="旧版运行记录未绑定终态消息，请查看原会话或手动重试。",
        )
        if updated:
            c.update(updated)
    return c, False, 0, []


def _enrich_and_sync_board(board: dict[str, Any]) -> dict[str, Any]:
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    now = time.time()
    project_id = board["project_id"]
    concurrency = dispatch_guard.get_project_concurrency(project_id, max_parallel=board.get("max_parallel"))
    available_slots = int(concurrency["available_slots"])
    max_parallel = int(concurrency["max_parallel"])
    active_count = int(concurrency["active_count"])

    plan_cache: dict[str, dict[str, Any] | None] = {}
    enriched_cards: list[dict[str, Any]] = []
    counts = {"todo": 0, "doing": 0, "review": 0, "done": 0}
    ready_count = 0

    for raw_card in board.get("cards") or []:
        c = dict(raw_card)
        sk = str(c.get("source_kind") or "manual")

        if sk == "plan_block":
            pid = str(c.get("plan_id") or "")
            bid = str(c.get("plan_block_id") or "")
            if pid not in plan_cache:
                try:
                    plan_cache[pid] = plan_weave.get_plan_synced(pid) if pid else None
                except LookupError:
                    plan_cache[pid] = None
            plan = plan_cache[pid]

            source_state = "synced"
            plan_title = plan["title"] if plan else ""
            plan_cur_ver = int(plan["version"]) if plan else 0
            depends_on_items: list[dict[str, Any]] = []
            running = False
            approvals: list[dict[str, Any]] = []
            elapsed_s = 0
            review_cycles = 0
            max_review_cycles = 2
            is_plan_verified = False

            if not plan:
                source_state = "missing_plan"
                exec_state = "stopped"
                can_run = False
                run_reason = "原实验方案已删除或不存在，禁止继续执行或审阅。"
                can_review = False
                review_reason = run_reason
                next_step = "返回方案编排确认原方案状态，或移除此失效卡片。"
            elif plan.get("project_id") != project_id:
                source_state = "cross_project_mismatch"
                exec_state = "stopped"
                can_run = False
                run_reason = "卡片关联方案不属于当前项目，禁止跨项目执行或审阅。"
                can_review = False
                review_reason = run_reason
                next_step = "仅允许在同一项目内关联和执行方案卡片。"
            else:
                blocks_by_id = {b["id"]: b for b in (plan.get("blocks") or [])}
                blk = blocks_by_id.get(bid)
                if not blk:
                    source_state = "missing_block"
                    exec_state = "stopped"
                    can_run = False
                    run_reason = "原方案中已不存在该任务块，禁止继续执行或审阅。"
                    can_review = False
                    review_reason = run_reason
                    next_step = "请在方案编排重新导出同步看板。"
                else:
                    for dep_id in (blk.get("depends_on") or []):
                        dep_blk = blocks_by_id.get(dep_id)
                        depends_on_items.append(
                            {
                                "id": dep_id,
                                "title": dep_blk["title"] if dep_blk else f"未知前置块 ({dep_id})",
                                "status": dep_blk.get("status", "missing") if dep_blk else "missing",
                                "passed": bool(dep_blk and dep_blk.get("status") == "passed"),
                            }
                        )
                    review_cycles = int(blk.get("review_cycles") or 0)
                    max_review_cycles = int(blk.get("max_review_cycles") or 2)
                    blk_status = str(blk.get("status") or "pending")
                    mapped_col = _map_plan_block_to_column(blk_status)
                    blk_cid = str(blk.get("conversation_id") or "")
                    blk_summary = str(blk.get("result_summary") or "")
                    blk_err = str(blk.get("last_run_error") or "")
                    blk_lrs = str(blk.get("last_run_status") or "")
                    blk_rnotes = str(blk.get("review_notes") or "")

                    # Keep persisted board card columns & excerpts synchronized with authoritative Plan Weave
                    sync_patch: dict[str, Any] = {}
                    if c["column_status"] != mapped_col:
                        sync_patch["column_status"] = mapped_col
                    if c.get("conversation_id", "") != blk_cid:
                        sync_patch["conversation_id"] = blk_cid
                    if c.get("last_summary", "") != blk_summary:
                        sync_patch["last_summary"] = blk_summary
                    if c.get("last_run_error", "") != blk_err:
                        sync_patch["last_run_error"] = blk_err
                    if c.get("last_run_status", "") != blk_lrs:
                        sync_patch["last_run_status"] = blk_lrs
                    if c.get("review_notes", "") != blk_rnotes:
                        sync_patch["review_notes"] = blk_rnotes
                    if sync_patch:
                        updated = storage.update_board_card(c["id"], **sync_patch)
                        if updated:
                            c.update(updated)

                    run = active_runs.get(blk_cid) if blk_cid else None
                    running = bool(blk.get("running"))
                    if running and run:
                        approvals = event_bus.pending_approvals(blk_cid)
                        elapsed_s = max(0, int(now - float(getattr(run, "started_at", now) or now)))

                    if int(c.get("plan_version") or 0) != plan_cur_ver:
                        source_state = "stale_version"
                        exec_state = "stopped"
                        can_run = False
                        run_reason = f"原方案已更新至 v{plan_cur_ver}（本卡导出自 v{c.get('plan_version') or 0}），请先在方案编排重新导出同步。"
                        can_review = False
                        review_reason = run_reason
                        next_step = f"回到方案编排点击「导出至科研看板」同步至 v{plan_cur_ver}。"
                    else:
                        is_plan_verified = blk_status == "passed"
                        if running or blk_status == "running":
                            exec_state = "running"
                            next_step = "正在执行，完成后将自动落入「审阅」等待人工核验。"
                        elif blk_status == "passed":
                            exec_state = "passed"
                            next_step = "已通过方案审阅门控，下游依赖已自动解锁。"
                        elif blk_status == "in_review":
                            exec_state = "waiting_review"
                            next_step = "请回看执行证据后点击「审阅通过」或填写意见「打回返工」。"
                        elif blk_status == "blocked":
                            exec_state = "stopped"
                            next_step = f"已达最大返工次数（{review_cycles}/{max_review_cycles}）并停止，请回到方案编排调整方案。"
                        elif blk_status == "pending":
                            exec_state = "waiting_deps"
                            unmet_titles = [d["title"] for d in depends_on_items if not d["passed"]]
                            next_step = f"等待前置条件通过：{'、'.join(unmet_titles) or '前置任务块'}。"
                        elif blk_status == "rework":
                            exec_state = "retryable"
                            next_step = "按审阅意见修正后点击「重试执行」。"
                        elif blk_err:
                            exec_state = "retryable"
                            next_step = "上次执行未完成，排查失败原因后可点击「重试执行」。"
                        else:
                            exec_state = "ready"
                            next_step = "前置条件已满足，可点击「启动执行」或通过「运行就绪任务」确认派发。"

                        can_run = bool(blk.get("can_execute"))
                        run_reason = str(blk.get("execute_disabled_reason") or "")
                        if not can_run and blk_status == "pending":
                            unmet_titles = [d["title"] for d in depends_on_items if not d["passed"]]
                            if unmet_titles:
                                run_reason = f"前置条件未通过：{'、'.join(unmet_titles)}，暂不可启动。"
                        if can_run and available_slots <= 0:
                            can_run = False
                            run_reason = f"同项目并发已达上限（{active_count}/{max_parallel}），请等待运行中任务结束。"
                        can_review = bool(blk.get("can_review"))
                        review_reason = str(blk.get("review_disabled_reason") or "")

            c["source_label"] = (
                f"方案已过期 v{c.get('plan_version') or 0}→v{plan_cur_ver}"
                if source_state == "stale_version"
                else (
                    "原方案缺失"
                    if source_state in {"missing_plan", "missing_block"}
                    else ("跨项目冲突" if source_state == "cross_project_mismatch" else f"方案 v{c.get('plan_version') or 1}")
                )
            )
            c["source_state"] = source_state
            c["plan_title"] = plan_title
            c["plan_current_version"] = plan_cur_ver
            c["is_plan_verified"] = is_plan_verified
            c["depends_on_items"] = depends_on_items
            c["execution_state"] = exec_state
            c["can_run"] = can_run
            c["run_disabled_reason"] = run_reason
            c["can_review"] = can_review
            c["review_disabled_reason"] = review_reason
            c["can_move_manually"] = False
            c["review_cycles"] = review_cycles
            c["max_review_cycles"] = max_review_cycles
            c["next_step"] = next_step
        else:
            c, running, elapsed_s, approvals = _reconcile_independent_card(c, active_runs=active_runs, now=now)
            col = c["column_status"]
            lrs = str(c.get("last_run_status") or "")
            lerr = str(c.get("last_run_error") or "")

            if running or col == "doing":
                exec_state = "running"
                can_run = False
                run_reason = "该卡片正在执行中，请勿重复启动。"
                can_review = False
                review_reason = "执行完成后才可审阅。"
                next_step = "正在执行中，完成后将进入审阅。"
            elif col == "review":
                exec_state = "waiting_review"
                can_run = False
                run_reason = "当前正等待研究者核验成果，请先接受完成或填写意见返工。"
                can_review = True
                review_reason = ""
                next_step = "回看执行证据后，可手工「接受完成」或填写意见「返工重跑」。"
            elif col == "done":
                exec_state = "done_manual"
                can_run = False
                run_reason = "已完成归档；如需重做请先放回待办。"
                can_review = False
                review_reason = "已归档完成。"
                next_step = "手工归档完成（不冒充方案门控通过）。"
            elif lrs == "stopped":
                exec_state = "stopped"
                can_run = available_slots > 0
                run_reason = "" if can_run else f"同项目并发已达上限（{active_count}/{max_parallel}），请等待运行中任务结束。"
                can_review = False
                review_reason = "任务已停止，需重新运行完成后再审阅。"
                next_step = "上次运行已停止，检查后可点击「重试执行」。"
            elif lrs in {"failed", "launch_failed", "needs_api_key", "interrupted", "missing_record"} or lerr:
                exec_state = "retryable"
                can_run = available_slots > 0
                run_reason = "" if can_run else f"同项目并发已达上限（{active_count}/{max_parallel}），请等待运行中任务结束。"
                can_review = False
                review_reason = "上次执行未正常完成，不可直接通过，请重试。"
                next_step = "查看失败原因并排查后点击「重试执行」。"
            else:
                exec_state = "ready"
                can_run = available_slots > 0
                run_reason = "" if can_run else f"同项目并发已达上限（{active_count}/{max_parallel}），请等待运行中任务结束。"
                can_review = False
                review_reason = "请先启动执行并等待完成。"
                next_step = "手工任务已就绪，可单卡启动或通过「运行就绪任务」确认派发。"

            c["source_label"] = "收拢会话（手工）" if sk == "gathered_thread" else "手工卡片"
            c["source_state"] = "manual"
            c["plan_title"] = ""
            c["plan_current_version"] = 0
            c["is_plan_verified"] = False
            c["depends_on_items"] = []
            c["execution_state"] = exec_state
            c["can_run"] = can_run
            c["run_disabled_reason"] = run_reason
            c["can_review"] = can_review
            c["review_disabled_reason"] = review_reason
            c["can_move_manually"] = not running
            c["review_cycles"] = 0
            c["max_review_cycles"] = 0
            c["next_step"] = next_step

        if c["can_run"]:
            ready_count += 1
        conv_id = str(c.get("conversation_id") or "")
        conv = storage.get_conversation(conv_id) if conv_id else None
        c["running"] = running
        c["needs_input"] = len(approvals) > 0
        c["approvals"] = approvals
        c["elapsed_s"] = elapsed_s
        c["conversation_title"] = conv["title"] if conv else ""
        c["agent_label"] = _resolve_agent_label(c["runtime_kind"], c["engine_id"], c.get("model") or "")
        counts[c["column_status"]] = counts.get(c["column_status"], 0) + 1
        enriched_cards.append(c)

    return {
        **board,
        "cards": enriched_cards,
        "counts": counts,
        "ready_count": ready_count,
        "concurrency": {
            "project_id": project_id,
            "max_parallel": max_parallel,
            "active_count": active_count,
            "available_slots": available_slots,
            "scope_note": concurrency["scope_note"],
        },
    }


def list_boards_synced(project_id: str | None = None) -> list[dict[str, Any]]:
    pid = project_hub.resolve_project_id(project_id, strict=False) if project_id and project_id != "all" else None
    boards = storage.list_boards(project_id=pid)
    if not boards and pid:
        default_b = storage.create_board(
            project_id=pid,
            title="主科研协作看板",
            description="把文献调研、实验验证、盲审批判与方案任务块拆成并行卡片，支持按项目并发管控与人工审阅。",
            max_parallel=dispatch_guard.DEFAULT_PROJECT_MAX_PARALLEL,
        )
        boards = [default_b]
    return [_enrich_and_sync_board(b) for b in boards]


def get_board_synced(board_id: str) -> dict[str, Any]:
    b = storage.get_board(board_id)
    if not b:
        raise LookupError("找不到该科研看板。")
    return _enrich_and_sync_board(b)


def create_board_card_guarded(board_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    board = storage.get_board(board_id)
    if not board:
        raise LookupError("找不到该科研看板。")
    conv_id = str(payload.get("conversation_id") or "").strip()
    if conv_id:
        conv = storage.get_conversation(conv_id)
        if not conv or conv.get("project_id") != board["project_id"]:
            raise ValueError("不能关联不存在或属于其他项目的会话。")
    card = storage.create_board_card(
        board_id=board_id,
        title=str(payload.get("title") or ""),
        brief=str(payload.get("brief") or ""),
        column_status=str(payload.get("column_status") or "todo"),
        runtime_kind=str(payload.get("runtime_kind") or "native"),
        engine_id=str(payload.get("engine_id") or "primary"),
        model=str(payload.get("model") or ""),
        effort=str(payload.get("effort") or "high"),
        isolated=bool(payload.get("isolated", False)),
        conversation_id=conv_id,
        source_kind="manual",
    )
    synced_board = get_board_synced(board_id)
    synced_card = next((c for c in synced_board["cards"] if c["id"] == card["id"]), card)
    return {"card": synced_card, "board": synced_board}


def update_board_card_guarded(card_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    card = storage.get_board_card(card_id)
    if not card:
        raise LookupError("找不到该任务卡片。")
    board = get_board_synced(card["board_id"])
    synced_card = next((c for c in board["cards"] if c["id"] == card_id), card)

    if card.get("source_kind") == "plan_block":
        forbidden = {"column_status", "source_kind", "plan_id", "plan_block_id", "plan_version", "depends_on", "requires_review"}
        if any(k in payload for k in forbidden):
            raise BoardStateConflictError(
                "方案关联卡片受 Plan Weave 依赖与人工审阅门控保护，不能通过普通修改或自由移列绕过；请使用启动执行或审阅通过/打回操作。"
            )
    else:
        if synced_card.get("running"):
            raise BoardStateConflictError("该任务卡片正在运行中，请等待运行结束后再修改状态。")
        if any(k in payload for k in {"source_kind", "plan_id", "plan_block_id", "plan_version"}):
            raise BoardStateConflictError("手工卡片不能直接伪造方案关联来源。")

    safe_fields = {
        k: v
        for k, v in payload.items()
        if k in {"title", "brief", "column_status", "runtime_kind", "engine_id", "model", "effort", "isolated", "last_summary", "order_index"}
    }
    updated = storage.update_board_card(card_id, **safe_fields)
    assert updated is not None
    refreshed = get_board_synced(updated["board_id"])
    final_card = next((c for c in refreshed["cards"] if c["id"] == card_id), updated)
    return {"card": final_card, "board": refreshed}


def _validate_plan_card_for_action(card: dict[str, Any], board: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    pid = str(card.get("plan_id") or "")
    bid = str(card.get("plan_block_id") or "")
    try:
        plan = plan_weave.get_plan_synced(pid) if pid else None
    except LookupError:
        plan = None
    if not plan:
        raise BoardStateConflictError("原实验方案已删除或不存在，禁止继续执行或审阅。")
    if plan.get("project_id") != board.get("project_id"):
        raise BoardStateConflictError("卡片关联方案不属于当前项目，禁止跨项目执行或审阅。")
    blk = next((b for b in (plan.get("blocks") or []) if b["id"] == bid), None)
    if not blk:
        raise BoardStateConflictError("原方案中已不存在该任务块，禁止继续执行或审阅。")
    if int(plan.get("version") or 1) != int(card.get("plan_version") or 0):
        raise BoardStateConflictError(
            f"原方案已更新至 v{plan['version']}（本卡片导出自 v{card.get('plan_version') or 0}），请先在方案编排重新导出同步后再执行。"
        )
    return plan, blk


async def _launch_independent_card_turn(
    *,
    card_id: str,
    user_text: str,
    permission_mode: str = "workspace",
    lease_already_reserved: bool = False,
) -> dict[str, Any]:
    lease_key = dispatch_guard.board_card_lease_key(card_id)
    reserved_here = False
    with _BOARD_LOCK:
        if card_id in _LAUNCHING_CARDS:
            raise BoardStateConflictError("该卡片正在启动中，请勿重复点击。")
        card = storage.get_board_card(card_id)
        if not card:
            raise LookupError("找不到该任务卡片。")
        board = storage.get_board(card["board_id"])
        if not board:
            raise LookupError("找不到卡片所属看板。")
        if card.get("source_kind") == "plan_block":
            raise BoardStateConflictError("方案关联卡片请通过方案门控接口执行。")

        synced = get_board_synced(board["id"])
        sc = next((x for x in synced["cards"] if x["id"] == card_id), card)
        if sc.get("running"):
            raise BoardStateConflictError("该任务卡片正在执行中，请勿重复启动。")

        cid = str(card.get("conversation_id") or "")
        if cid and event_bus.get_run(cid) is not None:
            raise BoardStateConflictError("该卡片关联会话已有运行中的任务，请等待其结束后再启动。")

        if not lease_already_reserved:
            try:
                dispatch_guard.reserve_slot(
                    board["project_id"],
                    lease_key,
                    max_parallel=board.get("max_parallel"),
                    board_id=board["id"],
                    card_id=card_id,
                )
                reserved_here = True
            except dispatch_guard.DispatchLimitConflictError as exc:
                raise BoardStateConflictError(str(exc)) from exc

        conv = storage.get_conversation(cid) if cid else None
        if conv and conv.get("project_id") != board["project_id"]:
            if reserved_here:
                dispatch_guard.release_lease(lease_key)
            raise BoardStateConflictError("卡片关联会话不属于当前项目，禁止跨项目执行。")
        if not conv:
            conv = storage.create_conversation(
                project_id=board["project_id"],
                title=f"{'盲审 · ' if card['isolated'] else ''}{card['title']}",
                workspace_mode="focused",
                workflow_mode="auto_pilot",
                execution_style="task",
                topology="single",
                model=card["model"] if card["runtime_kind"] == "native" else "",
                metadata={
                    "board_id": board["id"],
                    "board_card_id": card["id"],
                    "isolated": bool(card["isolated"]),
                    "runtime_kind": card["runtime_kind"],
                    "cli_agent_id": card["engine_id"] if card["runtime_kind"] == "cli" else "",
                },
            )
            cid = conv["id"]

        prev_col = card["column_status"] if card["column_status"] in {"todo", "review"} else "todo"
        _LAUNCHING_CARDS.add(card_id)
        storage.update_board_card(
            card_id,
            conversation_id=cid,
            pre_run_status=prev_col,
            column_status="doing",
            active_run_id="",
            active_assistant_message_id="",
            completed_message_id="",
            last_run_status="launching",
            last_run_error="",
        )

    mode_params = _build_engine_mode_params(
        runtime_kind=card["runtime_kind"],
        engine_id=card["engine_id"],
        model=card["model"],
        effort=card["effort"],
        permission_mode=permission_mode,
        isolated=bool(card["isolated"]),
    )
    try:
        try:
            run_res = await execute_conversation_turn(
                conversation_id=cid,
                user_text=user_text,
                mode_params=mode_params,
            )
        except Exception as exc:
            err_msg = str(exc).strip() or type(exc).__name__
            with _BOARD_LOCK:
                _LAUNCHING_CARDS.discard(card_id)
                dispatch_guard.release_lease(lease_key)
                storage.update_board_card(
                    card_id,
                    column_status=prev_col,
                    active_run_id="",
                    active_assistant_message_id="",
                    last_run_status="launch_failed",
                    last_run_error=f"启动执行异常：{err_msg}，已恢复为可重试状态。",
                )
            if isinstance(exc, ValueError):
                raise
            raise BoardLaunchError(f"启动卡片任务失败：{err_msg}") from exc

        run_id = str((run_res or {}).get("run_id") or "").strip()
        asst_msg = (run_res or {}).get("assistant_message")
        asst_msg_id = str(asst_msg.get("id") or "").strip() if isinstance(asst_msg, dict) else ""

        with _BOARD_LOCK:
            if not run_id or not asst_msg_id:
                err_msg = "启动未产生有效运行记录（缺少 run_id 或 assistant_message.id），已恢复为可重试状态。"
                _LAUNCHING_CARDS.discard(card_id)
                dispatch_guard.release_lease(lease_key)
                storage.update_board_card(
                    card_id,
                    column_status=prev_col,
                    active_run_id="",
                    active_assistant_message_id="",
                    last_run_status="missing_record",
                    last_run_error=err_msg,
                )
                raise ValueError(err_msg)

            storage.update_board_card(
                card_id,
                active_run_id=run_id,
                active_assistant_message_id=asst_msg_id,
                last_run_status="running",
                last_run_error="",
            )
            dispatch_guard.activate_lease(
                lease_key,
                project_id=board["project_id"],
                conversation_id=cid,
                run_id=run_id,
                assistant_message_id=asst_msg_id,
                board_id=board["id"],
                card_id=card_id,
            )
            _LAUNCHING_CARDS.discard(card_id)

        refreshed = get_board_synced(board["id"])
        final_card = next((x for x in refreshed["cards"] if x["id"] == card_id), card)
        return {
            "card": final_card,
            "board": refreshed,
            "run_id": run_id,
            "conversation_id": cid,
        }
    finally:
        with _BOARD_LOCK:
            if card_id in _LAUNCHING_CARDS:
                _LAUNCHING_CARDS.discard(card_id)
                if reserved_here or lease_already_reserved:
                    dispatch_guard.release_lease(lease_key)


async def run_board_card(
    card_id: str,
    *,
    extra_note: str = "",
    permission_mode: str = "workspace",
    lease_already_reserved: bool = False,
) -> dict[str, Any]:
    card = storage.get_board_card(card_id)
    if not card:
        raise LookupError("找不到该任务卡片。")
    board = storage.get_board(card["board_id"])
    if not board:
        raise LookupError("找不到卡片所属看板。")

    if card.get("source_kind") == "plan_block":
        plan, blk = _validate_plan_card_for_action(card, board)
        try:
            res = await plan_weave.execute_plan_block(
                plan["id"],
                blk["id"],
                permission_mode=permission_mode,
                max_parallel=board.get("max_parallel"),
                lease_already_reserved=lease_already_reserved,
            )
        except plan_weave.PlanStateConflictError as exc:
            raise BoardStateConflictError(str(exc)) from exc
        refreshed = get_board_synced(board["id"])
        final_card = next((x for x in refreshed["cards"] if x["id"] == card_id), card)
        return {
            "card": final_card,
            "board": refreshed,
            "plan": res["plan"],
            "run_id": res.get("run_id"),
            "conversation_id": res.get("conversation_id") or "",
        }

    prompt_lines = [
        f"【科研看板任务 · {board['title']}】",
        f"任务标题：{card['title']}",
        f"任务简报：{card['brief'] or card['title']}",
    ]
    if extra_note.strip():
        prompt_lines.append(f"补充要求：{extra_note.strip()}")
    return await _launch_independent_card_turn(
        card_id=card_id,
        user_text="\n".join(prompt_lines),
        permission_mode=permission_mode,
        lease_already_reserved=lease_already_reserved,
    )


def review_board_card(
    card_id: str,
    *,
    passed: bool,
    notes: str = "",
) -> dict[str, Any]:
    """Explicit board review gate: plan_block cards delegate atomically to Plan Weave."""
    card = storage.get_board_card(card_id)
    if not card:
        raise LookupError("找不到该任务卡片。")
    board = storage.get_board(card["board_id"])
    if not board:
        raise LookupError("找不到卡片所属看板。")

    if card.get("source_kind") == "plan_block":
        plan, blk = _validate_plan_card_for_action(card, board)
        try:
            res = plan_weave.review_plan_block(plan["id"], blk["id"], passed=passed, notes=notes)
        except plan_weave.PlanStateConflictError as exc:
            raise BoardStateConflictError(str(exc)) from exc
        refreshed = get_board_synced(board["id"])
        final_card = next((x for x in refreshed["cards"] if x["id"] == card_id), card)
        return {"card": final_card, "board": refreshed, "plan": res["plan"]}

    synced = get_board_synced(board["id"])
    sc = next((x for x in synced["cards"] if x["id"] == card_id), card)
    if sc.get("running"):
        raise BoardStateConflictError("该卡片仍在执行中，完成后才可审阅。")
    if sc.get("column_status") != "review":
        raise BoardStateConflictError("仅处于审阅列的卡片可提交审阅裁定。")

    clean_notes = (notes or "").strip()
    if passed:
        storage.update_board_card(
            card_id,
            column_status="done",
            review_notes=clean_notes or "手工核验完成（不计入方案门控通过）。",
        )
    else:
        storage.update_board_card(
            card_id,
            column_status="todo",
            completed_message_id="",
            review_notes=clean_notes or "打回返工，请补充证据后重试。",
        )
    refreshed = get_board_synced(board["id"])
    final_card = next((x for x in refreshed["cards"] if x["id"] == card_id), card)
    return {"card": final_card, "board": refreshed}


async def send_card_feedback(card_id: str, feedback: str) -> dict[str, Any]:
    fb = (feedback or "").strip()
    if not fb:
        raise ValueError("请输入返工反馈意见。")
    card = storage.get_board_card(card_id)
    if not card:
        raise LookupError("找不到该任务卡片。")
    if card.get("source_kind") == "plan_block":
        raise BoardStateConflictError(
            "方案关联卡片受 Plan Weave 审阅门控保护，请先点击「打回返工」记录意见，再重新启动执行。"
        )
    storage.update_board_card(card_id, review_notes=fb)
    if not card.get("conversation_id") or not storage.get_conversation(card["conversation_id"]):
        return await run_board_card(card_id, extra_note=fb)
    return await _launch_independent_card_turn(
        card_id=card_id,
        user_text=f"【审阅返工反馈】\n{fb}",
        permission_mode="workspace",
    )


def preview_ready_board_cards(board_id: str) -> dict[str, Any]:
    """Read-only preview of ready tasks, deferred tasks, skip reasons, and project concurrency cap."""
    board = get_board_synced(board_id)
    conc = board["concurrency"]
    available = int(conc["available_slots"])
    planned: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for c in board["cards"]:
        base = {
            "card_id": c["id"],
            "title": c["title"],
            "source_kind": c["source_kind"],
            "source_label": c["source_label"],
            "isolated": bool(c.get("isolated")),
            "agent_label": c.get("agent_label") or c.get("engine_id"),
            "execution_state": c.get("execution_state"),
            "plan_id": c.get("plan_id") or "",
            "plan_block_id": c.get("plan_block_id") or "",
            "plan_version": int(c.get("plan_version") or 0),
        }
        # Ready candidate check ignoring current slot cap so we can clearly distinguish planned vs deferred!
        is_structurally_ready = False
        skip_reason = ""
        if c["source_kind"] == "plan_block":
            if c["source_state"] != "synced":
                skip_reason = c.get("run_disabled_reason") or "来源方案状态不可执行。"
            elif c["execution_state"] in {"ready", "retryable"}:
                is_structurally_ready = True
            else:
                skip_reason = c.get("run_disabled_reason") or c.get("next_step") or "当前状态不可派发。"
        else:
            if c["execution_state"] in {"ready", "retryable"}:
                is_structurally_ready = True
            else:
                skip_reason = c.get("run_disabled_reason") or c.get("next_step") or "当前状态不可派发。"

        if is_structurally_ready:
            if len(planned) < available:
                planned.append(base)
            else:
                deferred.append(
                    {
                        **base,
                        "reason": f"超出当前同项目并发上限（{conc['max_parallel']}），将保留待办等待你下一次手动确认运行。",
                    }
                )
        else:
            skipped.append({**base, "reason": skip_reason})

    return {
        "board_id": board["id"],
        "project_id": board["project_id"],
        "max_parallel": conc["max_parallel"],
        "active_count": conc["active_count"],
        "available_slots": available,
        "planned_cards": planned,
        "planned_card_ids": [x["card_id"] for x in planned],
        "deferred_cards": deferred,
        "skipped_cards": skipped,
        "scope_note": conc["scope_note"],
    }


async def run_ready_board_cards(
    board_id: str,
    *,
    card_ids: list[str],
    confirmed: bool = False,
    permission_mode: str = "workspace",
) -> dict[str, Any]:
    """Explicit user-confirmed batch dispatch respecting per-project concurrency leases without auto-requeue."""
    if not confirmed:
        raise ValueError("批量派发前必须先由研究者预览并显式确认（confirmed=true）。")
    cleaned_ids = [str(cid).strip() for cid in (card_ids or []) if str(cid).strip()]
    if not cleaned_ids:
        raise ValueError("请至少勾选一项就绪任务后再确认派发。")

    board = get_board_synced(board_id)
    by_id = {c["id"]: c for c in board["cards"]}
    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_req: set[str] = set()

    for cid in cleaned_ids:
        if cid in seen_req:
            continue
        seen_req.add(cid)
        c = by_id.get(cid)
        if not c:
            skipped.append({"card_id": cid, "title": cid, "reason": "看板中不存在该任务卡片。"})
            continue
        if c["source_kind"] == "plan_block":
            if c["source_state"] != "synced" or c["execution_state"] not in {"ready", "retryable"}:
                skipped.append(
                    {
                        "card_id": cid,
                        "title": c["title"],
                        "reason": c.get("run_disabled_reason") or "方案前置条件或状态不满足派发要求。",
                    }
                )
                continue
            lk = dispatch_guard.plan_block_lease_key(c["plan_id"], c["plan_block_id"])
            candidates.append(
                {
                    "lease_key": lk,
                    "board_id": board["id"],
                    "card_id": cid,
                    "title": c["title"],
                    "plan_id": c["plan_id"],
                    "block_id": c["plan_block_id"],
                }
            )
        else:
            if c["execution_state"] not in {"ready", "retryable"}:
                skipped.append(
                    {
                        "card_id": cid,
                        "title": c["title"],
                        "reason": c.get("run_disabled_reason") or "卡片当前状态不可派发。",
                    }
                )
                continue
            lk = dispatch_guard.board_card_lease_key(cid)
            candidates.append(
                {
                    "lease_key": lk,
                    "board_id": board["id"],
                    "card_id": cid,
                    "title": c["title"],
                    "plan_id": "",
                    "block_id": "",
                }
            )

    reserved, deferred_raw, already_active = dispatch_guard.reserve_batch_slots(
        board["project_id"],
        candidates,
        max_parallel=board.get("max_parallel"),
    )
    for item in already_active:
        skipped.append(
            {
                "card_id": item["card_id"],
                "title": item["title"],
                "reason": "该任务已在启动或执行中，已避免重复派发。",
            }
        )
    deferred = [
        {
            "card_id": item["card_id"],
            "title": item["title"],
            "reason": "超出当前同项目并发上限，等待你下一次手动确认运行。",
        }
        for item in deferred_raw
    ]

    async def _run_one(item: dict[str, Any]) -> dict[str, Any]:
        try:
            res = await run_board_card(
                item["card_id"],
                permission_mode=permission_mode,
                lease_already_reserved=True,
            )
            res_board = res.get("board") or {}
            res_card = next((x for x in (res_board.get("cards") or []) if x.get("id") == item["card_id"]), None)
            card_err = str((res_card or {}).get("last_run_error") or "").strip()
            if card_err and not (res_card or {}).get("running"):
                return {
                    "ok": False,
                    "card_id": item["card_id"],
                    "title": item["title"],
                    "run_id": res.get("run_id"),
                    "conversation_id": res.get("conversation_id") or "",
                    "error": card_err,
                }
            return {
                "ok": True,
                "card_id": item["card_id"],
                "title": item["title"],
                "run_id": res.get("run_id"),
                "conversation_id": res.get("conversation_id") or "",
            }
        except Exception as exc:
            dispatch_guard.release_lease(item["lease_key"])
            return {
                "ok": False,
                "card_id": item["card_id"],
                "title": item["title"],
                "error": str(exc).strip() or type(exc).__name__,
            }

    outcomes = await asyncio.gather(*(_run_one(it) for it in reserved)) if reserved else []
    started = [o for o in outcomes if o["ok"]]
    failed = [o for o in outcomes if not o["ok"]]
    refreshed = get_board_synced(board_id)
    return {
        "started": started,
        "failed": failed,
        "deferred": deferred,
        "skipped": skipped,
        "board": refreshed,
        "concurrency": refreshed["concurrency"],
    }


def gather_active_threads(board_id: str, limit: int = 12) -> dict[str, Any]:
    """Alma Board 'Gather' action: pull project threads not yet on the board into explicitly labeled manual cards."""
    board = storage.get_board(board_id)
    if not board:
        raise LookupError("找不到该科研看板。")
    existing_cids = {c["conversation_id"] for c in (board.get("cards") or []) if c.get("conversation_id")}
    convs = storage.list_conversations(project_id=board["project_id"])
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}

    added = 0
    for conv in convs:
        if added >= limit:
            break
        cid = conv["id"]
        meta = conv.get("metadata") or {}
        if cid in existing_cids or meta.get("thread_status") == "archived":
            continue
        live_run = active_runs.get(cid)
        excerpt = _last_assistant_excerpt(cid, 220)
        if live_run is not None:
            col = "doing"
        elif meta.get("thread_status") == "done":
            col = "done"
        elif excerpt:
            col = "review"
        else:
            col = "todo"
        rk = "cli" if meta.get("runtime_kind") == "cli" else "native"
        eid = str(meta.get("cli_agent_id") or meta.get("model_profile_id") or "primary")
        storage.create_board_card(
            board_id=board_id,
            title=conv["title"],
            brief=f"从会话收拢（{conv.get('workflow_mode', 'auto_pilot')}）",
            column_status=col,
            runtime_kind=rk,
            engine_id=eid,
            model=conv.get("model") or "",
            isolated=bool(meta.get("isolated")),
            conversation_id=cid,
            last_summary=excerpt,
            source_kind="gathered_thread",
            active_run_id=live_run.run_id if live_run else "",
            active_assistant_message_id=live_run.assistant_message_id if live_run else "",
            pre_run_status="todo" if live_run else "",
            last_run_status="running" if live_run else "",
        )
        added += 1

    return {"added_count": added, "board": get_board_synced(board_id)}
