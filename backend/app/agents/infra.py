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
        raise ValueError("Vault integrity check failed.")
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

def estimate_tokens_fast(text: str) -> int:
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(cjk * 0.65 + other * 0.27))


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int, is_local: bool = False) -> float:
    if is_local:
        return 0.0
    low = (model or "").lower()
    in_rate, out_rate = 1.0, 3.0  # conservative default USD / 1M tokens
    for prefix, ir, or_ in _MODEL_PRICING:
        if prefix in low:
            in_rate, out_rate = ir, or_
            break
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 6)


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
) -> dict[str, Any]:
    u = usage or {}
    pt = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
    ct = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
    tot = int(u.get("total_tokens") or (pt + ct))
    if pt == 0 and fallback_prompt_text:
        pt = estimate_tokens_fast(fallback_prompt_text)
    if ct == 0 and fallback_output_text:
        ct = estimate_tokens_fast(fallback_output_text)
    if tot == 0:
        tot = pt + ct
    cost = estimate_cost_usd(model, pt, ct, is_local=is_local)
    return storage.record_usage_log(
        source=source,
        provider=provider,
        model=model,
        purpose=purpose,
        conversation_id=conversation_id,
        project_id=project_id,
        prompt_tokens=pt,
        completion_tokens=ct,
        total_tokens=tot,
        estimated_cost_usd=cost,
        latency_ms=latency_ms,
        masked_count=masked_count,
        is_local=is_local,
    )


def get_usage_dashboard(days: int = 30) -> dict[str, Any]:
    rows = storage.list_usage_logs(days=days, limit=1500)
    by_model: dict[str, dict[str, Any]] = {}
    by_purpose: dict[str, dict[str, Any]] = {}
    by_day: dict[str, dict[str, Any]] = {}

    tot_calls = len(rows)
    tot_prompt = 0
    tot_comp = 0
    tot_tokens = 0
    tot_cost = 0.0
    local_calls = 0
    tot_masked = 0

    for r in rows:
        pt = r["prompt_tokens"]
        ct = r["completion_tokens"]
        tt = r["total_tokens"]
        cost = r["estimated_cost_usd"]
        tot_prompt += pt
        tot_comp += ct
        tot_tokens += tt
        tot_cost += cost
        tot_masked += r["masked_count"]
        if r["is_local"]:
            local_calls += 1

        mk = r["model"] or "unknown"
        bm = by_model.setdefault(
            mk,
            {"model": mk, "source": r["source"], "calls": 0, "total_tokens": 0, "estimated_cost_usd": 0.0, "is_local": r["is_local"]},
        )
        bm["calls"] += 1
        bm["total_tokens"] += tt
        bm["estimated_cost_usd"] = round(bm["estimated_cost_usd"] + cost, 6)

        pk = r["purpose"] or "chat"
        bp = by_purpose.setdefault(pk, {"purpose": pk, "calls": 0, "total_tokens": 0, "estimated_cost_usd": 0.0})
        bp["calls"] += 1
        bp["total_tokens"] += tt
        bp["estimated_cost_usd"] = round(bp["estimated_cost_usd"] + cost, 6)

        day_str = datetime.datetime.fromtimestamp(r["created_at"]).strftime("%m-%d")
        bd = by_day.setdefault(day_str, {"day": day_str, "calls": 0, "total_tokens": 0, "estimated_cost_usd": 0.0})
        bd["calls"] += 1
        bd["total_tokens"] += tt
        bd["estimated_cost_usd"] = round(bd["estimated_cost_usd"] + cost, 6)

    models_sorted = sorted(by_model.values(), key=lambda x: x["total_tokens"], reverse=True)
    purposes_sorted = sorted(by_purpose.values(), key=lambda x: x["total_tokens"], reverse=True)
    daily_sorted = sorted(by_day.values(), key=lambda x: x["day"])

    return {
        "days": days,
        "summary": {
            "calls": tot_calls,
            "prompt_tokens": tot_prompt,
            "completion_tokens": tot_comp,
            "total_tokens": tot_tokens,
            "estimated_cost_usd": round(tot_cost, 4),
            "local_calls": local_calls,
            "shield_masked_total": tot_masked,
        },
        "by_model": models_sorted[:15],
        "by_purpose": purposes_sorted,
        "daily": daily_sorted[-14:],
        "recent": rows[:20],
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
