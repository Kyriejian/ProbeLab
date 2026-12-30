"""Structured, reproducible research-context compaction."""
from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from typing import Any


_RESEARCH_FILE_EXTENSIONS = ("csv", "xlsx", "pdf", "py", "tex", "svg", "png")
_DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
_ARXIV_RE = re.compile(
    r"\barXiv\s*:\s*(?:\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+/\d{7})(?![\w.-])",
    re.IGNORECASE,
)
_PMID_RE = re.compile(r"\bPMID\s*[:#-]?\s*\d{6,9}\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_BIBTEX_RE = re.compile(r"@\w+\s*\{\s*([^,\s}]+)", re.IGNORECASE)
_CITE_RE = re.compile(r"\\cite\w*\s*\{([^}]+)\}", re.IGNORECASE)
_FILE_TOKEN_RE = re.compile(r"[^\s<>\"'`]+")
_METRIC_RE = re.compile(
    r"(?:R\s*(?:\^?2|²)|p\s*[<=>]|RMSE|MAE|accuracy|准确率|精度|eV|cm(?:⁻¹|\-?1)|mg/L|%|F1|AUC|\b\d+(?:\.\d+)?\s*(?:K|°C|mol/L|mM|μM))",
    re.IGNORECASE,
)
_FAILURE_RE = re.compile(
    r"(?:失败|报错|错误|异常|根因|证伪|排除|未完成|待验证|未验证|不能复现|failed|failure|error|exception|pending|unverified|disprov)",
    re.IGNORECASE,
)
_GOAL_RE = re.compile(
    r"(?:目标|要求|约束|边界|指标|必须|不要|禁止|保留|研究|假设|goal|objective|constraint|metric|must|should)",
    re.IGNORECASE,
)


def _after_checkpoint(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for index in range(len(history) - 1, -1, -1):
        metadata = history[index].get("metadata") or {}
        if metadata.get("checkpoint"):
            return history[index:]
    return history


def _excerpt(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = max(1, (limit - 5) // 2)
    return text[:half] + " … " + text[-half:]


def _message_text(message: dict[str, Any]) -> str:
    pieces = [str(message.get("content") or "")]
    metadata = message.get("metadata") or {}
    attachments = metadata.get("attachments") or []
    if isinstance(attachments, (list, tuple)):
        pieces.extend(str(item) for item in attachments if item)
    for part in message.get("parts") or []:
        if not isinstance(part, dict):
            continue
        for key in ("text", "content", "result", "path", "name", "label"):
            value = part.get(key)
            if isinstance(value, (str, int, float)) and value:
                pieces.append(str(value))
    return "\n".join(piece for piece in pieces if piece)


def _clean_path(value: str) -> str:
    return value.strip().strip(".,;:!?)]}>")


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _extract_paths(text: str, message: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    metadata = message.get("metadata") or {}
    attachments = metadata.get("attachments") or []
    if isinstance(attachments, (list, tuple)):
        paths.extend(_clean_path(str(value)) for value in attachments if value)
    for part in message.get("parts") or []:
        if not isinstance(part, dict) or part.get("type") != "artifact":
            continue
        for key in ("path", "name"):
            value = part.get(key)
            if value:
                paths.append(_clean_path(str(value)))

    quoted = re.findall(r"`([^`]+)`|\"([^\"]+)\"|'([^']+)'", text)
    for groups in quoted:
        paths.extend(_clean_path(value) for value in groups if value)
    for token in _FILE_TOKEN_RE.findall(text):
        clean = _clean_path(token)
        if re.search(r"\.(?:" + "|".join(_RESEARCH_FILE_EXTENSIONS) + r")$", clean, re.IGNORECASE):
            paths.append(clean)
    return _unique(
        path for path in paths
        if re.search(r"\.(?:" + "|".join(_RESEARCH_FILE_EXTENSIONS) + r")$", path, re.IGNORECASE)
    )


def _extract_references(text: str) -> dict[str, list[str]]:
    dois = [_clean_path(match.group(0)) for match in _DOI_RE.finditer(text)]
    arxiv = [re.sub(r"\s+", "", match.group(0)) for match in _ARXIV_RE.finditer(text)]
    pmids = [re.sub(r"\s+", " ", match.group(0)).strip() for match in _PMID_RE.finditer(text)]
    bibtex = [match.group(1) for match in _BIBTEX_RE.finditer(text)]
    for match in _CITE_RE.finditer(text):
        bibtex.extend(key.strip() for key in match.group(1).split(","))
    citations = []
    for line in text.splitlines():
        clean = line.strip()
        if _YEAR_RE.search(clean) and re.search(r"[A-Za-z\u4e00-\u9fff]", clean):
            citations.append(clean)
    return {
        "doi": _unique(dois),
        "arxiv": _unique(arxiv),
        "pmid": _unique(pmids),
        "bibtex": _unique(bibtex),
        "citations": _unique(citations),
    }


def _selected_lines(text: str, pattern: re.Pattern[str]) -> list[str]:
    return _unique(line.strip() for line in text.splitlines() if line.strip() and pattern.search(line))


def _extract_slots(history: list[dict[str, Any]]) -> dict[str, list[str]]:
    goals: list[str] = []
    files: list[str] = []
    references = {"doi": [], "arxiv": [], "pmid": [], "bibtex": [], "citations": []}
    metrics: list[str] = []
    failures: list[str] = []
    messages = _after_checkpoint(history)
    meaningful = [
        message for message in messages
        if message.get("role") in {"user", "assistant"} and _message_text(message).strip()
    ]
    for message in meaningful:
        body = _message_text(message)
        files.extend(_extract_paths(body, message))
        current_refs = _extract_references(body)
        for key, values in current_refs.items():
            references[key].extend(values)
        metrics.extend(_selected_lines(body, _METRIC_RE))
        failures.extend(_selected_lines(body, _FAILURE_RE))
        if message.get("role") == "user":
            content = str(message.get("content") or "").strip()
            if content and content != "/compact":
                goals.append(content)
        else:
            goals.extend(_selected_lines(body, _GOAL_RE))

    return {
        "goals": _unique(goals),
        "files": _unique(files),
        "doi": _unique(references["doi"]),
        "arxiv": _unique(references["arxiv"]),
        "pmid": _unique(references["pmid"]),
        "bibtex": _unique(references["bibtex"]),
        "citations": _unique(references["citations"]),
        "metrics": _unique(metrics),
        "failures": _unique(failures),
    }


def _recent_dialogue(history: list[dict[str, Any]]) -> list[str]:
    recent: list[str] = []
    for message in _after_checkpoint(history):
        if message.get("role") not in {"user", "assistant"}:
            continue
        body = str(message.get("content") or "").strip()
        if not body or body == "/compact":
            continue
        label = "用户" if message.get("role") == "user" else "助手"
        recent.append(f"{label}：{_excerpt(re.sub(r'\s+', ' ', body), 1800)}")
    return recent[-6:]


def _bullet(values: list[str], empty: str = "无") -> str:
    return "\n".join(f"- {value}" for value in values) if values else f"- {empty}"


def _render_deterministic(history: list[dict[str, Any]], slots: dict[str, list[str]]) -> str:
    references = []
    references.extend(f"DOI：{value}" for value in slots["doi"])
    references.extend(f"arXiv：{value}" for value in slots["arxiv"])
    references.extend(f"PMID：{value}" for value in slots["pmid"])
    references.extend(f"BibTeX key：{value}" for value in slots["bibtex"])
    references.extend(f"作者/年份引用：{value}" for value in slots["citations"])
    return (
        f"**会话摘要** · [确定性科研上下文压缩] · 已整理 {len(history)} 条历史消息，原始记录保留在本机。\n\n"
        "### 研究目标与硬约束\n"
        f"{_bullet(slots['goals'])}\n\n"
        "### 已检索与引用文献锚点\n"
        f"{_bullet(references)}\n\n"
        "### 工作区文件与数据产物\n"
        f"{_bullet(slots['files'])}\n\n"
        "### 关键数值与实验结果\n"
        f"{_bullet(slots['metrics'])}\n\n"
        "### 已排除失败路径与待验证假设\n"
        f"{_bullet(slots['failures'])}\n\n"
        "### 近期对话脉络\n"
        f"{_bullet(_recent_dialogue(history))}"
    )


def _raw_transcript(history: list[dict[str, Any]]) -> str:
    rows = []
    for message in _after_checkpoint(history):
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        body = _message_text(message).strip()
        if body and body != "/compact":
            rows.append(f"{role}: {body}")
    return "\n\n".join(rows)


def _llm_prompt(history: list[dict[str, Any]], slots: dict[str, list[str]]) -> str:
    return (
        "请把下面科研对话压缩成高密度、可继续工作的六槽位上下文。必须保留原文中的所有 DOI、arXiv ID、PMID、"
        "文献年份/作者引用、BibTeX key、科研文件路径、关键数值、失败根因与待验证事项；不要根据标题或摘要脑补。"
        "只输出六个带标题的槽位，区分已验证事实、推断和假设。\n\n"
        "六个槽位：\n1. 研究目标与硬约束\n2. 已检索与引用文献锚点\n3. 工作区文件与数据产物\n"
        "4. 关键数值与实验结果\n5. 已排除失败路径与待验证假设\n6. 近期对话脉络\n\n"
        f"确定性提取锚点清单（用于校验，不可删）：\n{_render_deterministic(history, slots)}\n\n"
        f"原始对话：\n{_raw_transcript(history)}"
    )


def _coerce_llm_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("content", "text", "answer", "output"):
            if value.get(key):
                return str(value[key]).strip()
    return str(value).strip() if value else ""


def _append_missing(summary: str, heading: str, values: list[str]) -> str:
    missing = [value for value in values if value and value not in summary]
    if not missing:
        return summary
    return summary.rstrip() + f"\n\n### {heading}\n" + _bullet(missing)


def _ensure_anchor_integrity(summary: str, slots: dict[str, list[str]]) -> str:
    reference_values = slots["doi"] + slots["arxiv"] + slots["pmid"] + slots["bibtex"] + slots["citations"]
    summary = _append_missing(summary, "已检索与引用文献锚点（自动补附）", reference_values)
    summary = _append_missing(summary, "工作区文件与数据产物（自动补附）", slots["files"])
    summary = _append_missing(summary, "关键数值与实验结果（自动补附）", slots["metrics"])
    return _append_missing(summary, "已排除失败路径与待验证假设（自动补附）", slots["failures"])


def compact_messages(history: list[dict[str, Any]]) -> str:
    """Create a deterministic six-slot summary without dropping research anchors."""
    slots = _extract_slots(history)
    return _render_deterministic(history, slots)


async def compact_messages_smart(
    history: list[dict[str, Any]],
    llm_fn: Callable[[str], Any] | None = None,
) -> str:
    """Use an optional model for prose while deterministically restoring omitted anchors."""
    deterministic = compact_messages(history)
    if llm_fn is None:
        return deterministic
    slots = _extract_slots(history)
    try:
        result = llm_fn(_llm_prompt(history, slots))
        if inspect.isawaitable(result):
            result = await result
        summary = _coerce_llm_text(result)
        if not summary:
            return deterministic
        summary = _ensure_anchor_integrity(summary, slots)
        if "[LLM科研上下文压缩]" not in summary:
            summary = "**会话摘要** · [LLM科研上下文压缩]\n\n" + summary
        return summary
    except Exception:
        return deterministic


def history_messages(history: list[dict[str, Any]], context_window: int, reserved_chars: int) -> list[dict[str, str]]:
    remaining = max(0, context_window - reserved_chars - min(12000, context_window // 3))
    eligible = []
    for message in reversed(_after_checkpoint(history)):
        if remaining < 80:
            break
        if message.get("role") not in {"user", "assistant"} or not message.get("content"):
            continue
        if (message.get("metadata") or {}).get("status") == "running":
            continue
        eligible.append(str(message["content"]))
    total_length = sum(len(text) + 12 for text in eligible)
    if total_length <= remaining:
        return [
            {"role": message["role"], "content": str(message["content"])}
            for message in reversed(_after_checkpoint(history))
            if message.get("role") in {"user", "assistant"}
            and message.get("content")
            and (message.get("metadata") or {}).get("status") != "running"
        ]

    summary = compact_messages(history)
    summary_cost = len(summary) + 12
    recent_budget = max(0, remaining - summary_cost)
    recent: list[dict[str, str]] = []
    for message in reversed(_after_checkpoint(history)):
        if recent_budget < 80:
            break
        if message.get("role") not in {"user", "assistant"} or not message.get("content"):
            continue
        if (message.get("metadata") or {}).get("status") == "running":
            continue
        text = str(message["content"])
        excerpt = _excerpt(text, min(16000, recent_budget - 16))
        recent.append({"role": message["role"], "content": excerpt})
        recent_budget -= len(excerpt) + 12
    return [{"role": "assistant", "content": summary}] + list(reversed(recent))


compact = compact_messages
