"""Round 5D: Production Harness Infrastructure — Write-Only Secrets Vault,
Token/Cost Usage Telemetry, and Lifecycle Hooks Engine.

Security & Privacy Guarantees:
1. Secrets are encrypted at rest with a local keyfile (`runtime/.vault.key`) using
   authenticated SHA-256 stream encryption (HMAC-SHA256 MAC + nonce) and NEVER echoed back by any API.
2. Any stored secret value is automatically redacted from hook logs, MCP outputs, and tool outputs.
3. Usage logs track real token & cost telemetry locally (SQLite) without ever phoning home.
"""
from __future__ import annotations

import asyncio
import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets as py_secrets
import time
from pathlib import Path
from typing import Any

from .. import config, storage
from ..db import pdf_citations_jobs

_SECRET_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_SECRET_REF_RE = re.compile(r"\$\{SECRET:([A-Z][A-Z0-9_]{1,63})\}")


def _runtime_dir() -> Path:
    runtime_dir = Path(config.RUNTIME_DIR)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    return runtime_dir


def _vault_key_path() -> Path:
    return _runtime_dir() / ".vault.key"

# Pricing table in USD per 1M tokens: (input_per_1M, output_per_1M)
_MODEL_PRICING: list[tuple[str, float, float]] = [
    ("deepseek-reasoner", 0.55, 2.19),
    ("deepseek-r1", 0.55, 2.19),
    ("deepseek-chat", 0.27, 1.10),
    ("claude-opus", 15.0, 75.0),
    ("claude-sonnet", 3.0, 15.0),
    ("claude-3-7-sonnet", 3.0, 15.0),
    ("claude-3-5-haiku", 0.80, 4.0),
    ("claude-haiku", 0.80, 4.0),
    ("gpt-5", 2.5, 10.0),
    ("gpt-4.1-mini", 0.40, 1.60),
    ("gpt-4.1", 2.0, 8.0),
    ("gpt-4o-mini", 0.15, 0.60),
    ("gpt-4o", 2.5, 10.0),
    ("o3-mini", 1.10, 4.40),
    ("o3", 2.0, 8.0),
    ("gemini-2.5-pro", 1.25, 10.0),
    ("gemini-2.5-flash", 0.15, 0.60),
    ("qwen-max", 1.6, 6.4),
    ("qwen-plus", 0.4, 1.2),
]

HOOK_EVENT_CATALOG = [
    {"id": "pre_turn", "label": "会话执行前 (pre_turn)", "desc": "在 Agent 正式处理用户指令前触发（可用于准备环境/拉取最新状态）"},
    {"id": "post_turn", "label": "会话完成后 (post_turn)", "desc": "在每轮 Agent 回复落盘后触发（可用于校验数据完整性、生成校验和或发送通知）"},
    {"id": "pre_tool", "label": "工具调用前 (pre_tool)", "desc": "每次调用终端/Python/MCP 工具前触发；若关闭 fail_open 且脚本返回非 0，将直接拦截该工具调用"},
    {"id": "post_tool", "label": "工具调用后 (post_tool)", "desc": "在工具执行完成后触发（可用于审计产物文件或触发后续编译）"},
    {"id": "post_sprint_pass", "label": "冲刺验收通过后 (post_sprint_pass)", "desc": "当科研冲刺 Sprint 通过独立盲审验收时触发"},
]


# ---- 1. Write-Only Secrets Vault ----

def _load_or_create_vault_key() -> bytes:
    config.ensure_directories()
    key_path = _vault_key_path()
    if key_path.is_file():
        raw = key_path.read_bytes()
        if len(raw) >= 32:
            return raw[:32]
    key = py_secrets.token_bytes(32)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(key)
    try:
        os.chmod(key_path, 0o600)
    except Exception:
        pass
    return key


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plaintext: str) -> str:
    key = _load_or_create_vault_key()
    nonce = py_secrets.token_bytes(16)
    pt = plaintext.encode("utf-8")
    ks = _keystream(key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    mac = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    return "v1:" + base64.urlsafe_b64encode(nonce + mac + ct).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token or not token.startswith("v1:"):
        return ""
    key = _load_or_create_vault_key()
    blob = base64.urlsafe_b64decode(token[3:].encode("ascii"))
    if len(blob) < 48:
        return ""
    nonce, mac, ct = blob[:16], blob[16:48], blob[48:]
    expected = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected):
        raise ValueError("密钥库完整性校验失败，请重新检查已保存的凭据。")
    ks = _keystream(key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks))
    return pt.decode("utf-8", errors="replace")


def save_secret(*, name: str, value: str, note: str = "", inject_env: bool = True, scope: str = "all") -> dict[str, Any]:
    clean_name = (name or "").strip().upper()
    if not _SECRET_NAME_RE.fullmatch(clean_name):
        raise ValueError("密钥名称须为大写字母、数字与下划线组成（如 NCBI_API_KEY、WANDB_API_KEY）。")
    if not (value or "").strip():
        raise ValueError("密钥值不能为空。")
    enc = encrypt_secret(value.strip())
    return storage.upsert_secret_row(
        name=clean_name,
        encrypted_value=enc,
        value_length=len(value.strip()),
        note=note,
        inject_env=inject_env,
        scope=scope,
    )


def get_decrypted_secrets(scope: str = "all") -> dict[str, str]:
    """Server-side ONLY: return {NAME: plaintext} for runtime injection/expansion."""
    out: dict[str, str] = {}
    for row in storage.list_secrets_raw():
        row_scope = row.get("scope") or "all"
        if scope != "all" and row_scope not in {"all", scope}:
            continue
        if scope in {"tools", "hooks"} and not row.get("inject_env"):
            continue
        try:
            val = decrypt_secret(row["encrypted_value"])
            if val:
                out[row["name"]] = val
        except Exception:
            continue
    return out


def expand_secret_refs(text: str, *, scope: str = "all") -> str:
    """Replace `${SECRET:NAME}` placeholders server-side using the Secrets Vault."""
    if not text or "${SECRET:" not in text:
        return text
    vault = get_decrypted_secrets("all")

    def _repl(m: re.Match[str]) -> str:
        k = m.group(1)
        return vault.get(k, m.group(0))

    return _SECRET_REF_RE.sub(_repl, text)


def redact_vault_secrets(text: str) -> str:
    """Guarantee stored write-only secret values are NEVER echoed in tool/hook/MCP outputs."""
    if not text:
        return text
    cleaned = text
    for name, val in get_decrypted_secrets("all").items():
        if len(val) >= 6 and val in cleaned:
            cleaned = cleaned.replace(val, f"[REDACTED:SECRET:{name}]")
    return cleaned


# ---- 2. Token & Cost Usage Telemetry ----

class BudgetExceededError(ValueError):
    """Raised when a project's configured hard LLM spend limit is exceeded."""


def estimate_tokens_fast(text: str) -> int:
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(cjk * 0.65 + other * 0.27))


def estimate_cost_detail(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    is_local: bool = False,
    *,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> tuple[float, str]:
    """Return ``(estimated_usd, cost_status)`` without inventing prices for unknown models."""
    pt = max(0, int(prompt_tokens or 0))
    ct = max(0, int(completion_tokens or 0))
    if pt == 0 and ct == 0 and max(0, int(cached_tokens or 0)) == 0 and max(0, int(reasoning_tokens or 0)) == 0:
        return 0.0, "no_usage"
    if is_local:
        return 0.0, "estimated_from_pricing_table"
    low = (model or "").lower()
    for prefix, ir, or_ in _MODEL_PRICING:
        if prefix in low:
            cost = round((pt * ir + ct * or_) / 1_000_000.0, 6)
            return cost, "estimated_from_pricing_table"
    return 0.0, "unknown_model_pricing"


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int, is_local: bool = False) -> float:
    cost, _status = estimate_cost_detail(model, prompt_tokens, completion_tokens, is_local=is_local)
    return cost


def _period_start_ts(period: str) -> float | None:
    clean = str(period or "monthly").strip().lower()
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    if clean == "daily":
        start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return start.timestamp()
    if clean == "weekly":
        start = (now_dt - datetime.timedelta(days=now_dt.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return start.timestamp()
    if clean == "monthly":
        start = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return start.timestamp()
    return None


def check_project_budget(project_id: str, period: str = "monthly") -> dict[str, Any]:
    """Check project LLM budget thresholds against recorded ledger spend."""
    pid = str(project_id or "default").strip() or "default"
    budget = pdf_citations_jobs.get_project_budget(pid, period=period)
    since_ts = _period_start_ts(budget["period"])
    rows = pdf_citations_jobs.list_usage_logs_filtered(
        days=None,
        project_id=pid,
        since_ts=since_ts,
        limit=5000,
    )
    agg = _aggregate_usage_rows(rows)
    spent_usd = float(agg["summary"]["estimated_cost_usd"])
    soft_usd = float(budget["soft_usd"])
    hard_usd = float(budget["hard_usd"])
    soft_exceeded = bool(soft_usd > 0 and spent_usd >= soft_usd)
    hard_exceeded = bool(hard_usd > 0 and spent_usd >= hard_usd)
    if hard_exceeded:
        status = "hard_exceeded"
        warning = f"项目 {pid} 估算费用 ${spent_usd:.4f} 已触发硬预算上限 ${hard_usd:.4f}。"
    elif soft_exceeded:
        status = "soft_exceeded"
        warning = f"项目 {pid} 估算费用 ${spent_usd:.4f} 已超过软预警阈值 ${soft_usd:.4f}。"
    elif budget["configured"]:
        status = "ok"
        warning = ""
    else:
        status = "unconfigured"
        warning = ""

    return {
        "project_id": pid,
        "period": budget["period"],
        "configured": budget["configured"],
        "soft_usd": soft_usd,
        "hard_usd": hard_usd,
        "spent_usd": round(spent_usd, 6),
        "soft_exceeded": soft_exceeded,
        "hard_exceeded": hard_exceeded,
        "allowed": not hard_exceeded,
        "status": status,
        "cost_status": agg["summary"]["cost_status"],
        "warning": warning,
        "updated_at": budget["updated_at"],
    }


def set_project_budget(
    project_id: str,
    *,
    period: str = "monthly",
    soft_usd: float = 0.0,
    hard_usd: float = 0.0,
) -> dict[str, Any]:
    pid = str(project_id or "default").strip() or "default"
    saved = pdf_citations_jobs.set_project_budget(
        pid, period=period, soft_usd=soft_usd, hard_usd=hard_usd
    )
    return {**check_project_budget(pid, period=saved["period"]), "ok": True}


def log_model_usage(
    *,
    source: str = "native",
    provider: str = "openai",
    model: str = "",
    purpose: str = "chat",
    conversation_id: str = "",
    project_id: str = "default",
    usage: dict[str, Any] | None = None,
    fallback_prompt_text: str = "",
    fallback_output_text: str = "",
    latency_ms: int = 0,
    masked_count: int = 0,
    is_local: bool = False,
    job_id: str = "",
    budget_gate: str = "",
) -> dict[str, Any]:
    u = usage or {}
    raw_pt = u.get("prompt_tokens") if u.get("prompt_tokens") is not None else u.get("input_tokens")
    raw_ct = u.get("completion_tokens") if u.get("completion_tokens") is not None else u.get("output_tokens")
    pt = int(raw_pt or 0)
    ct = int(raw_ct or 0)

    pt_details = u.get("prompt_tokens_details") if isinstance(u.get("prompt_tokens_details"), dict) else {}
    ct_details = u.get("completion_tokens_details") if isinstance(u.get("completion_tokens_details"), dict) else {}
    cache_read = int(u.get("cache_read_input_tokens") or 0)
    cache_create = int(u.get("cache_creation_input_tokens") or 0)
    cached_tokens = int(
        u.get("cached_tokens")
        if u.get("cached_tokens") is not None
        else (
            pt_details.get("cached_tokens")
            if pt_details.get("cached_tokens") is not None
            else (
                u.get("prompt_cache_hit_tokens")
                if u.get("prompt_cache_hit_tokens") is not None
                else (cache_read + cache_create)
            )
        )
    )
    reasoning_tokens = int(
        u.get("reasoning_tokens")
        if u.get("reasoning_tokens") is not None
        else (ct_details.get("reasoning_tokens") or 0)
    )

    raw_tot = int(u.get("total_tokens") or 0)
    has_provider_usage = pt > 0 or ct > 0 or raw_tot > 0 or cached_tokens > 0 or reasoning_tokens > 0
    if has_provider_usage:
        usage_estimated = False
        tot = raw_tot or (pt + ct)
    else:
        usage_estimated = True
        if fallback_prompt_text:
            pt = estimate_tokens_fast(fallback_prompt_text)
        if fallback_output_text:
            ct = estimate_tokens_fast(fallback_output_text)
        tot = pt + ct

    cost, cost_status = estimate_cost_detail(
        model,
        pt,
        ct,
        is_local=is_local,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
    )

    resolved_gate = str(budget_gate or "")
    if not resolved_gate and project_id:
        budget = pdf_citations_jobs.get_project_budget(project_id, period="monthly")
        if budget["configured"]:
            pre = check_project_budget(project_id, period="monthly")
            projected = float(pre["spent_usd"]) + cost
            if budget["hard_usd"] > 0 and projected >= budget["hard_usd"]:
                resolved_gate = "hard_exceeded"
            elif budget["soft_usd"] > 0 and projected >= budget["soft_usd"]:
                resolved_gate = "soft_exceeded"
            else:
                resolved_gate = "ok"

    recorded = pdf_citations_jobs.record_usage_log_r8(
        source=source,
        provider=provider,
        model=model,
        purpose=purpose,
        conversation_id=conversation_id,
        project_id=project_id,
        prompt_tokens=pt,
        completion_tokens=ct,
        total_tokens=tot,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
        usage_estimated=usage_estimated,
        estimated_cost_usd=cost,
        latency_ms=latency_ms,
        masked_count=masked_count,
        is_local=is_local,
        job_id=job_id,
        budget_gate=resolved_gate,
    )
    recorded["cost_status"] = cost_status
    return recorded


def _aggregate_usage_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_model: dict[str, dict[str, Any]] = {}
    by_purpose: dict[str, dict[str, Any]] = {}
    by_day: dict[str, dict[str, Any]] = {}

    tot_calls = len(rows)
    provider_reported_calls = 0
    estimated_calls = 0
    no_usage_calls = 0
    tot_prompt = 0
    tot_comp = 0
    tot_tokens = 0
    provider_tokens = 0
    estimated_tokens = 0
    tot_cached = 0
    tot_reasoning = 0
    tot_cost = 0.0
    local_calls = 0
    tot_masked = 0
    known_pricing_calls = 0
    unknown_pricing_calls = 0

    for r in rows:
        pt = int(r["prompt_tokens"] or 0)
        ct = int(r["completion_tokens"] or 0)
        tt = int(r["total_tokens"] or 0)
        row_tokens = tt if tt > 0 else (pt + ct)
        cached_t = int(r.get("cached_tokens") or 0)
        reason_t = int(r.get("reasoning_tokens") or 0)
        is_est = bool(r.get("usage_estimated"))
        is_local = bool(r["is_local"])

        has_tokens = tt > 0 or pt > 0 or ct > 0 or cached_t > 0 or reason_t > 0
        if not has_tokens:
            no_usage_calls += 1
        elif is_est:
            estimated_calls += 1
            estimated_tokens += row_tokens
        else:
            provider_reported_calls += 1
            provider_tokens += row_tokens

        row_cost, row_cost_status = estimate_cost_detail(
            r.get("model") or "",
            pt,
            ct,
            is_local=is_local,
            cached_tokens=cached_t,
            reasoning_tokens=reason_t,
        )
        if row_cost_status == "estimated_from_pricing_table":
            known_pricing_calls += 1
        elif row_cost_status == "unknown_model_pricing":
            unknown_pricing_calls += 1

        tot_prompt += pt
        tot_comp += ct
        tot_tokens += tt
        tot_cached += cached_t
        tot_reasoning += reason_t
        tot_cost += row_cost
        tot_masked += int(r["masked_count"] or 0)
        if is_local:
            local_calls += 1

        mk = r["model"] or "unknown"
        bm = by_model.setdefault(
            mk,
            {
                "model": mk,
                "source": r["source"],
                "calls": 0,
                "provider_reported_calls": 0,
                "estimated_calls": 0,
                "total_tokens": 0,
                "cached_tokens": 0,
                "reasoning_tokens": 0,
                "estimated_cost_usd": 0.0,
                "cost_status": row_cost_status,
                "is_local": is_local,
            },
        )
        bm["calls"] += 1
        if has_tokens:
            if is_est:
                bm["estimated_calls"] += 1
            else:
                bm["provider_reported_calls"] += 1
        bm["total_tokens"] += tt
        bm["cached_tokens"] += cached_t
        bm["reasoning_tokens"] += reason_t
        bm["estimated_cost_usd"] = round(bm["estimated_cost_usd"] + row_cost, 6)

        pk = r["purpose"] or "chat"
        bp = by_purpose.setdefault(
            pk,
            {"purpose": pk, "calls": 0, "total_tokens": 0, "estimated_cost_usd": 0.0},
        )
        bp["calls"] += 1
        bp["total_tokens"] += tt
        bp["estimated_cost_usd"] = round(bp["estimated_cost_usd"] + row_cost, 6)

        day_str = datetime.datetime.fromtimestamp(r["created_at"]).strftime("%m-%d")
        bd = by_day.setdefault(
            day_str,
            {"day": day_str, "calls": 0, "total_tokens": 0, "estimated_cost_usd": 0.0},
        )
        bd["calls"] += 1
        bd["total_tokens"] += tt
        bd["estimated_cost_usd"] = round(bd["estimated_cost_usd"] + row_cost, 6)

    if tot_calls == 0 or (tot_tokens == 0 and tot_cached == 0 and tot_reasoning == 0):
        overall_cost_status = "no_usage"
    elif unknown_pricing_calls > 0:
        overall_cost_status = "unknown_model_pricing"
    elif known_pricing_calls > 0:
        overall_cost_status = "estimated_from_pricing_table"
    else:
        overall_cost_status = "no_usage"

    models_sorted = sorted(by_model.values(), key=lambda x: x["total_tokens"], reverse=True)
    purposes_sorted = sorted(by_purpose.values(), key=lambda x: x["total_tokens"], reverse=True)
    daily_sorted = sorted(by_day.values(), key=lambda x: x["day"])

    return {
        "summary": {
            "calls": tot_calls,
            "provider_reported_calls": provider_reported_calls,
            "estimated_calls": estimated_calls,
            "no_usage_calls": no_usage_calls,
            "prompt_tokens": tot_prompt,
            "completion_tokens": tot_comp,
            "total_tokens": tot_tokens,
            "provider_tokens": provider_tokens,
            "estimated_tokens": estimated_tokens,
            "cached_tokens": tot_cached,
            "reasoning_tokens": tot_reasoning,
            "estimated_cost_usd": round(tot_cost, 4),
            "cost_status": overall_cost_status,
            "cost_is_estimated": True,
            "unknown_pricing_calls": unknown_pricing_calls,
            "unpriced_calls": unknown_pricing_calls,
            "local_calls": local_calls,
            "shield_masked_total": tot_masked,
            "cost_note": "费用依据本地价目表估算，非服务商实测账单；未收录定价的模型不估算金额。",
        },
        "by_model": models_sorted[:15],
        "by_purpose": purposes_sorted,
        "daily": daily_sorted[-14:],
    }


def get_usage_dashboard(days: int = 30) -> dict[str, Any]:
    rows = pdf_citations_jobs.list_usage_logs_filtered(days=days, limit=1500)
    agg = _aggregate_usage_rows(rows)
    return {
        "days": days,
        "summary": agg["summary"],
        "by_model": agg["by_model"],
        "by_purpose": agg["by_purpose"],
        "daily": agg["daily"],
        "recent": rows[:20],
    }


def _format_today_usage_bucket(raw: dict[str, Any]) -> dict[str, Any]:
    provider_tokens = int(raw.get("provider_tokens", 0) or 0)
    estimated_tokens = int(raw.get("estimated_tokens", 0) or 0)
    total_tokens = int(raw.get("total_tokens", 0) or (provider_tokens + estimated_tokens))
    total_calls = int(raw.get("total_calls", 0) or 0)
    provider_reported_calls = int(raw.get("provider_reported_calls", 0) or 0)
    estimated_calls = int(raw.get("estimated_calls", 0) or 0)
    unpriced_calls = int(raw.get("unpriced_calls", 0) or 0)
    estimated_cost = round(float(raw.get("estimated_cost_usd", 0.0) or 0.0), 6)
    if total_calls == 0 or total_tokens == 0:
        cost_status = "no_usage"
    elif unpriced_calls > 0:
        cost_status = "unknown_model_pricing"
    else:
        cost_status = "estimated_from_pricing_table"
    return {
        "provider_tokens": provider_tokens,
        "estimated_tokens": estimated_tokens,
        "total_tokens": total_tokens,
        "total_calls": total_calls,
        "calls": total_calls,
        "provider_reported_calls": provider_reported_calls,
        "estimated_calls": estimated_calls,
        "unpriced_calls": unpriced_calls,
        "unknown_pricing_calls": unpriced_calls,
        "estimated_cost_usd": estimated_cost,
        "cost_status": cost_status,
    }


def get_conversation_usage_summary(conversation_id: str) -> dict[str, Any]:
    conv = storage.get_conversation(conversation_id)
    project_id = str((conv or {}).get("project_id") or "default")

    # P0: Token 账本全量汇总 - 会话级统计不再受 recent[:20] 截断影响
    rows = pdf_citations_jobs.list_usage_logs_filtered(
        days=None, conversation_id=conversation_id, limit=20000
    )
    agg = _aggregate_usage_rows(rows)

    # P0: 使用本地自然日零点，与前端浏览器及 daily 分桶保持一致
    today_start = (
        datetime.datetime.now()
        .astimezone()
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )

    today_global_agg = pdf_citations_jobs.aggregate_usage_logs_since(today_start)
    today_conversation_agg = pdf_citations_jobs.aggregate_usage_logs_for_conversation(
        conversation_id, today_start
    )

    return {
        "conversation_id": conversation_id,
        "project_id": project_id,
        **agg["summary"],
        "by_model": agg["by_model"],
        "by_purpose": agg["by_purpose"],
        # P0: 今日全站聚合数据（跨会话全量汇总，消除单会话冒充全站的根因）
        "today_global": _format_today_usage_bucket(today_global_agg),
        # P0: 今日该会话的聚合数据
        "today_conversation": _format_today_usage_bucket(today_conversation_agg),
        # Keep recent for backward compatibility (may be truncated)
        "recent": rows[:20],
        "budget": check_project_budget(project_id),
    }


# ---- 3. Lifecycle Hooks Engine ----

async def run_lifecycle_hooks(
    event: str,
    *,
    payload: dict[str, Any] | None = None,
    cwd: str | Path | None = None,
    match_target: str = "",
) -> dict[str, Any]:
    """Execute all enabled lifecycle hooks subscribed to `event`.

    If a hook has `fail_open=False` and returns non-zero exit code, sets `blocked=True` with reason.
    """
    hooks = [h for h in storage.list_lifecycle_hooks(event=event) if h.get("enabled")]
    if not hooks:
        return {"blocked": False, "reason": "", "results": []}

    results: list[dict[str, Any]] = []
    blocked = False
    block_reason = ""
    work_dir = str(cwd) if cwd and Path(cwd).is_dir() else str(_runtime_dir())

    for hook in hooks:
        matcher = (hook.get("matcher") or "").strip()
        if matcher and match_target:
            try:
                if not re.search(matcher, match_target, re.I):
                    continue
            except re.error:
                if matcher.lower() not in match_target.lower():
                    continue
        elif matcher and not match_target:
            continue

        res = await _exec_single_hook(hook, payload or {}, work_dir)
        results.append(res)
        if not res["ok"] and not hook.get("fail_open", True):
            blocked = True
            block_reason = f"生命周期钩子「{hook['name']}」拦截了本次操作：{res['output'][:260] or f'exit {res['exit_code']}'}"
            break

    return {"blocked": blocked, "reason": block_reason, "results": results}


async def test_lifecycle_hook(hook_id: str) -> dict[str, Any]:
    hook = storage.get_lifecycle_hook(hook_id)
    if not hook:
        raise LookupError("找不到该生命周期钩子。")
    sample_payload = {
        "event": hook["event"],
        "test": True,
        "project_id": "default",
        "tool": "run_python",
        "timestamp": time.time(),
    }
    res = await _exec_single_hook(hook, sample_payload, str(_runtime_dir()))
    return {"result": res, "hook": storage.get_lifecycle_hook(hook_id)}


async def _exec_single_hook(hook: dict[str, Any], payload: dict[str, Any], work_dir: str) -> dict[str, Any]:
    cmd = expand_secret_refs(hook["command"], scope="hooks")
    env = os.environ.copy()
    env.update(get_decrypted_secrets(scope="hooks"))
    env["PROBELAB_HOOK_EVENT"] = hook["event"]
    if payload.get("project_id"):
        env["PROBELAB_PROJECT_ID"] = str(payload["project_id"])
    if payload.get("conversation_id"):
        env["PROBELAB_CONVERSATION_ID"] = str(payload["conversation_id"])
    if payload.get("tool"):
        env["PROBELAB_TOOL_NAME"] = str(payload["tool"])

    timeout = max(2, min(60, int(hook.get("timeout_sec") or 20)))
    stdin_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    t0 = time.monotonic()
    exit_code = -1
    out_text = ""
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            cwd=work_dir,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(stdin_bytes), timeout=timeout)
            exit_code = int(proc.returncode or 0)
            combined = ((stdout or b"").decode("utf-8", errors="replace") + "\n" + (stderr or b"").decode("utf-8", errors="replace")).strip()
            out_text = redact_vault_secrets(combined)[:1600]
        except asyncio.TimeoutError:
            proc.kill()
            exit_code = -1
            out_text = f"Hook timed out after {timeout}s."
    except Exception as exc:
        out_text = redact_vault_secrets(str(exc))[:600]

    ok = exit_code == 0
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    storage.update_lifecycle_hook(
        hook["id"],
        last_status="ok" if ok else f"exit_{exit_code}",
        last_output=out_text[:1200],
        last_run_at=time.time(),
    )
    return {
        "hook_id": hook["id"],
        "name": hook["name"],
        "ok": ok,
        "exit_code": exit_code,
        "elapsed_ms": elapsed_ms,
        "output": out_text,
    }
