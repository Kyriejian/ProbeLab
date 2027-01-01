"""Falsifiable hypothesis generation, precedent checking, and live multi-model pairwise review.

Design principles:
- Strictly library-grounded: every evidence anchor is re-verified against indexed paper chunks
  via ``lit_library.verify_cell_provenance`` (fabricated quotes are marked unverified).
- Strictly honest: zero fake template hypotheses, zero black-box Elo scores, zero simulated
  offline multi-model roundtables.
- Decoupled Track 3A integration: prefers ``precedent.extract_research_gaps`` and
  ``precedent.check_precedent`` whenever ``precedent.py`` is available, with a deterministic
  local-library + bibliographic retrieval fallback preserving the same result schema.
"""
from __future__ import annotations

import asyncio
import dataclasses
import inspect
import itertools
import json
import re
import time
import uuid
from typing import Any, Callable

from .. import storage
from ..config import AppConfig, ChatModelConfig, load_config
from . import cli_agents, council, lit_library, literature, privacy
from .llm_client import complete_chat
from .tools import ToolExecutor

try:
    from . import precedent as _imported_precedent  # type: ignore[attr-defined]
except ImportError:
    _imported_precedent = None

precedent: Any = _imported_precedent

EMPTY_LIBRARY_WARNING = "当前项目文献库为空，请先自动检索建库或上传本地 PDF 后再挖掘空白与生成假说。"
GENERATE_MODEL_REQUIRED_MSG = (
    "自动挖掘研究空白并生成可证伪假说卡需要配置可用大模型，请在「设置 → 模型配置」中配置后重试。"
    "当前仍可直接使用「一键反查新」检索先驱文献。"
)
REVIEW_MODEL_REQUIRED_MSG = (
    "审稿评估至少需要配置 1 个可用大模型（配置 ≥2 个可开启多模型成对辩论审稿），"
    "请在「设置 → 模型配置」中配置后重试。"
)
SINGLE_MODEL_REVIEW_WARNING = (
    "当前仅配置 1 个可用模型，已降级为单模型审稿；"
    "在「设置 → 模型配置 → 多模型池」中补充 ≥2 个模型可开启多模型成对辩论审稿。"
)

CRITERIA_KEYS = (
    "novelty_vs_precedents",
    "falsifiability",
    "feasibility",
    "scientific_rigor",
)

_LIMITATION_MARKERS = (
    "limitation",
    "limitations",
    "drawback",
    "overfit",
    "small dataset",
    "remains unclear",
    "poor stability",
    "challenge",
    "lack of",
    "future work",
    "however",
    "bottleneck",
    "unstable",
    "degradation",
    "局限",
    "不足",
    "尚未",
    "缺乏",
    "仍存在",
    "挑战",
    "过拟合",
    "瓶颈",
    "有待",
)

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "using", "based", "via",
    "under", "over", "study", "paper", "method", "approach", "system", "model", "novel",
    "new", "improved", "enhanced", "analysis", "evaluation", "research", "results",
    "effect", "effects", "performance", "through", "between", "within", "across", "their",
    "were", "have", "been", "being", "can", "will", "should", "would", "could", "also",
    "研究", "方法", "模型", "系统", "基于", "一种", "用于", "及其", "以及", "通过",
    "采用", "提出", "分析", "实验", "性能", "效果", "问题", "机制", "设计", "优化",
}


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _as_str_list(value: Any, *, max_items: int = 12, item_limit: int = 400) -> list[str]:
    if isinstance(value, str):
        parts = [p.strip(" -•*\t") for p in re.split(r"[\n;；]+", value) if p.strip()]
        return [p[:item_limit] for p in parts[:max_items]]
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for entry in value:
        text = _clean_text(entry)
        if text and text not in out:
            out.append(text[:item_limit])
        if len(out) >= max_items:
            break
    return out


def _coerce_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "model_dump") and callable(value.model_dump):
        dumped = value.model_dump()
        if isinstance(dumped, dict):
            return dumped
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    return {}


def _strip_elo(obj: Any) -> Any:
    """Recursively strip any forbidden Elo keys from model or plugin outputs."""
    if isinstance(obj, dict):
        return {
            k: _strip_elo(v)
            for k, v in obj.items()
            if str(k).lower() not in {"elo", "elo_score", "elo_rating"}
        }
    if isinstance(obj, list):
        return [_strip_elo(v) for v in obj]
    return obj


def _parse_json_response(text: str, fallback: Any) -> Any:
    raw = str(text or "").strip()
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        pass
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, flags=re.I)
    if match:
        try:
            return json.loads(match.group(1))
        except (TypeError, ValueError):
            pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = raw.find(open_ch)
        end = raw.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except (TypeError, ValueError):
                continue
    return fallback


async def _call_callable(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    result = fn(*args, **kwargs)
    if inspect.isawaitable(result):
        result = await result
    return result


async def _invoke_llm_fn(llm_fn: Callable[[str], Any], prompt: str) -> str:
    response = await _call_callable(llm_fn, prompt)
    if isinstance(response, dict):
        response = response.get("text") or response.get("content") or ""
    elif hasattr(response, "text"):
        response = getattr(response, "text")
    return str(response or "").strip()


def _has_live_chat_model(cfg: AppConfig) -> bool:
    return bool(str(cfg.chat.api_key or "").strip()) or privacy.is_local_url(cfg.chat.base_url)


async def _call_chat_model(
    cfg: ChatModelConfig,
    app_cfg: AppConfig,
    *,
    system_prompt: str,
    user_prompt: str,
    project_id: str,
    purpose: str,
    max_tokens: int = 3600,
) -> str:
    privacy.check_endpoint_allowed(cfg.base_url, app_cfg.privacy, model_name=cfg.model)
    response = await complete_chat(
        cfg=cfg,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=max_tokens,
        stream=False,
        privacy_override=app_cfg.privacy,
        usage_purpose=purpose,
        usage_project_id=project_id,
    )
    return str(response.text or "").strip()


async def _call_precedent_func(func: Callable[..., Any], available_kwargs: dict[str, Any]) -> Any:
    """Invoke a Track 3A precedent function safely regardless of exact keyword subset."""
    sig = inspect.signature(func)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if has_var_kw:
        call_kwargs = {k: v for k, v in available_kwargs.items() if v is not None or k in params}
    else:
        call_kwargs = {k: v for k, v in available_kwargs.items() if k in params}
    return await _call_callable(func, **call_kwargs)


def _extract_tokens(text: str) -> list[str]:
    raw_tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-_/.+]*|[\u4e00-\u9fff]{2,}", str(text or ""))
    out: list[str] = []
    for tok in raw_tokens:
        low = tok.casefold().strip(".,;:()[]{}")
        if not low or low in _STOPWORDS:
            continue
        if len(low) == 1 and not low.isdigit():
            continue
        out.append(low)
    return out


def _extract_cjk_bigrams(text: str) -> set[str]:
    runs = re.findall(r"[\u4e00-\u9fff]{2,}", str(text or ""))
    grams: set[str] = set()
    for run in runs:
        for idx in range(len(run) - 1):
            bg = run[idx : idx + 2]
            if bg not in _STOPWORDS:
                grams.add(bg)
    return grams


def _build_search_queries(idea_text: str, title: str = "") -> list[str]:
    combined = _clean_text(f"{title} {idea_text}")
    tokens = _extract_tokens(combined)
    unique_terms: list[str] = []
    for tok in tokens:
        if tok not in unique_terms:
            unique_terms.append(tok)
        if len(unique_terms) >= 12:
            break
    queries: list[str] = []
    if title.strip():
        queries.append(_clean_text(title)[:180])
    if unique_terms:
        q_main = " ".join(unique_terms[:8])[:200]
        if q_main and q_main not in queries:
            queries.append(q_main)
    if not queries and combined:
        queries.append(combined[:180])
    return queries[:3]


def _overlap_between(query_text: str, candidate_text: str) -> tuple[float, list[str]]:
    q_tokens = set(_extract_tokens(query_text)) | _extract_cjk_bigrams(query_text)
    c_tokens = set(_extract_tokens(candidate_text)) | _extract_cjk_bigrams(candidate_text)
    if not q_tokens or not c_tokens:
        return 0.0, []
    matched = sorted(q_tokens & c_tokens, key=lambda t: (-len(t), t))
    if not matched:
        return 0.0, []
    recall = len(matched) / max(1, len(q_tokens))
    jaccard = len(matched) / max(1, len(q_tokens | c_tokens))
    # Weighted blend emphasizing coverage of the idea's technical terms while rewarding specificity.
    score = min(1.0, round(0.68 * recall + 0.32 * min(1.0, jaccard * 2.2), 4))
    return score, matched[:10]


def _fallback_extract_research_gaps(
    project_id: str,
    *,
    topic: str = "",
    focus: str = "",
    paper_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic limitation/gap extraction from project matrices and indexed paper chunks."""
    if paper_ids:
        papers = [p for pid in paper_ids if (p := storage.get_project_paper(project_id, pid))]
    else:
        papers = storage.list_project_papers(project_id, limit=40)
    papers_by_id = {p["id"]: p for p in papers}
    gaps: list[dict[str, Any]] = []
    seen_quotes: set[str] = set()

    # 1. Inspect recent literature comparison matrices for limitation columns
    for matrix in storage.list_literature_matrices(project_id, limit=3):
        limitation_cols = [
            str(col)
            for col in (matrix.get("columns") or [])
            if any(marker in str(col).casefold() for marker in ("局限", "不足", "挑战", "问题", "limitation", "gap", "weakness"))
        ]
        if not limitation_cols:
            continue
        for row in matrix.get("rows") or []:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("paper_id") or "")
            if paper_ids and pid not in papers_by_id:
                continue
            paper = papers_by_id.get(pid) or storage.get_project_paper(project_id, pid) or {}
            cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
            for col in limitation_cols:
                cell = cells.get(col)
                if not isinstance(cell, dict):
                    continue
                val = _clean_text(cell.get("value"))
                quote = _clean_text(cell.get("exact_quote"))
                if not val and not quote:
                    continue
                dedupe_key = (quote or val).casefold()[:120]
                if dedupe_key in seen_quotes:
                    continue
                seen_quotes.add(dedupe_key)
                gaps.append({
                    "id": f"gap_{len(gaps) + 1}",
                    "title": f"{str(paper.get('title') or '文献')[:60]} · {col}",
                    "description": val or quote,
                    "evidence_anchors": [
                        {
                            "paper_id": pid,
                            "title": str(paper.get("title") or ""),
                            "year": paper.get("year"),
                            "doi": str(paper.get("doi") or ""),
                            "page_number": cell.get("page_number"),
                            "exact_quote": quote or val,
                            "quote_verified": bool(cell.get("quote_verified")),
                            "source_scope": str(cell.get("source_scope") or "unverified"),
                        }
                    ],
                    "source_mode": "matrix_limitation",
                })
                if len(gaps) >= 8:
                    return gaps

    # 2. Scan fulltext / abstract chunks for explicit limitation cues
    focus_terms = set(_extract_tokens(f"{topic} {focus}"))
    for paper in papers[:20]:
        pid = paper["id"]
        chunks = storage.list_paper_chunks(project_id, pid)
        for chunk in chunks:
            text = _clean_text(chunk.get("text"))
            if not text:
                continue
            lowered = text.casefold()
            if not any(marker in lowered for marker in _LIMITATION_MARKERS):
                continue
            sentences = re.split(r"(?<=[.!?。！？])\s+", text)
            matching_sentences = [
                s.strip()
                for s in sentences
                if any(marker in s.casefold() for marker in _LIMITATION_MARKERS)
            ]
            snippet = (matching_sentences[0] if matching_sentences else text)[:320]
            dedupe_key = snippet.casefold()[:120]
            if dedupe_key in seen_quotes:
                continue
            seen_quotes.add(dedupe_key)
            # Boost relevance note if topic/focus overlaps
            chunk_terms = set(_extract_tokens(snippet))
            focus_match = bool(focus_terms and (focus_terms & chunk_terms))
            gaps.append({
                "id": f"gap_{len(gaps) + 1}",
                "title": f"{str(paper.get('title') or '文献')[:64]}（p.{chunk.get('page_number') or 0} 局限摘录）",
                "description": snippet,
                "focus_relevant": focus_match,
                "evidence_anchors": [
                    {
                        "paper_id": pid,
                        "title": str(paper.get("title") or ""),
                        "year": paper.get("year"),
                        "doi": str(paper.get("doi") or ""),
                        "page_number": int(chunk.get("page_number") or 0),
                        "exact_quote": snippet,
                        "quote_verified": True,
                        "source_scope": str(chunk.get("source_scope") or "fulltext"),
                    }
                ],
                "source_mode": "chunk_limitation_extract",
            })
            if len(gaps) >= 8:
                return gaps

    return gaps


def _normalize_precedent_result(
    raw: Any,
    *,
    idea_text: str,
    title: str,
) -> dict[str, Any]:
    mapped = _strip_elo(_coerce_mapping(raw))
    novelty_verdict = (
        str(mapped.get("novelty_verdict") or mapped.get("verdict") or "unchecked").strip()
        or "unchecked"
    )
    verdict_label = str(mapped.get("verdict_label") or mapped.get("label") or "").strip()

    raw_queries = mapped.get("queries_used")
    if not isinstance(raw_queries, list):
        raw_queries = mapped.get("queries")
    if not isinstance(raw_queries, list):
        raw_queries = mapped.get("search_queries") if isinstance(mapped.get("search_queries"), list) else []
    queries_used = [str(q).strip() for q in raw_queries if str(q).strip()]

    raw_precedents = mapped.get("precedents")
    if not isinstance(raw_precedents, list):
        raw_precedents = mapped.get("matches") if isinstance(mapped.get("matches"), list) else []
    precedents = raw_precedents

    raw_summary = mapped.get("summary")
    if isinstance(raw_summary, dict):
        summary_meta = dict(raw_summary)
        summary_text = str(summary_meta.get("text") or summary_meta.get("summary") or "").strip()
    elif isinstance(raw_summary, str):
        summary_text = raw_summary.strip()
        summary_meta = {"text": summary_text}
    else:
        summary_text = ""
        summary_meta = {}

    differentiation_advice = str(
        mapped.get("differentiation_advice")
        or summary_meta.get("differentiation_advice")
        or ""
    ).strip()
    raw_sources = mapped.get("sources_checked")
    if not isinstance(raw_sources, list):
        raw_sources = summary_meta.get("sources_checked") if isinstance(summary_meta.get("sources_checked"), list) else []
    sources_checked = [str(s).strip() for s in raw_sources if str(s).strip()]

    decomposed_facets = mapped.get("decomposed_facets")
    if not isinstance(decomposed_facets, (dict, list)):
        decomposed_facets = (
            summary_meta.get("decomposed_facets")
            if isinstance(summary_meta.get("decomposed_facets"), (dict, list))
            else {}
        )

    confidence = mapped.get("confidence", summary_meta.get("confidence"))
    mode = str(mapped.get("mode") or "deterministic_retrieval").strip() or "deterministic_retrieval"
    warnings = _as_str_list(mapped.get("warnings") or summary_meta.get("warnings") or [])
    raw_errors = mapped.get("errors", summary_meta.get("errors", {}))
    errors = raw_errors if isinstance(raw_errors, (dict, list)) else {}
    local_only = bool(
        mapped.get("local_only")
        or mapped.get("privacy_blocked")
        or summary_meta.get("local_only")
        or summary_meta.get("privacy_blocked")
    )

    summary_meta = {
        **summary_meta,
        "text": summary_text,
        "differentiation_advice": differentiation_advice,
        "sources_checked": sources_checked,
        "decomposed_facets": decomposed_facets,
        "confidence": confidence,
        "total_checked": int(summary_meta.get("total_checked", len(precedents))),
        "local_only": local_only,
        "privacy_blocked": local_only,
        "warnings": warnings,
        "errors": errors,
    }
    return {
        "idea_text": str(mapped.get("idea_text") or idea_text).strip(),
        "title": str(mapped.get("title") or title).strip(),
        "novelty_verdict": novelty_verdict,
        "verdict_label": verdict_label,
        "confidence": confidence,
        "summary": summary_text,
        "summary_meta": summary_meta,
        "differentiation_advice": differentiation_advice,
        "decomposed_facets": decomposed_facets,
        "queries": queries_used,
        "queries_used": queries_used,
        "sources_checked": sources_checked,
        "precedents": precedents,
        "mode": mode,
        "local_only": local_only,
        "privacy_blocked": local_only,
        "warnings": warnings,
        "errors": errors,
    }


async def _fallback_check_precedent(
    project_id: str,
    *,
    idea_text: str,
    title: str = "",
    sources: list[str] | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Deterministic local-library + bibliographic precedent search fallback."""
    safe_limit = max(1, min(30, int(limit or 8)))
    queries = _build_search_queries(idea_text, title)
    primary_query = queries[0] if queries else _clean_text(idea_text)[:180]
    reference_text = _clean_text(f"{title} {idea_text}")

    candidates_by_key: dict[str, dict[str, Any]] = {}
    local_hits = 0
    external_hits = 0
    warnings: list[str] = []
    errors: dict[str, str] = {}
    privacy_blocked = False

    def _register_candidate(entry: dict[str, Any]) -> None:
        doi = str(entry.get("doi") or "").strip().casefold()
        norm_title = re.sub(r"[^\w\u4e00-\u9fff]+", "", str(entry.get("title") or "").casefold())
        key = f"doi:{doi}" if doi else f"title:{norm_title}"
        if not norm_title and not doi:
            return
        existing = candidates_by_key.get(key)
        if existing:
            if entry.get("in_project_library"):
                existing["in_project_library"] = True
                existing["paper_id"] = entry.get("paper_id") or existing.get("paper_id", "")
            if len(str(entry.get("abstract") or "")) > len(str(existing.get("abstract") or "")):
                existing["abstract"] = entry["abstract"]
            if entry.get("doi") and not existing.get("doi"):
                existing["doi"] = entry["doi"]
            if entry.get("url") and not existing.get("url"):
                existing["url"] = entry["url"]
            if float(entry.get("overlap_score") or 0.0) > float(existing.get("overlap_score") or 0.0):
                existing["overlap_score"] = entry["overlap_score"]
                existing["matched_terms"] = entry["matched_terms"]
                existing["risk_level"] = entry["risk_level"]
                existing["why_similar"] = entry["why_similar"]
            srcs = list(dict.fromkeys([*(existing.get("sources") or []), *(entry.get("sources") or [])]))
            existing["sources"] = srcs
        else:
            candidates_by_key[key] = entry

    # 1. Search local project library (both FTS chunks and paper metadata/abstracts)
    chunk_hits = storage.search_paper_chunks(project_id, primary_query, limit=safe_limit * 2) if primary_query else []
    chunk_snippets_by_paper: dict[str, list[str]] = {}
    for hit in chunk_hits:
        pid = str(hit.get("paper_id") or "")
        if pid:
            chunk_snippets_by_paper.setdefault(pid, []).append(str(hit.get("text") or ""))

    for paper in storage.list_project_papers(project_id, limit=150):
        pid = paper["id"]
        snippet_text = " ".join(chunk_snippets_by_paper.get(pid, [])[:3])
        cand_text = f"{paper.get('title', '')} {paper.get('abstract', '')} {snippet_text}"
        score, matched = _overlap_between(reference_text, cand_text)
        if score < 0.12 and pid not in chunk_snippets_by_paper:
            continue
        local_hits += 1
        risk = "high" if score >= 0.60 else ("medium" if score >= 0.35 else "low")
        _register_candidate({
            "paper_id": pid,
            "title": str(paper.get("title") or "未命名文献"),
            "authors": paper.get("authors") or [],
            "year": paper.get("year"),
            "venue": str(paper.get("journal") or ""),
            "doi": str(paper.get("doi") or ""),
            "url": f"https://doi.org/{paper['doi']}" if paper.get("doi") else "",
            "abstract": str(paper.get("abstract") or "")[:1200],
            "abstract_snippet": str(paper.get("abstract") or snippet_text)[:420],
            "source_origin": "library",
            "sources": ["library"],
            "in_project_library": True,
            "overlap_score": score,
            "matched_terms": matched,
            "risk_level": risk,
            "why_similar": f"本地文献库重合关键词：{', '.join(matched[:6])}" if matched else "本地文献库文本命中",
            "comparison": {
                "system_overlap": f"重合关键词：{', '.join(matched[:4])}" if matched else "本地库文本相近",
                "method_overlap": f"本地文献库匹配（重合度 {score:.2f}）",
                "key_difference": "请对照原文核对具体体系、实验条件与定量指标差异。",
            },
        })

    # 2. Search external bibliographic databases unless local_only privacy mode blocks outbound calls
    cfg = load_config()
    external_attempted = False
    external_succeeded = False
    if cfg.privacy.mode == "local_only":
        privacy_blocked = True
        warnings.append("纯本地隐私模式已拦截外部先驱文献反查新，仅完成当前项目本地文献库排查。")
    elif primary_query:
        external_attempted = True
        selected_sources = [
            src for src in (sources or ["OpenAlex", "arXiv", "Crossref"]) if src in literature.SOURCES
        ] or ["OpenAlex", "arXiv", "Crossref"]
        executor = ToolExecutor(cfg.default_workspace)
        try:
            res = await literature.search(
                executor,
                {
                    "query": primary_query,
                    "sources": selected_sources,
                    "limit": safe_limit,
                },
            )
            external_succeeded = True
            if isinstance(res.get("errors"), dict):
                errors.update({str(k): str(v) for k, v in res["errors"].items()})
            for warn in res.get("warnings") or []:
                cleaned_w = _clean_text(warn)
                if cleaned_w and cleaned_w not in warnings:
                    warnings.append(cleaned_w)
            for p in res.get("papers") or []:
                cand_text = f"{p.get('title', '')} {p.get('abstract', '')}"
                score, matched = _overlap_between(reference_text, cand_text)
                external_hits += 1
                risk = "high" if score >= 0.60 else ("medium" if score >= 0.35 else "low")
                _register_candidate({
                    "paper_id": "",
                    "title": str(p.get("title") or "未命名文献"),
                    "authors": p.get("authors") or [],
                    "year": p.get("year"),
                    "venue": str(p.get("venue") or ""),
                    "doi": str(p.get("doi") or ""),
                    "url": str(p.get("url") or ""),
                    "abstract": str(p.get("abstract") or "")[:1200],
                    "abstract_snippet": str(p.get("abstract") or "")[:420],
                    "source_origin": "external",
                    "sources": list(p.get("sources") or ["external"]),
                    "in_project_library": False,
                    "overlap_score": score,
                    "matched_terms": matched,
                    "risk_level": risk,
                    "why_similar": f"外部先驱文献重合关键词：{', '.join(matched[:6])}" if matched else "检索候选先驱文献",
                    "comparison": {
                        "system_overlap": f"重合关键词：{', '.join(matched[:4])}" if matched else "检索候选相近文献",
                        "method_overlap": f"外部索引匹配（重合度 {score:.2f}）",
                        "key_difference": "请对照先驱论文核对研究对象、机制与定量指标边界。",
                    },
                })
        except privacy.PrivacyBlockedError as exc:
            privacy_blocked = True
            warnings.append(str(exc))
        except Exception as exc:
            errors["external_search"] = str(exc)[:200]
            warnings.append(f"外部文献反查新异常：{str(exc)[:180]}")

    precedents = sorted(
        candidates_by_key.values(),
        key=lambda item: (float(item.get("overlap_score") or 0.0), bool(item.get("in_project_library"))),
        reverse=True,
    )[:safe_limit]

    max_overlap = max((float(item.get("overlap_score") or 0.0) for item in precedents), default=0.0)
    high_overlap_count = sum(1 for item in precedents if item.get("risk_level") == "high")
    partial_overlap_count = sum(1 for item in precedents if item.get("risk_level") == "medium")

    if high_overlap_count > 0 or max_overlap >= 0.60:
        novelty_verdict = "likely_duplicate"
        verdict_label = "疑似撞车"
        summary_text = f"检测到 {high_overlap_count} 篇高重合先驱文献（最高重合度 {max_overlap:.2f}），建议转向差异化机制或边界条件。"
        advice = "存在高度重合的先驱文献，请在实验设计中明确区分研究对象、反应机制或验证基准，避免重复既有工作。"
    elif partial_overlap_count > 0 or max_overlap >= 0.35:
        novelty_verdict = "partial_overlap"
        verdict_label = "部分重合需聚焦差异"
        summary_text = f"检出 {partial_overlap_count} 篇部分重合先驱文献（最高重合度 {max_overlap:.2f}），需清晰界定创新差异。"
        advice = "已有部分方法或体系相近的先驱文献，建议将最相近文献列为直接基线对照并定量检验增益。"
    elif privacy_blocked or (external_attempted and not external_succeeded and local_hits == 0):
        novelty_verdict = "insufficient_evidence"
        verdict_label = "检索证据不足"
        summary_text = "纯本地隐私模式已拦截外网反查新或外部检索失败，暂无法断言外部新颖性。"
        advice = "当前未能完成外部数据库反查新，请仅将本地库比对作为初步参考。"
    else:
        novelty_verdict = "high_novelty"
        verdict_label = "高新颖性"
        summary_text = "未在已检索范围发现高度重合的先驱文献，具备初步新颖性基础。"
        advice = "未在已检索范围发现高度重合的先驱文献，可继续通过 MVP 可证伪实验检验核心假设。"

    sources_checked = ["library"]
    if not privacy_blocked and primary_query:
        sources_checked.extend(s for s in (sources or ["OpenAlex", "arXiv", "Crossref"]) if s in literature.SOURCES)
    mode = "local_only_retrieval" if privacy_blocked else "deterministic_retrieval"
    return {
        "idea_text": idea_text.strip(),
        "title": title.strip(),
        "novelty_verdict": novelty_verdict,
        "verdict_label": verdict_label,
        "confidence": 0.25 if novelty_verdict == "insufficient_evidence" else round(max(0.55, min(0.9, max_overlap)), 2),
        "summary": summary_text,
        "summary_meta": {
            "text": summary_text,
            "total_checked": len(precedents),
            "high_overlap_count": high_overlap_count,
            "partial_overlap_count": partial_overlap_count,
            "max_overlap_score": round(max_overlap, 4),
            "local_library_hits": local_hits,
            "external_hits": external_hits,
            "local_only": privacy_blocked,
            "privacy_blocked": privacy_blocked,
            "sources_checked": sources_checked,
            "warnings": warnings,
            "errors": errors,
            "differentiation_advice": advice,
            "decomposed_facets": {},
        },
        "differentiation_advice": advice,
        "decomposed_facets": {},
        "queries": queries,
        "queries_used": queries,
        "sources_checked": sources_checked,
        "precedents": precedents,
        "mode": mode,
        "local_only": privacy_blocked,
        "privacy_blocked": privacy_blocked,
        "warnings": warnings,
        "errors": errors,
    }


async def _extract_gaps(
    project_id: str,
    *,
    topic: str = "",
    focus: str = "",
    paper_ids: list[str] | None = None,
    llm_fn: Callable[[str], Any] | None = None,
    papers: list[dict[str, Any]] | None = None,
    use_llm: bool = False,
) -> list[dict[str, Any]]:
    """Prefer Track 3A ``precedent.extract_research_gaps`` when available, else local fallback."""
    mod = precedent
    extract_fn = getattr(mod, "extract_research_gaps", None) if mod is not None else None
    if callable(extract_fn):
        effective_topic = _clean_text(f"{topic} {focus}")
        raw = await _call_precedent_func(
            extract_fn,
            {
                "project_id": project_id,
                "topic": effective_topic,
                "focus": focus,
                "paper_ids": paper_ids,
                "llm_fn": llm_fn,
                "papers": papers,
                "use_llm": use_llm,
            },
        )
        if isinstance(raw, list):
            return [item if isinstance(item, dict) else _coerce_mapping(item) for item in raw]
        mapped = _coerce_mapping(raw)
        if isinstance(mapped.get("gaps"), list):
            return mapped["gaps"]
    return _fallback_extract_research_gaps(project_id, topic=topic, focus=focus, paper_ids=paper_ids)


async def _run_precedent_check(
    project_id: str,
    *,
    idea_text: str,
    title: str = "",
    hypothesis_id: str = "",
    sources: list[str] | None = None,
    limit: int = 8,
    llm_fn: Callable[[str], Any] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Prefer Track 3A ``precedent.check_precedent`` when available, else local fallback."""
    mod = precedent
    check_fn = getattr(mod, "check_precedent", None) if mod is not None else None
    if callable(check_fn):
        cfg = load_config()
        executor = ToolExecutor(cfg.default_workspace)
        raw = await _call_precedent_func(
            check_fn,
            {
                "project_id": project_id,
                "idea_text": idea_text,
                "title": title,
                "hypothesis_id": hypothesis_id,
                "sources": sources,
                "limit": limit,
                "executor": executor,
                "llm_fn": llm_fn,
                "use_llm": use_llm,
            },
        )
        return _normalize_precedent_result(raw, idea_text=idea_text, title=title)
    return await _fallback_check_precedent(
        project_id,
        idea_text=idea_text,
        title=title,
        sources=sources,
        limit=limit,
    )


def _normalize_feasibility(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    return {
        "synthesis_or_impl_difficulty": _clean_text(
            data.get("synthesis_or_impl_difficulty") or data.get("difficulty") or ""
        )[:600],
        "required_characterization_or_data": _as_str_list(
            data.get("required_characterization_or_data") or data.get("required_data") or []
        ),
        "compute_or_resource_cost": _clean_text(
            data.get("compute_or_resource_cost") or data.get("resource_cost") or ""
        )[:500],
        "key_failure_modes": _as_str_list(
            data.get("key_failure_modes") or data.get("failure_modes") or []
        ),
        "mitigation_plan": _clean_text(
            data.get("mitigation_plan") or data.get("mitigation") or ""
        )[:800],
    }


def _normalize_falsification_test(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    return {
        "mvp_experiment": _clean_text(
            data.get("mvp_experiment") or data.get("experiment") or ""
        )[:1200],
        "control_groups": _as_str_list(
            data.get("control_groups") or data.get("controls") or []
        ),
        "quantitative_metrics": _as_str_list(
            data.get("quantitative_metrics") or data.get("metrics") or []
        ),
        "falsification_threshold": _clean_text(
            data.get("falsification_threshold") or data.get("threshold") or ""
        )[:600],
        "expected_timeline": _clean_text(
            data.get("expected_timeline") or data.get("timeline") or ""
        )[:240],
    }


def _verify_evidence_anchors(
    project_id: str,
    raw_anchors: Any,
    papers_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    if not isinstance(raw_anchors, list):
        return []
    verified_anchors: list[dict[str, Any]] = []
    for item in raw_anchors[:10]:
        if not isinstance(item, dict):
            continue
        paper_id = str(item.get("paper_id") or "").strip()
        exact_quote = _clean_text(item.get("exact_quote") or item.get("quote"))
        if not paper_id and not exact_quote:
            continue
        paper = papers_by_id.get(paper_id) or (
            storage.get_project_paper(project_id, paper_id) if paper_id else None
        )
        checked = lit_library.verify_cell_provenance(
            project_id,
            paper_id,
            {
                "value": _clean_text(item.get("value") or exact_quote),
                "exact_quote": exact_quote,
                "page_number": item.get("page_number"),
            },
        )
        verified_anchors.append({
            "paper_id": paper_id,
            "title": str((paper or {}).get("title") or ""),
            "year": (paper or {}).get("year"),
            "doi": str((paper or {}).get("doi") or ""),
            "exact_quote": checked["exact_quote"],
            "page_number": checked["page_number"],
            "quote_verified": bool(checked["quote_verified"]),
            "match_score": float(checked["match_score"]),
            "source_scope": str(checked["source_scope"]),
        })
    return verified_anchors


def _build_library_context(
    project_id: str,
    papers: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    *,
    topic: str = "",
    focus: str = "",
) -> str:
    lines: list[str] = []
    if topic:
        lines.append(f"【研究主题】{topic}")
    if focus:
        lines.append(f"【聚焦方向/约束】{focus}")

    if gaps:
        lines.append("\n【已从项目文献库/对比矩阵提取的局限与空白线索】")
        for idx, g in enumerate(gaps[:8], 1):
            lines.append(f"{idx}. {g.get('title', '')}: {g.get('description', '')}")

    focus_query = _clean_text(f"{topic} {focus}")
    focused_chunks_by_paper: dict[str, list[dict[str, Any]]] = {}
    if focus_query:
        for hit in storage.search_paper_chunks(project_id, focus_query, limit=24, paper_ids=[p["id"] for p in papers]):
            focused_chunks_by_paper.setdefault(hit["paper_id"], []).append(hit)

    lines.append("\n【项目文献库原文与分块（引用 exact_quote 时必须逐字摘自下方内容）】")
    for paper in papers[:15]:
        pid = paper["id"]
        lines.append(
            f"- paper_id={pid} | title={paper.get('title', '')} | year={paper.get('year')} | doi={paper.get('doi', '')}"
        )
        if paper.get("abstract"):
            lines.append(f"  [abstract p.0] {str(paper['abstract'])[:900]}")
        chunks = storage.list_paper_chunks(project_id, pid)
        chosen: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        for c in focused_chunks_by_paper.get(pid, [])[:3]:
            cid = str(c.get("id") or "")
            if cid not in seen_cids:
                seen_cids.add(cid)
                chosen.append(c)
        for c in chunks:
            if len(chosen) >= 6:
                break
            cid = str(c.get("id") or "")
            if cid in seen_cids:
                continue
            if c.get("source_scope") == "fulltext" or not chosen:
                seen_cids.add(cid)
                chosen.append(c)
        for c in chosen:
            lines.append(
                f"  [page={c.get('page_number', 0)} scope={c.get('source_scope', 'fulltext')}] "
                f"{str(c.get('text') or '')[:600]}"
            )
    return "\n".join(lines)


async def generate_hypotheses(
    project_id: str,
    *,
    topic: str = "",
    focus: str = "",
    paper_ids: list[str] | None = None,
    count: int = 3,
    run_precedent_check: bool = True,
    llm_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Mine research gaps from the project library and synthesize falsifiable hypothesis cards."""
    target_count = max(1, min(5, int(count or 3)))
    if paper_ids:
        papers = [p for pid in paper_ids if (p := storage.get_project_paper(project_id, pid))]
    else:
        papers = storage.list_project_papers(project_id, limit=50)

    if not papers:
        return {
            "ok": False,
            "requires_library": True,
            "requires_model": False,
            "model_error": "",
            "warning": EMPTY_LIBRARY_WARNING,
            "gaps": [],
            "hypotheses": [],
        }

    papers_by_id = {p["id"]: p for p in papers}
    app_cfg = load_config()
    has_live_model = llm_fn is not None or _has_live_chat_model(app_cfg)

    # Extract baseline deterministic gaps without consuming the hypothesis-generation LLM call
    try:
        gaps = await _extract_gaps(
            project_id,
            topic=topic,
            focus=focus,
            paper_ids=[p["id"] for p in papers] if paper_ids else None,
            llm_fn=None,
            papers=papers,
        )
    except Exception:
        gaps = _fallback_extract_research_gaps(
            project_id,
            topic=topic,
            focus=focus,
            paper_ids=[p["id"] for p in papers] if paper_ids else None,
        )

    if not has_live_model:
        return {
            "ok": False,
            "requires_library": False,
            "requires_model": True,
            "model_error": GENERATE_MODEL_REQUIRED_MSG,
            "warning": "",
            "gaps": gaps,
            "hypotheses": [],
        }

    context_block = _build_library_context(project_id, papers, gaps, topic=topic, focus=focus)
    prompt = (
        f"请基于下方项目文献库原文，输出 {target_count} 张结构化可证伪科研假说卡。\n"
        "硬性要求：\n"
        "1. 只能输出严格 JSON，严禁输出任何 elo 评分；\n"
        "2. evidence_anchors 中的 paper_id 必须来自给定文献，exact_quote 必须逐字摘自原文分块，严禁编造；\n"
        "3. 每张假说必须包含现实可行性硬约束（feasibility）与最小可证伪对照实验（falsification_test，含定量证伪阈值）。\n"
        "返回 JSON 结构：\n"
        "{\n"
        '  "gaps": [{"title": "...", "description": "...", "paper_ids": ["..."]}],\n'
        '  "hypotheses": [\n'
        "    {\n"
        '      "title": "假说标题",\n'
        '      "gap_summary": "具体研究空白",\n'
        '      "hypothesis_statement": "清晰可证伪的科学假说陈述",\n'
        '      "mechanism_rationale": "机制推演与理论依据",\n'
        '      "evidence_anchors": [{"paper_id": "...", "exact_quote": "原文原句", "page_number": 2}],\n'
        '      "feasibility": {\n'
        '        "synthesis_or_impl_difficulty": "工艺或实现难度",\n'
        '        "required_characterization_or_data": ["所需表征或数据"],\n'
        '        "compute_or_resource_cost": "算力/试剂/机时成本",\n'
        '        "key_failure_modes": ["主要失败模式"],\n'
        '        "mitigation_plan": "风险缓解预案"\n'
        "      },\n"
        '      "falsification_test": {\n'
        '        "mvp_experiment": "最小可证伪验证实验",\n'
        '        "control_groups": ["阴性对照", "阳性/基线对照"],\n'
        '        "quantitative_metrics": ["定量指标"],\n'
        '        "falsification_threshold": "明确证伪阈值",\n'
        '        "expected_timeline": "预计周期"\n'
        "      }\n"
        "    }\n"
        "  ]\n"
        "}\n\n"
        f"{context_block}"
    )

    try:
        if llm_fn is not None:
            raw_text = await _invoke_llm_fn(llm_fn, prompt)
        else:
            raw_text = await _call_chat_model(
                app_cfg.chat,
                app_cfg,
                system_prompt="你是严谨的科研假说设计专家，只基于提供的文献原文提出可证伪、可执行的研究假说，严禁编造文献与数据。",
                user_prompt=prompt,
                project_id=project_id,
                purpose="hypothesis_generation",
                max_tokens=4000,
            )
    except privacy.PrivacyBlockedError as exc:
        return {
            "ok": False,
            "requires_library": False,
            "requires_model": True,
            "model_error": str(exc),
            "warning": "",
            "gaps": gaps,
            "hypotheses": [],
        }
    except Exception as exc:
        return {
            "ok": False,
            "requires_library": False,
            "requires_model": True,
            "model_error": f"调用模型生成假说失败：{str(exc)[:240]}",
            "warning": "",
            "gaps": gaps,
            "hypotheses": [],
        }

    if not raw_text:
        return {
            "ok": False,
            "requires_library": False,
            "requires_model": True,
            "model_error": GENERATE_MODEL_REQUIRED_MSG,
            "warning": "",
            "gaps": gaps,
            "hypotheses": [],
        }

    parsed = _strip_elo(_parse_json_response(raw_text, {}))
    raw_hyps: list[Any]
    if isinstance(parsed, dict):
        raw_hyps = parsed.get("hypotheses") if isinstance(parsed.get("hypotheses"), list) else []
        llm_gaps = parsed.get("gaps") if isinstance(parsed.get("gaps"), list) else []
    elif isinstance(parsed, list):
        raw_hyps = parsed
        llm_gaps = []
    else:
        raw_hyps = []
        llm_gaps = []

    if not raw_hyps:
        return {
            "ok": False,
            "requires_library": False,
            "requires_model": True,
            "model_error": "模型未返回有效的结构化假说 JSON，未写入任何模板假说，请调整模型配置或重试。",
            "warning": "",
            "gaps": gaps,
            "hypotheses": [],
        }

    # Merge any LLM-synthesized gap items with deterministic library gaps
    merged_gaps = list(gaps)
    existing_gap_titles = {_clean_text(g.get("title")).casefold() for g in merged_gaps if isinstance(g, dict)}
    for lg in llm_gaps:
        if not isinstance(lg, dict):
            continue
        g_title = _clean_text(lg.get("title"))
        g_desc = _clean_text(lg.get("description"))
        if not g_title and not g_desc:
            continue
        if g_title.casefold() in existing_gap_titles:
            continue
        existing_gap_titles.add(g_title.casefold())
        merged_gaps.append({
            "id": f"gap_{len(merged_gaps) + 1}",
            "title": g_title or g_desc[:64],
            "description": g_desc or g_title,
            "paper_ids": [str(pid) for pid in (lg.get("paper_ids") or []) if str(pid) in papers_by_id],
            "source_mode": "llm_gap_synthesis",
        })

    saved_hypotheses: list[dict[str, Any]] = []
    warnings: list[str] = []

    for item in raw_hyps[:target_count]:
        if not isinstance(item, dict):
            continue
        statement = _clean_text(item.get("hypothesis_statement") or item.get("statement"))
        title = _clean_text(item.get("title"))
        if not statement and not title:
            continue
        if not statement:
            statement = title
        if not title:
            title = statement[:80]

        verified_anchors = _verify_evidence_anchors(project_id, item.get("evidence_anchors"), papers_by_id)
        if any(not a["quote_verified"] for a in verified_anchors):
            msg = "部分模型引用的文献锚点未在原文分块中核验通过，已标记为 unverified。"
            if msg not in warnings:
                warnings.append(msg)

        feasibility = _normalize_feasibility(item.get("feasibility"))
        falsification_test = _normalize_falsification_test(item.get("falsification_test"))

        created = storage.create_research_hypothesis(
            project_id,
            title=title,
            gap_summary=_clean_text(item.get("gap_summary")),
            hypothesis_statement=statement,
            mechanism_rationale=_clean_text(item.get("mechanism_rationale")),
            evidence_anchors=verified_anchors,
            novelty_verdict="unchecked",
            precedent_check=None,
            feasibility=feasibility,
            falsification_test=falsification_test,
            review_history=[],
            pairwise_wins=0,
            pairwise_losses=0,
            status="draft",
            source_mode="llm_library_grounded",
        )

        if run_precedent_check:
            idea_query = f"{title}。{statement}"
            check_result = await _run_precedent_check(
                project_id,
                idea_text=idea_query,
                title=title,
                hypothesis_id=created["id"],
                limit=8,
                llm_fn=None,
                use_llm=False,
            )
            saved_check = storage.save_precedent_check(
                project_id,
                hypothesis_id=created["id"],
                idea_text=check_result["idea_text"],
                title=check_result["title"] or title,
                novelty_verdict=check_result["novelty_verdict"],
                verdict_label=check_result["verdict_label"],
                queries=check_result["queries_used"],
                queries_used=check_result["queries_used"],
                sources_checked=check_result["sources_checked"],
                precedents=check_result["precedents"],
                summary=check_result["summary"],
                summary_meta=check_result.get("summary_meta"),
                differentiation_advice=check_result["differentiation_advice"],
                decomposed_facets=check_result["decomposed_facets"],
                confidence=check_result.get("confidence"),
                local_only=check_result["local_only"],
                warnings=check_result["warnings"],
                errors=check_result["errors"],
                mode=check_result["mode"],
            )
            for w in check_result.get("warnings") or []:
                if w and w not in warnings:
                    warnings.append(w)
            updated = storage.update_research_hypothesis(
                project_id,
                created["id"],
                precedent_check=saved_check,
                novelty_verdict=saved_check["novelty_verdict"],
            )
            created = updated or created

        saved_hypotheses.append(created)

    if not saved_hypotheses:
        return {
            "ok": False,
            "requires_library": False,
            "requires_model": True,
            "model_error": "模型输出的假说项缺少有效标题与陈述，未写入假说库。",
            "warning": "",
            "gaps": merged_gaps,
            "hypotheses": [],
        }

    return {
        "ok": True,
        "requires_model": False,
        "requires_library": False,
        "model_error": "",
        "warning": "；".join(warnings),
        "gaps": merged_gaps,
        "hypotheses": saved_hypotheses,
    }


async def run_standalone_precedent_check(
    project_id: str,
    *,
    idea_text: str,
    title: str = "",
    hypothesis_id: str = "",
    sources: list[str] | None = None,
    limit: int = 8,
    llm_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Run deterministic/prior-art precedent check, persist it, and sync linked hypothesis."""
    cleaned_idea = _clean_text(idea_text)
    if not cleaned_idea:
        raise ValueError("请输入需要反查新的研究想法或假说陈述。")

    cleaned_hyp_id = str(hypothesis_id or "").strip()
    existing_hyp = (
        storage.get_research_hypothesis(project_id, cleaned_hyp_id) if cleaned_hyp_id else None
    )
    resolved_title = _clean_text(title) or (existing_hyp["title"] if existing_hyp else "")

    check_result = await _run_precedent_check(
        project_id,
        idea_text=cleaned_idea,
        title=resolved_title,
        hypothesis_id=existing_hyp["id"] if existing_hyp else "",
        sources=sources,
        limit=max(1, min(30, int(limit or 8))),
        llm_fn=llm_fn,
    )
    saved_check = storage.save_precedent_check(
        project_id,
        hypothesis_id=existing_hyp["id"] if existing_hyp else "",
        idea_text=check_result["idea_text"] or cleaned_idea,
        title=check_result["title"] or resolved_title,
        novelty_verdict=check_result["novelty_verdict"],
        verdict_label=check_result["verdict_label"],
        queries=check_result["queries_used"],
        queries_used=check_result["queries_used"],
        sources_checked=check_result["sources_checked"],
        precedents=check_result["precedents"],
        summary=check_result["summary"],
        summary_meta=check_result.get("summary_meta"),
        differentiation_advice=check_result["differentiation_advice"],
        decomposed_facets=check_result["decomposed_facets"],
        confidence=check_result.get("confidence"),
        local_only=check_result["local_only"],
        warnings=check_result["warnings"],
        errors=check_result["errors"],
        mode=check_result["mode"],
    )

    updated_hyp: dict[str, Any] | None = None
    if existing_hyp:
        updated_hyp = storage.update_research_hypothesis(
            project_id,
            existing_hyp["id"],
            precedent_check=saved_check,
            novelty_verdict=saved_check["novelty_verdict"],
        )

    return {
        "ok": True,
        "check": saved_check,
        "hypothesis": updated_hyp,
    }


def _resolve_reviewers(
    project_id: str,
    *,
    profile_ids: list[str] | None = None,
    llm_fns: list[Callable[[str], Any]] | dict[str, Callable[[str], Any]] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Resolve live reviewers from injected callables or configured multi-model pool + primary model."""
    if llm_fns is not None:
        reviewers: list[dict[str, Any]] = []
        if isinstance(llm_fns, dict):
            for idx, (name, fn) in enumerate(llm_fns.items(), 1):
                if not callable(fn):
                    continue
                rid = str(name or f"reviewer_{idx}").strip()
                reviewers.append({
                    "id": rid,
                    "name": rid,
                    "model": rid,
                    "engine": "injected",
                    "invoke": fn,
                })
        else:
            for idx, fn in enumerate(llm_fns, 1):
                if not callable(fn):
                    continue
                fn_name = getattr(fn, "__name__", "") or f"reviewer_{idx}"
                rid = f"{fn_name}_{idx}" if fn_name == "<lambda>" else f"{fn_name}"
                if any(r["id"] == rid for r in reviewers):
                    rid = f"{rid}_{idx}"
                reviewers.append({
                    "id": rid,
                    "name": rid,
                    "model": rid,
                    "engine": "injected",
                    "invoke": fn,
                })
        return reviewers, 0

    app_cfg = load_config()
    if profile_ids:
        raw_participants = council._resolve_participants(app_cfg, list(profile_ids))
    else:
        pool_participants = council._resolve_participants(app_cfg, [])
        primary_participants = council._resolve_participants(app_cfg, ["primary"])
        raw_participants = [*pool_participants, *primary_participants]

    live_reviewers: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    blocked_count = 0

    for part in raw_participants:
        if part.participant_id in seen_ids:
            continue
        seen_ids.add(part.participant_id)
        if not council._participant_can_run_live(part):
            continue
        if app_cfg.privacy.mode == "local_only" and not part.is_local:
            blocked_count += 1
            continue

        if part.engine == "cli" and part.cli_agent is not None:
            cli_agent = part.cli_agent
            eff_model = part.model

            async def _invoke_cli(prompt_text: str, _agent=cli_agent, _model=eff_model, _cfg=app_cfg) -> str:
                res = await cli_agents.run_cli_agent(
                    agent=_agent,
                    prompt=prompt_text,
                    cwd=_cfg.default_workspace,
                    model_override=_model if _model != _agent.kind else "",
                    permission_override="ask",
                    include_bridge=False,
                    privacy=_cfg.privacy,
                    timeout_sec=min(120, _agent.timeout_sec),
                )
                if res.error and not res.text:
                    raise RuntimeError(res.error)
                return res.text.strip()

            live_reviewers.append({
                "id": part.participant_id,
                "name": part.name,
                "model": part.model,
                "engine": "cli",
                "invoke": _invoke_cli,
            })
        elif part.chat_cfg is not None:
            chat_cfg = part.chat_cfg

            async def _invoke_api(prompt_text: str, _chat=chat_cfg, _app=app_cfg, _pid=project_id) -> str:
                return await _call_chat_model(
                    _chat,
                    _app,
                    system_prompt=(
                        "你是严谨的科研假说盲审专家。请严格从先驱文献新颖性、可证伪性、现实可行性"
                        "与科学严谨性四个维度评议，只输出严格 JSON，严禁输出任何 elo 分数。"
                    ),
                    user_prompt=prompt_text,
                    project_id=_pid,
                    purpose="hypothesis_review",
                    max_tokens=1800,
                )

            live_reviewers.append({
                "id": part.participant_id,
                "name": part.name,
                "model": part.model,
                "engine": "api",
                "invoke": _invoke_api,
            })

    return live_reviewers[:4], blocked_count


def _format_hypothesis_for_review(hyp: dict[str, Any], label: str) -> str:
    verified_count = sum(1 for a in (hyp.get("evidence_anchors") or []) if a.get("quote_verified"))
    total_anchors = len(hyp.get("evidence_anchors") or [])
    pc = hyp.get("precedent_check") or {}
    precedents_brief = [
        {
            "title": p.get("title"),
            "year": p.get("year"),
            "doi": p.get("doi"),
            "overlap_score": p.get("overlap_score"),
            "risk_level": p.get("risk_level"),
        }
        for p in (pc.get("precedents") or [])[:5]
        if isinstance(p, dict)
    ]
    payload = {
        "label": label,
        "hypothesis_id": hyp["id"],
        "title": hyp.get("title", ""),
        "gap_summary": hyp.get("gap_summary", ""),
        "hypothesis_statement": hyp.get("hypothesis_statement", ""),
        "mechanism_rationale": hyp.get("mechanism_rationale", ""),
        "verified_evidence_anchors": f"{verified_count}/{total_anchors}",
        "evidence_anchors": hyp.get("evidence_anchors") or [],
        "novelty_verdict": hyp.get("novelty_verdict", "unchecked"),
        "top_precedents": precedents_brief,
        "feasibility": hyp.get("feasibility") or {},
        "falsification_test": hyp.get("falsification_test") or {},
    }
    return json.dumps(payload, ensure_ascii=False)


def _normalize_criteria_breakdown(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    return {key: data.get(key, "") for key in CRITERIA_KEYS}


def _parse_pairwise_ballot(
    raw_text: str,
    hyp_a: dict[str, Any],
    hyp_b: dict[str, Any],
    reviewer: dict[str, Any],
) -> dict[str, Any] | None:
    parsed = _strip_elo(_parse_json_response(raw_text, {}))
    if not isinstance(parsed, dict) or not parsed:
        return None
    id_a = hyp_a["id"]
    id_b = hyp_b["id"]
    raw_outcome = str(parsed.get("outcome") or "").strip().lower()
    raw_winner = str(parsed.get("winner_id") or parsed.get("winner") or "").strip()

    winner_id = ""
    loser_id = ""
    if raw_outcome == "tie" or raw_winner.lower() in {"tie", "draw"}:
        winner_id, loser_id = "", ""
    elif raw_winner == id_a or raw_winner.upper() == "A":
        winner_id, loser_id = id_a, id_b
    elif raw_winner == id_b or raw_winner.upper() == "B":
        winner_id, loser_id = id_b, id_a
    elif raw_winner.lower() not in {"none", ""}:
        raw_loser = str(parsed.get("loser_id") or "").strip()
        if raw_loser == id_a:
            winner_id, loser_id = id_b, id_a
        elif raw_loser == id_b:
            winner_id, loser_id = id_a, id_b
    else:
        raw_loser = str(parsed.get("loser_id") or "").strip()
        if raw_loser == id_a:
            winner_id, loser_id = id_b, id_a
        elif raw_loser == id_b:
            winner_id, loser_id = id_a, id_b

    outcome = "tie" if not winner_id else "win"
    rationale = _clean_text(parsed.get("rationale") or parsed.get("reasoning") or "")
    criteria = _normalize_criteria_breakdown(parsed.get("criteria_breakdown"))

    raw_revs = parsed.get("revision_suggestions")
    rev_a = ""
    rev_b = ""
    if isinstance(raw_revs, dict):
        rev_a = _clean_text(raw_revs.get(id_a) or raw_revs.get("A") or raw_revs.get("a") or "")
        rev_b = _clean_text(raw_revs.get(id_b) or raw_revs.get("B") or raw_revs.get("b") or "")
    elif isinstance(parsed.get("revision_suggestion"), str):
        rev_a = _clean_text(parsed.get("revision_suggestion"))
        rev_b = rev_a

    return {
        "reviewer_id": reviewer["id"],
        "reviewer_name": reviewer["name"],
        "reviewer_model": reviewer["model"],
        "winner_id": winner_id,
        "loser_id": loser_id,
        "outcome": outcome,
        "rationale": rationale,
        "criteria_breakdown": criteria,
        "revision_suggestions": {id_a: rev_a, id_b: rev_b},
    }


def _aggregate_criteria(ballots: list[dict[str, Any]]) -> dict[str, Any]:
    aggregated: dict[str, Any] = {}
    for key in CRITERIA_KEYS:
        entries: list[str] = []
        for ballot in ballots:
            val = (ballot.get("criteria_breakdown") or {}).get(key)
            if val is None or val == "":
                continue
            rendered = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else _clean_text(val)
            if rendered:
                entries.append(f"[{ballot['reviewer_name']}] {rendered}")
        aggregated[key] = " | ".join(entries) if entries else ""
    return aggregated


async def pairwise_review_hypotheses(
    project_id: str,
    *,
    hypothesis_ids: list[str],
    profile_ids: list[str] | None = None,
    llm_fns: list[Callable[[str], Any]] | dict[str, Callable[[str], Any]] | None = None,
) -> dict[str, Any]:
    """Run honest multi-model pairwise review (>=2 models), single-model critique (1 model), or refuse (0 models)."""
    dedup_ids: list[str] = []
    for raw_id in hypothesis_ids or []:
        hid = str(raw_id or "").strip()
        if hid and hid not in dedup_ids:
            dedup_ids.append(hid)

    selected: list[dict[str, Any]] = []
    for hid in dedup_ids:
        hyp = storage.get_research_hypothesis(project_id, hid)
        if hyp and hyp.get("project_id") == project_id:
            selected.append(hyp)

    if len(selected) < 2:
        raise ValueError("成对审稿至少需要选择 2 张属于当前项目的假说卡。")

    reviewers, blocked_count = _resolve_reviewers(project_id, profile_ids=profile_ids, llm_fns=llm_fns)
    if len(reviewers) == 0:
        err = REVIEW_MODEL_REQUIRED_MSG
        if blocked_count > 0:
            err = f"{REVIEW_MODEL_REQUIRED_MSG}（纯本地隐私模式已拦截 {blocked_count} 个云端模型。）"
        return {
            "ok": False,
            "review_mode": "requires_model",
            "requires_model": True,
            "model_error": err,
            "warning": "",
            "matches": [],
            "hypotheses": selected,
        }

    now = time.time()

    # ---- Exactly 1 live model: honest single-model critical review ----
    if len(reviewers) == 1:
        reviewer = reviewers[0]
        critiques: list[dict[str, Any]] = []
        updated_hyps: list[dict[str, Any]] = []
        failed_count = 0

        for hyp in selected:
            prompt = (
                "请对以下可证伪科研假说卡做单模型批判性同行审稿，严禁输出任何 elo 分数。\n"
                "请只返回 JSON：\n"
                "{\n"
                '  "rationale": "核心批判性审稿结论",\n'
                '  "criteria_breakdown": {\n'
                '    "novelty_vs_precedents": "对照先驱文献的新颖性评价",\n'
                '    "falsifiability": "可证伪性与阈值严谨性评价",\n'
                '    "feasibility": "现实可行性与失败模式评价",\n'
                '    "scientific_rigor": "证据锚点与机制严谨性评价"\n'
                "  },\n"
                '  "revision_suggestion": "可执行的具体修订建议"\n'
                "}\n\n"
                f"【待审假说卡】\n{_format_hypothesis_for_review(hyp, 'TARGET')}"
            )
            try:
                raw_text = await _invoke_llm_fn(reviewer["invoke"], prompt)
            except Exception:
                failed_count += 1
                updated_hyps.append(hyp)
                continue

            parsed = _strip_elo(_parse_json_response(raw_text, {}))
            if not isinstance(parsed, dict) or not parsed:
                if not raw_text:
                    failed_count += 1
                    updated_hyps.append(hyp)
                    continue
                parsed = {"rationale": raw_text[:1000]}

            rationale = _clean_text(parsed.get("rationale") or parsed.get("reasoning") or raw_text[:600])
            criteria = _normalize_criteria_breakdown(parsed.get("criteria_breakdown"))
            revision_suggestion = _clean_text(
                parsed.get("revision_suggestion")
                or (parsed.get("revision_suggestions") or {}).get(hyp["id"], "")
                if isinstance(parsed.get("revision_suggestions"), dict)
                else parsed.get("revision_suggestion") or ""
            )

            record = {
                "id": f"rev_{uuid.uuid4().hex[:10]}",
                "mode": "single_model_review",
                "review_mode": "single_model_review",
                "reviewer_id": reviewer["id"],
                "reviewer_name": reviewer["name"],
                "reviewer_model": reviewer["model"],
                "reviewer_models": [reviewer["name"]],
                "opponent_id": "",
                "opponent_title": "",
                "outcome": "critique",
                "rationale": rationale,
                "criteria_breakdown": criteria,
                "revision_suggestion": revision_suggestion,
                "created_at": now,
            }
            history = [*(hyp.get("review_history") or []), record]
            updated = storage.update_research_hypothesis(
                project_id,
                hyp["id"],
                review_history=history,
            )
            updated_hyps.append(updated or hyp)
            critiques.append({"hypothesis_id": hyp["id"], **record})

        if not critiques:
            return {
                "ok": False,
                "review_mode": "requires_model",
                "requires_model": True,
                "model_error": "单模型审稿调用全部失败，未写入审稿记录，请检查模型配置后重试。",
                "warning": "",
                "matches": [],
                "hypotheses": selected,
            }

        warn = SINGLE_MODEL_REVIEW_WARNING
        if failed_count > 0:
            warn = f"{warn}（其中 {failed_count} 张假说卡调用失败已跳过。）"

        return {
            "ok": True,
            "review_mode": "single_model_review",
            "requires_model": False,
            "model_error": "",
            "warning": warn,
            "reviewers": [{"id": reviewer["id"], "name": reviewer["name"], "model": reviewer["model"]}],
            "matches": [],
            "critiques": critiques,
            "hypotheses": updated_hyps,
        }

    # ---- >=2 live models: Google AI Co-Scientist style lightweight pairwise debate review ----
    pairs = list(itertools.combinations(selected, 2))[:3]
    hyp_state: dict[str, dict[str, Any]] = {
        h["id"]: {
            **h,
            "review_history": list(h.get("review_history") or []),
            "pairwise_wins": int(h.get("pairwise_wins") or 0),
            "pairwise_losses": int(h.get("pairwise_losses") or 0),
        }
        for h in selected
    }
    matches: list[dict[str, Any]] = []
    pair_warnings: list[str] = []

    for hyp_a, hyp_b in pairs:
        prompt = (
            "你是科研假说双盲成对审稿评委。请对比下方两张候选假说卡（A 与 B），严禁输出任何 elo 分数。\n"
            "评判维度：novelty_vs_precedents（相对先驱文献的新颖性）、falsifiability（可证伪性与阈值清晰度）、"
            "feasibility（现实可行性与风险预案）、scientific_rigor（已核验文献锚点与机制严谨性）。\n"
            "请只返回严格 JSON：\n"
            "{\n"
            f'  "winner_id": "{hyp_a["id"]} 或 {hyp_b["id"]}（平局填空字符串）",\n'
            f'  "loser_id": "{hyp_b["id"]} 或 {hyp_a["id"]}（平局填空字符串）",\n'
            '  "outcome": "win 或 tie",\n'
            '  "rationale": "成对比较裁决依据",\n'
            '  "criteria_breakdown": {\n'
            '    "novelty_vs_precedents": "...",\n'
            '    "falsifiability": "...",\n'
            '    "feasibility": "...",\n'
            '    "scientific_rigor": "..."\n'
            "  },\n"
            '  "revision_suggestions": {\n'
            f'    "{hyp_a["id"]}": "给假说 A 的修订建议",\n'
            f'    "{hyp_b["id"]}": "给假说 B 的修订建议"\n'
            "  }\n"
            "}\n\n"
            f"【候选假说 A】\n{_format_hypothesis_for_review(hyp_a, 'A')}\n\n"
            f"【候选假说 B】\n{_format_hypothesis_for_review(hyp_b, 'B')}"
        )

        async def _run_ballot(rev: dict[str, Any]) -> dict[str, Any] | None:
            try:
                raw_text = await _invoke_llm_fn(rev["invoke"], prompt)
            except Exception:
                return None
            return _parse_pairwise_ballot(raw_text, hyp_a, hyp_b, rev)

        ballot_results = await asyncio.gather(*(_run_ballot(rev) for rev in reviewers))
        ballots = [b for b in ballot_results if b is not None]

        if len(ballots) < 2:
            pair_warnings.append(
                f"假说「{hyp_a['title'][:24]}」vs「{hyp_b['title'][:24]}」有效审稿模型不足 2 个，已跳过本次成对裁决。"
            )
            continue

        id_a = hyp_a["id"]
        id_b = hyp_b["id"]
        votes_a = sum(1 for b in ballots if b["winner_id"] == id_a)
        votes_b = sum(1 for b in ballots if b["winner_id"] == id_b)
        if votes_a > votes_b:
            winner_id, loser_id, match_outcome = id_a, id_b, "win"
        elif votes_b > votes_a:
            winner_id, loser_id, match_outcome = id_b, id_a, "win"
        else:
            winner_id, loser_id, match_outcome = "", "", "tie"

        aggregated_rationale = "；".join(
            f"[{b['reviewer_name']}] {b['rationale']}" for b in ballots if b.get("rationale")
        )
        aggregated_criteria = _aggregate_criteria(ballots)
        rev_a = "；".join(
            f"[{b['reviewer_name']}] {b['revision_suggestions'][id_a]}"
            for b in ballots
            if b.get("revision_suggestions", {}).get(id_a)
        )
        rev_b = "；".join(
            f"[{b['reviewer_name']}] {b['revision_suggestions'][id_b]}"
            for b in ballots
            if b.get("revision_suggestions", {}).get(id_b)
        )

        match_id = f"match_{uuid.uuid4().hex[:10]}"
        match_record = {
            "id": match_id,
            "match_id": match_id,
            "review_mode": "multi_model_pairwise",
            "hypothesis_a_id": id_a,
            "hypothesis_b_id": id_b,
            "hypothesis_a_title": hyp_a["title"],
            "hypothesis_b_title": hyp_b["title"],
            "winner_id": winner_id,
            "loser_id": loser_id,
            "outcome": match_outcome,
            "votes": {id_a: votes_a, id_b: votes_b, "tie": len(ballots) - votes_a - votes_b},
            "rationale": aggregated_rationale,
            "criteria_breakdown": aggregated_criteria,
            "revision_suggestions": {id_a: rev_a, id_b: rev_b},
            "reviewer_models": [b["reviewer_name"] for b in ballots],
            "reviewer_ballots": ballots,
            "created_at": now,
        }
        matches.append(match_record)

        # Update transparent wins/losses and review_history for both hypotheses (never Elo!)
        for cur_id, opp, rev_text in (
            (id_a, hyp_b, rev_a),
            (id_b, hyp_a, rev_b),
        ):
            if winner_id == cur_id:
                card_outcome = "win"
                hyp_state[cur_id]["pairwise_wins"] += 1
            elif loser_id == cur_id:
                card_outcome = "loss"
                hyp_state[cur_id]["pairwise_losses"] += 1
            else:
                card_outcome = "tie"

            hyp_state[cur_id]["review_history"].append({
                "id": f"rev_{uuid.uuid4().hex[:10]}",
                "match_id": match_id,
                "mode": "multi_model_pairwise",
                "review_mode": "multi_model_pairwise",
                "reviewers": [b["reviewer_name"] for b in ballots],
                "reviewer_models": [b["reviewer_name"] for b in ballots],
                "opponent_id": opp["id"],
                "opponent_title": opp["title"],
                "winner_id": winner_id,
                "loser_id": loser_id,
                "outcome": card_outcome,
                "rationale": aggregated_rationale,
                "criteria_breakdown": aggregated_criteria,
                "revision_suggestion": rev_text,
                "created_at": now,
            })

    if not matches:
        return {
            "ok": False,
            "review_mode": "requires_model",
            "requires_model": True,
            "model_error": "多模型成对审稿未能获得至少 2 个模型的有效响应，未更新胜负与审稿记录，请检查模型配置后重试。",
            "warning": "；".join(pair_warnings),
            "matches": [],
            "hypotheses": selected,
        }

    persisted_hyps: list[dict[str, Any]] = []
    for hyp in selected:
        st = hyp_state[hyp["id"]]
        updated = storage.update_research_hypothesis(
            project_id,
            hyp["id"],
            review_history=st["review_history"],
            pairwise_wins=st["pairwise_wins"],
            pairwise_losses=st["pairwise_losses"],
        )
        persisted_hyps.append(updated or st)

    return {
        "ok": True,
        "review_mode": "multi_model_pairwise",
        "requires_model": False,
        "model_error": "",
        "warning": "；".join(pair_warnings),
        "reviewers": [{"id": r["id"], "name": r["name"], "model": r["model"]} for r in reviewers],
        "matches": matches,
        "hypotheses": persisted_hyps,
    }


def build_experiment_handoff_prompt(hypothesis: dict[str, Any]) -> str:
    """Build a structured, evidence-grounded experiment design prompt from a hypothesis card."""
    title = _clean_text(hypothesis.get("title") or "未命名假说")
    gap_summary = _clean_text(hypothesis.get("gap_summary") or "（未填写）")
    statement = _clean_text(hypothesis.get("hypothesis_statement") or "（未填写）")
    mechanism = _clean_text(hypothesis.get("mechanism_rationale") or "（未填写）")

    anchors = [a for a in (hypothesis.get("evidence_anchors") or []) if isinstance(a, dict)]
    verified_anchors = [a for a in anchors if a.get("quote_verified")]
    unverified_count = len(anchors) - len(verified_anchors)

    anchor_lines: list[str] = []
    for idx, a in enumerate(verified_anchors, 1):
        loc = f"p.{a['page_number']}" if a.get("page_number") else (a.get("source_scope") or "abstract")
        doi_part = f" | DOI: {a['doi']}" if a.get("doi") else ""
        year_part = f" ({a['year']})" if a.get("year") else ""
        anchor_lines.append(
            f"{idx}. {a.get('title') or a.get('paper_id')}{year_part}{doi_part} [{loc}]：\"{a.get('exact_quote', '')}\""
        )
    if not anchor_lines:
        anchor_lines.append("- 当前暂无已通过原文分块核验的文献锚点，请先在项目文献库中核验关键引文。")
    if unverified_count > 0:
        anchor_lines.append(f"- 注意：另有 {unverified_count} 条未核验引用已排除，不得作为已验证依据使用。")

    pc = hypothesis.get("precedent_check") if isinstance(hypothesis.get("precedent_check"), dict) else {}
    novelty_verdict = str(hypothesis.get("novelty_verdict") or pc.get("novelty_verdict") or "unchecked")
    verdict_label = _clean_text(pc.get("verdict_label") or "")
    precedents = [p for p in (pc.get("precedents") or []) if isinstance(p, dict)]
    precedent_lines: list[str] = []
    for idx, p in enumerate(precedents[:6], 1):
        doi_or_url = p.get("doi") or p.get("url") or "无 DOI"
        year_part = f" ({p['year']})" if p.get("year") else ""
        overlap = p.get("overlap_score")
        overlap_part = f" | 重合度 {overlap:.2f}" if isinstance(overlap, (int, float)) else ""
        precedent_lines.append(
            f"{idx}. {p.get('title', '未命名先驱文献')}{year_part} | DOI/链接：{doi_or_url}{overlap_part}"
        )
    if not precedent_lines:
        precedent_lines.append("- 暂未记录高相关先驱文献；实验设计仍需与领域经典基线做定量对照。")

    feas = hypothesis.get("feasibility") if isinstance(hypothesis.get("feasibility"), dict) else {}
    chars = _as_str_list(feas.get("required_characterization_or_data") or [])
    failures = _as_str_list(feas.get("key_failure_modes") or [])

    fals = hypothesis.get("falsification_test") if isinstance(hypothesis.get("falsification_test"), dict) else {}
    controls = _as_str_list(fals.get("control_groups") or [])
    metrics = _as_str_list(fals.get("quantitative_metrics") or [])

    review_notes = [
        _clean_text(r.get("revision_suggestion"))
        for r in (hypothesis.get("review_history") or [])
        if isinstance(r, dict) and _clean_text(r.get("revision_suggestion"))
    ][-3:]

    sections = [
        f"# 可证伪科研假说实验设计任务：{title}",
        "",
        "## 1. 研究空白与核心假说",
        f"- **研究空白**：{gap_summary}",
        f"- **假说陈述**：{statement}",
        f"- **机制推演**：{mechanism}",
        "",
        "## 2. 已核验文献证据锚点",
        *anchor_lines,
        "",
        "## 3. 先驱文献反查新与差异化边界",
        f"- **新颖性判定**：`{novelty_verdict}`" + (f"（{verdict_label}）" if verdict_label else ""),
        "- **需明确差异化的先驱论文**：",
        *precedent_lines,
        "",
        "## 4. 现实可行性硬约束",
        f"- **合成/实现难度**：{_clean_text(feas.get('synthesis_or_impl_difficulty')) or '（待评估）'}",
        f"- **必需表征/数据**：{', '.join(chars) if chars else '（待补充）'}",
        f"- **算力/资源成本**：{_clean_text(feas.get('compute_or_resource_cost')) or '（待评估）'}",
        f"- **主要失败模式**：{'; '.join(failures) if failures else '（待识别）'}",
        f"- **缓解预案**：{_clean_text(feas.get('mitigation_plan')) or '（待制定）'}",
        "",
        "## 5. MVP 可证伪验证实验与证伪阈值",
        f"- **最小可证伪实验 (MVP)**：{_clean_text(fals.get('mvp_experiment')) or '（待细化）'}",
        f"- **对照组设置**：{'; '.join(controls) if controls else '（需补充阴性/阳性基线对照）'}",
        f"- **定量指标**：{'; '.join(metrics) if metrics else '（需明确主指标与统计检验）'}",
        f"- **证伪阈值**：{_clean_text(fals.get('falsification_threshold')) or '（必须先锁定定量证伪阈值）'}",
        f"- **预计验证周期**：{_clean_text(fals.get('expected_timeline')) or '（待估）'}",
    ]

    if review_notes:
        sections.extend([
            "",
            "## 6. 审稿修订要点",
            *[f"- {note}" for note in review_notes],
        ])

    sections.extend([
        "",
        "## 执行要求",
        "请基于上述假说卡、已核验文献锚点、先驱论文差异化要求与现实可行性硬约束，制定可直接执行的分步实验/计算验证方案（含对照组、样本量或参数网格、统计判定标准、失败分支处理），严禁编造文献或未运行的实验结果。",
    ])
    return "\n".join(sections)
