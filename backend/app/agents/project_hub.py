"""Project-Level Research Pipeline & Knowledge Metabolism.

Unifies Brainstorm Studio, Literature Reviews, Experimental/CLI Runs, Figure Assets,
Paper Studio 2.0, and Submission Checklists into a single project lifecycle engine
with automatic cross-session epistemic memory (verified findings, literature cards,
failure lessons / negative constraints, and method decisions)."""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

from .. import crystals as crystals_mod
from .. import storage
from ..config import load_config, resolve_model_profile, resolve_tool_model
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url

PIPELINE_STAGES: list[dict[str, str]] = [
    {
        "id": "ideation",
        "order": "1",
        "title": "选题头脑风暴",
        "subtitle": "假说发散、审稿对抗与研究方向锁定",
        "target_view": "brainstorm",
    },
    {
        "id": "literature",
        "order": "2",
        "title": "文献综述",
        "subtitle": "公开数据库检索、文献证据卡与引文核验",
        "target_view": "focused",
    },
    {
        "id": "experiments",
        "order": "3",
        "title": "计算 / 实验验证",
        "subtitle": "Python / 终端 / CLI 智能体实验与失败教训沉淀",
        "target_view": "auto_discovery",
    },
    {
        "id": "figures",
        "order": "4",
        "title": "数据图资产",
        "subtitle": "实验数据图入库、原始 CSV 真相绑定与视觉读图",
        "target_view": "paper",
    },
    {
        "id": "manuscript",
        "order": "5",
        "title": "论文定稿",
        "subtitle": "图文联合 LaTeX 起草、独立审稿与数值一致核查",
        "target_view": "paper",
    },
    {
        "id": "submission",
        "order": "6",
        "title": "投稿清单",
        "subtitle": "双栏格式、BibTeX 零虚构、伦理局限与投稿包导出",
        "target_view": "paper",
    },
]

DEFAULT_SUBMISSION_CHECKLIST: list[dict[str, Any]] = [
    {
        "id": "anon_check",
        "title": "双盲匿名性与作者署名核查",
        "detail": "确认正文、致谢与代码链接未泄露作者或机构身份（非双盲期刊可确认完整署名）。",
        "auto_key": "has_manuscript",
    },
    {
        "id": "figure_quality",
        "title": "科研图件清晰度与编号一致（Fig 1..N）",
        "detail": "所有位图 >= 300 DPI 或矢量 SVG/PDF，且全部图件均已通过 \\ref 在正文讨论。",
        "auto_key": "figures_verified",
    },
    {
        "id": "numerical_grounding",
        "title": "正文数值与原始 CSV / 图件真相零冲突",
        "detail": "独立审稿核验通过：无 UNGROUNDED_NUMBER 无依据数值，无统计学 p/R² 越界错误。",
        "auto_key": "numbers_grounded",
    },
    {
        "id": "bibtex_integrity",
        "title": "BibTeX 参考文献双源校验（零虚构、零撤稿）",
        "detail": "CrossRef + OpenAlex 核查完成，无 fabricated 或 retracted 引文且无悬空 \\cite。",
        "auto_key": "bibtex_clean",
    },
    {
        "id": "venue_sections",
        "title": "目标会场必备章节与单双栏版式合规",
        "detail": "包含 Abstract、Limitations / Ethics / Impact Statement（如要求）并满足页数与栏数规范。",
        "auto_key": "sections_complete",
    },
    {
        "id": "reproducibility_pack",
        "title": "实验代码、原始 CSV 与失败教训可复现归档",
        "detail": "工作区保留可复现脚本、CSV 数据表及知识代谢台账（knowledge_metabolism.md）。",
        "auto_key": "repro_ready",
    },
    {
        "id": "privacy_sanitized",
        "title": "科研隐私与敏感路径/脱敏复查",
        "detail": "确认手稿与投稿 ZIP 不含本机绝对路径、私有密钥、未脱敏受试者 PII 或敏感化合物内部代号。",
        "auto_key": "",
    },
    {
        "id": "zip_compiled",
        "title": "投稿 ZIP 打包与 Overleaf / 本机编译验收",
        "detail": "已在论文工坊 2.0 编译通过 main.pdf 或导出投稿包 ZIP 并验证 LaTeX 排版无严重 Overfull 溢出。",
        "auto_key": "pdf_compiled",
    },
]

VALID_CARD_TYPES = {"verified_finding", "literature_evidence", "failure_lesson", "method_decision"}
VALID_CARD_STATUSES = {"active", "candidate", "rejected", "superseded", "deprecated"}
PATCHABLE_CARD_STATUSES = {"active", "superseded", "deprecated"}
VALID_REVIEW_DECISIONS = {"confirm", "reject"}


class KnowledgeStateConflictError(ValueError):
    """Raised when a knowledge card review or mutation conflicts with its current state or revision."""


_AUTO_UNREVIEWED_SOURCE_TYPES = {
    "brainstorm",
    "roundtable",
    "ai_metabolism",
    "literature_search",
    "paper_bib",
    "paper_review",
}


def is_confirmed_active_card(card: dict[str, Any]) -> bool:
    """Only explicitly confirmed/approved active cards count as verified/active memory."""
    if card.get("status") != "active":
        return False
    rstate = str(card.get("review_state") or "").strip().lower()
    if rstate in {"confirmed", "approved"}:
        return True
    if rstate in {"pending", "rejected"}:
        return False
    vsrc = str(card.get("verification_source") or "").strip()
    if card.get("card_type") == "verified_finding":
        return False
    if vsrc.startswith("auto_") or str(card.get("source_type") or "") in _AUTO_UNREVIEWED_SOURCE_TYPES:
        return False
    return True


def list_active_verified_cards(
    project_id: str = "default",
    *,
    card_type: str | None = None,
    query: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    raw = storage.list_knowledge_cards(project_id, card_type=card_type, status="active", query=query, limit=limit)
    return [c for c in raw if is_confirmed_active_card(c)]


def _verification_source_label(card: dict[str, Any]) -> str:
    vsrc = str(card.get("verification_source") or "").strip()
    rstate = str(card.get("review_state") or "").strip()
    reviewed_by = str(card.get("reviewed_by") or "").strip()
    if rstate == "rejected":
        return "人工复核驳回"
    if vsrc == "manual_review":
        return "人工复核确认" if rstate == "confirmed" else "人工复核"
    if vsrc == "manual_create":
        return "研究员手动沉淀"
    if vsrc == "mission_manual_verdict":
        return "冲刺人工裁定通过"
    if vsrc == "mission_llm_blind":
        model = reviewed_by[len("llm_blind:") :] if reviewed_by.startswith("llm_blind:") else ""
        return f"模型盲审通过 ({model})" if model else "模型盲审通过"
    labels = {
        "auto_tool": "脚本输出候选（待复核）",
        "auto_literature": "自动检索文献候选（待复核）",
        "auto_brainstorm": "头脑风暴候选（待复核）",
        "auto_roundtable": "圆桌共识候选（待复核）",
        "auto_figure": "图件推断候选（待复核）",
        "auto_paper_bib": "论文校验引文候选（待复核）",
        "auto_paper_review": "审稿问题候选（待复核）",
        "auto_distill": "AI 提炼候选（待复核）",
        "legacy_auto_unreviewed": "旧库自动来源（待复核）",
    }
    if vsrc in labels:
        return labels[vsrc]
    return str(card.get("source_label") or card.get("source_type") or "项目沉淀")


def _resolve_card_source_nav(card: dict[str, Any]) -> dict[str, Any]:
    """Validate whether source_id points to an existing navigable record in the same project."""
    pid = str(card.get("project_id") or "default")
    stype = str(card.get("source_type") or "").strip()
    sid = str(card.get("source_id") or "").strip()

    if stype == "manual":
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "手动沉淀", "reason": "研究员手动沉淀记录，无外部源页面。"}
    if stype == "ai_metabolism":
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "AI 跨会话提炼", "reason": "AI 跨会话综合提炼，无单一源会话可跳转。"}
    if not sid:
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "无跳转来源", "reason": "未记录可回看的真实来源 ID。"}

    if stype in {"conversation", "cli_agent", "literature_search", "roundtable"}:
        conv = storage.get_conversation(sid)
        if conv and (conv.get("project_id") or "default") == pid:
            return {"can_jump": True, "kind": "conversation", "target_id": sid, "label": "回看源会话", "reason": ""}
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "源会话不可用", "reason": "原会话不存在或已删除，无法跳转。"}

    if stype == "brainstorm":
        from . import brainstorm as bs_mod

        sess = bs_mod.get_session(sid)
        if sess and (sess.get("project_id") or "default") == pid:
            return {"can_jump": True, "kind": "brainstorm", "target_id": sid, "label": "回看头脑风暴", "reason": ""}
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "头脑风暴不可用", "reason": "原头脑风暴会话不存在或已删除，无法跳转。"}

    if stype in {"paper_figure", "paper_bib", "paper_review"}:
        paper = storage.get_paper_project(sid)
        if paper and (paper.get("project_id") or "default") == pid:
            tab = "figures" if stype == "paper_figure" else "audit"
            lbl = "回看论文图件" if stype == "paper_figure" else "回看论文核验"
            return {"can_jump": True, "kind": "paper", "target_id": sid, "paper_tab": tab, "label": lbl, "reason": ""}
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "论文项目不可用", "reason": "原论文项目不存在或已删除，无法跳转。"}

    if stype == "mission":
        mission = storage.get_mission(sid)
        if mission and (mission.get("project_id") or "default") == pid:
            return {"can_jump": True, "kind": "mission", "target_id": sid, "label": "查看科研冲刺", "reason": ""}
        return {"can_jump": False, "kind": "none", "target_id": "", "label": "科研冲刺不可用", "reason": "原科研冲刺不存在或已删除，无法跳转。"}

    return {"can_jump": False, "kind": "none", "target_id": "", "label": "无法跳转", "reason": f"来源类型（{stype or '未知'}）不支持直接跳转。"}


def _compute_card_allowed_actions(card: dict[str, Any]) -> dict[str, bool]:
    is_finding = card.get("card_type") == "verified_finding"
    st = str(card.get("status") or "active")
    rstate = str(card.get("review_state") or "")
    reviewable = is_finding or st in {"candidate", "rejected"}
    return {
        "can_confirm": bool(reviewable and not (st == "active" and rstate == "confirmed")),
        "can_reject": bool(reviewable and not (st == "rejected" and rstate == "rejected")),
        "can_archive": st in {"active", "candidate"},
        "can_restore": bool(st in {"superseded", "deprecated"} and (not is_finding or rstate == "confirmed")),
        "can_pin": st == "active" and (not is_finding or rstate == "confirmed"),
        "can_edit_type_to_finding": is_finding,
    }


def enrich_knowledge_card(card: dict[str, Any]) -> dict[str, Any]:
    return {
        **card,
        "verification_source_label": _verification_source_label(card),
        "source_nav": _resolve_card_source_nav(card),
        "allowed_actions": _compute_card_allowed_actions(card),
    }


def list_knowledge_cards_enriched(
    project_id: str,
    *,
    card_type: str = "all",
    status: str = "active",
    query: str = "",
    limit: int = 200,
    strict: bool = True,
) -> list[dict[str, Any]]:
    pid = resolve_project_id(project_id, strict=strict)
    if status != "all" and status not in VALID_CARD_STATUSES:
        raise ValueError(f"不支持的知识卡状态筛选：{status}")
    if status == "active":
        cards = list_active_verified_cards(pid, card_type=card_type, query=query, limit=limit)
    else:
        cards = storage.list_knowledge_cards(pid, card_type=card_type, status=status, query=query, limit=limit)
    return [enrich_knowledge_card(c) for c in cards]


def create_manual_knowledge_card(
    project_id: str,
    *,
    card_type: str,
    title: str,
    summary: str = "",
    evidence: str = "",
    avoid_rule: str = "",
    doi_or_ref: str = "",
    confidence: float = 0.85,
    pinned: bool = False,
    tags: list[str] | None = None,
    metrics: list[float] | None = None,
) -> dict[str, Any]:
    pid = resolve_project_id(project_id, strict=True)
    if card_type not in VALID_CARD_TYPES:
        raise ValueError(f"不支持的知识卡类型：{card_type}")
    resolved_metrics = list(metrics or []) or _extract_metrics_from_text(f"{title} {summary} {evidence}")
    now = time.time()
    card, _ = storage.upsert_knowledge_card(
        project_id=pid,
        card_type=card_type,
        title=title,
        summary=summary,
        evidence=evidence,
        avoid_rule=avoid_rule,
        doi_or_ref=doi_or_ref,
        source_type="manual",
        source_id="",
        source_label="研究员手动沉淀",
        confidence=confidence,
        status="active",
        pinned=pinned,
        tags=tags or [],
        metrics=resolved_metrics,
        verification_source="manual_create",
        review_state="confirmed",
        reviewed_by="researcher",
        reviewed_at=now,
        review_note="研究员手动沉淀",
    )
    sync_project_knowledge_ledger(pid)
    return {"card": enrich_knowledge_card(card), "pipeline": compute_project_pipeline(pid)}


def update_knowledge_card_guarded(
    project_id: str,
    card_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Update non-review metadata on a knowledge card while blocking any review-bypass via generic PATCH."""
    pid = resolve_project_id(project_id, strict=True)
    existing = storage.get_knowledge_card(card_id)
    if not existing or existing["project_id"] != pid:
        raise LookupError("找不到该知识卡片。")

    data = dict(payload)
    expected_rev = data.pop("expected_revision", None)
    if expected_rev is not None and int(expected_rev) != int(existing["revision"]):
        raise KnowledgeStateConflictError("该知识卡已被更新（页面状态已过期），请刷新后重试。")

    if "card_type" in data:
        next_type = str(data["card_type"])
        if next_type not in VALID_CARD_TYPES:
            raise ValueError(f"不支持的知识卡类型：{next_type}")
        if next_type == "verified_finding" and existing["card_type"] != "verified_finding":
            raise KnowledgeStateConflictError("不能通过通用编辑将普通分类改为已确认结论，请通过手动沉淀或专用复核确认。")

    if "status" in data:
        next_status = str(data["status"])
        if next_status not in VALID_CARD_STATUSES:
            raise ValueError(f"不支持的知识卡状态：{next_status}")
        if next_status in {"candidate", "rejected"}:
            raise KnowledgeStateConflictError("待审候选与驳回裁定必须通过专用复核接口提交，不可使用通用 PATCH。")
        cur_status = str(existing["status"])
        if next_status == "active":
            if cur_status in {"candidate", "rejected"}:
                raise KnowledgeStateConflictError("未审核候选或已驳回卡片不能通过通用 PATCH 直接激活，请使用专用复核接口确认。")
            if existing["card_type"] == "verified_finding" and existing.get("review_state") != "confirmed":
                raise KnowledgeStateConflictError("未经过有效复核确认的结论不能通过归档恢复绕过审阅，请使用专用复核接口确认。")

    if data.get("pinned") is True:
        target_status = str(data.get("status") or existing["status"])
        if target_status != "active" or (
            existing["card_type"] == "verified_finding" and existing.get("review_state") != "confirmed"
        ):
            raise KnowledgeStateConflictError("仅已确认且活跃的知识卡可以置顶注入。")

    if any(k in data for k in ("title", "summary", "evidence")):
        merged_txt = f"{data.get('title', existing['title'])} {data.get('summary', existing['summary'])} {data.get('evidence', existing['evidence'])}"
        extracted = _extract_metrics_from_text(merged_txt)
        if extracted:
            data["metrics"] = extracted

    updated = storage.update_knowledge_card(card_id, expected_revision=expected_rev, **data)
    if not updated:
        raise KnowledgeStateConflictError("该知识卡已被并发修改，请刷新后重试。")
    sync_project_knowledge_ledger(pid)
    return {"card": enrich_knowledge_card(updated), "pipeline": compute_project_pipeline(pid)}


def review_knowledge_card(
    project_id: str,
    card_id: str,
    *,
    decision: str,
    reason: str = "",
    evidence_note: str = "",
    expected_revision: int | None = None,
    expected_status: str | None = None,
    actor: str = "researcher",
) -> dict[str, Any]:
    """Dedicated review endpoint logic for confirming or rejecting knowledge findings with audit history."""
    pid = resolve_project_id(project_id, strict=True)
    existing = storage.get_knowledge_card(card_id)
    if not existing or existing["project_id"] != pid:
        raise LookupError("找不到该知识卡片。")

    clean_decision = (decision or "").strip().lower()
    if clean_decision not in VALID_REVIEW_DECISIONS:
        raise ValueError("不支持的复核裁定，仅支持 confirm 或 reject。")

    clean_reason = (reason or "").strip()[:400]
    clean_ev = (evidence_note or "").strip()[:400]
    if not clean_reason and not clean_ev:
        raise ValueError("请填写复核理由或核验证据说明。")

    if existing["card_type"] != "verified_finding" and existing["status"] not in {"candidate", "rejected"}:
        raise ValueError("仅待审结论或结论类卡片支持证据复核裁定。")

    if expected_revision is not None and int(expected_revision) != int(existing["revision"]):
        raise KnowledgeStateConflictError("该知识卡已被其他操作更新（页面状态已过期），请刷新后核对最新裁定。")
    if expected_status and expected_status != existing["status"]:
        raise KnowledgeStateConflictError("该知识卡状态已变更（页面状态已过期），请刷新后重试。")

    if clean_decision == "confirm" and existing["status"] == "active" and existing.get("review_state") == "confirmed":
        raise KnowledgeStateConflictError("该结论已处于确认状态，无需重复确认。")
    if clean_decision == "reject" and existing["status"] == "rejected" and existing.get("review_state") == "rejected":
        raise KnowledgeStateConflictError("该结论已处于驳回状态，无需重复驳回。")

    next_status = "active" if clean_decision == "confirm" else "rejected"
    next_rstate = "confirmed" if clean_decision == "confirm" else "rejected"
    combined_note = clean_reason or clean_ev
    history_entry = {
        "decision": clean_decision,
        "reason": clean_reason,
        "evidence_note": clean_ev,
        "actor": (actor or "researcher").strip()[:80],
        "source": "manual_review",
        "prev_status": existing["status"],
        "next_status": next_status,
    }
    updated = storage.apply_knowledge_card_review(
        card_id,
        expected_revision=int(existing["revision"]),
        next_status=next_status,
        next_review_state=next_rstate,
        verification_source="manual_review",
        reviewed_by=(actor or "researcher").strip()[:80],
        review_note=combined_note,
        history_entry=history_entry,
        pinned=False if clean_decision == "reject" else None,
    )
    if not updated:
        raise KnowledgeStateConflictError("该知识卡已被并发复核（页面状态已过期），请刷新查看最新结果。")

    sync_project_knowledge_ledger(pid)
    return {"card": enrich_knowledge_card(updated), "pipeline": compute_project_pipeline(pid)}


def resolve_project_id(project_id: str, *, strict: bool = False) -> str:
    pid = project_id if project_id and project_id != "all" else "default"
    if pid != "default" and storage.get_project(pid) is None:
        if strict:
            raise LookupError(f"找不到科研项目 `{project_id}`。")
        return "default"
    return pid


def _fingerprint(card_type: str, title: str, core: str = "") -> str:
    norm = re.sub(r"\s+", " ", f"{card_type}|{title}|{core[:140]}".lower()).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def _extract_metrics_from_text(text: str) -> list[float]:
    nums: list[float] = []
    seen: set[float] = set()
    for m in re.finditer(r"(?<![A-Za-z0-9_\\])(\d+\.\d+)(?![A-Za-z0-9_])", text or ""):
        try:
            v = round(float(m.group(1)), 4)
            if v not in seen and len(nums) < 20:
                seen.add(v)
                nums.append(v)
        except ValueError:
            pass
    return nums


def _extract_failure_lesson_from_output(tool_name: str, inp: dict[str, Any], output: str) -> tuple[str, str, str]:
    """Distill a structured title, evidence summary, and negative constraint rule from a failed tool/CLI run."""
    lines = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
    err_lines = [
        ln
        for ln in lines
        if re.search(r"(error|exception|traceback|failed|denied|not found|timeout|nan|oom|syntaxerror|importerror|moduleNotFoundError)", ln, re.I)
    ]
    key_err = (err_lines[-1] if err_lines else (lines[-1] if lines else "命令执行异常退出"))[:220]
    cmd_hint = ""
    if tool_name == "run_shell":
        cmd_hint = str(inp.get("command") or "")[:90]
    elif tool_name == "run_python":
        cmd_hint = str(inp.get("script_path") or (str(inp.get("code") or "").splitlines()[0] if inp.get("code") else ""))[:90]
    elif tool_name == "cli_run":
        cmd_hint = str(inp.get("command") or inp.get("agent") or "CLI Agent")[:90]

    title = f"实验失败教训 ({tool_name}): {key_err[:68]}"
    evidence = f"命令/脚本: `{cmd_hint or tool_name}`\n错误摘要: {key_err}"
    avoid_rule = f"后续执行 {tool_name} 时需规避错误「{key_err[:120]}」，先检查依赖、路径与边界参数后再运行。"
    return title, evidence, avoid_rule


def metabolize_conversation_turn(
    *,
    project_id: str,
    conversation_id: str,
    conversation_title: str,
    parts: list[dict[str, Any]],
    assistant_text: str = "",
) -> dict[str, Any]:
    """Lightweight deterministic knowledge metabolism hook executed after a conversation turn completes."""
    pid = project_id if project_id and project_id != "all" else "default"
    created_ids: list[str] = []
    updated_count = 0

    for part in parts or []:
        ptype = part.get("type")
        # 1. Failed Python/Shell/CLI execution -> Candidate Failure Lesson (requires human approval before prompt injection)
        if ptype == "tool" and part.get("name") in {"run_python", "run_shell"} and part.get("error"):
            raw_out = str(part.get("output") or "").strip()
            if not raw_out:
                continue
            title, ev, rule = _extract_failure_lesson_from_output(
                str(part.get("name")),
                part.get("input") if isinstance(part.get("input"), dict) else {},
                raw_out,
            )
            card, is_new = storage.upsert_knowledge_card(
                project_id=pid,
                card_type="failure_lesson",
                title=title,
                summary=ev,
                evidence=raw_out[:600],
                avoid_rule=rule,
                source_type="conversation",
                source_id=conversation_id,
                source_label=f"会话 · {conversation_title[:40]}",
                confidence=0.88,
                status="candidate",
                pinned=False,
                tags=["auto-metabolized", "candidate", str(part.get("name")), "negative-result"],
                fingerprint=_fingerprint("failure_lesson", title, ev),
                verification_source="auto_tool",
                review_state="pending",
            )
            if is_new:
                created_ids.append(card["id"])
            else:
                updated_count += 1

        elif ptype == "cli_run" and part.get("exit_code") not in (None, 0):
            raw_out = str(part.get("output") or "").strip()
            if not raw_out:
                continue
            title, ev, rule = _extract_failure_lesson_from_output(
                "cli_run",
                {"agent": part.get("agent"), "command": part.get("command")},
                raw_out,
            )
            card, is_new = storage.upsert_knowledge_card(
                project_id=pid,
                card_type="failure_lesson",
                title=title,
                summary=ev,
                evidence=raw_out[:600],
                avoid_rule=rule,
                source_type="cli_agent",
                source_id=conversation_id,
                source_label=f"CLI ({part.get('agent') or 'Agent'}) · {conversation_title[:36]}",
                confidence=0.86,
                status="candidate",
                pinned=False,
                tags=["auto-metabolized", "candidate", "cli", "negative-result"],
                fingerprint=_fingerprint("failure_lesson", title, ev),
                verification_source="auto_tool",
                review_state="pending",
            )
            if is_new:
                created_ids.append(card["id"])
            else:
                updated_count += 1

        # 2. Successful quantitative Python/CLI run with concrete numeric stdout -> Unreviewed Candidate Finding!
        elif ptype == "tool" and part.get("name") in {"run_python", "profile_table"} and not part.get("error"):
            out = str(part.get("output") or "")
            metrics = _extract_metrics_from_text(out)
            if metrics:
                snippet = " | ".join(ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("Exit code:"))[:260]
                title = f"计算观测：{conversation_title[:50]}"
                card, is_new = storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="verified_finding",
                    title=title,
                    summary=snippet or "本地脚本返回定量输出（待人工复核确认）。",
                    evidence=out[:700],
                    source_type="conversation",
                    source_id=conversation_id,
                    source_label=f"脚本输出候选 · {conversation_title[:36]}",
                    confidence=0.78,
                    status="candidate",
                    pinned=False,
                    tags=["auto-metabolized", "candidate", str(part.get("name"))],
                    metrics=metrics,
                    fingerprint=_fingerprint("verified_finding", title, snippet),
                    verification_source="auto_tool",
                    review_state="pending",
                )
                if is_new:
                    created_ids.append(card["id"])
                else:
                    updated_count += 1

        # 3. Literature search sources -> Candidate Literature Cards (skip empty abstracts; require review before injection)
        elif ptype == "sources" and isinstance(part.get("result"), dict):
            papers = (part["result"].get("papers") or [])[:3]
            for p in papers:
                ptitle = str(p.get("title") or "").strip()
                abstract = str(p.get("abstract") or "").strip()[:360]
                if not ptitle or not abstract:
                    continue
                doi = str(p.get("doi") or p.get("url") or "").strip()
                yr = str(p.get("year") or "")
                venue = str(p.get("venue") or "")
                card, is_new = storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="literature_evidence",
                    title=ptitle[:140],
                    summary=abstract,
                    evidence=f"Authors: {', '.join((p.get('authors') or [])[:4])} | Venue: {venue} ({yr})",
                    doi_or_ref=doi,
                    source_type="literature_search",
                    source_id=conversation_id,
                    source_label=f"文献检索候选 · {conversation_title[:32]}",
                    confidence=0.82 if doi else 0.72,
                    status="candidate",
                    pinned=False,
                    tags=["auto-metabolized", "candidate", "literature"] + ([yr] if yr else []),
                    fingerprint=_fingerprint("literature_evidence", ptitle, doi),
                    verification_source="auto_literature",
                    review_state="pending",
                )
                if is_new:
                    created_ids.append(card["id"])
                else:
                    updated_count += 1

    if created_ids or updated_count:
        storage.update_project_pipeline_record(pid, last_metabolized_at=time.time())
        sync_project_knowledge_ledger(pid)
    return {"created": len(created_ids), "updated": updated_count, "created_ids": created_ids}


def metabolize_roundtable_result(
    *,
    project_id: str,
    conversation_id: str,
    title: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    """Capture high-signal real multi-model roundtable consensus as a pending candidate card."""
    pid = resolve_project_id(project_id)
    if not isinstance(result, dict) or result.get("requires_model"):
        return {"created": 0, "updated": 0}
    synthesis = str(result.get("synthesis") or result.get("consensus") or "").strip()
    if len(synthesis) < 24:
        return {"created": 0, "updated": 0}
    offline_or_err_markers = ("未产生有效回复", "调用失败", "被纯本地隐私模式拦截", "本机离线推演", "综合跳过")
    if any(m in synthesis for m in offline_or_err_markers):
        return {"created": 0, "updated": 0}
    live_entries = [
        e for e in (result.get("entries") or [])
        if e.get("status") == "done" and e.get("source") in {"live_model", "live_cli"}
    ]
    raw_entries = [e for e in (result.get("entries") or []) if e.get("status") == "done"]
    if int(result.get("live_count") or 0) <= 0:
        return {"created": 0, "updated": 0}
    if raw_entries and not live_entries:
        return {"created": 0, "updated": 0}
    entries = live_entries or raw_entries
    clean = re.sub(r"[#*_`>]+", "", " ".join(synthesis.split())).strip()
    panel = ", ".join(str(e.get("name") or e.get("model") or "")[:24] for e in entries[:4]) or "多模型圆桌"
    card_title = f"圆桌共识：{title[:56]}"
    _, is_new = storage.upsert_knowledge_card(
        project_id=pid,
        card_type="method_decision",
        title=card_title,
        summary=clean[:700],
        evidence=f"参与视角 ({len(entries)}): {panel}",
        source_type="roundtable",
        source_id=conversation_id,
        source_label=f"多模型圆桌候选 · {title[:30]}",
        confidence=0.86 if int(result.get("live_count") or 0) >= 2 else 0.72,
        status="candidate",
        pinned=False,
        tags=["auto-metabolized", "candidate", "roundtable-consensus"],
        metrics=_extract_metrics_from_text(clean),
        fingerprint=_fingerprint("method_decision", card_title, clean[:120]),
        verification_source="auto_roundtable",
        review_state="pending",
    )
    storage.update_project_pipeline_record(pid, last_metabolized_at=time.time())
    sync_project_knowledge_ledger(pid)
    return {"created": 1 if is_new else 0, "updated": 0 if is_new else 1}


def metabolize_brainstorm_session(sess: dict[str, Any], *, sync_ledger: bool = True) -> dict[str, Any]:
    """High-SNR harvester for a single Brainstorm Studio session.

    All harvested directions, critiques, and literature items land strictly as pending candidates
    requiring explicit human approval before entering active context injection.
    """
    if not isinstance(sess, dict) or sess.get("requires_model") or sess.get("stage") == "requires_model":
        return {"created": 0, "updated": 0}
    pid = resolve_project_id(str(sess.get("project_id") or "default"))
    created = 0
    updated = 0

    def _record(res: tuple[dict[str, Any], bool]) -> None:
        nonlocal created, updated
        if res[1]:
            created += 1
        else:
            updated += 1

    dirs = list(sess.get("directions") or [])
    if not dirs:
        return {"created": 0, "updated": 0}
    sel_id = str(sess.get("selected_direction_id") or "")
    chosen = next((d for d in dirs if d.get("id") == sel_id), None)
    sorted_dirs = sorted(dirs, key=lambda x: int(x.get("elo") or 0), reverse=True)
    focus_dir = chosen or (sorted_dirs[0] if sorted_dirs else None)

    for d in dirs:
        is_sel = bool(sel_id and d.get("id") == sel_id)
        is_top_elo = not is_sel and d is (sorted_dirs[0] if sorted_dirs else None) and int(d.get("elo") or 0) >= 1320
        if is_sel or is_top_elo:
            _record(
                storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="method_decision" if is_sel else "verified_finding",
                    title=f"{'锁定研究方向' if is_sel else '高分候选方向'}：{d.get('title') or sess['title']}",
                    summary=f"核心假说：{d.get('hypothesis') or ''}\n方法路径：{d.get('method') or ''}".strip(),
                    evidence=f"Elo={d.get('elo', 1200)} | Novelty={d.get('novelty', 0)} | Feasibility={d.get('feasibility', 0)} | Gap: {d.get('literature_gap') or ''}",
                    source_type="brainstorm",
                    source_id=sess["id"],
                    source_label=f"头脑风暴候选 · {sess['title'][:36]}",
                    confidence=0.92 if is_sel else 0.76,
                    status="candidate",
                    pinned=False,
                    tags=["brainstorm", "candidate", "locked-hypothesis" if is_sel else "top-candidate"],
                    fingerprint=_fingerprint(
                        "method_decision" if is_sel else "verified_finding",
                        str(d.get("title") or ""),
                        str(d.get("hypothesis") or ""),
                    ),
                    verification_source="auto_brainstorm",
                    review_state="pending",
                )
            )

    # Harvest critique ONLY for the locked (or top-ranked) direction as a pending candidate
    if focus_dir:
        critique = str(focus_dir.get("critique") or "").strip()
        if critique and len(critique) >= 16:
            _record(
                storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="failure_lesson",
                    title=f"主方向审稿风险：{str(focus_dir.get('title') or '')[:60]}",
                    summary=critique[:500],
                    evidence=f"来自头脑风暴对抗审稿（{sess['title']} · 方向 {focus_dir.get('letter', '')}）",
                    avoid_rule=f"设计实验与撰写论文时须正面回应或规避：{critique[:180]}",
                    source_type="brainstorm",
                    source_id=sess["id"],
                    source_label=f"头脑风暴审稿候选 · {sess['title'][:32]}",
                    confidence=0.82 if chosen else 0.75,
                    status="candidate",
                    pinned=False,
                    tags=["brainstorm", "candidate", "reviewer-risk"],
                    fingerprint=_fingerprint("failure_lesson", str(focus_dir.get("title") or ""), critique[:120]),
                    verification_source="auto_brainstorm",
                    review_state="pending",
                )
            )

    for lit in (sess.get("literature") or [])[:5]:
        ltitle = str(lit.get("title") or "").strip()
        labstract = str(lit.get("abstract") or "").strip()[:360]
        if not ltitle or not labstract:
            continue
        doi = str(lit.get("doi") or lit.get("url") or "").strip()
        _record(
            storage.upsert_knowledge_card(
                project_id=pid,
                card_type="literature_evidence",
                title=ltitle[:140],
                summary=labstract,
                evidence=f"{', '.join((lit.get('authors') or [])[:3])} ({lit.get('year') or ''}) · {lit.get('venue') or ''}",
                doi_or_ref=doi,
                source_type="brainstorm",
                source_id=sess["id"],
                source_label=f"头脑风暴文献候选 · {sess['title'][:30]}",
                confidence=0.84 if doi else 0.72,
                status="candidate",
                pinned=False,
                tags=["brainstorm", "candidate", "literature"],
                fingerprint=_fingerprint("literature_evidence", ltitle, doi),
                verification_source="auto_brainstorm",
                review_state="pending",
            )
        )

    if sync_ledger and (created or updated):
        storage.update_project_pipeline_record(pid, last_metabolized_at=time.time())
        sync_project_knowledge_ledger(pid)
    return {"created": created, "updated": updated}


def metabolize_paper_project(paper: dict[str, Any], *, sync_ledger: bool = True) -> dict[str, Any]:
    """Incremental harvester for a single Paper Studio 2.0 manuscript (figures, CSV, BibTeX, peer review)."""
    pid = resolve_project_id(str(paper.get("project_id") or "default"))
    created = 0
    updated = 0

    def _record(res: tuple[dict[str, Any], bool]) -> None:
        nonlocal created, updated
        if res[1]:
            created += 1
        else:
            updated += 1

    for fig in paper.get("figures") or []:
        findings = [str(x).strip() for x in (fig.get("key_findings") or []) if str(x).strip()]
        ds = fig.get("data_summary") or {}
        va = fig.get("vision_analysis") or {}
        if not findings and va.get("quantitative_findings"):
            findings = [str(x) for x in va["quantitative_findings"]]
        if not findings and ds.get("columns"):
            findings = [
                f"{c['name']}: mean={c['mean']}±{c['std']} (range {c['min']}–{c['max']}, n={c['n']})"
                for c in ds["columns"][:4]
                if c.get("numeric")
            ]
        if findings or fig.get("caption"):
            summary_txt = " ".join(findings) if findings else str(fig.get("caption") or "")
            gt_nums = [float(x) for x in (ds.get("ground_truth_numbers") or [])[:40]] or _extract_metrics_from_text(summary_txt)
            _record(
                storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="verified_finding",
                    title=f"Fig. {fig['order_index']} ({fig['label']}) · {fig.get('title') or paper['title'][:36]}",
                    summary=summary_txt[:800],
                    evidence=f"论文《{paper['title']}》图件 {fig['file_path']}" + (f" + 原始表 {fig['data_file_path']}" if fig.get("data_file_path") else ""),
                    doi_or_ref=fig["label"],
                    source_type="paper_figure",
                    source_id=paper["id"],
                    source_label=f"论文图件候选 · {paper['title'][:30]}",
                    confidence=0.88 if fig.get("data_file_path") else 0.78,
                    status="candidate",
                    tags=["paper-figure", "candidate", fig["label"]] + (["csv-grounded"] if fig.get("data_file_path") else []),
                    metrics=gt_nums,
                    fingerprint=_fingerprint("verified_finding", f"{paper['id']}|{fig['label']}", summary_txt[:100]),
                    verification_source="auto_figure",
                    review_state="pending",
                )
            )

    for entry in (paper.get("bib_report") or {}).get("entries") or []:
        if entry.get("status") == "verified" and entry.get("title"):
            _record(
                storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="literature_evidence",
                    title=str(entry["title"])[:140],
                    summary=f"已通过 {entry.get('source', 'CrossRef/OpenAlex')} 双源校验的论文参考文献（\\cite{{{entry['key']}}}）。",
                    evidence=f"Year: {entry.get('year', '')} | DOI: {entry.get('doi', '')}",
                    doi_or_ref=str(entry.get("doi") or entry["key"]),
                    source_type="paper_bib",
                    source_id=paper["id"],
                    source_label=f"校验引文候选 · {entry['key']}",
                    confidence=0.96,
                    status="candidate",
                    pinned=False,
                    tags=["verified-bibtex", "candidate", entry["key"]],
                    fingerprint=_fingerprint("literature_evidence", str(entry["title"]), str(entry.get("doi") or "")),
                    verification_source="auto_paper_bib",
                    review_state="pending",
                )
            )

    for iss in ((paper.get("review_report") or {}).get("peer_review") or {}).get("major_issues") or []:
        iss_s = str(iss).strip()
        if len(iss_s) >= 12:
            _record(
                storage.upsert_knowledge_card(
                    project_id=pid,
                    card_type="failure_lesson",
                    title=f"独立审稿拦截：{iss_s[:64]}",
                    summary=iss_s[:500],
                    evidence=f"来自论文《{paper['title']}》独立审稿核验报告",
                    avoid_rule=f"投稿前必须闭环修复：{iss_s[:180]}",
                    source_type="paper_review",
                    source_id=paper["id"],
                    source_label=f"独立审稿候选 · {paper['title'][:28]}",
                    confidence=0.9,
                    status="candidate",
                    pinned=False,
                    tags=["peer-review", "candidate", "must-fix"],
                    fingerprint=_fingerprint("failure_lesson", paper["id"], iss_s[:120]),
                    verification_source="auto_paper_review",
                    review_state="pending",
                )
            )

    if sync_ledger and (created or updated):
        storage.update_project_pipeline_record(pid, last_metabolized_at=time.time())
        sync_project_knowledge_ledger(pid)
    return {"created": created, "updated": updated}


def metabolize_project_artifacts(project_id: str, *, strict: bool = False) -> dict[str, Any]:
    """Full deterministic project-wide knowledge metabolism across Brainstorm, Conversations, and Paper Studio 2.0."""
    pid = resolve_project_id(project_id, strict=strict)
    created = 0
    updated = 0

    # 1. Harvest Brainstorm Studio sessions
    from . import brainstorm as bs_mod

    for sess in bs_mod.list_sessions(project_id=pid):
        r = metabolize_brainstorm_session(sess, sync_ledger=False)
        created += r["created"]
        updated += r["updated"]

    # 2. Harvest Conversations (messages & tool/CLI runs & roundtable syntheses)
    for conv in storage.list_conversations(project_id=pid)[:40]:
        msgs = storage.list_messages(conv["id"])
        for m in msgs:
            if m.get("role") == "assistant" and m.get("parts"):
                res = metabolize_conversation_turn(
                    project_id=pid,
                    conversation_id=conv["id"],
                    conversation_title=conv.get("title") or "科研任务",
                    parts=m["parts"],
                    assistant_text=str(m.get("content") or ""),
                )
                created += res["created"]
                updated += res["updated"]
                for p in m["parts"]:
                    if p.get("type") == "council" and isinstance(p.get("council"), dict):
                        rr = metabolize_roundtable_result(
                            project_id=pid,
                            conversation_id=conv["id"],
                            title=conv.get("title") or "多模型圆桌",
                            result=p["council"],
                        )
                        created += rr["created"]
                        updated += rr["updated"]

    # 3. Harvest Paper Studio 2.0 (Figures + CSV ground-truth + Verified BibTeX + Review Major Issues)
    for p_summary in storage.list_paper_projects(project_id=pid):
        paper = storage.get_paper_project(p_summary["id"])
        if paper:
            pr = metabolize_paper_project(paper, sync_ledger=False)
            created += pr["created"]
            updated += pr["updated"]

    storage.update_project_pipeline_record(pid, last_metabolized_at=time.time())
    sync_project_knowledge_ledger(pid)
    return {
        "project_id": pid,
        "created": created,
        "updated": updated,
        "total_active": len(list_active_verified_cards(pid)),
        "total_candidates": len(storage.list_knowledge_cards(pid, status="candidate")),
    }


async def distill_project_knowledge(project_id: str, model_profile_id: str = "", *, strict: bool = False) -> dict[str, Any]:
    """Run deterministic metabolism first, then optionally use an LLM (Privacy-Shield protected)
    to propose candidate cross-session syntheses strictly from confirmed/active inputs without
    prematurely superseding active evidence."""
    base = metabolize_project_artifacts(project_id, strict=strict)
    pid = base["project_id"]
    active_cards = list_active_verified_cards(pid, limit=60)
    if len(active_cards) < 2:
        return {
            **base,
            "distilled_mode": "deterministic_only",
            "new_syntheses": 0,
            "superseded_ids": [],
            "suggested_superseded_ids": [],
            "note": "已同步项目资产；当前已确认活跃知识卡少于 2 条（未审核候选与驳回卡不参与提炼），暂无需深度融合。",
        }

    cfg = load_config()
    pair = resolve_model_profile(cfg, model_profile_id) if model_profile_id and model_profile_id != "primary" else None
    chat_cfg = pair[0] if pair else resolve_tool_model(cfg, "knowledge_distill")
    if not chat_cfg.api_key.strip() and not is_local_url(chat_cfg.base_url):
        return {
            **base,
            "distilled_mode": "deterministic_only",
            "new_syntheses": 0,
            "superseded_ids": [],
            "suggested_superseded_ids": [],
            "note": "已完成全项目确定性知识代谢；配置对话模型或本地 Ollama 后可进一步生成 AI 候选综合结论。",
        }

    card_lines = [
        f"- [{c['id']}] ({c['card_type']}, conf={c['confidence']:.2f}) {c['title']} :: {c['summary'][:220]}"
        + (f" | Avoid: {c['avoid_rule'][:120]}" if c.get("avoid_rule") else "")
        for c in active_cards[:35]
    ]
    prompt = (
        "你是 ProbeLab 项目级知识代谢引擎（Knowledge Metabolism Synthesizer）。\n"
        "请审视下方同一科研项目已确认的活跃知识卡，完成两件事：\n"
        "1. 提炼 1–3 条高阶跨会话候选洞察或关键负向避坑约束（切勿重复已有卡片内容，严禁编造未出现的数值或 DOI）。\n"
        "2. 指出可能冗余、建议人工复核后再决定是否归档的旧卡片 ID（仅作建议，不得直接删除或替换原证据）。\n\n"
        "严格返回 JSON：\n"
        "{\n"
        '  "syntheses": [\n'
        '    {"card_type": "verified_finding|failure_lesson|method_decision", "title": "...", "summary": "...", "avoid_rule": "...", "confidence": 0.85, "tags": ["synthesis"]}\n'
        "  ],\n"
        '  "superseded_ids": ["kc_xxx"],\n'
        '  "brief": "1-2 句代谢总结"\n'
        "}\n\n"
        f"【项目当前已确认活跃知识卡】\n{chr(10).join(card_lines)}"
    )
    try:
        resp = await complete_chat(
            cfg=chat_cfg,
            messages=[
                {"role": "system", "content": "You are a scientific research memory curator. Output strictly valid JSON."},
                {"role": "user", "content": prompt},
            ],
            tools=None,
            stream=False,
            max_tokens=1600,
        )
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp.text.strip(), flags=re.I)
        m = re.search(r"\{[\s\S]*\}", raw)
        parsed = json.loads(m.group(0) if m else raw)
    except PrivacyBlockedError:
        raise
    except Exception as exc:
        return {
            **base,
            "distilled_mode": "deterministic_fallback",
            "new_syntheses": 0,
            "superseded_ids": [],
            "suggested_superseded_ids": [],
            "note": f"已完成本地全量知识代谢；外部 AI 深度提炼暂不可用（{exc}）。",
        }

    valid_ids = {c["id"] for c in active_cards if not c.get("pinned")}
    suggested_superseded = [
        sid for sid in (parsed.get("superseded_ids") or []) if isinstance(sid, str) and sid in valid_ids
    ]

    new_syn = 0
    created_pending_candidate = False
    for item in (parsed.get("syntheses") or [])[:3]:
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            continue
        raw_ctype = str(item.get("card_type") or "verified_finding")
        ctype = raw_ctype if raw_ctype in VALID_CARD_TYPES else "verified_finding"
        created_pending_candidate = True
        ev_bits = [f"基于 {len(active_cards)} 条已确认活跃卡片提炼（模型：{chat_cfg.model}）"]
        if suggested_superseded:
            ev_bits.append(f"建议人工复核确认后再归档旧卡：{', '.join(suggested_superseded)}")
        _, is_new = storage.upsert_knowledge_card(
            project_id=pid,
            card_type=ctype,
            title=str(item["title"]),
            summary=str(item.get("summary") or ""),
            evidence="\n".join(ev_bits),
            avoid_rule=str(item.get("avoid_rule") or ""),
            source_type="ai_metabolism",
            source_id="",
            source_label="AI 自动提炼候选",
            confidence=float(item.get("confidence") or 0.8),
            status="candidate",
            pinned=False,
            tags=[str(t) for t in (item.get("tags") or ["ai-synthesis"])][:6] + ["candidate"],
            fingerprint=_fingerprint(ctype, str(item["title"]), str(item.get("summary") or "")[:100]),
            verification_source="auto_distill",
            review_state="pending",
        )
        if is_new:
            new_syn += 1

    # Pending candidate syntheses MUST NEVER prematurely supersede existing active evidence!
    superseded_done: list[str] = []
    if not created_pending_candidate and suggested_superseded:
        for sid in suggested_superseded:
            card_obj = storage.get_knowledge_card(sid)
            if card_obj and card_obj.get("card_type") != "verified_finding":
                storage.update_knowledge_card(sid, status="superseded")
                superseded_done.append(sid)

    sync_project_knowledge_ledger(pid)
    return {
        **base,
        "distilled_mode": "llm_hybrid",
        "model": chat_cfg.model,
        "new_syntheses": new_syn,
        "superseded_ids": superseded_done,
        "suggested_superseded_ids": suggested_superseded,
        "note": str(parsed.get("brief") or f"AI 提炼新增 {new_syn} 条待审候选结论，原活跃证据已保留等待人工确认。"),
    }


def _replication_run_label(run: dict[str, Any]) -> str:
    rec = run.get("record") if isinstance(run.get("record"), dict) else {}
    target = rec.get("paper_target") if isinstance(rec.get("paper_target"), dict) else {}
    for cand in (
        run.get("paper_ref"),
        target.get("paper_identifier"),
        run.get("paper_title"),
        run.get("title"),
        run.get("effective_method"),
        run.get("method"),
        run.get("id"),
    ):
        text = str(cand or "").strip()
        if text:
            return text
    return "复现记录"


def _build_factual_asset_index(project_id: str, max_chars: int = 900) -> str:
    """Build a compact objective factual inventory (library papers, hypotheses, replication runs).

    Strictly separated from human-confirmed knowledge cards; never bypasses manual review gates
    and never reads candidate/rejected knowledge cards.
    """
    lib_papers = storage.list_project_papers(project_id, limit=100)
    hypotheses = storage.list_research_hypotheses(project_id, limit=50)
    rep_runs = storage.list_replication_runs(project_id, limit=20)
    if not lib_papers and not hypotheses and not rep_runs:
        return ""

    header = "## 项目事实资产索引（客观台账，非已人工确认结论）"
    lines = [header]
    used = len(header)

    if lib_papers:
        indexed_n = sum(
            1
            for p in lib_papers
            if str(p.get("fulltext_status") or "") == "indexed" or int(p.get("fulltext_pages") or p.get("page_count") or 0) > 0
        )
        summary_ln = f"- 项目文献库：共 {len(lib_papers)} 篇（已索引全文 {indexed_n} 篇；可用 `search_project_library` / `get_library_paper_pages` 检索原文）："
        if used + len(summary_ln) + 20 <= max_chars:
            lines.append(summary_ln)
            used += len(summary_ln) + 2
            for p in lib_papers[:5]:
                yr = p.get("year") or "n.d."
                doi_s = f", DOI:{p['doi']}" if p.get("doi") else ""
                item_ln = f"  · 《{str(p.get('title') or '未命名文献')[:58]}》({yr}{doi_s})"
                if used + len(item_ln) + 20 > max_chars:
                    break
                lines.append(item_ln)
                used += len(item_ln) + 2

    if hypotheses:
        preferred = [
            h
            for h in hypotheses
            if h.get("status") in {"selected", "approved", "testing", "validated", "verified", "promoted", "reviewing", "draft"}
        ] or hypotheses
        summary_ln = f"- 研究假说库：共 {len(hypotheses)} 条（可用 `list_project_hypotheses` / `record_hypothesis_evidence` 查阅与回写）："
        if used + len(summary_ln) + 20 <= max_chars:
            lines.append(summary_ln)
            used += len(summary_ln) + 2
            for h in preferred[:5]:
                item_ln = f"  · [{h.get('status', 'draft')}] {str(h.get('title') or '')[:58]}（反查新：{h.get('novelty_verdict') or 'unchecked'}）"
                if used + len(item_ln) + 20 > max_chars:
                    break
                lines.append(item_ln)
                used += len(item_ln) + 2

    if rep_runs:
        summary_ln = f"- 近期复现运行：共 {len(rep_runs)} 次："
        if used + len(summary_ln) + 20 <= max_chars:
            lines.append(summary_ln)
            used += len(summary_ln) + 2
            for r in rep_runs[:3]:
                label = _replication_run_label(r)[:56]
                status = str(r.get("status") or "unknown")
                item_ln = f"  · [{status}] {label}"
                if used + len(item_ln) + 20 > max_chars:
                    break
                lines.append(item_ln)
                used += len(item_ln) + 2

    return "\n".join(lines) if len(lines) > 1 else ""


def build_knowledge_context(project_id: str, *, target: str = "chat", max_chars: int = 2400) -> str:
    """Build a compact Knowledge Metabolism block (confirmed cards) + verified crystals + factual asset index."""
    pid = project_id if project_id and project_id != "all" else "default"
    rec = storage.get_project_pipeline_record(pid)
    if not rec.get("auto_inject_knowledge", True):
        return ""
    cards = list_active_verified_cards(pid, limit=30)
    verified_crystals = crystals_mod.recall_crystals(pid, limit=10)
    asset_index = _build_factual_asset_index(pid, max_chars=min(900, max(360, max_chars // 2)))
    if not cards and not verified_crystals and not asset_index:
        return ""

    blocks: list[str] = []
    crystal_reserve = min(650, max(240, max_chars // 3)) if verified_crystals else 0
    used = 0
    if cards:
        by_type: dict[str, list[dict[str, Any]]] = {
            "verified_finding": [],
            "failure_lesson": [],
            "literature_evidence": [],
            "method_decision": [],
        }
        for c in cards:
            by_type.setdefault(c["card_type"], []).append(c)

        header = {
            "brainstorm": "## 项目持续知识代谢（仅含已确认结论与常规活跃记忆，请继承并避开失败路径）",
            "paper": "## 项目持续知识代谢（仅含已确认结论与已核实文献，未审候选已排除）",
        }.get(target, "## 项目持续知识代谢（仅含已确认结论与常规活跃记忆，请继承并避免重复踩坑）")

        card_budget = max_chars - (len(asset_index) + 20 if asset_index else 0) - crystal_reserve
        lines = [header]
        sections = [
            ("method_decision", "### 锁定研究方向与方法共识", 4),
            ("verified_finding", "### 已确认结论", 6),
            ("failure_lesson", "### 失败实验教训与负向避坑约束（重要）", 5),
            ("literature_evidence", "### 项目文献证据卡", 5),
        ]
        used = len(header)
        for key, title, cap in sections:
            group = by_type.get(key) or []
            if not group:
                continue
            block_lines = [title]
            for c in group[:cap]:
                pin = "★ " if c.get("pinned") else ""
                ref = f" [{c['doi_or_ref']}]" if c.get("doi_or_ref") else ""
                src_tag = f"（{_verification_source_label(c)}）" if key == "verified_finding" else ""
                extra = f" → 避坑：{c['avoid_rule'][:120]}" if (key == "failure_lesson" and c.get("avoid_rule")) else ""
                ln = f"- {pin}**{c['title']}**{ref}{src_tag}：{c['summary'][:180]}{extra}"
                if used + len(ln) + 40 > card_budget:
                    break
                block_lines.append(ln)
                used += len(ln) + 2
            if len(block_lines) > 1:
                lines.extend(block_lines)
        if len(lines) > 1:
            blocks.append("\n".join(lines))

    if verified_crystals:
        remaining_c = max_chars - sum(len(b) for b in blocks) - (4 if blocks else 0)
        if remaining_c >= 80:
            c_lines = ["### 【已核验科研结晶】"]
            c_used = len(c_lines[0])
            for cry in verified_crystals:
                if cry.get("status") != "verified" or not cry.get("auto_recall"):
                    continue
                pin = "★ " if cry.get("pinned") else ""
                origin = "文献摘录" if cry.get("source_kind") == "literature_quote" else "内部结晶"
                cite = (
                    f" [@{cry['citation_key']}]"
                    if (cry.get("source_kind") == "literature_quote" and cry.get("citation_key"))
                    else ""
                )
                snippet = str(cry.get("content") or "")[:160].replace("\n", " ")
                ln = f"- {pin}[{origin}/{cry.get('crystal_type', 'insight')}]{cite} **{cry['title']}**：{snippet}"
                if c_used + len(ln) + 2 > remaining_c:
                    break
                c_lines.append(ln)
                c_used += len(ln) + 2
            if len(c_lines) > 1:
                blocks.append("\n".join(c_lines))

    if asset_index:
        remaining = max_chars - sum(len(b) for b in blocks) - (4 if blocks else 0)
        if remaining >= 120:
            blocks.append(asset_index[:remaining])

    return "\n\n".join(blocks)


def render_knowledge_ledger_md(project_id: str) -> str:
    """Render a clean Markdown ledger containing ONLY confirmed findings and regular active cards."""
    pid = project_id if project_id and project_id != "all" else "default"
    proj = storage.get_project(pid)
    rec = storage.get_project_pipeline_record(pid)
    cards = list_active_verified_cards(pid, limit=200)
    candidates = storage.list_knowledge_cards(pid, status="candidate", limit=200)
    rejected = storage.list_knowledge_cards(pid, status="rejected", limit=200)
    archived = storage.list_knowledge_cards(pid, status="superseded", limit=60)
    lines = [
        f"# ProbeLab Project Knowledge Metabolism Ledger — {proj['name'] if proj else pid}",
        "",
        f"- Project ID: `{pid}`",
        f"- Goal: {rec.get('goal') or '（未设定项目目标）'}",
        f"- Active Confirmed Cards: {len(cards)} | Pending Candidates (excluded): {len(candidates)} | Rejected (excluded): {len(rejected)} | Archived: {len(archived)}",
        "",
    ]
    labels = [
        ("method_decision", "## 1. 锁定方向与方法共识 (Method Decisions)"),
        ("verified_finding", "## 2. 已确认结论 (Confirmed Findings)"),
        ("failure_lesson", "## 3. 失败实验教训与负向约束 (Failure Lessons & Negative Constraints)"),
        ("literature_evidence", "## 4. 文献证据卡 (Literature Evidence Cards)"),
    ]
    for ctype, heading in labels:
        sub = [c for c in cards if c["card_type"] == ctype]
        lines.append(heading)
        if not sub:
            lines.append("- （暂无记录）")
        else:
            for c in sub:
                pin = "[PINNED] " if c.get("pinned") else ""
                ref = f" (`{c['doi_or_ref']}`)" if c.get("doi_or_ref") else ""
                vlabel = _verification_source_label(c)
                lines.append(
                    f"- {pin}**{c['title']}**{ref} · 置信度 {int(round(c['confidence'] * 100))}% · 确认来源：{vlabel} · 原始来源：{c.get('source_label') or c.get('source_type')}"
                )
                if c.get("summary"):
                    lines.append(f"  - 摘要：{c['summary']}")
                if c.get("review_note") and ctype == "verified_finding":
                    lines.append(f"  - 复核说明：{c['review_note']}")
                if c.get("avoid_rule"):
                    lines.append(f"  - 避坑约束：{c['avoid_rule']}")
        lines.append("")
    return "\n".join(lines)


def sync_project_knowledge_ledger(project_id: str) -> Path | None:
    """Write knowledge_metabolism.md directly into the project's workspace directory."""
    proj = storage.get_project(project_id)
    if not proj or not proj.get("cwd"):
        return None
    try:
        out = Path(proj["cwd"]) / "knowledge_metabolism.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_knowledge_ledger_md(project_id), encoding="utf-8")
        return out
    except Exception:
        return None


def compute_project_pipeline(project_id: str, *, strict: bool = False) -> dict[str, Any]:
    """Assemble live 6-stage Project Pipeline + Submission Checklist + Knowledge Summary."""
    from . import brainstorm as bs_mod
    from . import paper_studio

    pid = resolve_project_id(project_id, strict=strict)
    proj = storage.get_project(pid) or storage.list_projects()[0]
    pid = proj["id"]
    rec = storage.get_project_pipeline_record(pid)

    brainstorms = bs_mod.list_sessions(project_id=pid)
    convs = storage.list_conversations(project_id=pid)
    papers_raw = storage.list_paper_projects(project_id=pid)
    papers = [storage.get_paper_project(p["id"]) or p for p in papers_raw]
    library_papers = storage.list_project_papers(pid, limit=500)
    hypotheses = storage.list_research_hypotheses(pid, limit=200)
    precedent_checks = storage.list_precedent_checks(pid, limit=200)
    replication_runs = storage.list_replication_runs(pid, limit=100)
    active_cards = list_active_verified_cards(pid, limit=300)
    candidate_cards = storage.list_knowledge_cards(pid, status="candidate", limit=300)
    rejected_cards = storage.list_knowledge_cards(pid, status="rejected", limit=300)
    archived_cards = storage.list_knowledge_cards(pid, status="superseded", limit=100) + storage.list_knowledge_cards(
        pid, status="deprecated", limit=100
    )

    # Aggregate real metrics across ProbeLab modules
    locked_hypotheses = [s for s in brainstorms if s.get("selected_direction_id")]
    locked_hyp_cards = [
        h for h in hypotheses if h.get("status") in {"selected", "approved", "verified", "validated", "promoted"}
    ]
    indexed_lib_papers = [
        p
        for p in library_papers
        if str(p.get("fulltext_status") or "") == "indexed" or int(p.get("fulltext_pages") or p.get("page_count") or 0) > 0
    ]
    completed_rep_runs = [
        r
        for r in replication_runs
        if str(r.get("status") or "").lower()
        in {"passed_exact", "discrepancy_rounding_explained", "completed", "passed", "done"}
    ]
    lit_cards = [c for c in active_cards if c["card_type"] == "literature_evidence"]
    finding_cards = [c for c in active_cards if c["card_type"] == "verified_finding"]
    failure_cards = [c for c in active_cards if c["card_type"] == "failure_lesson"]
    method_cards = [c for c in active_cards if c["card_type"] == "method_decision"]

    brainstorm_lit_count = sum(len(s.get("literature") or []) for s in brainstorms)
    exp_convs = [c for c in convs if c.get("workspace_mode") in {"focused", "auto_discovery", "chat"}]

    all_figures: list[dict[str, Any]] = []
    csv_bound_figs = 0
    fdv_analyzed_figs = 0
    best_readiness = 0
    has_clean_numbers = False
    has_clean_bib = False
    has_all_figs_referenced = False
    has_complete_sections = False
    has_compiled_pdf = False
    total_bib_verified = 0
    total_bib_issues = 0

    for p in papers:
        figs = p.get("figures") or []
        all_figures.extend(figs)
        csv_bound_figs += sum(1 for f in figs if f.get("data_file_path"))
        fdv_analyzed_figs += sum(1 for f in figs if (f.get("vision_analysis") or {}).get("chart_type"))
        if p.get("cwd") and (Path(p["cwd"]) / "main.pdf").is_file():
            has_compiled_pdf = True
        det = (p.get("review_report") or {}).get("deterministic") or {}
        if det:
            sc = int(det.get("readiness_score") or 0)
            best_readiness = max(best_readiness, sc)
            if not det.get("ungrounded_numbers") and not det.get("stat_sanity_issues"):
                has_clean_numbers = True
            if figs and not det.get("dangling_fig_refs") and not det.get("unreferenced_figs"):
                has_all_figs_referenced = True
            if not det.get("missing_sections"):
                has_complete_sections = True
        bcounts = (p.get("bib_report") or {}).get("counts") or {}
        if bcounts:
            total_bib_verified += int(bcounts.get("verified") or 0)
            issues_n = int(bcounts.get("fabricated") or 0) + int(bcounts.get("retracted") or 0) + int(bcounts.get("mismatch") or 0)
            total_bib_issues += issues_n
            if int(bcounts.get("verified") or 0) > 0 and issues_n == 0 and not (p.get("bib_report") or {}).get("missing_in_bib"):
                has_clean_bib = True

    auto_flags = {
        "has_manuscript": len(papers) > 0,
        "figures_verified": has_all_figs_referenced,
        "numbers_grounded": has_clean_numbers,
        "bibtex_clean": has_clean_bib,
        "sections_complete": has_complete_sections,
        "repro_ready": (len(exp_convs) > 0 or csv_bound_figs > 0) and len(active_cards) > 0,
        "pdf_compiled": has_compiled_pdf,
    }

    # Build interactive Submission Checklist (merge saved manual ticks + live auto-checks)
    saved_checks = {str(x.get("id")): x for x in (rec.get("checklist") or []) if isinstance(x, dict) and x.get("id")}
    checklist: list[dict[str, Any]] = []
    for item in DEFAULT_SUBMISSION_CHECKLIST:
        sid = item["id"]
        prev = saved_checks.get(sid) or {}
        auto_ok = bool(auto_flags.get(item["auto_key"], False)) if item["auto_key"] else False
        has_manual = "checked" in prev
        checked = bool(prev["checked"]) if has_manual else auto_ok
        checklist.append(
            {
                "id": sid,
                "title": item["title"],
                "detail": item["detail"],
                "auto_verified": auto_ok,
                "manual_override": has_manual,
                "checked": checked,
                "note": str(prev.get("note") or ""),
            }
        )
    checklist_done = sum(1 for c in checklist if c["checked"])

    # Auto-derive status & summary for each of the 6 lifecycle stages
    overrides = rec.get("stage_overrides") or {}

    def _stage_payload(
        sid: str,
        auto_status: str,
        metric_label: str,
        summary: str,
        artifacts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        meta = next(s for s in PIPELINE_STAGES if s["id"] == sid)
        ov = overrides.get(sid) if isinstance(overrides.get(sid), dict) else {}
        manual_status = str(ov.get("status") or "")
        effective_status = manual_status if manual_status in {"not_started", "in_progress", "completed", "blocked"} else auto_status
        return {
            **meta,
            "auto_status": auto_status,
            "manual_status": manual_status,
            "status": effective_status,
            "note": str(ov.get("note") or ""),
            "metric_label": metric_label,
            "summary": summary,
            "artifacts": artifacts[:6],
        }

    ideation_artifacts = [
        {"id": s["id"], "title": s["title"], "meta": f"阶段: {s['stage']} · {len(s.get('directions') or [])} 方向", "kind": "brainstorm"}
        for s in brainstorms[:3]
    ] + [
        {"id": h["id"], "title": h["title"], "meta": f"假说:{h['status']} · 反查新:{h.get('novelty_verdict', 'unchecked')}", "kind": "hypothesis"}
        for h in hypotheses[:3]
    ]
    lit_artifacts = [
        {"id": p["id"], "title": p["title"], "meta": f"{p.get('year') or 'n.d.'} · {int(p.get('fulltext_pages') or 0)} 页全文" if int(p.get("fulltext_pages") or 0) > 0 else (p.get("doi") or "题录"), "kind": "library_paper"}
        for p in library_papers[:4]
    ] + [
        {"id": c["id"], "title": c["title"], "meta": c.get("doi_or_ref") or c.get("source_label") or "", "kind": "knowledge"}
        for c in lit_cards[:2]
    ]
    exp_artifacts = [
        {"id": r["id"], "title": _replication_run_label(r), "meta": f"复现 · {r.get('status', '')}", "kind": "replication"}
        for r in replication_runs[:2]
    ] + [
        {"id": c["id"], "title": c["title"], "meta": f"{c['workflow_mode']} · {c['status']}", "kind": "conversation"}
        for c in exp_convs[:4]
    ]

    stages = [
        _stage_payload(
            "ideation",
            "completed" if (locked_hypotheses or locked_hyp_cards) else ("in_progress" if (brainstorms or hypotheses or precedent_checks) else "not_started"),
            f"{len(hypotheses)} 条假说 · {len(precedent_checks)} 次反查新 · {len(brainstorms)} 场头脑风暴",
            (
                f"已锁定 {len(locked_hypotheses) + len(locked_hyp_cards)} 条研究方向/假说，完成 {len(precedent_checks)} 次反查新，沉淀 {len(method_cards)} 条方法共识。"
                if (brainstorms or hypotheses or precedent_checks)
                else "尚未启动假说生成或头脑风暴，可基于项目文献库挖掘空白并验证新颖性。"
            ),
            ideation_artifacts,
        ),
        _stage_payload(
            "literature",
            "completed" if (len(lit_cards) >= 3 or total_bib_verified >= 2 or len(indexed_lib_papers) >= 2 or len(library_papers) >= 5) else ("in_progress" if (lit_cards or brainstorm_lit_count > 0 or total_bib_verified > 0 or library_papers) else "not_started"),
            f"{len(library_papers)} 篇项目文献（{len(indexed_lib_papers)} 全文）· {len(lit_cards)} 张证据卡 · {total_bib_verified} 条校验 BibTeX",
            (
                f"项目文献库收录 {len(library_papers)} 篇（已索引全文 {len(indexed_lib_papers)} 篇），已确认 {len(lit_cards)} 张文献证据卡。"
                if (library_papers or lit_cards or brainstorm_lit_count)
                else "建议在项目文献库检索建库或上传 PDF，并通过 /search 或论文工坊核验核心引文。"
            ),
            lit_artifacts,
        ),
        _stage_payload(
            "experiments",
            "completed" if (len(finding_cards) >= 2 or len(completed_rep_runs) >= 1) else ("in_progress" if (exp_convs or finding_cards or failure_cards or candidate_cards or replication_runs) else "not_started"),
            f"{len(exp_convs)} 次会话 · {len(replication_runs)} 次复现 · {len(finding_cards)} 已确认 / {len(candidate_cards)} 待审",
            (
                f"已确认 {len(finding_cards)} 条结论、复现运行 {len(replication_runs)} 次、待复核 {len(candidate_cards)} 条候选、沉淀 {len(failure_cards)} 条失败教训。"
                if (exp_convs or finding_cards or failure_cards or candidate_cards or replication_runs)
                else "尚未开展计算或实验记录，可在对话、自主探索或复现面板运行实验并复核证据。"
            ),
            exp_artifacts,
        ),
        _stage_payload(
            "figures",
            "completed" if (all_figures and (csv_bound_figs > 0 or fdv_analyzed_figs > 0)) else ("in_progress" if all_figures else "not_started"),
            f"{len(all_figures)} 张图件 · {csv_bound_figs} 份 CSV · {fdv_analyzed_figs} 次读图",
            f"已入库 {len(all_figures)} 张发表级数据图，其中 {csv_bound_figs} 张绑定原始 CSV 真相表。" if all_figures else "前往「论文工坊 2.0 → 科研图件库」批量上传实验结果图与 CSV 表格。",
            [{"id": f["id"], "title": f"Fig. {f['order_index']} · {f['title']}", "meta": f"{f['label']} · {f['file_kind'].upper()}", "kind": "figure", "paper_id": f["paper_id"]} for f in all_figures[:6]],
        ),
        _stage_payload(
            "manuscript",
            "completed" if (papers and best_readiness >= 85) else ("in_progress" if papers else "not_started"),
            f"{len(papers)} 篇论文 · 最高就绪度 {best_readiness}/100" if papers else "0 篇论文项目",
            f"已关联 {len(papers)} 篇 LaTeX 手稿，独立审稿就绪度最高 {best_readiness}/100。" if papers else "在论文工坊 2.0 创建目标顶会手稿并一键图文联合起草 Results & Discussion。",
            [{"id": p["id"], "title": p["title"], "meta": f"{p['venue_id']} · {len(p.get('figures') or [])} 图", "kind": "paper"} for p in papers[:5]],
        ),
        _stage_payload(
            "submission",
            "completed" if checklist_done == len(checklist) else ("in_progress" if checklist_done >= 3 else "not_started"),
            f"投稿清单 {checklist_done}/{len(checklist)} 项已就绪",
            f"已完成 {checklist_done}/{len(checklist)} 项投稿合规自检（自动校验 {sum(1 for c in checklist if c['auto_verified'])} 项）。",
            [{"id": c["id"], "title": c["title"], "meta": "已通过" if c["checked"] else "待核查", "kind": "check"} for c in checklist if not c["checked"]][:4],
        ),
    ]

    completed_stages = sum(1 for s in stages if s["status"] == "completed")
    in_progress_stages = sum(1 for s in stages if s["status"] == "in_progress")
    overall_pct = int(round((completed_stages * 100 + in_progress_stages * 45) / max(1, len(stages))))

    target_venue = paper_studio.get_venue(rec.get("target_venue_id") or "") if rec.get("target_venue_id") else None
    if not target_venue and papers:
        target_venue = paper_studio.get_venue(papers[0].get("venue_id") or "")

    return {
        "project": proj,
        "goal": rec.get("goal") or "",
        "target_venue_id": rec.get("target_venue_id") or (target_venue["id"] if target_venue else ""),
        "target_venue": target_venue,
        "auto_inject_knowledge": bool(rec.get("auto_inject_knowledge", True)),
        "last_metabolized_at": rec.get("last_metabolized_at") or 0,
        "overall_progress": min(100, overall_pct),
        "stages": stages,
        "checklist": checklist,
        "assets_summary": {
            "library_papers": len(library_papers),
            "library_fulltext_papers": len(indexed_lib_papers),
            "hypotheses": len(hypotheses),
            "locked_hypotheses": len(locked_hyp_cards),
            "precedent_checks": len(precedent_checks),
            "replication_runs": len(replication_runs),
            "completed_replication_runs": len(completed_rep_runs),
        },
        "knowledge_summary": {
            "active_total": len(active_cards),
            "candidate_total": len(candidate_cards),
            "rejected_total": len(rejected_cards),
            "archived_total": len(archived_cards),
            "verified_finding": len(finding_cards),
            "literature_evidence": len(lit_cards),
            "failure_lesson": len(failure_cards),
            "method_decision": len(method_cards),
            "pinned": sum(1 for c in active_cards if c.get("pinned")),
        },
        "knowledge_cards": [enrich_knowledge_card(c) for c in active_cards[:80]],
    }
