"""Local, reproducible history compaction. Original messages remain in SQLite."""
from __future__ import annotations

import re
from typing import Any


def _after_checkpoint(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for i in range(len(history) - 1, -1, -1):
        if history[i]["metadata"].get("checkpoint"):
            return history[i:]
    return history


def _excerpt(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit // 2] + " … " + text[-limit // 2:]


def compact(history: list[dict[str, Any]]) -> str:
    entries, files = [], []
    for msg in _after_checkpoint(history):
        if msg["role"] not in {"user", "assistant"}:
            continue
        if msg["metadata"].get("status") in {"needs_api_key", "error"}:
            continue
        files.extend(msg["metadata"].get("attachments", []))
        files.extend(part["path"] for part in msg["parts"] if part.get("type") == "artifact")
        label = "问题" if msg["role"] == "user" else "回复"
        body = re.sub(r"\s+", " ", msg["content"]).strip()
        if body and body != "/compact":
            entries.append(f"- {label}　{_excerpt(body, 1200 if msg['metadata'].get('checkpoint') else 400)}")
    text = _excerpt("\n".join(entries), 4800)
    paths = "、".join(dict.fromkeys(files))[-1200:]
    return f"**会话摘要** · 已整理 {len(history)} 条历史消息，后续使用以下摘录。原始记录保留在本机。\n\n{text or '暂无可摘录的内容。'}\n\n工作区文件　{paths or '无'}"


def history_messages(history: list[dict[str, Any]], context_window: int, reserved_chars: int) -> list[dict[str, str]]:
    # Conservative character budget for mixed Chinese/English. Leave room for tools and output.
    remaining = max(0, context_window - reserved_chars - min(12000, context_window // 3))
    recent = []
    for msg in reversed(_after_checkpoint(history)):
        if remaining < 80:
            break
        if msg["role"] not in {"user", "assistant"} or not msg["content"]:
            continue
        if msg["metadata"].get("status") in {"needs_api_key", "error", "running"}:
            continue
        text = _excerpt(msg["content"], min(16000, remaining - 16))
        recent.append({"role": msg["role"], "content": text})
        remaining -= len(text) + 12
    return list(reversed(recent))
