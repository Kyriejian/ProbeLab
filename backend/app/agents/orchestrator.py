"""Round 5B: Alma-Inspired Multi-Agent Lead Orchestrator, Blind-Review Isolation,
Research Board Kanban, and Cross-Agent Handoff.

Keeps 100% compatibility with ProbeLab Native Agent, Multi-Model Pool, and local CLI Agents
(Claude Code / Codex / OpenCode / Pi / AGY / Custom).
"""
from __future__ import annotations

import time
from typing import Any

from .. import storage
from ..config import load_config
from ..sse.bus import event_bus
from . import cli_agents, project_hub
from .runtime import execute_conversation_turn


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


# ---- 3. Research Board Kanban (Alma `board` adapted for Scientific Research) ----

def _enrich_and_sync_board(board: dict[str, Any]) -> dict[str, Any]:
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    now = time.time()
    enriched_cards: list[dict[str, Any]] = []
    counts = {"todo": 0, "doing": 0, "review": 0, "done": 0}

    for card in board.get("cards") or []:
        c = dict(card)
        cid = c.get("conversation_id") or ""
        run = active_runs.get(cid) if cid else None
        running = run is not None
        approvals = event_bus.pending_approvals(cid) if run else []
        conv = storage.get_conversation(cid) if cid else None

        # Live auto-column sync just like Alma Board:
        # running -> doing; stopped after doing -> review with captured last_summary
        if running and c["column_status"] in {"todo", "review"}:
            updated = storage.update_board_card(c["id"], column_status="doing")
            if updated:
                c.update(updated)
        elif cid and not running and c["column_status"] == "doing":
            excerpt = _last_assistant_excerpt(cid, 240)
            updated = storage.update_board_card(
                c["id"],
                column_status="review",
                last_summary=excerpt or c.get("last_summary") or "执行已结束，等待审阅验收",
            )
            if updated:
                c.update(updated)

        c["running"] = running
        c["needs_input"] = len(approvals) > 0
        c["approvals"] = approvals
        c["elapsed_s"] = max(0, int(now - run.started_at)) if run else 0
        c["conversation_title"] = conv["title"] if conv else ""
        c["agent_label"] = _resolve_agent_label(c["runtime_kind"], c["engine_id"], c.get("model") or "")
        counts[c["column_status"]] = counts.get(c["column_status"], 0) + 1
        enriched_cards.append(c)

    return {**board, "cards": enriched_cards, "counts": counts}


def list_boards_synced(project_id: str | None = None) -> list[dict[str, Any]]:
    pid = project_hub.resolve_project_id(project_id, strict=False) if project_id and project_id != "all" else None
    boards = storage.list_boards(project_id=pid)
    if not boards and pid:
        # Auto-bootstrap a clean default board for the project on first visit
        default_b = storage.create_board(
            project_id=pid,
            title="主科研协作看板",
            description="把文献调研、实验验证、盲审批判与论文撰写拆成并行卡片，每张卡片绑定独立 Agent 线程。",
        )
        boards = [default_b]
    return [_enrich_and_sync_board(b) for b in boards]


def get_board_synced(board_id: str) -> dict[str, Any]:
    b = storage.get_board(board_id)
    if not b:
        raise LookupError("找不到该科研看板。")
    return _enrich_and_sync_board(b)


async def run_board_card(
    card_id: str,
    *,
    extra_note: str = "",
    permission_mode: str = "workspace",
) -> dict[str, Any]:
    card = storage.get_board_card(card_id)
    if not card:
        raise LookupError("找不到该任务卡片。")
    board = storage.get_board(card["board_id"])
    if not board:
        raise LookupError("找不到卡片所属看板。")

    cid = card.get("conversation_id") or ""
    conv = storage.get_conversation(cid) if cid else None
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

    storage.update_board_card(card_id, conversation_id=cid, column_status="doing")

    prompt_lines = [
        f"【科研看板任务 · {board['title']}】",
        f"任务标题：{card['title']}",
        f"任务简报：{card['brief'] or card['title']}",
    ]
    if extra_note.strip():
        prompt_lines.append(f"补充要求：{extra_note.strip()}")
    mode_params = _build_engine_mode_params(
        runtime_kind=card["runtime_kind"],
        engine_id=card["engine_id"],
        model=card["model"],
        effort=card["effort"],
        permission_mode=permission_mode,
        isolated=bool(card["isolated"]),
    )
    run_res = await execute_conversation_turn(
        conversation_id=cid,
        user_text="\n".join(prompt_lines),
        mode_params=mode_params,
    )
    return {
        "card": next((x for x in get_board_synced(board["id"])["cards"] if x["id"] == card_id), card),
        "board": get_board_synced(board["id"]),
        "run_id": run_res.get("run_id"),
        "conversation_id": cid,
    }


async def send_card_feedback(card_id: str, feedback: str) -> dict[str, Any]:
    fb = (feedback or "").strip()
    if not fb:
        raise ValueError("请输入返工反馈意见。")
    card = storage.get_board_card(card_id)
    if not card:
        raise LookupError("找不到该任务卡片。")
    if not card.get("conversation_id") or not storage.get_conversation(card["conversation_id"]):
        return await run_board_card(card_id, extra_note=fb)

    storage.update_board_card(card_id, column_status="doing")
    mode_params = _build_engine_mode_params(
        runtime_kind=card["runtime_kind"],
        engine_id=card["engine_id"],
        model=card["model"],
        effort=card["effort"],
        permission_mode="workspace",
        isolated=bool(card["isolated"]),
    )
    run_res = await execute_conversation_turn(
        conversation_id=card["conversation_id"],
        user_text=f"【审阅返工反馈】\n{fb}",
        mode_params=mode_params,
    )
    board = get_board_synced(card["board_id"])
    return {
        "card": next((x for x in board["cards"] if x["id"] == card_id), card),
        "board": board,
        "run_id": run_res.get("run_id"),
    }


def gather_active_threads(board_id: str, limit: int = 12) -> dict[str, Any]:
    """Alma Board 'Gather' action: pull project threads not yet on the board into cards."""
    board = storage.get_board(board_id)
    if not board:
        raise LookupError("找不到该科研看板。")
    existing_cids = {c["conversation_id"] for c in (board.get("cards") or []) if c.get("conversation_id")}
    convs = storage.list_conversations(project_id=board["project_id"])
    active_runs = {r.conversation_id for r in event_bus.list_runs()}

    added = 0
    for conv in convs:
        if added >= limit:
            break
        cid = conv["id"]
        meta = conv.get("metadata") or {}
        if cid in existing_cids or meta.get("thread_status") == "archived":
            continue
        is_running = cid in active_runs
        excerpt = _last_assistant_excerpt(cid, 220)
        if is_running:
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
        )
        added += 1

    return {"added_count": added, "board": get_board_synced(board_id)}
