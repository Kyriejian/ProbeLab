"""Structured research run comparison, secure evidence traceback, and automatic failure diagnostics (Batch F2).

100% deterministic and offline: NEVER calls any LLM, gateway, or user config/secrets.
Strictly enforces project isolation, symlink & path-traversal rejection, file allowlists,
live SHA-256 / file-stamp re-verification, and privacy-safe summary exports matching UI state.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .. import storage
from . import compound_clause_audit, discovery, replication_audit

EVIDENCE_DIR_ALLOWLIST: frozenset[str] = frozenset({
    "audit_record.json",
    "results.json",
    "diagnostics.json",
    "remediated_diagnostics.json",
    "results_summary.csv",
    "audit_report.md",
})

RUNS_DIR_ALLOWLIST: frozenset[str] = frozenset({
    "report.md",
    "research-log.md",
    "manifest.json",
    "error-report.md",
})

FORBIDDEN_FILENAMES: frozenset[str] = frozenset({
    "paper.pdf",
    "data.csv",
    "penguins.csv",
    "pages.json",
    "fulltext.md",
    "messages.json",
    "config.json",
    ".env",
})

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]{8,}\b"),
    re.compile(r'(?i)("?(?:api_key|authorization|secret|token)"?\s*[:=]\s*"?)[^"\s,;]{4,}("?)'),
    re.compile(r"\b[A-Za-z]:\\[^\s\"'<>|]{2,}"),
)

VERDICT_ZH: dict[str, str] = {
    "PASS": "通过",
    "REVISE": "待修订",
    "BLOCKED": "受阻",
    "UNVERIFIED": "证据不足",
}

PHASE_ZH: dict[str, str] = {
    "prepare": "准备证据",
    "plan": "制定方案",
    "work": "并行执行",
    "review": "独立复核",
    "deliver": "汇总交付",
    "done": "已完成",
}


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _redact_text(text: str, limit: int = 800) -> str:
    s = str(text or "")
    for pat in SECRET_PATTERNS:
        if pat.groups >= 2:
            s = pat.sub(r"\1[redacted]\2", s)
        else:
            s = pat.sub("[redacted]", s)
    s = s.strip()
    if len(s) > limit:
        return s[: limit - 1] + "…"
    return s


def _sanitize_rel_path(path: str) -> str:
    raw = str(path or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:/", raw):
        return ""
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return ""
    return "/".join(parts)


def _validate_allowlisted_workspace_file(workspace_root: Path, rel_path: str) -> Path:
    """Strictly validate relative path against allowlist, traversal, forbidden names, and symlinks."""
    clean = _sanitize_rel_path(rel_path)
    if not clean:
        raise PermissionError("拒绝访问：文件路径非法或包含绝对路径/越界跳转。")
    parts = clean.split("/")
    fname = parts[-1]
    fname_lower = fname.lower()
    if (
        fname_lower in FORBIDDEN_FILENAMES
        or fname_lower.endswith((".env", ".key", ".pem", ".sqlite", ".db", ".pdf"))
    ):
        raise PermissionError(f"拒绝访问受保护或敏感文件：{fname}")

    allowed = False
    if len(parts) == 2 and parts[0] == "evidence" and fname in EVIDENCE_DIR_ALLOWLIST:
        allowed = True
    elif len(parts) == 3 and parts[0] == "runs" and re.fullmatch(r"[A-Za-z0-9_-]{4,64}", parts[1]) and fname in RUNS_DIR_ALLOWLIST:
        allowed = True
    if not allowed:
        raise PermissionError(f"拒绝访问白名单之外的路径：{clean}")

    root_resolved = workspace_root.resolve()
    cur = workspace_root
    for segment in parts:
        cur = cur / segment
        if cur.is_symlink():
            raise PermissionError(f"拒绝读取符号链接路径：{clean}")
    if cur.exists():
        resolved = cur.resolve()
        try:
            resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise PermissionError(f"拒绝访问工作区之外的路径：{clean}") from exc
    return cur


def diagnose_run(ctx: dict[str, Any]) -> dict[str, Any]:
    """Classify a research or replication run from structured signals (zero LLM, never modifies history)."""
    status = str(ctx.get("status") or "").lower()
    outcome = str(ctx.get("outcome") or "").lower()
    verdict_status = str(ctx.get("verdict_status") or "").lower()
    phase = str(ctx.get("phase") or "")
    round_num = int(ctx.get("round") or 1)
    error_text = _redact_text(str(ctx.get("error") or ctx.get("last_error") or ""), 500)
    err_low = error_text.lower()
    backoffs = list(ctx.get("backoffs") or [])
    telemetry = list(ctx.get("call_telemetry") or [])
    reviews = list(ctx.get("reviews") or [])
    evidence = list(ctx.get("evidence") or [])
    plan_error = _redact_text(str(ctx.get("plan_error") or ""), 300)
    comparison = ctx.get("comparison") or {}
    tampered_files = list(ctx.get("tampered_files") or [])
    missing_files = list(ctx.get("missing_files") or [])

    stage_label = f"{PHASE_ZH.get(phase, phase or '未知阶段')}（第 {round_num} 轮）" if phase else f"第 {round_num} 轮"
    truncated_calls = [
        c for c in telemetry
        if str(c.get("finish_reason") or "").lower() in {"length", "max_tokens"} or c.get("status") == "truncated"
    ]
    retry_after_s: int | None = None
    for b in reversed(backoffs):
        ra = b.get("retry_after")
        if isinstance(ra, (int, float)) and ra > 0:
            retry_after_s = int(ra)
            break

    signals: list[str] = []
    if status:
        signals.append(f"运行状态={status}")
    if outcome:
        signals.append(f"调度终态={outcome}")
    if phase:
        signals.append(f"阶段={stage_label}")
    if len(evidence) > 0:
        signals.append(f"已登记工具证据={len(evidence)} 条")
    elif status in {"error", "partial"} and not verdict_status:
        signals.append("已登记工具证据=0 条")

    # 1. User stopped
    if status == "stopped" or verdict_status == "stopped":
        return {
            "code": "user_stopped",
            "category_label": "用户主动终止",
            "severity": "info",
            "domain": "user_action",
            "domain_label": "用户主动终止",
            "summary": "本次任务由用户手动停止，已保留停止前的阶段产物与文件，并非程序崩溃或科学结论失败。",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "打开会话继续研究", "action_type": "open_conversation"},
                {"label": "检查已有证据", "action_type": "open_evidence"},
            ],
            "system_cannot_determine": "系统无法判断您停止任务的原因是参数调整、临时中断还是方向变更，需由研究者决定是否手动恢复。",
        }

    # 2. Gateway model unavailable / Free models only
    if (
        "free models only" in err_low
        or "model_not_found" in err_low
        or ("404" in err_low and ("charges for it" in err_low or "not available" in err_low or "model" in err_low))
    ):
        signals.append("网关拒绝：HTTP 404 / model_not_found（仅免费模型限制）")
        return {
            "code": "gateway_free_only_model_unavailable",
            "category_label": "网关模型不可用（仅免费设置限制）",
            "severity": "error",
            "domain": "runtime_config",
            "domain_label": "程序停止 · 外部网关限制",
            "summary": "所选模型在当前网关「仅免费模型」策略下不可用或需付费，系统已按规则停止且未更改配置。",
            "affected_stage": stage_label,
            "retryable": False,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "打开模型配置", "action_type": "open_settings", "target": "chat"},
                {"label": "改用已授权本机模型", "action_type": "open_settings", "target": "chat"},
            ],
            "system_cannot_determine": "系统不会自动关闭网关的「仅免费模型」开关或切换付费账户；需研究者确认授权模型策略或切换至本机开源权重。",
        }

    # 3. Rate limited (HTTP 429 / Retry-After)
    has_429_backoff = any(str(b.get("code") or "") in {"429", "rate_limit_error", "rate_limit_exceeded"} for b in backoffs)
    if has_429_backoff or "429" in err_low or "rate_limit" in err_low or "限流" in error_text or "每日限额" in error_text:
        if retry_after_s:
            signals.append(f"Retry-After={retry_after_s}s")
        signals.append(f"退避次数={len(backoffs) or 1}")
        wait_hint = f"建议等待 {retry_after_s} 秒后再手动重试。" if retry_after_s else "请等待配额窗口恢复后再手动重试。"
        return {
            "code": "rate_limited_429",
            "category_label": "接口限流（HTTP 429）",
            "severity": "warning",
            "domain": "runtime_config",
            "domain_label": "程序停止 · 供应商限流",
            "summary": f"模型接口触发频率或额度限制（HTTP 429），{wait_hint}",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": retry_after_s,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "打开会话查看退避记录", "action_type": "open_conversation"},
                {"label": "检查模型配置与并发设置", "action_type": "open_settings", "target": "chat"},
            ],
            "system_cannot_determine": "系统无法确认服务商账户剩余配额与并发政策，也不会绕过 Retry-After 自动高频重试。",
        }

    # 4. Missing API key / auth failure
    if (
        status == "needs_api_key"
        or "api key" in err_low
        or "密钥" in error_text
        or "401" in err_low
        or "403" in err_low
        or "拒绝授权" in error_text
        or "authentication_error" in err_low
    ):
        signals.append("缺少可用模型密钥或接口鉴权被拒")
        return {
            "code": "missing_api_key",
            "category_label": "缺少模型密钥或未授权",
            "severity": "error",
            "domain": "runtime_config",
            "domain_label": "程序停止 · 配置缺失",
            "summary": "当前未配置有效对话模型 API Key，或接口返回鉴权拒绝；离线双路复算与核查包导出不受影响。",
            "affected_stage": stage_label,
            "retryable": False,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "前往对话模型设置", "action_type": "open_settings", "target": "chat"},
            ],
            "system_cannot_determine": "系统不会读取外部凭据文件或自动代填密钥，需研究者自行在设置中配置有效接口或本机模型端点。",
        }

    # 5. Connection / Timeout
    if any(k in err_low for k in ("connecttimeout", "readtimeout", "connecterror", "timeout", "timed out", "connection refused", "连接失败", "超时")):
        signals.append("网络或本机服务连接超时")
        return {
            "code": "connection_timeout",
            "category_label": "模型服务连接超时",
            "severity": "error",
            "domain": "program_stop",
            "domain_label": "程序停止 · 连接异常",
            "summary": "请求模型端点超时或无法建立连接，本轮执行已中断并保留已完成阶段记录。",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "检查模型服务地址与运行状态", "action_type": "open_settings", "target": "chat"},
                {"label": "查看中断前会话记录", "action_type": "open_conversation"},
            ],
            "system_cannot_determine": "系统无法区分是本机推理服务未启动、端口占用还是上游网络拥堵，需研究者确认服务连通性后手动重试。",
        }

    # 6. Output truncated (length / max_tokens)
    if truncated_calls or "输出已达到上限" in error_text or "max_tokens" in err_low or "finish_reason=length" in err_low:
        if truncated_calls:
            c0 = truncated_calls[-1]
            signals.append(f"调用 #{c0.get('seq')} ({c0.get('role') or c0.get('phase')}) finish_reason={c0.get('finish_reason')}")
        return {
            "code": "output_truncated",
            "category_label": "模型输出截断（达到长度上限）",
            "severity": "error",
            "domain": "model_protocol",
            "domain_label": "程序停止 · 模型输出截断",
            "summary": "模型生成达到上下文或 max_tokens 上限，输出不完整，系统拒绝将截断文本映射为通过。",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "检查截断阶段与上下文参数", "action_type": "open_conversation"},
                {"label": "使用受控小模型模式或更换长上下文模型", "action_type": "open_settings", "target": "chat"},
            ],
            "system_cannot_determine": "系统无法补全被截断的推理后半段，也不能假设模型本意为通过；需精简上下文、启用结构化约束或换用更大上下文模型重跑。",
        }

    # 7. Evidence missing or changed
    if (
        outcome == "changed"
        or tampered_files
        or missing_files
        or "已被修改" in error_text
        or "已缺失" in error_text
        or "校验和不一致" in error_text
        or (status == "partial" and outcome == "unverified" and len(evidence) == 0)
    ):
        if tampered_files:
            signals.append(f"变更文件={', '.join(tampered_files[:4])}")
        if missing_files:
            signals.append(f"缺失文件={', '.join(missing_files[:4])}")
        return {
            "code": "evidence_missing_or_changed",
            "category_label": "证据文件缺失或已变更",
            "severity": "error",
            "domain": "scientific_evidence",
            "domain_label": "科研证据不足 · 完整性拦截",
            "summary": "本轮复核引用的证据文件在读取后发生变更、已缺失，或全程未登记任何有效工具证据，系统已阻止通过。",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "核查证据完整性详情", "action_type": "open_evidence"},
                {"label": "重新运行离线复算生成核查文件", "action_type": "open_custom_lab"},
            ],
            "system_cannot_determine": "系统可检测文件字节与 SHA-256 变化，但无法判断变更是研究者有意修订还是误覆盖，需人工核实后重新执行。",
        }

    # 8. Model format / protocol error
    if (
        plan_error
        or "未返回 json" in err_low
        or "任务格式错误" in error_text
        or "没有返回有效文本" in error_text
        or "无效的 choices" in error_text
        or "无效的数据格式" in error_text
    ):
        if plan_error:
            signals.append(f"规划解析失败：{plan_error[:120]}")
        return {
            "code": "model_format_error",
            "category_label": "模型输出格式或协议错误",
            "severity": "error",
            "domain": "model_protocol",
            "domain_label": "程序停止 · 协议解析失败",
            "summary": "模型未按要求返回有效 JSON 任务图或有效文本，调度器已拒绝派发或自动通过。",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "查看原始阶段记录", "action_type": "open_conversation"},
                {"label": "调整模型或启用结构化约束", "action_type": "open_settings", "target": "chat"},
            ],
            "system_cannot_determine": "系统无法判断模型协议失败是偶发采样波动还是当前模型能力不足，需检查模型设置或降低任务复杂度。",
        }

    # 8b. Genuine incomplete required workers / unsatisfied dependencies (never triggered if rework recovered all!)
    if outcome == "dependencies":
        return {
            "code": "task_dependencies_incomplete",
            "category_label": "必需子任务未全部完成（存在失败或依赖阻塞）",
            "severity": "warning",
            "domain": "workflow_execution",
            "domain_label": "调度与依赖未闭环",
            "summary": "当前轮次仍有必需子任务失败、跳过或前置依赖未满足，已保留已完成部分结果及历史失败记录，未放行通过。",
            "affected_stage": stage_label if phase != "done" else f"并行执行（第 {round_num} 轮）",
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "查看失败或跳过的子任务记录", "action_type": "open_conversation"},
            ],
            "system_cannot_determine": "系统无法自动判断子任务失败是偶发输出截断还是角色拆分超出当前模型能力，需检查任务失败原因后再重试。",
        }

    # 9. Independent review not passed (BLOCKED / REVISE / UNVERIFIED / round_limit)
    last_rev = reviews[-1] if reviews else None
    last_verdict = str((last_rev or {}).get("verdict") or "").upper()
    if (
        outcome in {"blocked", "round_limit", "unverified"}
        or last_verdict in {"BLOCKED", "REVISE", "UNVERIFIED"}
        or verdict_status == "blocked"
    ):
        if last_rev:
            checks = last_rev.get("checks") or []
            c_summary = " / ".join(f"C{i+1}:{c.get('verdict')}" for i, c in enumerate(checks))
            if c_summary:
                signals.append(f"分项裁定={c_summary}")
            cited = last_rev.get("evidence") or []
            signals.append(f"评审引用={','.join(cited) or '无'}")
        return {
            "code": "review_not_passed",
            "category_label": f"独立复核未通过（{VERDICT_ZH.get(last_verdict, outcome or '受阻')}）",
            "severity": "warning",
            "domain": "scientific_evidence",
            "domain_label": "科研证据不足 · 复核拦停",
            "summary": (
                "科研流程已完整执行至交付，但独立复核对部分或全部条款判定未通过/受阻；"
                "系统保留原始裁定，未将结论写入已确认知识库。"
            ),
            "affected_stage": stage_label if phase != "done" else f"独立复核（第 {round_num} 轮）",
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "逐条查看证据与复核分歧", "action_type": "open_evidence"},
                {"label": "在对比视图对照历史运行", "action_type": "switch_compare"},
            ],
            "system_cannot_determine": (
                "系统无法自动判定复核受阻是因为科学结论本身不成立、证据缺口未补齐（如未运行作者原始脚本），"
                "还是小模型保守误判；需研究者逐条核对 [E#] 原文与数值证据。"
            ),
        }

    # 10. Numeric discrepancy (e.g., rounding order 88.16% vs 88.15%)
    if (
        verdict_status == "discrepancy_rounding_explained"
        or (comparison and comparison.get("methods_agree") and not comparison.get("matches_printed"))
    ):
        return {
            "code": "numeric_discrepancy",
            "category_label": "双路计算一致但与论文印刷值存在差异",
            "severity": "warning",
            "domain": "scientific_evidence",
            "domain_label": "科研证据边界 · 舍入/口径差异",
            "summary": (
                "本机两条独立数值路径结果一致，但直接舍入结果与论文印刷值存在微小差异（如分项舍入顺序可解释的 0.01 个百分点差异），"
                "保留差异标记供研究者核实。"
            ),
            "affected_stage": "数值核对与舍入审计",
            "retryable": False,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "查看双路数值与核查文件", "action_type": "open_evidence"},
                {"label": "与同项目其他运行对比", "action_type": "switch_compare"},
            ],
            "system_cannot_determine": "仅凭公开论文文本与数据表无法确认作者原始脚本的实际舍入顺序，需获取并运行作者原始代码确认。",
        }

    # 11. Verified pass
    if outcome == "passed" or verdict_status == "passed_exact":
        return {
            "code": "passed_verified",
            "category_label": "核查通过",
            "severity": "ok",
            "domain": "verified",
            "domain_label": "已通过当前核对清单",
            "summary": "本轮所有必选核对项均关联有效只读证据且文件指纹未变更。",
            "affected_stage": "已完成",
            "retryable": False,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "回看已登记证据", "action_type": "open_evidence"},
                {"label": "与同项目运行对照", "action_type": "switch_compare"},
            ],
            "system_cannot_determine": "通过仅覆盖本次登记的单一指标、数据版本与核对清单，不代表整篇论文其他图表或因果推论已获证实。",
        }

    # 12. Call limit / unknown fallback
    if outcome == "call_limit":
        return {
            "code": "call_limit_reached",
            "category_label": "达到本轮调用上限",
            "severity": "warning",
            "domain": "program_stop",
            "domain_label": "程序停止 · 预算上限",
            "summary": "已达到设定的最大模型调用次数上限，调度器主动停止并保留已完成阶段产物。",
            "affected_stage": stage_label,
            "retryable": True,
            "retry_after_s": None,
            "evidence_signals": signals,
            "next_steps": [
                {"label": "查看已留存证据", "action_type": "open_evidence"},
                {"label": "打开会话调整预算后继续", "action_type": "open_conversation"},
            ],
            "system_cannot_determine": "系统无法预估继续追加调用能否使剩余核对项通过，需研究者根据已有证据决定是否追加预算。",
        }

    return {
        "code": "unknown_state",
        "category_label": "未分类异常或历史不完整状态",
        "severity": "warning" if status in {"partial", "interrupted", "paused"} else "error",
        "domain": "program_stop" if status == "error" else "scientific_evidence",
        "domain_label": "程序停止 · 待人工排查" if status == "error" else "状态未完结",
        "summary": error_text or "当前记录缺少足够的结构化诊断字段，系统不猜测失败原因，请查看原会话或证据详情。",
        "affected_stage": stage_label,
        "retryable": status in {"error", "interrupted", "paused", "partial"},
        "retry_after_s": retry_after_s,
        "evidence_signals": signals,
        "next_steps": [
            {"label": "回看原会话日志", "action_type": "open_conversation"},
            {"label": "检查已登记证据", "action_type": "open_evidence"},
        ],
        "system_cannot_determine": "记录中缺少明确错误码或阶段清单（可能为旧版历史记录），需研究者人工核对。",
    }


def _load_research_run_snapshot(conv: dict[str, Any], run_id: str = "") -> dict[str, Any] | None:
    """Extract persisted manifest + message parts for a multi-role research conversation (strictly non-replication)."""
    msgs = storage.list_messages(conv["id"])
    target_msg = None
    target_prog = None
    for msg in reversed(msgs):
        if msg.get("role") != "assistant":
            continue
        parts = msg.get("parts") or []
        prog = next((p for p in parts if isinstance(p, dict) and p.get("type") == "research_progress"), None)
        if not prog:
            continue
        if prog.get("replication"):
            continue
        if run_id and str(prog.get("run_id") or "") != run_id:
            continue
        target_msg = msg
        target_prog = prog
        break
    if not target_msg or not target_prog:
        return None

    parts = target_msg.get("parts") or []
    cwd = Path(conv["cwd"])
    folder_rel = _sanitize_rel_path(str(target_prog.get("folder") or ""))
    manifest_data: dict[str, Any] = {}
    has_manifest = False
    if folder_rel and folder_rel.startswith("runs/"):
        try:
            mpath = _validate_allowlisted_workspace_file(cwd, f"{folder_rel}/manifest.json")
            if mpath.is_file():
                manifest_data = json.loads(mpath.read_text(encoding="utf-8"))
                has_manifest = True
        except Exception:
            manifest_data = {}

    meta = conv.get("metadata") or {}
    msg_meta = target_msg.get("metadata") or {}
    grounded_hashes: dict[str, str] = {}
    if isinstance(meta.get("grounded_evidence_hashes"), dict):
        grounded_hashes.update(meta["grounded_evidence_hashes"])
    if isinstance(target_prog.get("grounded_evidence_hashes"), dict):
        grounded_hashes.update(target_prog["grounded_evidence_hashes"])
    if isinstance(manifest_data.get("grounded_evidence_hashes"), dict):
        grounded_hashes.update(manifest_data["grounded_evidence_hashes"])

    raw_evidence = manifest_data.get("evidence") or [
        p for p in parts if isinstance(p, dict) and p.get("evidence_id") and p.get("status") == "done"
    ]
    evidence_items: list[dict[str, Any]] = []
    tampered_files: list[str] = []
    missing_files: list[str] = []

    for e in raw_evidence:
        eid = str(e.get("evidence_id") or e.get("id") or "")
        if not eid:
            continue
        file_meta = e.get("file") if isinstance(e.get("file"), dict) else {}
        rel = _sanitize_rel_path(str(file_meta.get("path") or (e.get("input") or {}).get("path") or ""))
        check_status = "unverified_legacy"
        actual_sha = ""
        recorded_sha = (
            str(file_meta.get("sha256") or "").strip()
            or (grounded_hashes.get(Path(rel).name, "") if rel else "")
        )
        if rel:
            try:
                fpath = _validate_allowlisted_workspace_file(cwd, rel)
                if not fpath.is_file():
                    check_status = "missing"
                    missing_files.append(rel)
                else:
                    raw_b = fpath.read_bytes()
                    actual_sha = _sha256_bytes(raw_b)
                    st = fpath.stat()
                    sha_ok = bool(recorded_sha) and actual_sha == recorded_sha
                    stamp_ok = (
                        isinstance(file_meta.get("bytes"), int)
                        and isinstance(file_meta.get("modified_ns"), int)
                        and st.st_size == file_meta["bytes"]
                        and st.st_mtime_ns == file_meta["modified_ns"]
                    )
                    if recorded_sha and not sha_ok:
                        check_status = "changed"
                        tampered_files.append(rel)
                    elif file_meta.get("bytes") is not None and not stamp_ok and not sha_ok:
                        check_status = "changed"
                        tampered_files.append(rel)
                    elif sha_ok or stamp_ok:
                        check_status = "verified"
                    else:
                        check_status = "unverified_legacy"
            except PermissionError:
                check_status = "restricted"
        evidence_items.append(
            {
                "id": eid,
                "round": int(e.get("round") or 1),
                "tool": str(e.get("tool") or e.get("name") or "unknown"),
                "stage": str(e.get("stage") or ""),
                "file": rel,
                "recorded_bytes": file_meta.get("bytes"),
                "recorded_sha256": recorded_sha,
                "actual_sha256": actual_sha,
                "verification_status": check_status,
            }
        )

    reviews = manifest_data.get("reviews") or target_prog.get("reviews") or []
    registered_ids = [item["id"] for item in evidence_items]
    cited_ids_all: list[str] = []
    check_rows: list[dict[str, Any]] = []
    check_verdict_counts: dict[str, int] = {"PASS": 0, "REVISE": 0, "BLOCKED": 0, "UNVERIFIED": 0}
    latest_rev = reviews[-1] if reviews else None
    if latest_rev:
        for ev_id in latest_rev.get("evidence") or []:
            if ev_id not in cited_ids_all:
                cited_ids_all.append(str(ev_id))
        for idx, chk in enumerate(latest_rev.get("checks") or [], 1):
            v = str(chk.get("verdict") or "UNVERIFIED").upper()
            check_verdict_counts[v] = check_verdict_counts.get(v, 0) + 1
            c_evs = [str(x) for x in (chk.get("evidence") or [])]
            for ev_id in c_evs:
                if ev_id not in cited_ids_all:
                    cited_ids_all.append(ev_id)
            check_rows.append(
                {
                    "index": idx,
                    "item": str(chk.get("item") or ""),
                    "verdict": v,
                    "verdict_label": VERDICT_ZH.get(v, v),
                    "evidence": c_evs,
                }
            )

    uncited_ids = [eid for eid in registered_ids if eid not in cited_ids_all]
    repeated_single_citation = (
        len(registered_ids) >= 2
        and len(cited_ids_all) == 1
        and len(check_rows) >= 2
        and all(len(c["evidence"]) == 1 and c["evidence"][0] == cited_ids_all[0] for c in check_rows if c["evidence"])
    )
    coverage_warnings: list[str] = []
    if not registered_ids:
        coverage_warnings.append("本轮未登记任何真实工具证据 [E#]，无法支撑自动通过。")
    if repeated_single_citation:
        coverage_warnings.append(
            f"独立复核在多项条款中仅重复引用 {cited_ids_all[0]}，未覆盖其余已登记证据（{', '.join(uncited_ids)}）；引用存在不等于语义完整覆盖。"
        )
    elif uncited_ids and cited_ids_all:
        coverage_warnings.append(f"尚有 {len(uncited_ids)} 条已登记工具证据未被复核引用：{', '.join(uncited_ids)}。")
    if tampered_files:
        coverage_warnings.append(f"检测到 {len(tampered_files)} 个证据文件在读取后已变更：{', '.join(tampered_files)}。")
    if missing_files:
        coverage_warnings.append(f"检测到 {len(missing_files)} 个证据文件已缺失：{', '.join(missing_files)}。")

    telemetry = manifest_data.get("call_telemetry") or target_prog.get("call_telemetry") or []
    http_conc = manifest_data.get("http_concurrency") or discovery.summarize_http_concurrency(telemetry)
    tasks_raw = manifest_data.get("tasks") or [p for p in parts if isinstance(p, dict) and p.get("type") == "parallel_task"]
    tasks = []
    for t in tasks_raw:
        raw_pf = t.get("prior_failures") if isinstance(t.get("prior_failures"), list) else []
        safe_pf = []
        for pf in raw_pf:
            if isinstance(pf, dict):
                safe_pf.append(
                    {
                        "stage": str(pf.get("stage") or ""),
                        "status": str(pf.get("status") or ""),
                        "reason": _redact_text(str(pf.get("reason") or pf.get("error") or ""), 220),
                    }
                )
            elif pf:
                safe_pf.append({"stage": "", "status": "error", "reason": _redact_text(str(pf), 220)})
        tasks.append(
            {
                "round": int(t.get("round") or 1),
                "task_id": str(t.get("task_id") or ""),
                "name": str(t.get("name") or ""),
                "depends_on": list(t.get("depends_on") or []),
                "status": str(t.get("status") or ""),
                "seconds": t.get("seconds"),
                "reason": _redact_text(str(t.get("reason") or ""), 200),
                "activity": _redact_text(str(t.get("activity") or ""), 120),
                "reworked": bool(t.get("reworked")),
                "rework_reason": _redact_text(str(t.get("rework_reason") or ""), 160),
                "prior_failures": safe_pf,
            }
        )

    # Index fact catalog (supporting both dict {"facts": [...]} and legacy list shapes!)
    raw_fc = manifest_data.get("fact_catalog") or target_prog.get("fact_catalog")
    fc_list = raw_fc.get("facts") if isinstance(raw_fc, dict) else (raw_fc if isinstance(raw_fc, list) else [])
    fact_map: dict[str, dict[str, str]] = {}
    for raw_fact in list(fc_list or []):
        if isinstance(raw_fact, dict) and raw_fact.get("fact_id"):
            fid = str(raw_fact["fact_id"]).upper()
            fact_map[fid] = {
                "fact_id": fid,
                "evidence_id": str(raw_fact.get("evidence_id") or ""),
                "locator": str(raw_fact.get("locator") or ""),
                "summary": _redact_text(str(raw_fact.get("summary") or ""), 240),
            }
    remediation_raw = manifest_data.get("remediation") or target_prog.get("remediation")
    if isinstance(remediation_raw, dict):
        for act in remediation_raw.get("actions") or []:
            if not isinstance(act, dict):
                continue
            for af in [*(act.get("added_facts") or []), *(act.get("relocated_facts") or [])]:
                if isinstance(af, dict) and af.get("fact_id"):
                    fid = str(af["fact_id"]).upper()
                    fact_map.setdefault(
                        fid,
                        {
                            "fact_id": fid,
                            "evidence_id": str(af.get("evidence_id") or ""),
                            "locator": str(af.get("locator") or ""),
                            "summary": _redact_text(str(af.get("summary") or ""), 240),
                        },
                    )

    top_cv = manifest_data.get("claim_verification")
    structured_reviews: list[dict[str, Any]] = []
    fc_dict_for_reaudit = raw_fc if isinstance(raw_fc, dict) and raw_fc.get("facts") else None
    for r_pos, r in enumerate(reviews):
        if not isinstance(r, dict):
            continue
        is_last = r_pos == len(reviews) - 1
        cv_obj = r.get("claim_verification") or (top_cv if is_last else None)
        cv_by_idx: dict[int, dict[str, Any]] = {}
        if isinstance(cv_obj, dict):
            for ci, cc in enumerate(cv_obj.get("checks") or [], 1):
                if isinstance(cc, dict):
                    cv_by_idx[int(cc.get("check_index") or ci)] = cc
        reaudit = compound_clause_audit.reaudit_historical_review(
            {**r, "claim_verification": cv_obj} if cv_obj else r,
            fc_dict_for_reaudit,
        )
        reaudit_by_idx = reaudit.get("per_check") or {}
        checks_out: list[dict[str, Any]] = []
        for idx, c in enumerate(r.get("checks") or [], 1):
            if not isinstance(c, dict):
                continue
            cv_c = cv_by_idx.get(idx) or {}
            ra_c = reaudit_by_idx.get(idx) or {}
            fids = [str(x).upper() for x in (c.get("fact_ids") or []) if str(x).strip()]
            fact_details = [fact_map[fid] for fid in fids if fid in fact_map]
            raw_cgaps = cv_c.get("gaps") if isinstance(cv_c.get("gaps"), list) else []
            safe_cgaps = [
                {
                    "code": str(g.get("code") or ""),
                    "detail": _redact_text(str(g.get("detail") or ""), 240),
                    "actionable_hint": _redact_text(str(g.get("actionable_hint") or ""), 220),
                    "reworkable": bool(g.get("reworkable")),
                }
                for g in raw_cgaps
                if isinstance(g, dict)
            ]
            saved_v = str(c.get("verdict") or "UNVERIFIED").upper()
            ra_status = str(ra_c.get("reaudit_status") or "current_g4")
            ra_verdict = str(ra_c.get("reaudit_verdict") or saved_v).upper()
            ra_verdict_label = str(ra_c.get("reaudit_verdict_label") or VERDICT_ZH.get(ra_verdict, ra_verdict))
            checks_out.append(
                {
                    "index": idx,
                    "item": str(c.get("item") or ""),
                    "statement": _redact_text(str(c.get("statement") or cv_c.get("statement") or ""), 420),
                    "limitation": _redact_text(str(c.get("limitation") or cv_c.get("limitation") or ""), 360),
                    "verdict": saved_v,
                    "verdict_label": VERDICT_ZH.get(saved_v, "未核实"),
                    "historical_verdict": str(ra_c.get("historical_verdict") or saved_v).upper(),
                    "historical_verdict_label": str(ra_c.get("historical_verdict_label") or VERDICT_ZH.get(saved_v, "未核实")),
                    "reaudit_status": ra_status,
                    "reaudit_verdict": ra_verdict,
                    "reaudit_verdict_label": ra_verdict_label,
                    "reaudit_issues": [_redact_text(str(x), 240) for x in (ra_c.get("reaudit_issues") or [])],
                    "verified_parts": list(ra_c.get("verified_parts") or c.get("verified_parts") or cv_c.get("verified_parts") or []),
                    "missing_parts": list(ra_c.get("missing_parts") or c.get("missing_parts") or cv_c.get("missing_parts") or []),
                    "model_verdict": str(c.get("model_verdict") or c.get("verdict") or "UNVERIFIED").upper(),
                    "model_judgment": str(c.get("model_judgment") or cv_c.get("model_judgment") or ""),
                    "model_stance": str(c.get("model_stance") or cv_c.get("model_stance") or ""),
                    "rule_verdict": str(c.get("rule_verdict") or ""),
                    "evidence": list(c.get("evidence") or []),
                    "fact_ids": fids,
                    "fact_details": fact_details,
                    "model_fact_ids": list(c.get("model_fact_ids") or fids),
                    "model_evidence_ids": list(c.get("model_evidence_ids") or []),
                    "mapped_evidence_ids": list(c.get("mapped_evidence_ids") or []),
                    "evidence_binding_mode": str(c.get("evidence_binding_mode") or ""),
                    "independent_numeric_check": c.get("independent_numeric_check") or cv_c.get("independent_numeric_check"),
                    "locators": list(c.get("locators") or []),
                    "issues": [_redact_text(str(x), 240) for x in (c.get("issues") or [])],
                    "gaps": safe_cgaps,
                    "missing_dimensions": [str(x) for x in (cv_c.get("missing_dimensions") or [])],
                }
            )
        structured_reviews.append(
            {
                "round": int(r.get("round") or 1),
                "verdict": str(r.get("verdict") or "UNVERIFIED").upper(),
                "verdict_label": VERDICT_ZH.get(str(r.get("verdict") or "UNVERIFIED").upper(), "未核实"),
                "model_verdict": str(r.get("model_verdict") or r.get("verdict") or "UNVERIFIED").upper(),
                "rule_verdict": str(r.get("rule_verdict") or ""),
                "evidence": list(r.get("evidence") or []),
                "gaps": list(r.get("gaps") or []),
                "historical_reaudit": {
                    "is_historical_replay": bool(reaudit.get("is_historical_replay")),
                    "changed_clause_count": int(reaudit.get("changed_clause_count") or 0),
                    "unaudited_clause_count": int(reaudit.get("unaudited_clause_count") or 0),
                },
                "checks": checks_out,
            }
        )
    stages_raw = manifest_data.get("stages") or [
        {k: p.get(k) for k in ("id", "agent", "model", "label", "round", "seconds", "status")}
        for p in parts
        if isinstance(p, dict) and p.get("type") == "agent_stage"
    ]

    err_parts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("error")]
    error_msg = _redact_text(
        str(manifest_data.get("error") or target_prog.get("last_error") or msg_meta.get("error") or (err_parts[-1] if err_parts else "")),
        500,
    )
    status_str = str(manifest_data.get("status") or target_prog.get("status") or msg_meta.get("status") or "unknown")
    outcome_str = str(manifest_data.get("outcome") or target_prog.get("outcome") or "")
    phase_str = str(manifest_data.get("phase") or target_prog.get("phase") or "")

    diagnosis = diagnose_run(
        {
            "status": status_str,
            "outcome": outcome_str,
            "phase": phase_str,
            "round": target_prog.get("round") or 1,
            "error": error_msg,
            "backoffs": target_prog.get("backoffs") or manifest_data.get("backoffs") or [],
            "call_telemetry": telemetry,
            "reviews": reviews,
            "evidence": evidence_items,
            "plan_error": target_prog.get("plan_error") or manifest_data.get("plan_error") or "",
            "tampered_files": tampered_files,
            "missing_files": missing_files,
        }
    )

    roles_list: list[str] = []
    for st in stages_raw:
        ag = str(st.get("agent") or "")
        if ag and ag not in roles_list:
            roles_list.append(ag)
    for t in tasks:
        lbl = f"Worker:{t['task_id']}" if t["task_id"] else "Worker"
        if lbl not in roles_list:
            roles_list.append(lbl)

    source_rep_id = str(
        meta.get("source_replication_run_id")
        or target_prog.get("source_replication_run_id")
        or ""
    )

    return {
        "kind": "multi_role_research",
        "project_id": conv["project_id"],
        "conversation_id": conv["id"],
        "assistant_message_id": target_msg["id"],
        "run_id": str(target_prog.get("run_id") or ""),
        "title": conv.get("title") or "多角色研究记录",
        "created_at": float(target_msg.get("created_at") or conv.get("created_at") or 0),
        "source_replication_run_id": source_rep_id,
        "model": str(target_prog.get("model") or msg_meta.get("model") or ""),
        "review_model": str(target_prog.get("review_model") or target_prog.get("model") or ""),
        "controlled_small_model": bool(meta.get("controlled_small_model") or target_prog.get("controlled_small_model")),
        "status": status_str,
        "outcome": outcome_str,
        "reason": str(manifest_data.get("reason") or target_prog.get("activity") or ""),
        "error": error_msg,
        "phase": phase_str,
        "rounds_executed": int(manifest_data.get("round") or target_prog.get("round") or 1),
        "max_rounds": int(manifest_data.get("max_rounds") or target_prog.get("max_rounds") or 1),
        "calls": int(manifest_data.get("calls") or target_prog.get("calls") or len(telemetry)),
        "max_calls": int(manifest_data.get("max_calls") or target_prog.get("max_calls") or 0),
        "elapsed_seconds": float(manifest_data.get("elapsed") or target_prog.get("elapsed") or sum(float(s.get("seconds") or 0) for s in stages_raw)),
        "has_manifest": has_manifest,
        "is_legacy_incomplete": not has_manifest or not telemetry,
        "incomplete": bool(
            manifest_data.get("incomplete")
            if "incomplete" in manifest_data
            else target_prog.get("incomplete", False)
        ),
        "task_completion": manifest_data.get("task_completion") or target_prog.get("task_completion"),
        "folder": folder_rel,
        "roles": roles_list,
        "stages": stages_raw,
        "tasks": tasks,
        "http_concurrency": http_conc,
        "call_telemetry": [
            {
                "seq": c.get("seq"),
                "round": c.get("round"),
                "phase": c.get("phase"),
                "role": c.get("role"),
                "model": c.get("model"),
                "attempt": c.get("attempt"),
                "retries": c.get("retries"),
                "duration_s": c.get("duration_s"),
                "prompt_tokens": c.get("prompt_tokens"),
                "completion_tokens": c.get("completion_tokens"),
                "finish_reason": c.get("finish_reason"),
                "status": c.get("status"),
            }
            for c in telemetry
        ],
        "reviews": structured_reviews,
        "context_guard": list(manifest_data.get("context_guard") or target_prog.get("context_guard") or []),
        "independent_numeric_checks": [
            c.get("independent_numeric_check")
            for c in ((structured_reviews[-1].get("checks") or []) if structured_reviews else [])
            if isinstance(c.get("independent_numeric_check"), dict)
        ],
        "claim_verification": (
            manifest_data.get("claim_verification")
            or (reviews[-1].get("claim_verification") if reviews and isinstance(reviews[-1], dict) else None)
        ),
        "remediation": remediation_raw if isinstance(remediation_raw, dict) else None,
        "gaps": list(
            manifest_data.get("gaps")
            or (reviews[-1].get("gaps") if reviews and isinstance(reviews[-1], dict) else [])
            or []
        ),
        "evidence": evidence_items,
        "evidence_coverage": {
            "registered_count": len(registered_ids),
            "cited_count": len(cited_ids_all),
            "registered_ids": registered_ids,
            "cited_ids": cited_ids_all,
            "uncited_ids": uncited_ids,
            "repeated_single_citation": repeated_single_citation,
            "check_verdict_counts": check_verdict_counts,
            "warnings": coverage_warnings,
        },
        "diagnosis": diagnosis,
    }


def list_project_research_runs(
    project_id: str,
    *,
    source_replication_run_id: str = "",
    limit: int = 50,
) -> list[dict[str, Any]]:
    convs = storage.list_conversations(project_id=project_id)
    results: list[dict[str, Any]] = []
    for conv in convs:
        snap = _load_research_run_snapshot(conv)
        if not snap:
            continue
        if source_replication_run_id and snap["source_replication_run_id"] != source_replication_run_id:
            continue
        results.append(snap)
    results.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
    return results[:limit]


def get_research_run_detail(project_id: str, conversation_id: str, run_id: str = "") -> dict[str, Any]:
    conv = storage.get_conversation(conversation_id)
    if not conv or conv.get("project_id") != project_id:
        raise LookupError("找不到该项目的关联研究记录（禁止跨项目访问）。")
    snap = _load_research_run_snapshot(conv, run_id=run_id)
    if not snap:
        raise LookupError("该会话不包含多角色研究进度记录。")
    return snap


def compare_project_research_runs(project_id: str, conv_id_a: str, conv_id_b: str) -> dict[str, Any]:
    """Compare two same-project multi-role research runs (explicitly separated from numeric replication comparison)."""
    if not conv_id_a or not conv_id_b:
        raise ValueError("请选择两条同项目多角色研究记录进行对比。")
    if conv_id_a == conv_id_b:
        raise ValueError("请选择两条不同的多角色研究记录进行对比。")
    run_a = get_research_run_detail(project_id, conv_id_a)
    run_b = get_research_run_detail(project_id, conv_id_b)

    same_source = bool(
        run_a["source_replication_run_id"]
        and run_a["source_replication_run_id"] == run_b["source_replication_run_id"]
    )
    cov_a, cov_b = run_a["evidence_coverage"], run_b["evidence_coverage"]
    rev_a = run_a["reviews"][-1]["verdict"] if run_a["reviews"] else "NONE"
    rev_b = run_b["reviews"][-1]["verdict"] if run_b["reviews"] else "NONE"

    differences: list[str] = []
    if not same_source:
        differences.append(
            f"源复算记录不同：A={run_a['source_replication_run_id'] or '未绑定'}，B={run_b['source_replication_run_id'] or '未绑定'}。"
        )
    if run_a["model"] != run_b["model"]:
        differences.append(f"使用模型不同：A={run_a['model'] or '未知'}，B={run_b['model'] or '未知'}。")
    if rev_a != rev_b or run_a["outcome"] != run_b["outcome"]:
        differences.append(f"终态与复核裁定变化：A={run_a['status']}/{rev_a} → B={run_b['status']}/{rev_b}。")
    if cov_a["registered_count"] != cov_b["registered_count"] or cov_a["cited_count"] != cov_b["cited_count"]:
        differences.append(
            f"证据覆盖变化：已登记 {cov_a['registered_count']}→{cov_b['registered_count']} 条，"
            f"复核引用 {cov_a['cited_count']}→{cov_b['cited_count']} 条。"
        )
    if run_a["diagnosis"]["code"] != run_b["diagnosis"]["code"]:
        differences.append(
            f"诊断分类变化：A={run_a['diagnosis']['category_label']} → B={run_b['diagnosis']['category_label']}。"
        )
    if not differences:
        differences.append("两次研究在源复算、模型、终态、证据覆盖与诊断分类上保持一致。")

    def _compact_side(r: dict[str, Any]) -> dict[str, Any]:
        last_r = r["reviews"][-1] if r["reviews"] else None
        return {
            "conversation_id": r["conversation_id"],
            "run_id": r["run_id"],
            "title": r["title"],
            "created_at": r["created_at"],
            "source_replication_run_id": r["source_replication_run_id"],
            "model": r["model"],
            "controlled_small_model": r["controlled_small_model"],
            "roles": r["roles"],
            "rounds_executed": r["rounds_executed"],
            "calls": r["calls"],
            "status": r["status"],
            "outcome": r["outcome"],
            "review_verdict": last_r["verdict"] if last_r else "NONE",
            "review_verdict_label": last_r["verdict_label"] if last_r else "未到达复核",
            "evidence_registered": r["evidence_coverage"]["registered_count"],
            "evidence_cited": r["evidence_coverage"]["cited_count"],
            "evidence_cited_ids": r["evidence_coverage"]["cited_ids"],
            "evidence_uncited_ids": r["evidence_coverage"]["uncited_ids"],
            "diagnosis_code": r["diagnosis"]["code"],
            "diagnosis_label": r["diagnosis"]["category_label"],
            "diagnosis_domain": r["diagnosis"]["domain_label"],
            "elapsed_seconds": r["elapsed_seconds"],
            "http_overlap_detected": bool((r.get("http_concurrency") or {}).get("http_overlap_detected")),
            "max_concurrent_http": int((r.get("http_concurrency") or {}).get("max_concurrent_http") or 0),
            "max_overlap_ms": float((r.get("http_concurrency") or {}).get("max_overlap_ms") or 0.0),
            "is_legacy_incomplete": r["is_legacy_incomplete"],
        }

    return {
        "kind": "multi_role_research_comparison",
        "project_id": project_id,
        "same_source_replication": same_source,
        "disclaimer": "多角色研究过程对照仅展示规划、证据覆盖、独立复核与诊断差异，不构成新的数值复算实验，亦不生成模型排名。",
        "differences": differences,
        "run_a": _compact_side(run_a),
        "run_b": _compact_side(run_b),
    }


def _extract_file_anchors_and_excerpt(fpath: Path, rel_path: str) -> tuple[dict[str, Any], str]:
    raw_txt = fpath.read_text(encoding="utf-8", errors="replace")
    fname = fpath.name
    anchors: dict[str, Any] = {"pages": [], "columns": []}
    if fname == "audit_record.json":
        try:
            rec = json.loads(raw_txt)
            tgt = rec.get("paper_target") or {}
            inp = rec.get("inputs_and_method") or {}
            anchors["pages"] = list(tgt.get("anchor_pages") or [])
            anchors["columns"] = list(inp.get("columns") or [])
            snippet = (
                f"论文：{tgt.get('paper_identifier', '—')} | 目标：{tgt.get('target_value', '—')}{tgt.get('unit', '')} | "
                f"页码：{anchors['pages']} | 列：{', '.join(anchors['columns'])} | "
                f"差异说明：{(rec.get('comparison_summary') or {}).get('discrepancy_explanation', '')}"
            )
            return anchors, _redact_text(snippet, 720)
        except ValueError:
            pass
    elif fname == "results.json":
        try:
            res = json.loads(raw_txt)
            prim = res.get("primary") or {}
            chk = res.get("check") or {}
            snippet = (
                f"主算：{prim.get('value')} (n={prim.get('used')}, 剔除={prim.get('dropped')}) | "
                f"独立核对：{chk.get('value')} | 分量：{prim.get('components')}"
            )
            return anchors, _redact_text(snippet, 720)
        except ValueError:
            pass
    elif fname in {"diagnostics.json", "remediated_diagnostics.json"}:
        try:
            diag = json.loads(raw_txt)
            rows_d = diag.get("rows") or {}
            prec = diag.get("precision") or {}
            origin = diag.get("remediation_origin") or {}
            origin_part = ""
            if isinstance(origin, dict) and origin:
                origin_part = (
                    f" | 补证来源：源复算 {origin.get('source_replication_run_id', '—')}, "
                    f"数据 SHA-256={str(origin.get('data_sha256') or '')[:12]}…, 计算器={origin.get('calculator', '—')}"
                )
            delta_part = (
                f", delta_from_primary={rows_d.get('delta_from_primary'):.6f}"
                if isinstance(rows_d.get("delta_from_primary"), (int, float))
                else ""
            )
            snippet = (
                f"全列完整敏感性：checked={rows_d.get('checked')}, n={rows_d.get('n')}, value={rows_d.get('value')}{delta_part}, "
                f"consistent={rows_d.get('consistent')} | "
                f"精度核查：直接舍入={prec.get('direct')}, 分项舍入={prec.get('by_parts')}, parts_match={prec.get('parts_match')}"
                f"{origin_part}"
            )
            return anchors, _redact_text(snippet, 720)
        except ValueError:
            pass
    elif fname == "results_summary.csv":
        lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
        if lines:
            anchors["columns"] = [c.strip() for c in lines[0].split(",") if c.strip()]
        return anchors, _redact_text("\n".join(lines[:10]), 720)
    return anchors, _redact_text(raw_txt[:900], 720)


def inspect_research_evidence(
    project_id: str,
    conversation_id: str,
    evidence_id: str,
    *,
    run_id: str = "",
) -> dict[str, Any]:
    """Securely inspect a specific registered [E#] evidence item with live checksum re-verification."""
    norm_eid = str(evidence_id or "").strip().upper()
    if not re.fullmatch(r"E[1-9]\d*", norm_eid):
        raise ValueError(f"无效的证据编号格式：{evidence_id}")

    conv = storage.get_conversation(conversation_id)
    if not conv or conv.get("project_id") != project_id:
        raise LookupError("找不到该项目的关联研究记录（禁止跨项目查看证据）。")

    detail = _load_research_run_snapshot(conv, run_id=run_id)
    if not detail:
        raise LookupError("该会话不包含可追溯的研究进度记录。")

    # Locate raw tool part or manifest evidence entry for input summary & output excerpt
    msgs = storage.list_messages(conversation_id)
    target_msg = next((m for m in msgs if m["id"] == detail["assistant_message_id"]), None)
    parts = (target_msg or {}).get("parts") or []
    part_match = next(
        (p for p in parts if isinstance(p, dict) and str(p.get("evidence_id") or "").upper() == norm_eid),
        None,
    )
    ev_summary = next((e for e in detail["evidence"] if e["id"].upper() == norm_eid), None)
    if not ev_summary:
        raise LookupError(f"本轮研究中不存在证据编号 {norm_eid}。")

    cwd = Path(conv["cwd"])
    rel_file = ev_summary.get("file") or ""
    anchors: dict[str, Any] = {"pages": [], "columns": []}
    excerpt = ""
    actual_bytes: int | None = None
    actual_sha256 = ""
    recorded_sha256 = ev_summary.get("recorded_sha256") or ""
    verification_status = ev_summary.get("verification_status") or "unverified_legacy"
    evidence_gaps: list[str] = []

    if rel_file:
        fpath = _validate_allowlisted_workspace_file(cwd, rel_file)
        if not fpath.is_file():
            verification_status = "missing"
            evidence_gaps.append(f"磁盘上的证据文件 `{rel_file}` 已缺失，无法复核内容。")
        else:
            raw_bytes = fpath.read_bytes()
            actual_bytes = len(raw_bytes)
            actual_sha256 = _sha256_bytes(raw_bytes)
            anchors, excerpt = _extract_file_anchors_and_excerpt(fpath, rel_file)
            if verification_status == "changed":
                evidence_gaps.append("文件当前 SHA-256 或时间戳与本轮工具读取时不一致，结论可能已过期。")
            elif verification_status == "unverified_legacy":
                evidence_gaps.append("该历史记录缺少原始 SHA-256 / 文件指纹，当前内容标记为「未核实」。")
    else:
        raw_out = str((part_match or {}).get("output") or "")
        excerpt = _redact_text(raw_out, 720)
        verification_status = "unverified_legacy"
        evidence_gaps.append("该证据未绑定工作区只读文件，无法做磁盘校验和重算。")

    # Sanitized input summary
    raw_input = (part_match or {}).get("input") if isinstance((part_match or {}).get("input"), dict) else {}
    safe_input = {
        str(k): _redact_text(str(v), 140)
        for k, v in raw_input.items()
        if str(k).lower() not in {"api_key", "token", "secret", "authorization"}
    }

    # Review checks referencing or omitting this E#
    latest_rev = detail["reviews"][-1] if detail["reviews"] else None
    citing_checks = []
    other_checks_summary = []
    if latest_rev:
        for chk in latest_rev.get("checks") or []:
            if norm_eid in (chk.get("evidence") or []):
                citing_checks.append(chk)
            else:
                other_checks_summary.append(chk)
    if detail["evidence_coverage"]["repeated_single_citation"] and norm_eid in detail["evidence_coverage"]["cited_ids"]:
        evidence_gaps.append(
            f"注意：独立复核在多项条款中重复引用 {norm_eid}，未引用其余证据（{', '.join(detail['evidence_coverage']['uncited_ids'])}）；引用存在不等于语义成立。"
        )
    if not citing_checks and latest_rev:
        evidence_gaps.append(f"本次独立复核未在任何条款中引用 {norm_eid}。")

    status_labels = {
        "verified": "已重算校验一致",
        "changed": "文件已变更（校验失败）",
        "missing": "文件已缺失",
        "unverified_legacy": "旧记录字段不足（未核实）",
        "restricted": "受限路径（已拒绝）",
    }
    citation_text = (
        f"[{norm_eid}] {rel_file or ev_summary['tool']} "
        f"({ev_summary['tool']}, 第{ev_summary['round']}轮, {status_labels.get(verification_status, verification_status)}"
        + (f", sha256={actual_sha256[:12]}" if actual_sha256 else "")
        + ")"
    )

    return {
        "project_id": project_id,
        "conversation_id": conversation_id,
        "run_id": detail["run_id"],
        "source_replication_run_id": detail["source_replication_run_id"],
        "evidence_id": norm_eid,
        "round": ev_summary["round"],
        "stage": ev_summary["stage"],
        "tool": ev_summary["tool"],
        "source_file": rel_file,
        "anchors": anchors,
        "input_summary": safe_input,
        "excerpt": excerpt,
        "verification_status": verification_status,
        "verification_label": status_labels.get(verification_status, verification_status),
        "recorded_bytes": ev_summary.get("recorded_bytes"),
        "actual_bytes": actual_bytes,
        "recorded_sha256": recorded_sha256,
        "actual_sha256": actual_sha256,
        "citing_checks": citing_checks,
        "other_checks_count": len(other_checks_summary),
        "evidence_gaps": evidence_gaps,
        "citation_text": citation_text,
    }


def export_research_verification_summary(
    project_id: str,
    conversation_id: str,
    *,
    run_id: str = "",
    fmt: str = "md",
) -> tuple[str, str, str]:
    """Export a privacy-safe verification summary matching the exact live UI state (no keys/prompts/full PDF)."""
    detail = get_research_run_detail(project_id, conversation_id, run_id=run_id)
    summary_obj = {
        "schema_version": "probelab.research_verification_summary.v1",
        "project_id": project_id,
        "conversation_id": detail["conversation_id"],
        "run_id": detail["run_id"],
        "source_replication_run_id": detail["source_replication_run_id"],
        "title": detail["title"],
        "model": detail["model"],
        "controlled_small_model": detail["controlled_small_model"],
        "status": detail["status"],
        "outcome": detail["outcome"],
        "rounds_executed": detail["rounds_executed"],
        "calls": detail["calls"],
        "max_calls": detail.get("max_calls", 0),
        "elapsed_seconds": detail["elapsed_seconds"],
        "incomplete": detail.get("incomplete", False),
        "task_completion": detail.get("task_completion"),
        "http_concurrency": detail["http_concurrency"],
        "diagnosis": detail["diagnosis"],
        "evidence_coverage": detail["evidence_coverage"],
        "evidence": detail["evidence"],
        "reviews": detail["reviews"],
        "remediation": detail.get("remediation"),
        "context_guard": detail.get("context_guard") or [],
        "tasks": detail["tasks"],
    }
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "", detail["run_id"] or detail["conversation_id"])[:24] or "run"
    if fmt == "json":
        return (
            f"probelab-verification-summary-{safe_id}.json",
            "application/json; charset=utf-8",
            json.dumps(summary_obj, ensure_ascii=False, indent=2) + "\n",
        )

    diag = detail["diagnosis"]
    cov = detail["evidence_coverage"]
    ev_lines = "\n".join(
        f"- `[{e['id']}]` 第{e['round']}轮 · `{e['tool']}` · `{e['file'] or '—'}` · 校验状态：`{e['verification_status']}`"
        + (f" · SHA-256 `{e['actual_sha256'][:16]}…`" if e.get("actual_sha256") else "")
        for e in detail["evidence"]
    ) or "- （无已登记工具证据）"
    chk_lines = ""
    if detail["reviews"]:
        last_r = detail["reviews"][-1]
        chk_lines = "\n".join(
            f"- CHECK {c['index']}（{c['verdict_label']} / `{c['verdict']}`）：{c['item']} · 引用 `{', '.join(c['evidence']) or '无'}`"
            for c in (last_r.get("checks") or [])
        )
    warn_lines = "\n".join(f"- {w}" for w in cov["warnings"]) or "- 无额外覆盖告警"
    rem = detail.get("remediation")
    rem_block = ""
    if isinstance(rem, dict) and rem.get("triggered"):
        todos = rem.get("researcher_todo") or []
        todo_lines = "\n".join(
            f"- {t.get('title', '待处理')}：{t.get('required_material') or t.get('detail') or ''}"
            for t in todos
            if isinstance(t, dict)
        )
        rem_block = (
            f"\n## 补证与局部返工记录\n\n"
            f"- 触发补证：是（动作数：{len(rem.get('actions') or [])}，停止原因：`{rem.get('stop_reason') or '—'}`）\n"
            f"- 复用角色：`{', '.join(rem.get('reused_workers') or []) or '无'}` · 局部重跑：`{', '.join(rem.get('rerun_workers') or []) or '无'}`\n"
            + (f"\n### 研究者待补材料 / 人工审查指引\n\n{todo_lines}\n" if todo_lines else "")
        )
    md = (
        f"# ProbeLab 研究证据与诊断核验摘要\n\n"
        f"- **研究标题**：{detail['title']}\n"
        f"- **运行 ID / 源复算 ID**：`{detail['run_id']}` / `{detail['source_replication_run_id'] or '未绑定'}`\n"
        f"- **模型**：`{detail['model'] or '未知'}`（受控小模型模式：`{detail['controlled_small_model']}`）\n"
        f"- **状态与终态**：`{detail['status']}` / `{detail['outcome'] or '—'}`（调用 {detail['calls']}/{detail.get('max_calls') or '—'} 次，耗时 {detail['elapsed_seconds']:.1f}s）\n"
        f"- **自动诊断**：`{diag['category_label']}`（分类 `{diag['domain_label']}`，可重试：`{diag['retryable']}`）\n"
        f"- **诊断说明**：{diag['summary']}\n"
        f"- **系统无法判定边界**：{diag['system_cannot_determine']}\n\n"
        f"## 已登记工具证据（实时校验和重算）\n\n{ev_lines}\n\n"
        f"## 证据覆盖与复核分歧\n\n"
        f"- 已登记 `{cov['registered_count']}` 条，复核引用 `{cov['cited_count']}` 条（未引用：`{', '.join(cov['uncited_ids']) or '无'}`）\n"
        f"{warn_lines}\n\n"
        f"{chk_lines or '- （无分项复核记录）'}\n"
        f"{rem_block}\n"
        f"> 本摘要不含密钥、本机绝对路径、私有提示词、原始模型日志或完整论文原文。\n"
    )
    return f"probelab-verification-summary-{safe_id}.md", "text/markdown; charset=utf-8", md
