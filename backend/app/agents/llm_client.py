"""Universal OpenAI-compatible and Anthropic-compatible async LLM client with tool calling."""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Any, Awaitable, Callable

import httpx

from ..config import ChatModelConfig, PrivacyConfig, load_config, normalize_base_url
from .privacy import (
    PrivacySession,
    StreamingRestorer,
    check_endpoint_allowed,
    extra_privacy_headers,
    is_local_url,
    is_official_openai_host,
    sanitize_messages,
)


@dataclass
class ToolCallItem:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    text: str = ""
    reasoning: str = ""
    tool_calls: list[ToolCallItem] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    finish_reason: str = "stop"
    privacy_report: dict[str, Any] = field(default_factory=dict)


class ProviderBusy(ValueError):
    """Transient failure reported via HTTP status or inside a provider event."""

    def __init__(self, message: str, retry_after: str = "", *, code: str = "busy", category: str = ""):
        super().__init__(message)
        self.code = code
        self.category = category
        self.retry_after = 0
        if not retry_after:
            return
        try:
            raw = str(retry_after).strip()
            seconds = float(raw) if re.fullmatch(r"\d+(?:\.\d+)?", raw) else parsedate_to_datetime(raw).timestamp() - time.time()
            self.retry_after = min(31536000, max(0, math.ceil(seconds)))
        except (ValueError, TypeError, OverflowError, OSError):
            pass


def _category(value):
    """Classify throttles without storing or returning server text."""
    text = str(value).lower()
    for name, terms in (("daily", ("daily limit", "per day", "requests/day", "每日", "当天额度")),
                        ("minute", ("per minute", "requests/minute", "每分钟", "tokens/min")),
                        ("capacity", ("overloaded", "capacity", "no available", "无可用", "过载", "繁忙")),
                        ("parallel", ("concurrency", "concurrent", "并发"))):
        if any(term in text for term in terms):
            return name
    return "unknown"


def _check_status(status: int, body: str, secret: str = "", retry_after: str = "") -> None:
    if status in {408, 429, 500, 502, 503, 504, 529}:
        try:
            error = json.loads(body).get("error")
        except (ValueError, AttributeError):
            error = None
        if isinstance(error,dict):
            if {str(error.get(k)) for k in ("type","code")} & {"insufficient_quota","billing_error","billing_hard_limit_reached"}:
                raise ValueError("模型账户额度不足，请检查服务商配额。")
            retry_after = retry_after or error.get("retry_after")
        label = "模型接口限流" if status == 429 else "模型接口暂不可用"
        raise ProviderBusy(f"{label} (HTTP {status})。", retry_after, code=str(status), category=_category(body))
    if secret.strip():
        body = body.replace(secret.strip(), "[redacted]")
    raise ValueError(f"模型接口返回 HTTP {status}: {body[:600]}")


def _openai_choice(payload: Any, retry_after: str = "") -> dict:
    """Recognize provider errors even when the HTTP response itself is successful."""
    if not isinstance(payload, dict):
        raise ValueError("模型接口返回了无效的数据格式。")
    choices = payload.get("choices") or []
    if not isinstance(choices, list) or (choices and not isinstance(choices[0], dict)):
        raise ValueError("模型接口返回了无效的 choices。")
    choice = choices[0] if choices else {}
    error = payload.get("error") or choice.get("error")
    reason = choice.get("finish_reason")
    if error or payload.get("type") == "error" or reason == "error":
        # A provider message can contain credentials or the submitted prompt. Do not echo it.
        info = error if isinstance(error, dict) else {}
        code = str(info.get("code") or info.get("status") or info.get("type") or "").lower()
        if {str(info.get(k)) for k in ("type","code")} & {"insufficient_quota","billing_error","billing_hard_limit_reached"}:
            raise ValueError("模型账户额度不足，请检查服务商配额。")
        if code in {"408", "429", "500", "502", "503", "504", "529", "rate_limit_exceeded",
                    "rate_limit_error", "server_error", "overloaded_error"}:
            label = "模型接口限流" if code in {"429","rate_limit_error","rate_limit_exceeded"} else "模型接口暂不可用"
            raise ProviderBusy(f"{label} ({code})。", retry_after or info.get("retry_after"),
                               code=code,category=_category(info.get("message")))
        if code in {"401", "403", "invalid_api_key", "authentication_error"}:
            raise ValueError("模型接口拒绝授权，请检查密钥与模型权限。")
        raise ValueError("模型接口在响应中报告了错误，请检查服务商运行状态。")
    if reason == "content_filter":
        raise ValueError("模型接口已拦截本次输出。")
    return choice


def _extract_think_tags(text: str) -> tuple[str, str]:
    """Separate <think>...</think> blocks if a provider embeds reasoning inline."""
    thoughts: list[str] = []

    def repl(match: re.Match[str]) -> str:
        thoughts.append(match.group(1).strip())
        return ""

    cleaned = re.sub(r"<think>([\s\S]*?)</think>", repl, text, flags=re.I).strip()
    return cleaned, "\n\n".join(t for t in thoughts if t)


def _extract_inline_tool_calls(text: str, tools: list[dict[str, Any]] | None) -> tuple[str, list[ToolCallItem]]:
    """Parse native <tool_call>{...}</tool_call> blocks emitted by local open-weight models (e.g. Qwen2.5)."""
    if not tools or "<tool_call>" not in text:
        return text, []
    allowed = {
        str((t.get("function") or {}).get("name") or "")
        for t in tools
        if isinstance(t, dict)
    }
    allowed.discard("")
    calls: list[ToolCallItem] = []

    def _consume(match: re.Match[str]) -> str:
        raw = match.group(1).strip()
        try:
            obj = json.loads(raw)
        except Exception:
            return match.group(0)
        if not isinstance(obj, dict):
            return match.group(0)
        name = str(obj.get("name") or "").strip()
        if name not in allowed:
            return match.group(0)
        args = obj.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"raw": args}
        if not isinstance(args, dict):
            args = {}
        calls.append(ToolCallItem(id=f"inline_call_{len(calls) + 1}", name=name, arguments=args))
        return ""

    stripped = re.sub(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", _consume, text, flags=re.I).strip()
    return stripped, calls


def _openai_endpoint(base_url: str, path: str) -> str:
    base = normalize_base_url(base_url)
    if base.endswith("/v1") and path.startswith("/v1/"):
        path = path[3:]
    elif not base.endswith("/v1") and not path.startswith("/v1/") and "/v1/" not in base:
        path = "/v1" + path
    return base + path


async def list_models(base_url: str, api_key: str, provider_type: str = "openai") -> list[dict[str, Any]]:
    local = is_local_url(base_url)
    if not api_key.strip() and not local:
        raise ValueError("请先配置 API Key 后再获取模型列表。")
    url = _openai_endpoint(base_url, "/v1/models")
    headers = {"Accept": "application/json"}
    if provider_type == "anthropic":
        if api_key.strip():
            headers["x-api-key"] = api_key.strip()
        headers["anthropic-version"] = "2023-06-01"
    else:
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code >= 400:
            detail = resp.text[:400]
            raise ValueError(f"获取模型列表失败 (HTTP {resp.status_code}): {detail.replace(api_key.strip(), '[redacted]')}")
        payload = resp.json()
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("服务商返回的模型列表格式不受支持。")
    models: list[dict[str, Any]] = []
    for item in rows:
        if isinstance(item, str):
            mid = item
            meta: dict[str, Any] = {}
        elif isinstance(item, dict) and item.get("id"):
            mid = str(item["id"])
            meta = item
        else:
            continue
        lower = mid.lower()
        modalities = str(meta.get("output_modalities") or meta.get("capabilities") or "").lower()
        is_image = (
            "image" in modalities
            or any(k in lower for k in ("image", "flux", "dall-e", "seedream", "imagen", "banana", "midjourney"))
        ) and not any(k in lower for k in ("embed", "rerank", "whisper", "tts"))
        models.append(
            {
                "id": mid,
                "owned_by": str(meta.get("owned_by", "")),
                "is_image_candidate": is_image,
            }
        )
    models.sort(key=lambda m: m["id"].lower())
    return models


async def test_connection(cfg: ChatModelConfig) -> dict[str, Any]:
    if not cfg.api_key.strip() and not is_local_url(cfg.base_url):
        raise ValueError("请先输入并保存 API Key。")
    res = await complete_chat(
        cfg=cfg,
        messages=[
            {"role": "system", "content": "Reply with exactly: OK"},
            {"role": "user", "content": "Health check. Reply with OK."},
        ],
        tools=None,
        max_tokens=32,
        stream=False,
    )
    if not res.text.strip():
        raise ValueError("模型接口已连接，但未返回有效文本。")
    return {"ok": True, "model": cfg.model, "reply": res.text.strip()[:120], "privacy": res.privacy_report}


async def complete_chat(
    cfg: ChatModelConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    on_text_delta: Callable[[str], Awaitable[None]] | None = None,
    on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
    max_tokens: int = 8192,
    stream: bool = True,
    privacy_override: PrivacyConfig | None = None,
    usage_purpose: str = "chat",
    usage_conversation_id: str = "",
    usage_project_id: str = "default",
    response_format: dict[str, Any] | None = None,
) -> LLMResponse:
    t0 = time.monotonic()
    local = is_local_url(cfg.base_url)
    if not cfg.api_key.strip() and not local:
        raise ValueError("尚未配置外部模型 API Key，请点击侧边栏「设置 → 对话大模型 / 多模型池」填写后重试。")
    privacy = privacy_override or load_config().privacy
    check_endpoint_allowed(cfg.base_url, privacy, cfg.model)
    safe_messages, p_session = sanitize_messages(messages, privacy, cfg.base_url, cfg.model)
    p_headers = extra_privacy_headers(privacy)

    text_restorer = StreamingRestorer(p_session)
    reason_restorer = StreamingRestorer(p_session)

    async def _wrapped_text_delta(delta: str) -> None:
        if not on_text_delta:
            return
        restored = text_restorer.feed(delta)
        if restored:
            await on_text_delta(restored)

    async def _wrapped_reason_delta(delta: str) -> None:
        if not on_reasoning_delta:
            return
        restored = reason_restorer.feed(delta)
        if restored:
            await on_reasoning_delta(restored)

    if cfg.provider_type == "anthropic":
        res = await _complete_anthropic(
            cfg,
            safe_messages,
            tools,
            _wrapped_text_delta if on_text_delta else None,
            _wrapped_reason_delta if on_reasoning_delta else None,
            max_tokens,
            extra_headers=p_headers,
        )
    else:
        res = await _complete_openai(
            cfg,
            safe_messages,
            tools,
            _wrapped_text_delta if on_text_delta else None,
            _wrapped_reason_delta if on_reasoning_delta else None,
            max_tokens,
            stream,
            extra_headers=p_headers,
            no_store=bool(privacy.mode != "off" and privacy.send_no_train_headers and is_official_openai_host(cfg.base_url)),
            response_format=response_format,
        )

    tail_reason = reason_restorer.flush()
    if tail_reason and on_reasoning_delta:
        await on_reasoning_delta(tail_reason)
    tail_text = text_restorer.flush()
    if tail_text and on_text_delta:
        await on_text_delta(tail_text)

    if p_session.total_masked > 0 and p_session.restore_enabled:
        res.text = p_session.restore_text(res.text)
        res.reasoning = p_session.restore_text(res.reasoning)
        for tc in res.tool_calls:
            tc.arguments = p_session.restore_obj(tc.arguments)
    res.privacy_report = p_session.report()
    try:
        from . import infra

        prompt_preview = " ".join(str(m.get("content") or "")[:1500] for m in messages[-8:])
        infra.log_model_usage(
            source="native",
            provider=cfg.provider_type,
            model=cfg.model,
            purpose=usage_purpose,
            conversation_id=usage_conversation_id,
            project_id=usage_project_id,
            usage=res.usage,
            fallback_prompt_text=prompt_preview,
            fallback_output_text=(res.text or "") + "\n" + (res.reasoning or ""),
            latency_ms=int((time.monotonic() - t0) * 1000),
            masked_count=p_session.total_masked,
            is_local=local,
        )
    except Exception:
        pass
    return res


async def _complete_openai(
    cfg: ChatModelConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    on_text_delta: Callable[[str], Awaitable[None]] | None,
    on_reasoning_delta: Callable[[str], Awaitable[None]] | None,
    max_tokens: int,
    stream: bool = True,
    extra_headers: dict[str, str] | None = None,
    no_store: bool = False,
    response_format: dict[str, Any] | None = None,
) -> LLMResponse:
    url = _openai_endpoint(cfg.base_url, "/v1/chat/completions")
    headers = {
        "Content-Type": "application/json",
    }
    if cfg.api_key.strip():
        headers["Authorization"] = f"Bearer {cfg.api_key.strip()}"
    elif is_local_url(cfg.base_url):
        headers["Authorization"] = "Bearer ollama"
    if extra_headers:
        headers.update(extra_headers)
    body: dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature,
        "max_tokens": max_tokens,
        "stream": stream,
    }
    if no_store:
        body["store"] = False
    if stream and is_local_url(cfg.base_url):
        body["stream_options"] = {"include_usage": True}
    if response_format:
        body["response_format"] = response_format
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    text_chunks: list[str] = []
    reasoning_chunks: list[str] = []
    tool_map: dict[int, dict[str, str]] = {}
    finish_reason = "stop"
    usage: dict[str, Any] = {}

    async with httpx.AsyncClient(timeout=httpx.Timeout(240.0, connect=30.0), follow_redirects=True) as client:
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            retry_after = resp.headers.get("retry-after", "")
            if resp.status_code >= 400:
                err_body = (await resp.aread()).decode("utf-8", errors="replace")
                _check_status(resp.status_code, err_body, cfg.api_key, retry_after)
            content_type = resp.headers.get("content-type", "")
            if "text/event-stream" not in content_type.lower():
                raw = json.loads((await resp.aread()).decode("utf-8", errors="replace"))
                choice = _openai_choice(raw, retry_after)
                msg = choice.get("message") or choice.get("delta") or {}
                raw_text = msg.get("content") or ""
                raw_reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
                cleaned, inline_think = _extract_think_tags(raw_text)
                full_reasoning = "\n\n".join(x for x in (raw_reasoning, inline_think) if x)
                if full_reasoning and on_reasoning_delta:
                    await on_reasoning_delta(full_reasoning)
                if cleaned and on_text_delta:
                    await on_text_delta(cleaned)
                calls: list[ToolCallItem] = []
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {"raw": fn.get("arguments") or ""}
                    calls.append(ToolCallItem(id=str(tc.get("id") or ""), name=str(fn.get("name") or ""), arguments=args))
                if not calls and tools:
                    cleaned, calls = _extract_inline_tool_calls(cleaned, tools)
                return LLMResponse(
                    text=cleaned,
                    reasoning=full_reasoning,
                    tool_calls=calls,
                    usage=raw.get("usage") or {},
                    finish_reason=str(choice.get("finish_reason") or "stop"),
                )

            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except Exception:
                    continue
                c0 = _openai_choice(chunk, retry_after)
                if isinstance(chunk.get("usage"), dict):
                    usage = chunk["usage"]
                if not c0:
                    continue
                if c0.get("finish_reason"):
                    finish_reason = str(c0["finish_reason"])
                delta = c0.get("delta") or {}
                if not delta and not text_chunks and not tool_map:
                    delta = c0.get("message") or {}
                r_delta = delta.get("reasoning_content") or delta.get("reasoning") or ""
                if r_delta:
                    reasoning_chunks.append(str(r_delta))
                    if on_reasoning_delta:
                        await on_reasoning_delta(str(r_delta))
                t_delta = delta.get("content") or ""
                if t_delta:
                    text_chunks.append(str(t_delta))
                    if on_text_delta:
                        await on_text_delta(str(t_delta))
                for position, tc in enumerate(delta.get("tool_calls") or []):
                    idx = int(tc.get("index", position))
                    entry = tool_map.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        entry["id"] = str(tc["id"])
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        entry["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        entry["arguments"] += str(fn["arguments"])

    full_text = "".join(text_chunks)
    cleaned_text, inline_think = _extract_think_tags(full_text)
    full_reasoning = "".join(reasoning_chunks)
    if inline_think:
        full_reasoning = (full_reasoning + "\n\n" + inline_think).strip()
    tool_calls: list[ToolCallItem] = []
    for idx in sorted(tool_map):
        entry = tool_map[idx]
        try:
            args = json.loads(entry["arguments"] or "{}")
            if not isinstance(args, dict):
                args = {"value": args}
        except Exception:
            args = {"raw": entry["arguments"]}
        tool_calls.append(
            ToolCallItem(
                id=entry["id"] or f"call_{idx}",
                name=entry["name"],
                arguments=args,
            )
        )
    if not tool_calls and tools:
        cleaned_text, tool_calls = _extract_inline_tool_calls(cleaned_text, tools)
    return LLMResponse(
        text=cleaned_text,
        reasoning=full_reasoning,
        tool_calls=tool_calls,
        usage=usage,
        finish_reason=finish_reason,
    )


async def _complete_anthropic(
    cfg: ChatModelConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    on_text_delta: Callable[[str], Awaitable[None]] | None,
    on_reasoning_delta: Callable[[str], Awaitable[None]] | None,
    max_tokens: int,
    extra_headers: dict[str, str] | None = None,
) -> LLMResponse:
    url = _openai_endpoint(cfg.base_url, "/v1/messages")
    system_parts: list[str] = []
    anthropic_msgs: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            system_parts.append(str(m.get("content") or ""))
        elif role == "tool":
            anthropic_msgs.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": str(m.get("tool_call_id") or ""),
                            "content": str(m.get("content") or ""),
                        }
                    ],
                }
            )
        elif role == "assistant" and m.get("tool_calls"):
            blocks: list[dict[str, Any]] = []
            if m.get("content"):
                blocks.append({"type": "text", "text": str(m["content"])})
            for tc in m["tool_calls"]:
                fn = tc.get("function") or {}
                try:
                    inp = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    inp = {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(tc.get("id") or ""),
                        "name": str(fn.get("name") or ""),
                        "input": inp,
                    }
                )
            anthropic_msgs.append({"role": "assistant", "content": blocks})
        else:
            raw_content = m.get("content")
            if isinstance(raw_content, list):
                converted_blocks: list[dict[str, Any]] = []
                for blk in raw_content:
                    if not isinstance(blk, dict):
                        continue
                    btype = blk.get("type")
                    if btype == "text":
                        converted_blocks.append({"type": "text", "text": str(blk.get("text") or "")})
                    elif btype == "image_url":
                        url_val = str((blk.get("image_url") or {}).get("url") or "")
                        m_data = re.match(r"^data:([^;]+);base64,(.+)$", url_val, re.S)
                        if m_data:
                            converted_blocks.append(
                                {
                                    "type": "image",
                                    "source": {
                                        "type": "base64",
                                        "media_type": m_data.group(1),
                                        "data": m_data.group(2),
                                    },
                                }
                            )
                        elif url_val:
                            converted_blocks.append(
                                {"type": "image", "source": {"type": "url", "url": url_val}}
                            )
                    elif btype == "image":
                        converted_blocks.append(blk)
                anthropic_msgs.append({"role": role, "content": converted_blocks or ""})
            else:
                anthropic_msgs.append({"role": role, "content": str(raw_content or "")})

    anthropic_tools = []
    for t in tools or []:
        fn = t.get("function") or {}
        anthropic_tools.append(
            {
                "name": fn.get("name", ""),
                "description": fn.get("description", ""),
                "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
            }
        )

    headers = {
        "x-api-key": cfg.api_key.strip(),
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    body: dict[str, Any] = {
        "model": cfg.model,
        "max_tokens": max_tokens,
        "messages": anthropic_msgs,
    }
    if system_parts:
        body["system"] = "\n\n".join(system_parts)
    if anthropic_tools:
        body["tools"] = anthropic_tools

    async with httpx.AsyncClient(timeout=httpx.Timeout(240.0, connect=30.0), follow_redirects=True) as client:
        resp = await client.post(url, headers=headers, json=body)
        if resp.status_code >= 400:
            _check_status(resp.status_code, resp.text, cfg.api_key, resp.headers.get("retry-after", ""))
        data = resp.json()

    texts: list[str] = []
    thoughts: list[str] = []
    calls: list[ToolCallItem] = []
    for block in data.get("content") or []:
        btype = block.get("type")
        if btype == "thinking":
            t = str(block.get("thinking") or "")
            thoughts.append(t)
            if on_reasoning_delta and t:
                await on_reasoning_delta(t)
        elif btype == "text":
            t = str(block.get("text") or "")
            texts.append(t)
            if on_text_delta and t:
                await on_text_delta(t)
        elif btype == "tool_use":
            calls.append(
                ToolCallItem(
                    id=str(block.get("id") or ""),
                    name=str(block.get("name") or ""),
                    arguments=block.get("input") if isinstance(block.get("input"), dict) else {},
                )
            )
    return LLMResponse(
        text="\n".join(texts).strip(),
        reasoning="\n\n".join(thoughts).strip(),
        tool_calls=calls,
        usage=data.get("usage") or {},
        finish_reason=str(data.get("stop_reason") or "stop"),
    )
